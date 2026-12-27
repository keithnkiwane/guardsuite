"""Wrappers around the vendored LeakGuard, KYCGuard, and AMLGuard engines.

Every metric returned here is computed by the real engine on the supplied or
generated records. Nothing in this module invents scores or totals.
"""
from __future__ import annotations

import io
import math
from typing import Any

import pandas as pd

from .paths import ensure_engine_paths

ensure_engine_paths()

from amlguard.datagen import START, Dataset, generate as aml_generate  # noqa: E402
from amlguard.explain import Explainer, baseline, check_citations, family_effects  # noqa: E402
from amlguard.features import build_features  # noqa: E402
from amlguard.policy import AUTO_CLEAR, decide, fit_thresholds  # noqa: E402
from amlguard.rules import run_rules  # noqa: E402
from amlguard.sar import draft_sar  # noqa: E402
from amlguard.scoring import MODEL_VERSION, evaluate, score, time_split, train  # noqa: E402
from amlguard import POLICY_VERSION  # noqa: E402
from kycguard.config import Config  # noqa: E402
from kycguard.engine import review_queue, screen_batch  # noqa: E402
from kycguard.generate import generate as kyc_generate, make_lists  # noqa: E402
from kycguard.mrz import check_digit  # noqa: E402
from kycguard.web import parse_applicants  # noqa: E402
from kycguard import policy as kyc_policy  # noqa: E402
from leakguard.universal.packs import PACKS  # noqa: E402
from leakguard.universal.service import AnalyzeError, analyze, packs_list, schema  # noqa: E402

SYNTHETIC_NOTICE = (
    "SYNTHETIC DATA. Sample numbers reflect synthetic test data, not a live bank or client."
)

LEAK_UPLOAD_BYTES = 4_400_000
KYC_UPLOAD_BYTES = 1_000_000
AML_UPLOAD_BYTES = 4_400_000

AML_SAMPLE = {
    "n_customers": 4000,
    "n_tx": 80000,
    "days": 150,
    "seed": 7,
    "case_rate": 0.006,
}
KYC_SAMPLE = {"seed": 1, "n": 80, "profile": "hard"}
LEAK_DEFAULT_PACK = "banking"

CUSTOMER_COLUMNS = [
    "customer_id",
    "segment",
    "home_country",
    "risk_tier",
    "pep",
    "kyc_pending",
    "account_age_days",
    "expected_monthly_volume",
]
TX_COLUMNS = ["tx_id", "ts", "src", "dst", "amount", "channel", "dst_country"]


class EngineError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


def jsonable(value: Any) -> Any:
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return None
        return value
    if isinstance(value, dict):
        return {str(k): jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(v) for v in value]
    if hasattr(value, "item"):
        try:
            return jsonable(value.item())
        except Exception:
            pass
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def leak_packs() -> dict:
    data = packs_list()
    data["notice"] = SYNTHETIC_NOTICE
    return jsonable(data)


def leak_schema(pack: str) -> dict:
    try:
        return jsonable(schema(pack))
    except AnalyzeError as exc:
        raise EngineError(exc.message, exc.status) from exc


def run_leakguard(*, pack: str, sample: bool, files: dict[str, bytes] | None = None, as_of: str | None = None) -> dict:
    try:
        result = analyze(pack, files=files, sample=sample, as_of=as_of)
    except AnalyzeError as exc:
        raise EngineError(exc.message, exc.status) from exc
    result = jsonable(result)
    result["module"] = "leakguard"
    result["notice"] = SYNTHETIC_NOTICE if sample else (
        "Uploaded files are processed by the LeakGuard engine. Confirm the source before acting on findings."
    )
    summary = {
        "pack": result["pack"],
        "title": result["title"],
        "total_findings": result["total_findings"],
        "total_estimated_loss_usd": result["total_estimated_loss_usd"],
        "overbilling_findings": result["overbilling_risk"]["findings"],
        "overbilling_amount_usd": result["overbilling_risk"]["amount_usd"],
        "rows": result["rows"],
        "as_of": result["as_of"],
        "open_items": result["total_findings"] + result["overbilling_risk"]["findings"],
    }
    return {"summary": summary, "result": result, "synthetic": bool(sample), "title": f"LeakGuard · {result['title']}"}


