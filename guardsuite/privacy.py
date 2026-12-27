"""Privacy requests, workspace export, and account deletion."""
from __future__ import annotations

import json
import secrets

from . import audit, auth, db

REQUEST_TYPES = {
    "access": "Access to my data",
    "deletion": "Delete my data",
    "other": "Other privacy question",
}
CONTACT_EMAIL = "keithnkiwane48@gmail.com"


def validate_request(body: dict) -> str | None:
    email = auth.normalize_email(str(body.get("email") or ""))
    request_type = str(body.get("request_type") or "").strip()
    details = str(body.get("details") or "").strip()
    if not auth.EMAIL_RE.match(email):
        return "Enter a valid email."
    if request_type not in REQUEST_TYPES:
        return "Choose access, deletion, or another privacy question."
    if len(details) > 2000:
        return "Keep the details under 2000 characters."
    return None


def create_request(body: dict, company_id: str | None = None) -> dict:
    request_id = secrets.token_hex(16)
    email = auth.normalize_email(str(body.get("email") or ""))
    request_type = str(body.get("request_type") or "").strip()
    details = str(body.get("details") or "").strip()
    created_at = auth.iso()
    db.execute(
        "INSERT INTO privacy_requests (id, email, request_type, details, company_id, status, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (request_id, email, request_type, details, company_id, "received", created_at),
    )
    return get_request(request_id)


def get_request(request_id: str) -> dict | None:
    row = db.query_one(
        "SELECT id, email, request_type, details, company_id, status, created_at FROM privacy_requests WHERE id = ?",
        (request_id,),
    )
    if not row:
        return None
    row["request_label"] = REQUEST_TYPES.get(row["request_type"], row["request_type"])
    return row


def list_requests() -> list[dict]:
    rows = db.query(
        "SELECT id, email, request_type, details, company_id, status, created_at "
        "FROM privacy_requests ORDER BY created_at DESC, email ASC"
    )
    for row in rows:
        row["request_label"] = REQUEST_TYPES.get(row["request_type"], row["request_type"])
    return rows


def export_workspace(company: dict) -> dict:
    company_id = company["id"]
    runs = db.query(
        "SELECT id, module, source, synthetic, title, summary_json, result_json, created_at "
        "FROM runs WHERE company_id = ? ORDER BY created_at",
        (company_id,),
    )
    for run in runs:
        run["summary"] = json.loads(run.pop("summary_json"))
        run["result"] = json.loads(run.pop("result_json"))
        run["synthetic"] = bool(run["synthetic"])
        run["reviews"] = db.query(
            "SELECT item_id, decision, note, analyst, created_at FROM reviews "
            "WHERE company_id = ? AND run_id = ? ORDER BY created_at",
            (company_id, run["id"]),
        )
    visitor = db.query_one(
        "SELECT email, company_name, first_sign_in_at, last_active_at, sign_in_count FROM visitors WHERE email = ?",
        (company["email"],),
    )
    return {
        "exported_at": auth.iso(),
        "company": {
            "id": company["id"],
            "name": company["name"],
            "email": company["email"],
            "created_at": company["created_at"],
        },
        "visitor_record": visitor,
        "runs": runs,
        "pilot_requests": db.query(
            "SELECT id, invoice_number, company_name, contact_name, work_email, tier, engine, "
            "amount_usd, payment_method, created_at FROM pilot_requests WHERE company_id = ? ORDER BY created_at",
            (company_id,),
        ),
        "audit_log": audit.list_entries(company_id, limit=5000),
        "privacy_requests": db.query(
            "SELECT id, email, request_type, details, status, created_at FROM privacy_requests "
            "WHERE email = ? OR company_id = ? ORDER BY created_at",
            (company["email"], company_id),
        ),
        "notice": (
            "This export contains the GuardSuite records stored for this company workspace. "
            "Passwords are stored only as hashes and are not included."
        ),
    }


def delete_workspace(company: dict, password: str) -> str | None:
    row = auth.get_company_by_email(company["email"])
    if not row or not auth.verify_password(password, row["password_hash"]):
        return "Email or password is incorrect."
    company_id = company["id"]
    db.execute("DELETE FROM reviews WHERE company_id = ?", (company_id,))
    db.execute("DELETE FROM runs WHERE company_id = ?", (company_id,))
    db.execute("DELETE FROM audit_log WHERE company_id = ?", (company_id,))
    db.execute("DELETE FROM sessions WHERE company_id = ?", (company_id,))
    db.execute("DELETE FROM pilot_requests WHERE company_id = ?", (company_id,))
    db.execute("DELETE FROM privacy_requests WHERE company_id = ? OR email = ?", (company_id, company["email"]))
    db.execute("DELETE FROM visitors WHERE email = ?", (company["email"],))
    db.execute("DELETE FROM companies WHERE id = ?", (company_id,))
    return None
