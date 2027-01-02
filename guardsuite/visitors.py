"""Signed-in visitor records for the GuardSuite owner view."""
from __future__ import annotations

import os
import secrets

from . import auth, db


def owner_email() -> str:
    return auth.normalize_email(os.environ.get("GUARDSUITE_OWNER_EMAIL", ""))


def owner_password() -> str:
    return os.environ.get("GUARDSUITE_OWNER_PASSWORD", "")


def is_owner(company: dict | None) -> bool:
    expected = owner_email()
    if not company or not expected:
        return False
    return auth.normalize_email(company.get("email") or "") == expected


def owner_password_matches(password: str) -> bool:
    expected = owner_password()
    given = password or ""
    if not expected or not given:
        return False
    if len(given) != len(expected):
        secrets.compare_digest(expected.encode(), expected.encode())
        return False
    return secrets.compare_digest(given.encode(), expected.encode())


def owner_pages_open(company: dict | None) -> bool:
    return bool(company and is_owner(company) and company.get("owner_unlocked") and owner_password())


def record_sign_in(email: str, company_name: str = "") -> None:
    normalized = auth.normalize_email(email)
    if not normalized:
        return
    now = auth.iso()
    name = (company_name or "").strip()
    existing = db.query_one("SELECT email, company_name, sign_in_count FROM visitors WHERE email = ?", (normalized,))
    if existing:
        db.execute(
            "UPDATE visitors SET company_name = ?, last_active_at = ?, sign_in_count = ? WHERE email = ?",
            (name or existing["company_name"], now, int(existing["sign_in_count"]) + 1, normalized),
        )
        return
    db.execute(
        "INSERT INTO visitors (email, company_name, first_sign_in_at, last_active_at, sign_in_count) VALUES (?, ?, ?, ?, ?)",
        (normalized, name, now, now, 1),
    )


def touch(email: str) -> None:
    normalized = auth.normalize_email(email)
    if not normalized:
        return
    db.execute("UPDATE visitors SET last_active_at = ? WHERE email = ?", (auth.iso(), normalized))


def list_visitors() -> list[dict]:
    return db.query(
        "SELECT email, company_name, first_sign_in_at, last_active_at, sign_in_count "
        "FROM visitors ORDER BY last_active_at DESC, email ASC"
    )