def _kyc_summary(screened: dict) -> dict:
    counts = screened["counts"]
    return {
        "count": screened["count"],
        "approve": counts.get(kyc_policy.APPROVE, 0),
        "review": counts.get(kyc_policy.REVIEW, 0),
        "reject_recommended": counts.get(kyc_policy.REJECT, 0),
        "queue_size": screened["queue_size"],
        "assumed_analyst_minutes": screened["assumed_analyst_minutes"],
        "assumption": screened["assumption"],
        "open_items": screened["queue_size"],
    }


def _screen_applicants(applicants: list[dict]) -> dict:
    cfg = Config()
    sanctions, peps = make_lists(seed=7)
    results = screen_batch(applicants, sanctions, peps, cfg)
    queue = review_queue(results)
    counts = {d: sum(1 for r in results if r["decision"] == d) for d in (kyc_policy.APPROVE, kyc_policy.REVIEW, kyc_policy.REJECT)}
    by_id = {a.get("applicant_id"): a for a in applicants}
    for row in results:
        src = by_id.get(row["applicant_id"], {})
        row["full_name"] = src.get("full_name", "")
        row["nationality"] = src.get("nationality", "")
    return {
        "count": len(results),
        "counts": counts,
        "queue_size": len(queue),
        "assumed_analyst_minutes": round(len(queue) * cfg.review_minutes),
        "assumption": f"{cfg.review_minutes:g} minutes per case is an ASSUMPTION, not a measurement",
        "watch_lists": "SYNTHETIC (invented names; not real sanctions or PEP data)",
        "config": cfg.as_dict(),
        "config_digest": cfg.digest(),
        "queue": queue,
        "results": results,
        "applicants": applicants,
    }


def run_kycguard_sample(*, include_overlap: bool = False) -> dict:
    generated = kyc_generate(KYC_SAMPLE["seed"], KYC_SAMPLE["n"], KYC_SAMPLE["profile"])
    applicants = list(generated["applicants"])
    if include_overlap:
        from .overlap import kyc_overlap_applicants

        applicants.extend(kyc_overlap_applicants())
    screened = jsonable(_screen_applicants(applicants))
    screened["module"] = "kycguard"
    screened["source"] = "sample"
    screened["notice"] = SYNTHETIC_NOTICE
    screened["generator"] = generated["meta"]
    return {
        "summary": _kyc_summary(screened),
        "result": screened,
        "synthetic": True,
        "title": "KYCGuard · synthetic applicants",
    }


def run_kycguard_csv(body: bytes, content_type: str = "") -> dict:
    try:
        applicants = parse_applicants(body, content_type)
    except Exception as exc:
        raise EngineError(str(exc)) from exc
    screened = jsonable(_screen_applicants(applicants))
    screened["module"] = "kycguard"
    screened["source"] = "upload"
    screened["notice"] = "Uploaded applicant records were screened by KYCGuard against synthetic watch lists."
    return {
        "summary": _kyc_summary(screened),
        "result": screened,
        "synthetic": False,
        "title": "KYCGuard · uploaded batch",
    }


def run_kycguard_form(fields: dict) -> dict:
    record = {k: fields.get(k) for k in (
        "applicant_id", "full_name", "dob", "nationality", "country_of_residence", "id_type",
        "id_number", "id_check_digit", "id_issue_date", "id_expiry_date", "phone", "address",
        "selfie_match", "doc_ocr_confidence", "agent_id",
    ) if fields.get(k) not in (None, "")}
    if not record.get("full_name") or not record.get("dob"):
        raise EngineError("Full name and date of birth are required.")
    record.setdefault("applicant_id", "FORM-0001")
    number = str(record.get("id_number", "")).strip()
    if number and record.get("id_check_digit") in (None, ""):
        try:
            record["id_check_digit"] = check_digit(number)
        except ValueError as exc:
            raise EngineError("Document number contains characters the check-digit rule cannot read.") from exc
    for key in ("id_check_digit",):
        if key in record:
            record[key] = int(record[key])
    for key in ("selfie_match", "doc_ocr_confidence"):
        if key in record:
            record[key] = float(record[key])
    screened = jsonable(_screen_applicants([record]))
    screened["module"] = "kycguard"
    screened["source"] = "form"
    screened["notice"] = "This applicant was screened by KYCGuard against synthetic watch lists."
    return {
        "summary": _kyc_summary(screened),
        "result": screened,
        "synthetic": False,
        "title": f"KYCGuard · {record.get('full_name')}",
    }


