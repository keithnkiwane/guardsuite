from __future__ import annotations

import csv
import html
import io
import json
import secrets

from . import audit, db
from .auth import iso


def save_run(company_id: str, module: str, source: str, payload: dict) -> dict:
    run_id = secrets.token_hex(16)
    db.execute(
        "INSERT INTO runs (id, company_id, module, source, synthetic, title, summary_json, result_json, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            run_id,
            company_id,
            module,
            source,
            1 if payload["synthetic"] else 0,
            payload["title"],
            json.dumps(payload["summary"]),
            json.dumps(payload["result"]),
            iso(),
        ),
    )
    audit.append(company_id, "system", "RUN_SAVED", {"module": module, "source": source, "title": payload["title"]}, run_id=run_id)
    return get_run(company_id, run_id)


def get_run(company_id: str, run_id: str) -> dict | None:
    row = db.query_one(
        "SELECT id, company_id, module, source, synthetic, title, summary_json, result_json, created_at "
        "FROM runs WHERE id = ? AND company_id = ?",
        (run_id, company_id),
    )
    if not row:
        return None
    row["summary"] = json.loads(row.pop("summary_json"))
    row["result"] = json.loads(row.pop("result_json"))
    row["synthetic"] = bool(row["synthetic"])
    row["reviews"] = list_reviews(company_id, run_id)
    return row


def list_runs(company_id: str, module: str | None = None) -> list[dict]:
    if module:
        rows = db.query(
            "SELECT id, module, source, synthetic, title, summary_json, created_at FROM runs "
            "WHERE company_id = ? AND module = ? ORDER BY created_at DESC",
            (company_id, module),
        )
    else:
        rows = db.query(
            "SELECT id, module, source, synthetic, title, summary_json, created_at FROM runs "
            "WHERE company_id = ? ORDER BY created_at DESC",
            (company_id,),
        )
    out = []
    for row in rows:
        row["summary"] = json.loads(row.pop("summary_json"))
        row["synthetic"] = bool(row["synthetic"])
        out.append(row)
    return out


def list_reviews(company_id: str, run_id: str) -> list[dict]:
    return db.query(
        "SELECT item_id, decision, note, analyst, created_at FROM reviews WHERE company_id = ? AND run_id = ? ORDER BY created_at",
        (company_id, run_id),
    )


def save_review(company_id: str, run: dict, item_id: str, decision: str, note: str, analyst: str) -> dict:
    existing = db.query_one(
        "SELECT id FROM reviews WHERE run_id = ? AND item_id = ? AND company_id = ?",
        (run["id"], item_id, company_id),
    )
    if existing:
        db.execute(
            "UPDATE reviews SET decision = ?, note = ?, analyst = ?, created_at = ? WHERE id = ?",
            (decision, note, analyst, iso(), existing["id"]),
        )
    else:
        db.execute(
            "INSERT INTO reviews (id, company_id, run_id, module, item_id, decision, note, analyst, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (secrets.token_hex(16), company_id, run["id"], run["module"], item_id, decision, note, analyst, iso()),
        )
    audit.append(
        company_id,
        analyst,
        "REVIEW_" + decision,
        {"decision": decision, "note": note, "module": run["module"]},
        run_id=run["id"],
        item_id=item_id,
    )
    return get_run(company_id, run["id"])


def open_items(company_id: str) -> dict:
    runs = list_runs(company_id)
    reviews_by_run: dict[str, set[str]] = {}
    for row in db.query("SELECT run_id, item_id FROM reviews WHERE company_id = ?", (company_id,)):
        reviews_by_run.setdefault(row["run_id"], set()).add(row["item_id"])
    counts = {"leakguard": 0, "kycguard": 0, "amlguard": 0}
    latest = {}
    for run in runs:
        latest.setdefault(run["module"], run)
    for module, run in latest.items():
        reviewed = reviews_by_run.get(run["id"], set())
        full = get_run(company_id, run["id"])
        if not full:
            continue
        if module == "leakguard":
            ids = [f["id"] for f in full["result"].get("findings", [])]
            counts[module] = sum(1 for item in ids if item not in reviewed)
        elif module == "kycguard":
            ids = [r["applicant_id"] for r in full["result"].get("results", []) if r.get("decision") != "APPROVE"]
            counts[module] = sum(1 for item in ids if item not in reviewed)
        elif module == "amlguard":
            ids = [str(a["alert_id"]) for a in full["result"].get("queue", []) if a.get("action") != "AUTO_CLEAR"]
            counts[module] = sum(1 for item in ids if item not in reviewed)
    return counts


def overview(company: dict) -> dict:
    runs = list_runs(company["id"])
    opens = open_items(company["id"])
    return {
        "company": company,
        "total_runs": len(runs),
        "open_items": opens,
        "open_total": sum(opens.values()),
        "recent_runs": runs[:8],
        "modules": {
            "leakguard": next((r for r in runs if r["module"] == "leakguard"), None),
            "kycguard": next((r for r in runs if r["module"] == "kycguard"), None),
            "amlguard": next((r for r in runs if r["module"] == "amlguard"), None),
        },
    }


