from fastapi.testclient import TestClient

from guardsuite.app import create_app

MCP_KEY = "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8S9t0"


def _client(monkeypatch, key=MCP_KEY):
    monkeypatch.setenv("MCP_KEY", key)
    return TestClient(create_app(skip_seed=True))


def test_mcp_http_initialize_and_tools_list_without_login(monkeypatch):
    with _client(monkeypatch) as client:
        initialize = client.post(
            f"/mcp/{MCP_KEY}",
            json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}}},
        )
        assert initialize.status_code == 200, initialize.text
        body = initialize.json()
        assert body["jsonrpc"] == "2.0"
        assert body["id"] == 1
        assert body["result"]["serverInfo"]["name"] == "guardsuite"

        listed = client.post(
            f"/mcp/{MCP_KEY}",
            json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        )
        assert listed.status_code == 200, listed.text
        names = [tool["name"] for tool in listed.json()["result"]["tools"]]
        assert names == [
            "leakguard_run_audit",
            "kycguard_screen_applicant",
            "kycguard_screen_batch",
            "amlguard_triage_alerts",
            "amlguard_draft_sar",
            "guardsuite_correlate_engines",
            "guardsuite_list_capabilities",
        ]


def test_mcp_http_wrong_key_is_404(monkeypatch):
    with _client(monkeypatch) as client:
        response = client.post(
            "/mcp/wrong-key-value-that-is-not-the-secret",
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
        assert response.status_code == 404


def test_mcp_http_allows_cross_site_post(monkeypatch):
    with _client(monkeypatch) as client:
        response = client.post(
            f"/mcp/{MCP_KEY}",
            json={"jsonrpc": "2.0", "id": 3, "method": "ping"},
            headers={"Sec-Fetch-Site": "cross-site", "Origin": "https://claude.ai"},
        )
        assert response.status_code == 200, response.text
        assert response.json()["result"] == {}
