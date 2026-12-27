"""Deterministic MCP tools that call the real GuardSuite engines.

Every score, decision, and total comes from LeakGuard, KYCGuard, or AMLGuard.
Built-in samples are labelled SYNTHETIC DATA.
"""
from __future__ import annotations

import csv
import io
import json
import time
from collections import deque
from typing import Any

from guardsuite import engines

MAX_ARGUMENT_BYTES = 2_000_000
MAX_KYC_BATCH = 500
MAX_PRIORITY_CASES = 25
ENGINE_CALLS_PER_MINUTE = 12

KYC_DECISION = {
    "APPROVE": "Approve",
    "REVIEW": "Escalate",
    "REJECT_RECOMMENDED": "Reject",
}

_engine_hits: deque[float] = deque()


class ToolError(ValueError):
    pass


def _schema(properties: dict, required: list[str] | None = None) -> dict:
    return {
        "type": "object",
        "properties": properties,
        "required": required or [],
        "additionalProperties": False,
    }


TOOLS: list[dict[str, Any]] = [
    {
        "name": "leakguard_run_audit",
        "description": (
            "Run the LeakGuard billing and revenue-leakage engine on CSV or JSON billing "
            "records, or on a built-in SYNTHETIC DATA sample. Returns findings and estimated loss "
            "computed by the engine."
        ),
        "inputSchema": _schema(
            {
                "sample": {
                    "type": "boolean",
                    "description": "If true, run the built-in SYNTHETIC DATA sample for the chosen pack.",
                },
                "pack": {
                    "type": "string",
                    "description": "LeakGuard pack: banking, telecom, airports, or construction. Default banking.",
                },
                "as_of": {"type": "string", "description": "Optional review date YYYY-MM-DD."},
                "records": {
                    "type": "object",
                    "description": (
                        "Billing tables as CSV text or JSON row arrays. Required tables: "
                        "agreements, events, charges. Optional: settlements, approvers."
                    ),
                    "additionalProperties": True,
                },
            }
        ),
    },
    {
        "name": "kycguard_screen_applicant",
        "description": (
            "Screen one applicant with KYCGuard. Returns a deterministic Approve, Escalate, "
            "or Reject recommendation and the engine reasons. Watch lists are SYNTHETIC DATA."
        ),
        "inputSchema": _schema(
            {
                "applicant": {
                    "type": "object",
                    "description": "Applicant fields. full_name and dob (YYYY-MM-DD) are required.",
                    "additionalProperties": True,
                }
            },
            ["applicant"],
        ),
    },
    {
        "name": "kycguard_screen_batch",
        "description": (
            "Screen a batch of applicants with KYCGuard. Accepts a JSON array or CSV text. "
            "Each result includes Approve, Escalate, or Reject plus reasons. Watch lists are SYNTHETIC DATA."
        ),
        "inputSchema": _schema(
            {
                "applicants": {
                    "description": "JSON array of applicant objects, or CSV text with a header row.",
                },
                "sample": {
                    "type": "boolean",
                    "description": "If true, screen the built-in SYNTHETIC DATA applicant sample.",
                },
            }
        ),
    },
    {
        "name": "amlguard_triage_alerts",
        "description": (
            "Run AMLGuard alert triage on customer and transaction records, or on the built-in "
            "SYNTHETIC DATA sample. Returns cleared false alarms, top priority cases, and a ring/network summary."
        ),
        "inputSchema": _schema(
            {
                "sample": {
                    "type": "boolean",
                    "description": "If true, triage the built-in SYNTHETIC DATA sample.",
                },
                "customers": {
                    "description": "Customer rows as a JSON array or CSV text.",
                },
                "transactions": {
                    "description": "Transaction rows as a JSON array or CSV text.",
                },
            }
        ),
    },
    {
        "name": "amlguard_draft_sar",
        "description": (
            "Generate a DRAFT-stamped suspicious activity report summary for a flagged AMLGuard case. "
            "The text is a draft for analyst review and is not a filed report."
        ),
        "inputSchema": _schema(
            {
                "alert": {
                    "type": "object",
                    "description": "A flagged case from amlguard_triage_alerts, including customer and evidence_detail.",
                    "additionalProperties": True,
                },
                "alert_id": {
                    "type": "integer",
                    "description": "When alert is omitted, triage the SYNTHETIC DATA sample and draft this alert id.",
                },
                "sample": {
                    "type": "boolean",
                    "description": "Use the SYNTHETIC DATA sample when drafting from alert_id.",
                },
            }
        ),
    },
    {
        "name": "guardsuite_correlate_engines",
        "description": (
            "Run LeakGuard, KYCGuard, and AMLGuard and correlate entities flagged by more than one engine. "
            "Matches use account ID, customer ID, and normalized name. Dollar exposure and tiers come only from engine outputs. "
            "Built-in samples are SYNTHETIC DATA."
        ),
        "inputSchema": _schema(
            {
                "sample": {
                    "type": "boolean",
                    "description": "Run the SYNTHETIC DATA sample, including the overlap cohort, and correlate the engine outputs.",
                },
                "leak_records": {
                    "type": "object",
                    "description": "Optional LeakGuard billing tables as CSV text or JSON rows.",
                    "additionalProperties": True,
                },
                "kyc_applicants": {
                    "description": "Optional KYCGuard applicants as a JSON array or CSV text.",
                },
                "aml_customers": {
                    "description": "Optional AMLGuard customers CSV text or JSON rows.",
                },
                "aml_transactions": {
                    "description": "Optional AMLGuard transactions CSV text or JSON rows.",
                },
                "pack": {"type": "string", "description": "LeakGuard pack. Defaults to banking."},
            }
        ),
    },
    {
        "name": "guardsuite_list_capabilities",
        "description": (
            "List GuardSuite engines, MCP tools, input schemas, and the SYNTHETIC DATA disclosure."
        ),
        "inputSchema": _schema({}),
    },
]