def report_json(run: dict) -> bytes:
    payload = {
        "id": run["id"],
        "module": run["module"],
        "title": run["title"],
        "synthetic": run["synthetic"],
        "created_at": run["created_at"],
        "summary": run["summary"],
        "reviews": run["reviews"],
        "result": run["result"],
    }
    return json.dumps(payload, indent=2).encode()


def report_csv(run: dict) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    module = run["module"]
    reviews = {r["item_id"]: r for r in run["reviews"]}
    if module == "leakguard":
        writer.writerow(["finding_id", "rule", "counterparty", "category", "records", "estimated_loss_usd", "affected_ids", "review"])
        for finding in run["result"].get("findings", []):
            review = reviews.get(finding["id"], {})
            writer.writerow([
                finding["id"], finding["rule"], finding["counterparty"], finding["category"],
                finding["n_affected"], finding["estimated_loss_usd"], " ".join(finding.get("affected_ids") or []),
                review.get("decision", ""),
            ])
    elif module == "kycguard":
        writer.writerow(["applicant_id", "full_name", "decision", "priority", "checks", "analyst_decision"])
        for row in run["result"].get("results", []):
            review = reviews.get(row["applicant_id"], {})
            writer.writerow([
                row["applicant_id"], row.get("full_name", ""), row["decision"], row["priority"],
                " ".join(f["check"] for f in row.get("findings", [])), review.get("decision", ""),
            ])
    else:
        writer.writerow(["alert_id", "rule", "customer_id", "score", "action", "trigger_amount", "analyst_decision"])
        for row in run["result"].get("queue", []):
            review = reviews.get(str(row["alert_id"]), {})
            writer.writerow([
                row["alert_id"], row["rule"], row["customer_id"], f"{row['score']:.6f}", row["action"],
                row["trigger_amount"], review.get("decision", ""),
            ])
    return buf.getvalue().encode()


def report_html(run: dict) -> bytes:
    notice = "SYNTHETIC DATA. Sample numbers reflect synthetic test data, not a live bank or client." if run["synthetic"] else ""
    rows = []
    if run["module"] == "leakguard":
        for finding in run["result"].get("findings", [])[:200]:
            rows.append(
                "<tr>"
                f"<td>{html.escape(finding['id'])}</td>"
                f"<td>{html.escape(finding['rule'])}</td>"
                f"<td>{html.escape(str(finding['counterparty']))}</td>"
                f"<td>{finding['estimated_loss_usd']}</td>"
                f"<td>{html.escape(', '.join(finding.get('affected_ids') or []))}</td>"
                "</tr>"
            )
        table = "<table><thead><tr><th>Finding</th><th>Rule</th><th>Counterparty</th><th>Estimated loss USD</th><th>Record citations</th></tr></thead><tbody>" + "".join(rows) + "</tbody></table>"
    elif run["module"] == "kycguard":
        for item in run["result"].get("results", [])[:200]:
            checks = ", ".join(f["check"] for f in item.get("findings", []))
            rows.append(
                "<tr>"
                f"<td>{html.escape(item['applicant_id'])}</td>"
                f"<td>{html.escape(item.get('full_name', ''))}</td>"
                f"<td>{html.escape(item['decision'])}</td>"
                f"<td>{html.escape(checks)}</td>"
                "</tr>"
            )
        table = "<table><thead><tr><th>Applicant</th><th>Name</th><th>Engine decision</th><th>Flags</th></tr></thead><tbody>" + "".join(rows) + "</tbody></table>"
    else:
        for item in run["result"].get("queue", [])[:200]:
            rows.append(
                "<tr>"
                f"<td>{item['alert_id']}</td>"
                f"<td>{html.escape(item['rule'])}</td>"
                f"<td>{item['customer_id']}</td>"
                f"<td>{item['score']:.3f}</td>"
                f"<td>{html.escape(item['action'])}</td>"
                "</tr>"
            )
        table = "<table><thead><tr><th>Alert</th><th>Rule</th><th>Customer</th><th>Score</th><th>Action</th></tr></thead><tbody>" + "".join(rows) + "</tbody></table>"
    body = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{html.escape(run['title'])}</title>
<style>body{{font:15px/1.5 Georgia,serif;color:#0B1F3A;margin:32px}} table{{border-collapse:collapse;width:100%}}
th,td{{border:1px solid #D5Dbe6;padding:6px 8px;text-align:left}} th{{background:#0B1F3A;color:#fff}}
.note{{border-left:4px solid #D4AF37;padding:8px 12px;background:#fff}}</style></head><body>
<h1>{html.escape(run['title'])}</h1>
<p>{html.escape(run['created_at'])}</p>
<p class="note">{html.escape(notice)}</p>
<pre>{html.escape(json.dumps(run['summary'], indent=2))}</pre>
{table}
</body></html>"""
    return body.encode()
