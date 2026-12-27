"""Synthetic overlap cohort shared by the three engines.

These records are SYNTHETIC DATA. They exist so the sample workspace can show
cross-engine correlation. Findings, decisions, and alerts still come only from
LeakGuard, KYCGuard, and AMLGuard.
"""
from __future__ import annotations

import csv
import io
from pathlib import Path

import pandas as pd

from .paths import ensure_engine_paths

ensure_engine_paths()

from kycguard.mrz import check_digit  # noqa: E402
from leakguard.universal.service import SAMPLE_DIR  # noqa: E402

OVERLAP_ENTITIES = (
    {"account_id": "GS-OVERLAP-01", "full_name": "Nia Okonkwo", "fee": 25.0},
    {"account_id": "GS-OVERLAP-02", "full_name": "Kwesi Boateng", "fee": 30.0},
    {"account_id": "GS-OVERLAP-03", "full_name": "Amina Diallo", "fee": 18.5},
)


def leak_sample_files() -> dict[str, bytes]:
    """Banking SYNTHETIC sample plus unbilled fee events for the overlap accounts."""
    folder = Path(SAMPLE_DIR) / "banking"
    files = {}
    for table in ("agreements", "events", "charges", "settlements", "approvers"):
        path = folder / f"{table}.csv"
        if path.exists():
            files[table] = path.read_bytes()
    agreements = _rows(files["agreements"])
    events = _rows(files["events"])
    for index, entity in enumerate(OVERLAP_ENTITIES, start=1):
        account = entity["account_id"]
        agreements.append({
            "agreement_id": f"AG-{account}-overdraft_fee",
            "counterparty": account,
            "item": "overdraft_fee",
            "basis": "per_unit",
            "rate": f"{entity['fee']:.2f}",
        })
        events.append({
            "event_id": f"E-OVERLAP-{index:02d}",
            "ts": "2026-06-01",
            "counterparty": account,
            "item": "overdraft_fee",
            "qty": "1",
            "value": "0",
            "source": "system",
        })
    files["agreements"] = _csv(agreements)
    files["events"] = _csv(events)
    return files


def kyc_overlap_applicants() -> list[dict]:
    applicants = []
    for index, entity in enumerate(OVERLAP_ENTITIES, start=1):
        number = f"GS{index:07d}"
        applicants.append({
            "applicant_id": entity["account_id"],
            "full_name": entity["full_name"],
            "dob": "1988-04-12",
            "nationality": "GHA",
            "country_of_residence": "GHA",
            "id_type": "passport",
            "id_number": number,
            "id_check_digit": check_digit(number),
            "id_issue_date": "2016-01-15",
            "id_expiry_date": "2024-01-15",
            "phone": f"23320000010{index}",
            "address": "Synthetic overlap record",
            "selfie_match": 0.96,
            "doc_ocr_confidence": 0.97,
            "agent_id": "AGENT-OVERLAP",
        })
    return applicants


def append_aml_overlap(customers: pd.DataFrame, transactions: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Add overlap customers and large cash deposits that AMLGuard rules can alert on."""
    extra_customers = []
    extra_tx = []
    next_tx = int(transactions["tx_id"].max()) + 1 if len(transactions) else 0
    next_customer = int(customers["customer_id"].max()) + 1 if len(customers) else 0
    start = pd.Timestamp(transactions["ts"].min()).normalize() if len(transactions) else pd.Timestamp("2026-01-01")
    for offset, entity in enumerate(OVERLAP_ENTITIES):
        customer_id = next_customer + offset
        extra_customers.append({
            "customer_id": customer_id,
            "segment": "sme",
            "home_country": "GHA",
            "risk_tier": "high",
            "pep": 0,
            "kyc_pending": 1,
            "account_age_days": 40,
            "expected_monthly_volume": 12000.0,
            "cash_heavy": 1,
            "account_id": entity["account_id"],
            "full_name": entity["full_name"],
        })
        for step in range(3):
            ts = start + pd.Timedelta(days=20 + offset, hours=step * 6)
            day = int((ts - start).total_seconds() // 86400)
            extra_tx.append({
                "tx_id": next_tx,
                "ts": ts,
                "src": -1,
                "dst": customer_id,
                "amount": 15000.0 + step,
                "channel": "cash_in",
                "dst_country": "GHA",
                "is_laundering": 1,
                "case_id": 9000 + offset,
                "day": day,
            })
            next_tx += 1
    customers = customers.copy()
    if "account_id" not in customers.columns:
        customers["account_id"] = customers["customer_id"].map(lambda value: f"AML-{int(value)}")
    if "full_name" not in customers.columns:
        customers["full_name"] = customers["customer_id"].map(lambda value: f"Synthetic customer {int(value)}")
    customers = pd.concat([customers, pd.DataFrame(extra_customers)], ignore_index=True)
    customers = customers.sort_values("customer_id", kind="stable").reset_index(drop=True)
    transactions = pd.concat([transactions, pd.DataFrame(extra_tx)], ignore_index=True)
    transactions = transactions.sort_values("ts", kind="stable").reset_index(drop=True)
    transactions["tx_id"] = range(len(transactions))
    start = pd.Timestamp(transactions["ts"].min()).normalize()
    transactions["day"] = ((pd.to_datetime(transactions["ts"]) - start).dt.total_seconds() // 86400).astype(int)
    return customers, transactions


def _rows(data: bytes) -> list[dict]:
    return list(csv.DictReader(io.StringIO(data.decode("utf-8"))))


def _csv(rows: list[dict]) -> bytes:
    if not rows:
        return b""
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(rows[0].keys()))
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8")
