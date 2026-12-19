"""Per-company hash-chained audit trail."""
from __future__ import annotations

import hashlib
import json
import secrets

from . import db
from .auth import iso

GENESIS = "0" * 64


def _hash(prev: str, ts: str, actor: str, event: str, run_id, item_id, payload: str) -> str:
    body = json.dumps([prev, ts, actor, event, run_id, item_id, payload], separators=(",", ":"))
    return hashlib.sha256(body.encode()).hexdigest()


def append(company_id: str, actor: str, event: str, payload: dict, run_id: str | None = None, item_id: str | None = None) -> str:
    last = db.query_one(
        "SELECT seq, hash FROM audit_log WHERE company_id = ? ORDER BY seq DESC LIMIT 1",
        (company_id,),
    )
    seq = 1 if not last else int(last["seq"]) + 1
    prev = GENESIS if not last else last["hash"]
    ts = iso()
    body = json.dumps(payload, sort_keys=True, default=str)
    digest = _hash(prev, ts, actor, event, run_id, item_id, body)
    db.execute(
        "INSERT INTO audit_log (id, company_id, seq, ts, actor, event, run_id, item_id, payload_json, prev_hash, hash) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (secrets.token_hex(16), company_id, seq, ts, actor, event, run_id, item_id, body, prev, digest),
    )
    return digest


def list_entries(company_id: str, limit: int = 200) -> list[dict]:
    rows = db.query(
        "SELECT seq, ts, actor, event, run_id, item_id, payload_json, prev_hash, hash "
        "FROM audit_log WHERE company_id = ? ORDER BY seq DESC LIMIT ?",
        (company_id, limit),
    )
    for row in rows:
        row["payload"] = json.loads(row.pop("payload_json"))
    return rows


def verify(company_id: str) -> dict:
    rows = db.query(
        "SELECT seq, ts, actor, event, run_id, item_id, payload_json, prev_hash, hash "
        "FROM audit_log WHERE company_id = ? ORDER BY seq",
        (company_id,),
    )
    prev = GENESIS
    for row in rows:
        expected = _hash(prev, row["ts"], row["actor"], row["event"], row["run_id"], row["item_id"], row["payload_json"])
        if row["prev_hash"] != prev or row["hash"] != expected:
            return {"ok": False, "broken_at": row["seq"], "entries": len(rows)}
        prev = row["hash"]
    return {"ok": True, "broken_at": None, "entries": len(rows)}