TOOL_NAMES = {tool["name"] for tool in TOOLS}
ENGINE_TOOLS = TOOL_NAMES - {"guardsuite_list_capabilities"}


def list_tools() -> list[dict[str, Any]]:
    return TOOLS


def catalog() -> dict[str, Any]:
    return {
        "name": "guardsuite",
        "transport": "stdio",
        "command": "python -m guardsuite.mcp",
        "protocol": "MCP JSON-RPC 2.0",
        "notice": engines.SYNTHETIC_NOTICE,
        "engines": ["leakguard", "kycguard", "amlguard"],
        "tools": list_tools(),
        "connect": {
            "claude_desktop": {
                "mcpServers": {
                    "guardsuite": {"command": "python", "args": ["-m", "guardsuite.mcp"]}
                }
            },
            "cursor": {
                "mcpServers": {
                    "guardsuite": {"command": "python", "args": ["-m", "guardsuite.mcp"]}
                }
            },
        },
    }


def _limit_engine_call() -> None:
    now = time.time()
    while _engine_hits and now - _engine_hits[0] > 60:
        _engine_hits.popleft()
    if len(_engine_hits) >= ENGINE_CALLS_PER_MINUTE:
        raise ToolError("Too many engine runs. Wait a minute and try again.")
    _engine_hits.append(now)


def _check_size(arguments: dict) -> None:
    encoded = json.dumps(arguments, default=str).encode("utf-8")
    if len(encoded) > MAX_ARGUMENT_BYTES:
        raise ToolError(f"Tool arguments exceed {MAX_ARGUMENT_BYTES} bytes.")


def _as_csv(value: Any, label: str) -> bytes:
    if value is None:
        raise ToolError(f"{label} is required.")
    if isinstance(value, str):
        text = value.strip()
        if not text:
            raise ToolError(f"{label} is empty.")
        return text.encode("utf-8")
    if isinstance(value, list):
        if not value:
            raise ToolError(f"{label} has no rows.")
        if not all(isinstance(row, dict) for row in value):
            raise ToolError(f"{label} JSON rows must be objects.")
        columns: list[str] = []
        for row in value:
            for key in row:
                if key not in columns:
                    columns.append(str(key))
        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        for row in value:
            writer.writerow({key: row.get(key, "") for key in columns})
        return buffer.getvalue().encode("utf-8")
    raise ToolError(f"{label} must be CSV text or a JSON array of objects.")