def _truthy(value) -> int:
    if isinstance(value, str):
        return 1 if value.strip().lower() in {"1", "true", "yes", "y"} else 0
    return 1 if bool(value) else 0


def dataset_from_csv(customers_csv: bytes, transactions_csv: bytes) -> tuple[Dataset, bool]:
    try:
        customers = pd.read_csv(io.BytesIO(customers_csv))
        transactions = pd.read_csv(io.BytesIO(transactions_csv))
    except Exception as exc:
        raise EngineError("Could not read the uploaded CSV files.") from exc
    missing_c = [c for c in CUSTOMER_COLUMNS if c not in customers.columns]
    missing_t = [c for c in TX_COLUMNS if c not in transactions.columns]
    if missing_c:
        raise EngineError("customers.csv is missing columns: " + ", ".join(missing_c))
    if missing_t:
        raise EngineError("transactions.csv is missing columns: " + ", ".join(missing_t))
    if len(customers) == 0 or len(transactions) == 0:
        raise EngineError("Both customer and transaction files must contain rows.")
    if len(customers) > 20000 or len(transactions) > 200000:
        raise EngineError("Upload is larger than the workspace limit (20,000 customers or 200,000 transactions).")
    customers = customers.copy()
    transactions = transactions.copy()
    customers["customer_id"] = customers["customer_id"].astype(int)
    customers["pep"] = customers["pep"].map(_truthy).astype(int)
    customers["kyc_pending"] = customers["kyc_pending"].map(_truthy).astype(int)
    customers["account_age_days"] = customers["account_age_days"].astype(int)
    customers["expected_monthly_volume"] = customers["expected_monthly_volume"].astype(float)
    if "cash_heavy" not in customers.columns:
        customers["cash_heavy"] = 0
    transactions["ts"] = pd.to_datetime(transactions["ts"], utc=False)
    transactions["src"] = transactions["src"].astype(int)
    transactions["dst"] = transactions["dst"].astype(int)
    transactions["amount"] = transactions["amount"].astype(float)
    labelled = "is_laundering" in transactions.columns
    if not labelled:
        transactions["is_laundering"] = 0
    else:
        transactions["is_laundering"] = transactions["is_laundering"].map(_truthy).astype(int)
    if "case_id" not in transactions.columns:
        transactions["case_id"] = -1
    transactions = transactions.sort_values("ts", kind="stable").reset_index(drop=True)
    transactions["tx_id"] = range(len(transactions))
    start = transactions["ts"].min().normalize()
    transactions["day"] = ((transactions["ts"] - start).dt.total_seconds() // 86400).astype(int)
    days = int(transactions["day"].max()) + 1
    cases = pd.DataFrame(columns=["case_id", "typology", "stealth", "start_day", "subjects"])
    return Dataset(customers, transactions, cases, days), labelled


def _train_bundle(ds: Dataset, seed: int):
    alerts = run_rules(ds.transactions)
    if len(alerts) < 40:
        raise EngineError("The AMLGuard rules produced too few alerts to train and triage this file.")
    features, ctx = build_features(ds, alerts)
    labels = alerts.label.to_numpy()
    if int(labels.sum()) < 4:
        raise EngineError("Training needs labelled alerts. Upload transactions with is_laundering, or use the synthetic sample.")
    train_mask, valid_mask, test_mask = time_split(alerts)
    if train_mask.sum() < 20 or valid_mask.sum() < 5:
        raise EngineError("The alert history is too short for the AMLGuard time split.")
    model = train(features[train_mask], labels[train_mask], seed=seed)
    scores = score(model, features)
    thresholds = fit_thresholds(labels[valid_mask], scores[valid_mask], target_recall=0.99)
    return alerts, features, ctx, model, scores, thresholds, train_mask, valid_mask, test_mask


def _network_view(ds: Dataset, alert, ctx: dict) -> dict:
    subject = int(alert.customer_id)
    day = int(alert.alert_day)
    tx = ds.transactions
    window = tx[(tx.day >= day - 29) & (tx.day <= day)]
    nodes = {subject: {"id": subject, "kind": "subject", "label": str(subject)}}
    info = ctx.get(int(alert.alert_id), {})
    for member in info.get("ring_members", []):
        member = int(member)
        if member >= 0:
            nodes[member] = {"id": member, "kind": "subject" if member == subject else "ring", "label": str(member)}
    for member in info.get("confirmed_neighbors", []):
        member = int(member)
        if member >= 0 and member not in nodes:
            nodes[member] = {"id": member, "kind": "confirmed", "label": str(member)}
    subject_window = window[(window.src == subject) | (window.dst == subject)]
    for row in subject_window.itertuples(index=False):
        src, dst = int(row.src), int(row.dst)
        other = dst if src == subject else src
        if other < 0 or other == subject:
            continue
        nodes.setdefault(other, {"id": other, "kind": "counterparty", "label": str(other)})
    keep = set(list(nodes)[:16])
    nodes = {nid: nodes[nid] for nid in keep}
    grouped: dict[tuple[int, int], float] = {}
    for row in window.itertuples(index=False):
        src, dst = int(row.src), int(row.dst)
        if src in nodes and dst in nodes and src != dst:
            grouped[(src, dst)] = grouped.get((src, dst), 0.0) + float(row.amount)
    edges = [{"from": src, "to": dst, "amount": round(amount, 2)} for (src, dst), amount in grouped.items()]
    edges.sort(key=lambda edge: -edge["amount"])
    return {"subject": subject, "nodes": list(nodes.values()), "edges": edges[:36]}


def _triage_dataset(ds: Dataset, *, synthetic: bool, labelled: bool, seed: int, train_on: Dataset | None = None) -> dict:
    alerts = run_rules(ds.transactions)
    if len(alerts) == 0:
        raise EngineError("AMLGuard rules produced no alerts for this data.")
    features, ctx = build_features(ds, alerts)
    if train_on is None:
        alerts, features, ctx, model, scores, thresholds, train_mask, valid_mask, test_mask = _train_bundle(ds, seed)
        train_features = features
        labels = alerts.label.to_numpy()
        evaluation = None
        if labelled and test_mask.any() and len(set(labels[test_mask].tolist())) > 1:
            evaluation = jsonable(evaluate(labels[test_mask], scores[test_mask]))
        train_note = "Model trained on the older slice of this dataset; thresholds fitted on the validation slice."
    else:
        _, train_features, _, model, _, thresholds, train_mask, _, _ = _train_bundle(train_on, seed)
        scores = score(model, features)
        evaluation = None
        train_note = (
            "Uploaded transactions had no is_laundering labels, so the model and thresholds were fitted on the "
            "built-in synthetic sample and then applied to the uploaded alerts."
        )
    decisions = decide(scores, features, thresholds)
    base = baseline(train_features[train_mask])
    effects = family_effects(model, features, base)
    explainer = Explainer(ds, alerts, ctx)
    customers = ds.customers.set_index("customer_id")
    queue = []
    citation_problems = 0
    for pos, decision in decisions.iterrows():
        alert = alerts.loc[pos]
        human = decision.action != AUTO_CLEAR
        explanation = explainer.explain(int(pos), features, effects) if human else None
        if explanation:
            citation_problems += len(check_citations(explanation, ds, alerts))
        evidence_ids = [int(t) for t in list(alert.evidence)[:40]]
        detail_cols = ["tx_id", "ts", "src", "dst", "amount", "channel"]
        detail = ds.transactions.loc[evidence_ids, detail_cols]
        customer = customers.loc[int(alert.customer_id)]
        item = {
            "alert_id": int(alert.alert_id),
            "rule": str(alert.rule),
            "customer_id": int(alert.customer_id),
            "alert_day": int(alert.alert_day),
            "trigger_amount": float(alert.trigger_amount),
            "score": float(decision.score),
            "action": str(decision.action),
            "guards": list(decision.guards),
            "status": "CLEARED_AUTO" if decision.action == AUTO_CLEAR else "OPEN",
            "explanation": explanation,
            "customer": {k: jsonable(customer[k]) for k in customer.index},
            "evidence_detail": [
                {
                    "tx_id": int(r.tx_id),
                    "ts": str(r.ts),
                    "src": int(r.src),
                    "dst": int(r.dst),
                    "amount": float(r.amount),
                    "channel": str(r.channel),
                }
                for r in detail.itertuples(index=False)
            ],
            "network": _network_view(ds, alert, ctx) if human else {"subject": int(alert.customer_id), "nodes": [], "edges": []},
        }
        if labelled:
            item["label"] = int(alert.label)
        queue.append(item)
    queue.sort(key=lambda row: (-row["score"], row["alert_id"]))
    counts = {
        "AUTO_CLEAR": sum(1 for row in queue if row["action"] == "AUTO_CLEAR"),
        "REVIEW": sum(1 for row in queue if row["action"] == "REVIEW"),
        "ESCALATE": sum(1 for row in queue if row["action"] == "ESCALATE"),
    }
    summary = {
        "customers": int(len(ds.customers)),
        "transactions": int(len(ds.transactions)),
        "alerts": len(queue),
        "auto_clear": counts["AUTO_CLEAR"],
        "review": counts["REVIEW"],
        "escalate": counts["ESCALATE"],
        "open_items": counts["REVIEW"] + counts["ESCALATE"],
        "thresholds": thresholds.as_dict(),
        "model_version": MODEL_VERSION,
        "policy_version": POLICY_VERSION,
        "citation_problems": citation_problems,
        "labelled": labelled,
        "evaluation": evaluation,
        "train_note": train_note,
    }
    result = {
        "module": "amlguard",
        "notice": SYNTHETIC_NOTICE if synthetic else train_note,
        "summary": summary,
        "queue": queue,
        "start": str(START.date()) if synthetic else str(ds.transactions.ts.min().date()),
    }
    return {
        "summary": summary,
        "result": jsonable(result),
        "synthetic": synthetic,
        "title": "AMLGuard · synthetic alerts" if synthetic else "AMLGuard · uploaded transactions",
    }


_SAMPLE_DATASET = None


def sample_aml_dataset() -> Dataset:
    global _SAMPLE_DATASET
    if _SAMPLE_DATASET is None:
        _SAMPLE_DATASET = aml_generate(**AML_SAMPLE)
    return _SAMPLE_DATASET


def run_amlguard_sample(*, include_overlap: bool = False) -> dict:
    ds = sample_aml_dataset()
    if include_overlap:
        from .overlap import append_aml_overlap

        customers, transactions = append_aml_overlap(ds.customers, ds.transactions)
        days = int(transactions["day"].max()) + 1
        ds = Dataset(customers, transactions, ds.cases, days)
    return _triage_dataset(ds, synthetic=True, labelled=True, seed=AML_SAMPLE["seed"])


def run_workspace_sample(module: str) -> dict:
    """Synthetic sample used by the sample workspace, including the overlap cohort."""
    if module == "leakguard":
        from .overlap import leak_sample_files

        payload = run_leakguard(pack=LEAK_DEFAULT_PACK, sample=False, files=leak_sample_files(), as_of="2026-06-29")
        payload["synthetic"] = True
        payload["result"]["synthetic"] = True
        payload["result"]["notice"] = SYNTHETIC_NOTICE
        payload["title"] = "LeakGuard · Banking"
        return payload
    if module == "kycguard":
        return run_kycguard_sample(include_overlap=True)
    if module == "amlguard":
        return run_amlguard_sample(include_overlap=True)
    raise EngineError("Unknown sample module.")


def run_amlguard_upload(customers_csv: bytes, transactions_csv: bytes) -> dict:
    ds, labelled = dataset_from_csv(customers_csv, transactions_csv)
    train_on = None if labelled else sample_aml_dataset()
    if not labelled:
        # Confirm the sample can train before scoring the upload.
        sample_aml_dataset()
    return _triage_dataset(ds, synthetic=False, labelled=labelled, seed=AML_SAMPLE["seed"], train_on=train_on)


def sar_text(alert: dict) -> str:
    rec = {
        "alert_id": alert["alert_id"],
        "rule": alert["rule"],
        "alert_day": alert["alert_day"],
        "score": alert["score"],
        "customer_id": alert["customer_id"],
        "customer": alert["customer"],
        "evidence_detail": alert["evidence_detail"],
        "explanation": alert.get("explanation"),
        "guards": alert.get("guards") or [],
    }
    text = draft_sar(rec)
    if "DRAFT" not in text.splitlines()[0]:
        text = "DRAFT SUSPICIOUS ACTIVITY REPORT - NOT FILED - REQUIRES ANALYST APPROVAL\n" + text
    return text


def leak_pack_names() -> list[str]:
    return sorted(PACKS)
