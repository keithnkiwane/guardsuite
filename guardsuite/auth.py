from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
from datetime import datetime, timedelta, timezone

from . import db

SESSION_COOKIE = "guardsuite_session"
SESSION_DAYS = 14
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
SAMPLE_EMAIL = "sample@guardsuite.workspace"
SAMPLE_NAME = "Sample Workspace"


def now() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime | None = None) -> str:
    return (dt or now()).isoformat(timespec="seconds")


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, salt_hex, digest_hex = stored.split("$", 2)
    except ValueError:
        return False
    if scheme != "scrypt":
        return False
    salt = bytes.fromhex(salt_hex)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return hmac.compare_digest(digest.hex(), digest_hex)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def normalize_email(email: str) -> str:
    return email.strip().lower()


def validate_signup(company_name: str, email: str, password: str) -> str | None:
    if not company_name.strip() or len(company_name.strip()) > 120:
        return "Enter a company name."
    if not EMAIL_RE.match(normalize_email(email)):
        return "Enter a valid work email."
    if len(password) < 10:
        return "Password must be at least 10 characters."
    if len(password) > 200:
        return "Password is too long."
    return None


def create_company(company_name: str, email: str, password: str, *, sample: bool = False) -> dict:
    company_id = secrets.token_hex(16)
    db.execute(
        "INSERT INTO companies (id, name, email, password_hash, is_sample, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (company_id, company_name.strip(), normalize_email(email), hash_password(password), 1 if sample else 0, iso()),
    )
    return get_company(company_id)


def get_company(company_id: str) -> dict | None:
    return db.query_one("SELECT id, name, email, is_sample, created_at FROM companies WHERE id = ?", (company_id,))


def get_company_by_email(email: str) -> dict | None:
    return db.query_one("SELECT * FROM companies WHERE email = ?", (normalize_email(email),))


def create_session(company_id: str) -> str:
    token = secrets.token_urlsafe(32)
    db.execute(
        "INSERT INTO sessions (id, company_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
        (hash_token(token), company_id, iso(), iso(now() + timedelta(days=SESSION_DAYS))),
    )
    return token


def company_from_token(token: str | None) -> dict | None:
    if not token:
        return None
    row = db.query_one(
        "SELECT c.id, c.name, c.email, c.is_sample, c.created_at, s.expires_at, s.owner_unlocked "
        "FROM sessions s JOIN companies c ON c.id = s.company_id WHERE s.id = ?",
        (hash_token(token),),
    )
    if not row:
        return None
    if row["expires_at"] < iso():
        db.execute("DELETE FROM sessions WHERE id = ?", (hash_token(token),))
        return None
    company = {k: row[k] for k in ("id", "name", "email", "is_sample", "created_at")}
    company["owner_unlocked"] = bool(row["owner_unlocked"])
    return company


def unlock_owner(token: str | None) -> None:
    if token:
        db.execute("UPDATE sessions SET owner_unlocked = 1 WHERE id = ?", (hash_token(token),))


def destroy_session(token: str | None) -> None:
    if token:
        db.execute("DELETE FROM sessions WHERE id = ?", (hash_token(token),))


def create_sample_company() -> dict:
    """Create a private sample company for one visitor session."""
    email = f"sample-{secrets.token_hex(8)}@guardsuite.workspace"
    password = secrets.token_urlsafe(24)
    return create_company(SAMPLE_NAME, email, password, sample=True)


def legacy_sample_company() -> dict | None:
    return get_company_by_email(SAMPLE_EMAIL)
