"""Paid pilot requests and invoices for GuardSuite."""
from __future__ import annotations

import html
import re
import secrets

from . import auth, db

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
BILLED_BY = "Keith Nkiwane, Independent Consultant (ClientForge Systems)"

TIERS = {
    "single": {
        "id": "single",
        "name": "Single-Engine Pilot",
        "amount_usd": 1000,
        "summary": "Choice of LeakGuard, KYCGuard, or AMLGuard. 30-day audit cadence on client exports.",
    },
    "full": {
        "id": "full",
        "name": "Full GuardSuite Pilot",
        "amount_usd": 1500,
        "summary": "All 3 engines plus cross-engine correlation. 30-day audit cadence.",
    },
}

ENGINES = {
    "leakguard": "LeakGuard",
    "kycguard": "KYCGuard",
    "amlguard": "AMLGuard",
    "all": "LeakGuard, KYCGuard, AMLGuard, and cross-engine correlation",
}

PAYMENT_METHODS = {
    "bank_wire": "Bank Wire",
    "airtm": "Airtm",
    "direct_invoice": "Direct Invoice",
}


def offer() -> dict:
    return {
        "headline": "Free audit first. Paid pilot and billing after.",
        "price_range": "$1,000 to $1,500",
        "billed_by": BILLED_BY,
        "tiers": [TIERS["single"], TIERS["full"]],
        "payment_methods": [{"id": key, "label": label} for key, label in PAYMENT_METHODS.items()],
        "engines": [{"id": key, "label": label} for key, label in ENGINES.items() if key != "all"],
    }


def validate_request(body: dict) -> str | None:
    company_name = str(body.get("company_name") or "").strip()
    contact_name = str(body.get("contact_name") or "").strip()
    work_email = auth.normalize_email(str(body.get("work_email") or ""))
    tier = str(body.get("tier") or "").strip()
    engine = str(body.get("engine") or "").strip()
    payment_method = str(body.get("payment_method") or "").strip()
    if not company_name or len(company_name) > 120:
        return "Enter a company name."
    if not contact_name or len(contact_name) > 120:
        return "Enter a contact name."
    if not EMAIL_RE.match(work_email):
        return "Enter a valid work email."
    if tier not in TIERS:
        return "Choose the $1,000 pilot or the $1,500 pilot."
    if tier == "single" and engine not in {"leakguard", "kycguard", "amlguard"}:
        return "Choose LeakGuard, KYCGuard, or AMLGuard for the $1,000 pilot."
    if payment_method not in PAYMENT_METHODS:
        return "Choose Bank Wire, Airtm, or Direct Invoice."
    return None


def create_request(company_id: str, body: dict) -> dict:
    tier = str(body.get("tier") or "").strip()
    engine = "all" if tier == "full" else str(body.get("engine") or "").strip()
    request_id = secrets.token_hex(16)
    invoice_number = "GS-" + secrets.token_hex(4).upper()
    created_at = auth.iso()
    db.execute(
        "INSERT INTO pilot_requests (id, company_id, invoice_number, company_name, contact_name, work_email, "
        "tier, engine, amount_usd, payment_method, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            request_id,
            company_id,
            invoice_number,
            str(body.get("company_name") or "").strip(),
            str(body.get("contact_name") or "").strip(),
            auth.normalize_email(str(body.get("work_email") or "")),
            tier,
            engine,
            TIERS[tier]["amount_usd"],
            str(body.get("payment_method") or "").strip(),
            created_at,
        ),
    )
    saved = get_request(company_id, request_id)
    if not saved:
        raise RuntimeError("Pilot request was not saved.")
    return saved


def _public(row: dict) -> dict:
    tier = TIERS[row["tier"]]
    return {
        "id": row["id"],
        "invoice_number": row["invoice_number"],
        "company_name": row["company_name"],
        "contact_name": row["contact_name"],
        "work_email": row["work_email"],
        "tier": row["tier"],
        "tier_name": tier["name"],
        "engine": row["engine"],
        "engine_label": ENGINES[row["engine"]],
        "amount_usd": row["amount_usd"],
        "payment_method": row["payment_method"],
        "payment_label": PAYMENT_METHODS[row["payment_method"]],
        "created_at": row["created_at"],
        "billed_by": BILLED_BY,
        "cadence": "30-day audit cadence",
        "status": "Invoice issued. Payment requested.",
    }


def get_request(company_id: str, request_id: str) -> dict | None:
    row = db.query_one(
        "SELECT id, company_id, invoice_number, company_name, contact_name, work_email, tier, engine, "
        "amount_usd, payment_method, created_at FROM pilot_requests WHERE id = ? AND company_id = ?",
        (request_id, company_id),
    )
    return _public(row) if row else None


def list_requests(company_id: str) -> list[dict]:
    rows = db.query(
        "SELECT id, company_id, invoice_number, company_name, contact_name, work_email, tier, engine, "
        "amount_usd, payment_method, created_at FROM pilot_requests WHERE company_id = ? ORDER BY created_at DESC",
        (company_id,),
    )
    return [_public(row) for row in rows]


def invoice_html(request: dict) -> bytes:
    amount = f"{int(request['amount_usd']):,}"
    body = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Invoice {html.escape(request['invoice_number'])}</title>
  <style>
    body {{ font: 16px/1.5 Georgia, serif; color: #0B1F3A; margin: 32px; }}
    h1 {{ margin-bottom: 4px; }}
    .gold {{ border-top: 4px solid #D4AF37; padding-top: 16px; }}
    table {{ border-collapse: collapse; width: 100%; margin-top: 16px; }}
    th, td {{ border: 1px solid #D7DEE8; padding: 8px; text-align: left; }}
    th {{ background: #0B1F3A; color: #fff; }}
    .actions {{ margin: 16px 0; }}
    @media print {{ .actions {{ display: none; }} }}
  </style>
</head>
<body>
  <div class="actions">
    <button type="button" onclick="window.print()">Print invoice</button>
  </div>
  <div class="gold">
    <h1>Invoice and Pilot Summary</h1>
    <p>Billed by {html.escape(BILLED_BY)}</p>
    <p>Invoice number: {html.escape(request['invoice_number'])}</p>
    <p>Date: {html.escape(request['created_at'])}</p>
    <p>{html.escape(request['status'])}</p>
  </div>
  <h2>Bill to</h2>
  <p>{html.escape(request['company_name'])}<br>
     {html.escape(request['contact_name'])}<br>
     {html.escape(request['work_email'])}</p>
  <table>
    <thead><tr><th>Item</th><th>Detail</th><th>Amount</th></tr></thead>
    <tbody>
      <tr>
        <td>{html.escape(request['tier_name'])}</td>
        <td>{html.escape(request['engine_label'])}. {html.escape(request['cadence'])}.</td>
        <td>USD {html.escape(amount)}</td>
      </tr>
    </tbody>
  </table>
  <p>Preferred payment method: {html.escape(request['payment_label'])}</p>
  <p>Amount due: USD {html.escape(amount)}</p>
  <p>This invoice requests payment for the selected GuardSuite pilot. It is not a receipt.</p>
</body>
</html>
"""
    return body.encode()
