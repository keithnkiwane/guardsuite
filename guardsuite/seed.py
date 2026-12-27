from __future__ import annotations

import copy
import gzip
import json
import threading
from datetime import timedelta
from pathlib import Path

from . import auth, db, workspace

_TEMPLATE: list[tuple[str, dict]] | None = None
_TEMPLATE_LOCK = threading.Lock()
TEMPLATE_NAME = "workspace-sample-v1"
MAX_SAMPLE_COMPANIES = 250
ARTIFACT = Path(__file__).resolve().parent / "sample_template.json.gz"
REQUIRED_MODULES = ("leakguard", "kycguard", "amlguard")


class SampleTemplateUnavailable(RuntimeError):
    """Raised when the precomputed sample workspace cannot be loaded."""


def template_payloads() -> list[tuple[str, dict]]:
    """Load the precomputed synthetic sample runs. The HTTP path never runs the engines."""
    global _TEMPLATE
    with _TEMPLATE_LOCK:
        if _TEMPLATE is None:
            loaded = _load_artifact() or _load_cached_template()
            if loaded is None:
                raise SampleTemplateUnavailable("Sample workspace template is unavailable.")
            _TEMPLATE = loaded
        return _TEMPLATE


def _valid_template(payload: object) -> list[tuple[str, dict]] | None:
    if not isinstance(payload, list) or len(payload) != 3:
        return None
    loaded: list[tuple[str, dict]] = []
    for expected, item in zip(REQUIRED_MODULES, payload):
        if not isinstance(item, dict):
            return None
        module = item.get("module")
        body = item.get("payload")
        if module != expected or not isinstance(body, dict):
            return None
        notice = str((body.get("result") or {}).get("notice") or body.get("notice") or "")
        if not body.get("synthetic") or "SYNTHETIC DATA" not in notice:
            return None
        loaded.append((module, body))
    return loaded


def _load_artifact() -> list[tuple[str, dict]] | None:
    if not ARTIFACT.is_file():
        return None
    try:
        with gzip.open(ARTIFACT, "rt", encoding="utf-8") as handle:
            payload = json.load(handle)
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return None
    return _valid_template(payload)


def _load_cached_template() -> list[tuple[str, dict]] | None:
    row = db.query_one("SELECT payload_json FROM sample_templates WHERE name = ?", (TEMPLATE_NAME,))
    if not row:
        return None
    try:
        payload = json.loads(row["payload_json"])
    except json.JSONDecodeError:
        return None
    return _valid_template(payload)


def delete_company(company_id: str) -> None:
    db.execute("DELETE FROM reviews WHERE company_id = ?", (company_id,))
    db.execute("DELETE FROM runs WHERE company_id = ?", (company_id,))
    db.execute("DELETE FROM audit_log WHERE company_id = ?", (company_id,))
    db.execute("DELETE FROM sessions WHERE company_id = ?", (company_id,))
    db.execute("DELETE FROM pilot_requests WHERE company_id = ?", (company_id,))
    db.execute("DELETE FROM companies WHERE id = ?", (company_id,))


def cleanup_sample_workspaces() -> None:
    """Remove expired sample sessions and sample companies that no longer have a live session."""
    now = auth.iso()
    db.execute("DELETE FROM sessions WHERE expires_at < ?", (now,))
    legacy = auth.legacy_sample_company()
    if legacy:
        delete_company(legacy["id"])
    stale = db.query(
        "SELECT c.id FROM companies c WHERE c.is_sample = 1 AND NOT EXISTS ("
        "SELECT 1 FROM sessions s WHERE s.company_id = c.id AND s.expires_at >= ?)",
        (now,),
    )
    for row in stale:
        delete_company(row["id"])
    live = db.query("SELECT c.id FROM companies c WHERE c.is_sample = 1 ORDER BY c.created_at ASC")
    overflow = len(live) - MAX_SAMPLE_COMPANIES
    if overflow > 0:
        cutoff = auth.iso(auth.now() - timedelta(hours=1))
        for row in live:
            if overflow <= 0:
                break
            recent = db.query_one(
                "SELECT id FROM sessions WHERE company_id = ? AND expires_at >= ? AND created_at >= ?",
                (row["id"], now, cutoff),
            )
            if recent:
                continue
            delete_company(row["id"])
            overflow -= 1


def prepare_sample_template() -> None:
    cleanup_sample_workspaces()
    template_payloads()


def warm_sample_template() -> None:
    """Load the precomputed sample template without blocking process startup."""
    try:
        prepare_sample_template()
    except Exception:
        return


def preload_company_samples(company_id: str) -> None:
    """Copy the precomputed synthetic sample runs into a signed-in workspace once."""
    existing = db.query_one("SELECT id FROM runs WHERE company_id = ? LIMIT 1", (company_id,))
    if existing:
        return
    for module, payload in template_payloads():
        workspace.save_run(company_id, module, "sample", copy.deepcopy(payload))


def open_sample_workspace() -> dict:
    cleanup_sample_workspaces()
    company = auth.create_sample_company()
    preload_company_samples(company["id"])
    return company
