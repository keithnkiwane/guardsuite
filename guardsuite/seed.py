from __future__ import annotations

import copy
from datetime import timedelta

from . import auth, db, engines, workspace

_TEMPLATE: list[tuple[str, dict]] | None = None
MAX_SAMPLE_COMPANIES = 250


def template_payloads() -> list[tuple[str, dict]]:
    """Compute the synthetic sample runs once, then copy them into each visitor workspace."""
    global _TEMPLATE
    if _TEMPLATE is None:
        _TEMPLATE = [
            ("leakguard", engines.run_leakguard(pack=engines.LEAK_DEFAULT_PACK, sample=True)),
            ("kycguard", engines.run_kycguard_sample()),
            ("amlguard", engines.run_amlguard_sample()),
        ]
    return _TEMPLATE


def delete_company(company_id: str) -> None:
    db.execute("DELETE FROM reviews WHERE company_id = ?", (company_id,))
    db.execute("DELETE FROM runs WHERE company_id = ?", (company_id,))
    db.execute("DELETE FROM audit_log WHERE company_id = ?", (company_id,))
    db.execute("DELETE FROM sessions WHERE company_id = ?", (company_id,))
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


def open_sample_workspace() -> dict:
    cleanup_sample_workspaces()
    company = auth.create_sample_company()
    for module, payload in template_payloads():
        workspace.save_run(company["id"], module, "sample", copy.deepcopy(payload))
    return company
