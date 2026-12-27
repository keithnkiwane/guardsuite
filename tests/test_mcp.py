import json
import subprocess
import sys

from guardsuite.mcp.server import handle
from guardsuite.mcp.tools import call_tool, list_tools


def rpc(method, params=None, mid=1):
    message = {"jsonrpc": "2.0", "id": mid, "method": method}
    if params is not None:
        message["params"] = params
    response = handle(message)
    assert response["jsonrpc"] == "2.0"
    assert response["id"] == mid
    return response


def tool_payload(response):
    assert "result" in response, response
    text = response["result"]["content"][0]["text"]
    return json.loads(text), response["result"]["isError"]


def test_mcp_tools_list():
    names = [tool["name"] for tool in list_tools()]
    assert names == [
        "leakguard_run_audit",
        "kycguard_screen_applicant",
        "kycguard_screen_batch",
        "amlguard_triage_alerts",
        "amlguard_draft_sar",
        "guardsuite_correlate_engines",
        "guardsuite_list_capabilities",
    ]
    response = rpc("tools/list")
    listed = [tool["name"] for tool in response["result"]["tools"]]
    assert listed == names
    for tool in response["result"]["tools"]:
        assert tool["inputSchema"]["type"] == "object"


def test_mcp_initialize_and_capabilities():
    init = rpc("initialize", {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "test", "version": "0"}})
    assert init["result"]["serverInfo"]["name"] == "guardsuite"
    payload, is_error = tool_payload(rpc("tools/call", {"name": "guardsuite_list_capabilities", "arguments": {}}))
    assert is_error is False
    assert payload["engines"] == ["leakguard", "kycguard", "amlguard"]
    assert "SYNTHETIC DATA" in payload["notice"]


def test_mcp_leakguard_sample_matches_engine():
    from guardsuite import engines

    direct = engines.run_leakguard(pack="banking", sample=True)
    payload, is_error = tool_payload(rpc("tools/call", {"name": "leakguard_run_audit", "arguments": {"sample": True, "pack": "banking"}}))
    assert is_error is False
    assert payload["summary"]["total_findings"] == direct["summary"]["total_findings"]
    assert payload["summary"]["total_estimated_loss_usd"] == direct["summary"]["total_estimated_loss_usd"]
    assert payload["synthetic"] is True
    assert "SYNTHETIC DATA" in payload["notice"]


def test_mcp_kycguard_applicant_and_batch():
    applicant = {
        "full_name": "Ama Mensah",
        "dob": "1990-04-12",
        "nationality": "GHA",
        "country_of_residence": "GHA",
        "id_number": "G1234567",
        "id_issue_date": "2020-01-01",
        "id_expiry_date": "2030-01-01",
        "phone": "233200000001",
        "address": "1 Market Rd Accra",
        "selfie_match": 0.91,
        "doc_ocr_confidence": 0.94,
    }
    single, single_error = tool_payload(rpc("tools/call", {"name": "kycguard_screen_applicant", "arguments": {"applicant": applicant}}))
    assert single_error is False
    assert single["decision"] in {"Approve", "Escalate", "Reject"}
    assert "reasons" in single
    from guardsuite import engines

    direct = engines.run_kycguard_sample()
    batch, batch_error = tool_payload(rpc("tools/call", {"name": "kycguard_screen_batch", "arguments": {"sample": True}}))
    assert batch_error is False
    assert batch["summary"]["count"] == direct["summary"]["count"]
    assert batch["synthetic"] is True
    assert {row["decision"] for row in batch["results"]} <= {"Approve", "Escalate", "Reject"}
    assert "SYNTHETIC DATA" in batch["notice"]


def test_mcp_amlguard_triage_and_draft_sar():
    from guardsuite import engines

    direct = engines.run_amlguard_sample()
    payload, is_error = tool_payload(rpc("tools/call", {"name": "amlguard_triage_alerts", "arguments": {"sample": True}}))
    assert is_error is False
    assert payload["summary"]["alerts"] == direct["summary"]["alerts"]
    assert payload["cleared_false_alarms"]["count"] == direct["summary"]["auto_clear"]
    assert payload["top_priority_cases"]
    assert payload["ring_network_summary"]["nodes"]
    assert payload["synthetic"] is True
    flagged = payload["top_priority_cases"][0]
    draft, draft_error = tool_payload(rpc("tools/call", {"name": "amlguard_draft_sar", "arguments": {"alert": flagged}}))
    assert draft_error is False
    assert draft["draft"] is True
    assert draft["sar"].startswith("DRAFT")


def test_mcp_catalog_endpoint(client):
    response = client.get("/api/mcp/tools")
    assert response.status_code == 200, response.text
    body = response.json()
    names = [tool["name"] for tool in body["tools"]]
    assert "leakguard_run_audit" in names
    assert "amlguard_draft_sar" in names
    assert "guardsuite_correlate_engines" in names
    assert body["command"] == "python -m guardsuite.mcp"
    assert "SYNTHETIC DATA" in body["notice"]


def test_mcp_stdio_tools_list():
    proc = subprocess.run(
        [sys.executable, "-m", "guardsuite.mcp"],
        input='{"jsonrpc":"2.0","id":1,"method":"tools/list"}\n',
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )
    assert proc.returncode == 0, proc.stderr
    response = json.loads(proc.stdout.splitlines()[0])
    names = [tool["name"] for tool in response["result"]["tools"]]
    assert "kycguard_screen_applicant" in names


def test_call_tool_rejects_unknown():
    try:
        call_tool("not_a_tool", {})
        raised = False
    except Exception:
        raised = True
    assert raised