def _leak_files(records: Any) -> dict[str, bytes]:
    if not isinstance(records, dict) or not records:
        raise ToolError("records must be an object of billing tables.")
    files = {}
    for table, value in records.items():
        name = str(table).lower().removesuffix(".csv")
        files[name] = _as_csv(value, name)
    return files


def _kyc_view(row: dict) -> dict:
    engine_decision = row.get("decision")
    reasons = [finding.get("summary") or finding.get("check") for finding in row.get("findings") or []]
    return {
        "applicant_id": row.get("applicant_id"),
        "full_name": row.get("full_name", ""),
        "decision": KYC_DECISION.get(engine_decision, engine_decision),
        "engine_decision": engine_decision,
        "next_step": row.get("next_step"),
        "priority": row.get("priority"),
        "reasons": reasons,
        "findings": row.get("findings") or [],
        "cleared": row.get("cleared") or [],
    }


def leakguard_run_audit(sample: bool = False, pack: str | None = None, as_of: str | None = None, records: Any = None) -> dict:
    pack_name = pack or engines.LEAK_DEFAULT_PACK
    if sample or records in (None, {}, ""):
        if not sample and records in (None, {}, ""):
            raise ToolError("Pass sample=true or billing records.")
        payload = engines.run_leakguard(pack=pack_name, sample=True, as_of=as_of)
    else:
        payload = engines.run_leakguard(pack=pack_name, sample=False, files=_leak_files(records), as_of=as_of)
    result = payload["result"]
    return {
        "module": "leakguard",
        "synthetic": payload["synthetic"],
        "notice": result.get("notice") or engines.SYNTHETIC_NOTICE,
        "title": payload["title"],
        "summary": payload["summary"],
        "findings": result.get("findings") or [],
        "deterministic": result.get("deterministic", True),
    }


def kycguard_screen_applicant(applicant: dict) -> dict:
    if not isinstance(applicant, dict):
        raise ToolError("applicant must be an object.")
    payload = engines.run_kycguard_form(applicant)
    row = payload["result"]["results"][0]
    view = _kyc_view(row)
    view.update(
        {
            "module": "kycguard",
            "synthetic_watch_lists": True,
            "notice": payload["result"]["notice"],
            "watch_lists": payload["result"]["watch_lists"],
        }
    )
    return view


def kycguard_screen_batch(applicants: Any = None, sample: bool = False) -> dict:
    if sample:
        payload = engines.run_kycguard_sample()
    else:
        if applicants is None:
            raise ToolError("Pass applicants or sample=true.")
        if isinstance(applicants, str):
            payload = engines.run_kycguard_csv(applicants.encode("utf-8"), "text/csv")
        elif isinstance(applicants, list):
            if len(applicants) > MAX_KYC_BATCH:
                raise ToolError(f"Batch is larger than {MAX_KYC_BATCH} applicants.")
            if not applicants or not all(isinstance(row, dict) for row in applicants):
                raise ToolError("applicants must be a non-empty array of objects.")
            screened = engines.jsonable(engines._screen_applicants(applicants))
            screened["module"] = "kycguard"
            screened["source"] = "mcp"
            screened["notice"] = "Applicant records were screened by KYCGuard against synthetic watch lists."
            payload = {
                "summary": engines._kyc_summary(screened),
                "result": screened,
                "synthetic": False,
                "title": "KYCGuard · MCP batch",
            }
        else:
            raise ToolError("applicants must be a JSON array or CSV text.")
    results = [_kyc_view(row) for row in payload["result"]["results"]]
    return {
        "module": "kycguard",
        "synthetic": payload["synthetic"],
        "notice": payload["result"]["notice"],
        "watch_lists": payload["result"]["watch_lists"],
        "summary": payload["summary"],
        "results": results,
    }


