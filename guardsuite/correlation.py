"""Deterministic cross-engine correlation over real LeakGuard, KYCGuard, and AMLGuard outputs.

A match is an account ID, customer ID, or normalized name that appears in more than
one engine result. Dollar exposure is the sum of LeakGuard estimated losses for the
matched findings. The combined tier is a label derived from those engine outputs.
"""
from __future__ import annotations

import re
from typing import Any

TIER_RULE = (
    "CRITICAL: flagged by all three engines and AMLGuard ESCALATE or KYCGuard reject. "
    "HIGH: flagged by all three engines. "
    "ELEVATED: flagged by two engines. "
    "Dollar exposure is the sum of LeakGuard estimated_loss_usd on the matched findings."
)


def normalize_name(value: Any) -> str:
    text = re.sub(r"[^a-z0-9]+", " ", str(value or "").lower())
    return " ".join(text.split())


def normalize_id(value: Any) -> str:
    return str(value or "").strip().upper()


def correlate_runs(leak: dict | None, kyc: dict | None, aml: dict | None, *, synthetic: bool) -> dict:
    groups: dict[str, dict] = {}

    def bucket(keys: list[str]) -> dict:
        keys = [key for key in keys if key]
        existing = next((groups[key] for key in keys if key in groups), None)
        if existing is None:
            existing = {
                "keys": set(),
                "account_ids": set(),
                "names": set(),
                "leakguard": [],
                "kycguard": [],
                "amlguard": [],
            }
        for key in keys:
            groups[key] = existing
            existing["keys"].add(key)
        return existing

    for finding in (leak or {}).get("findings") or []:
        account = normalize_id(finding.get("counterparty"))
        name = normalize_name(finding.get("counterparty"))
        row = bucket([f"id:{account}" if account else "", f"name:{name}" if name and not account.startswith("ACC-") else ""])
        if account:
            row["account_ids"].add(account)
        if name:
            row["names"].add(str(finding.get("counterparty")))
        row["leakguard"].append({
            "finding_id": finding.get("id"),
            "rule_id": finding.get("rule_id"),
            "rule": finding.get("rule"),
            "counterparty": finding.get("counterparty"),
            "estimated_loss_usd": finding.get("estimated_loss_usd"),
            "affected_ids": finding.get("affected_ids") or [],
            "category": finding.get("category"),
        })

    for applicant in (kyc or {}).get("results") or []:
        if applicant.get("decision") == "APPROVE":
            continue
        account = normalize_id(applicant.get("applicant_id"))
        name = normalize_name(applicant.get("full_name"))
        row = bucket([f"id:{account}" if account else "", f"name:{name}" if name else ""])
        if account:
            row["account_ids"].add(account)
        if applicant.get("full_name"):
            row["names"].add(applicant.get("full_name"))
        row["kycguard"].append({
            "applicant_id": applicant.get("applicant_id"),
            "full_name": applicant.get("full_name"),
            "decision": applicant.get("decision"),
            "priority": applicant.get("priority"),
            "reasons": [item.get("summary") or item.get("check") for item in applicant.get("findings") or []],
            "checks": [item.get("check") for item in applicant.get("findings") or []],
        })

    for alert in (aml or {}).get("queue") or []:
        if alert.get("action") == "AUTO_CLEAR":
            continue
        customer = alert.get("customer") or {}
        account = normalize_id(customer.get("account_id") or alert.get("customer_id"))
        customer_id = normalize_id(alert.get("customer_id"))
        name = normalize_name(customer.get("full_name"))
        row = bucket([
            f"id:{account}" if account else "",
            f"id:{customer_id}" if customer_id else "",
            f"name:{name}" if name else "",
        ])
        if account:
            row["account_ids"].add(account)
        if customer_id:
            row["account_ids"].add(customer_id)
        if customer.get("full_name"):
            row["names"].add(customer.get("full_name"))
        network = alert.get("network") or {}
        row["amlguard"].append({
            "alert_id": alert.get("alert_id"),
            "customer_id": alert.get("customer_id"),
            "account_id": customer.get("account_id"),
            "full_name": customer.get("full_name"),
            "rule": alert.get("rule"),
            "action": alert.get("action"),
            "score": alert.get("score"),
            "trigger_amount": alert.get("trigger_amount"),
            "network_nodes": len(network.get("nodes") or []),
            "ring_members": sum(1 for node in network.get("nodes") or [] if node.get("kind") == "ring"),
        })

    entities = []
    seen = set()
    for row in groups.values():
        marker = id(row)
        if marker in seen:
            continue
        seen.add(marker)
        engines = [name for name in ("leakguard", "kycguard", "amlguard") if row[name]]
        if len(engines) < 2:
            continue
        exposure = round(sum(float(item.get("estimated_loss_usd") or 0) for item in row["leakguard"]), 2)
        entities.append({
            "account_ids": sorted(row["account_ids"]),
            "names": sorted(row["names"]),
            "engines": engines,
            "engine_count": len(engines),
            "combined_tier": _tier(engines, row),
            "leakguard_exposure_usd": exposure,
            "leakguard": row["leakguard"],
            "kycguard": row["kycguard"],
            "amlguard": row["amlguard"],
        })
    entities.sort(key=lambda item: (-item["engine_count"], -item["leakguard_exposure_usd"], item["account_ids"], item["names"]))
    return {
        "synthetic": synthetic,
        "notice": (
            "SYNTHETIC DATA. Sample numbers reflect synthetic test data, not a live bank or client."
            if synthetic else
            "Correlation uses the saved engine outputs in this company workspace."
        ),
        "tier_rule": TIER_RULE,
        "matched_entities": len(entities),
        "three_engine_matches": sum(1 for item in entities if item["engine_count"] == 3),
        "two_engine_matches": sum(1 for item in entities if item["engine_count"] == 2),
        "entities": entities,
    }


def _tier(engines: list[str], row: dict) -> str:
    aml_escalate = any(item.get("action") == "ESCALATE" for item in row["amlguard"])
    kyc_reject = any(item.get("decision") == "REJECT_RECOMMENDED" for item in row["kycguard"])
    if len(engines) == 3 and (aml_escalate or kyc_reject):
        return "CRITICAL"
    if len(engines) == 3:
        return "HIGH"
    return "ELEVATED"