def _network_summary(cases: list[dict]) -> dict:
    nodes: dict[int, dict] = {}
    edges: dict[tuple[int, int], float] = {}
    rings = 0
    for case in cases:
        network = case.get("network") or {}
        case_nodes = network.get("nodes") or []
        if any(node.get("kind") == "ring" for node in case_nodes):
            rings += 1
        for node in case_nodes:
            nodes[int(node["id"])] = node
        for edge in network.get("edges") or []:
            key = (int(edge["from"]), int(edge["to"]))
            edges[key] = edges.get(key, 0.0) + float(edge.get("amount") or 0)
    ranked = sorted(
        ({"from": src, "to": dst, "amount": round(amount, 2)} for (src, dst), amount in edges.items()),
        key=lambda edge: -edge["amount"],
    )
    return {
        "priority_cases_with_ring_members": rings,
        "nodes": list(nodes.values())[:40],
        "edges": ranked[:40],
    }


def amlguard_triage_alerts(sample: bool = False, customers: Any = None, transactions: Any = None) -> dict:
    if sample or (customers is None and transactions is None):
        if not sample and customers is None and transactions is None:
            raise ToolError("Pass sample=true or customers and transactions.")
        payload = engines.run_amlguard_sample()
    else:
        payload = engines.run_amlguard_upload(_as_csv(customers, "customers"), _as_csv(transactions, "transactions"))
    queue = payload["result"]["queue"]
    cleared = [row for row in queue if row["action"] == "AUTO_CLEAR"]
    priority = [row for row in queue if row["action"] != "AUTO_CLEAR"]
    top = priority[:MAX_PRIORITY_CASES]
    return {
        "module": "amlguard",
        "synthetic": payload["synthetic"],
        "notice": payload["result"]["notice"],
        "summary": payload["summary"],
        "cleared_false_alarms": {
            "count": len(cleared),
            "alert_ids": [row["alert_id"] for row in cleared[:50]],
        },
        "top_priority_cases": top,
        "ring_network_summary": _network_summary(top),
    }


def amlguard_draft_sar(alert: dict | None = None, alert_id: int | None = None, sample: bool = False) -> dict:
    synthetic = False
    notice = "DRAFT text generated by AMLGuard for analyst review. It is not a filed report."
    if alert is None:
        if alert_id is None:
            raise ToolError("Pass a flagged alert object, or alert_id with sample=true.")
        if not sample:
            raise ToolError("Drafting from alert_id requires sample=true, or pass the alert object.")
        triage = amlguard_triage_alerts(sample=True)
        synthetic = True
        notice = engines.SYNTHETIC_NOTICE
        match = next((row for row in triage["top_priority_cases"] if int(row["alert_id"]) == int(alert_id)), None)
        if match is None:
            # The requested alert may have been auto-cleared; re-read the engine queue.
            payload = engines.run_amlguard_sample()
            match = next((row for row in payload["result"]["queue"] if int(row["alert_id"]) == int(alert_id)), None)
        if match is None:
            raise ToolError(f"Alert {alert_id} was not found.")
        if match.get("action") == "AUTO_CLEAR":
            raise ToolError("That alert was cleared as a false alarm. Draft a SAR only for a flagged case.")
        alert = match
    if not isinstance(alert, dict):
        raise ToolError("alert must be an object.")
    required = ("alert_id", "rule", "alert_day", "score", "customer_id", "customer", "evidence_detail")
    missing = [key for key in required if key not in alert]
    if missing:
        raise ToolError("alert is missing fields: " + ", ".join(missing))
    text = engines.sar_text(alert)
    if not text.startswith("DRAFT"):
        text = "DRAFT\n" + text
    return {
        "module": "amlguard",
        "alert_id": alert["alert_id"],
        "draft": True,
        "synthetic": synthetic,
        "notice": notice,
        "sar": text,
    }


def guardsuite_correlate_engines(
    sample: bool = False,
    leak_records: Any = None,
    kyc_applicants: Any = None,
    aml_customers: Any = None,
    aml_transactions: Any = None,
    pack: str | None = None,
) -> dict:
    from guardsuite import correlation

    supplied = any(value not in (None, "", {}, []) for value in (leak_records, kyc_applicants, aml_customers, aml_transactions))
    if sample or not supplied:
        if not sample and not supplied:
            raise ToolError("Pass sample=true or records for the engines to correlate.")
        leak = engines.run_workspace_sample("leakguard")
        kyc = engines.run_workspace_sample("kycguard")
        aml = engines.run_workspace_sample("amlguard")
        synthetic = True
    else:
        if leak_records in (None, "", {}):
            raise ToolError("leak_records are required when correlating supplied data.")
        if kyc_applicants in (None, "", []):
            raise ToolError("kyc_applicants are required when correlating supplied data.")
        if aml_customers in (None, "") or aml_transactions in (None, ""):
            raise ToolError("aml_customers and aml_transactions are required when correlating supplied data.")
        leak = engines.run_leakguard(pack=pack or engines.LEAK_DEFAULT_PACK, sample=False, files=_leak_files(leak_records))
        if isinstance(kyc_applicants, str):
            kyc = engines.run_kycguard_csv(kyc_applicants.encode("utf-8"), "text/csv")
        elif isinstance(kyc_applicants, list):
            screened = engines.jsonable(engines._screen_applicants(kyc_applicants))
            screened["module"] = "kycguard"
            screened["notice"] = "Applicant records were screened by KYCGuard against synthetic watch lists."
            kyc = {"summary": engines._kyc_summary(screened), "result": screened, "synthetic": False, "title": "KYCGuard · MCP batch"}
        else:
            raise ToolError("kyc_applicants must be a JSON array or CSV text.")
        aml = engines.run_amlguard_upload(_as_csv(aml_customers, "aml_customers"), _as_csv(aml_transactions, "aml_transactions"))
        synthetic = False
    payload = correlation.correlate_runs(leak["result"], kyc["result"], aml["result"], synthetic=synthetic)
    payload["summaries"] = {
        "leakguard": leak["summary"],
        "kycguard": kyc["summary"],
        "amlguard": aml["summary"],
    }
    return payload


def guardsuite_list_capabilities() -> dict:
    data = catalog()
    data["leakguard_packs"] = engines.leak_pack_names()
    data["kyc_decisions"] = ["Approve", "Escalate", "Reject"]
    data["aml_actions"] = ["AUTO_CLEAR", "REVIEW", "ESCALATE"]
    return data


_HANDLERS = {
    "leakguard_run_audit": leakguard_run_audit,
    "kycguard_screen_applicant": kycguard_screen_applicant,
    "kycguard_screen_batch": kycguard_screen_batch,
    "amlguard_triage_alerts": amlguard_triage_alerts,
    "amlguard_draft_sar": amlguard_draft_sar,
    "guardsuite_correlate_engines": guardsuite_correlate_engines,
    "guardsuite_list_capabilities": guardsuite_list_capabilities,
}


def call_tool(name: str, arguments: dict | None = None) -> dict:
    if name not in _HANDLERS:
        raise ToolError(f"Unknown tool {name!r}.")
    args = arguments or {}
    if not isinstance(args, dict):
        raise ToolError("arguments must be an object.")
    allowed = set(next(tool["inputSchema"]["properties"] for tool in TOOLS if tool["name"] == name))
    extra = set(args) - allowed
    if extra:
        raise ToolError(f"Unexpected arguments: {sorted(extra)}")
    _check_size(args)
    if name in ENGINE_TOOLS:
        _limit_engine_call()
    try:
        return _HANDLERS[name](**args)
    except engines.EngineError as exc:
        raise ToolError(exc.message) from exc
    except TypeError as exc:
        raise ToolError(str(exc)) from exc
