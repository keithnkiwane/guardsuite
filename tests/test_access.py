from tests.conftest import signup
from tests.test_mcp_http import MCP_KEY

OWNER_EMAIL = "owner@guardsuite.test"


def test_checks_require_email_sign_in(client):
    leak = client.post("/api/leakguard/run", data={"sample": "1", "pack": "banking"})
    assert leak.status_code == 401
    overview = client.get("/api/overview")
    assert overview.status_code == 401
    sample = client.post("/api/sample-workspace")
    assert sample.status_code == 401


def test_signup_preloads_sample_runs_and_records_the_visitor(client):
    company = signup(client, email="prospect@northwind.test", name="Prospect Ltd")
    overview = client.get("/api/overview").json()
    assert overview["total_runs"] == 3
    assert {run["module"] for run in overview["recent_runs"]} == {"leakguard", "kycguard", "amlguard"}
    assert all(run["synthetic"] for run in overview["recent_runs"])

    from guardsuite import db

    row = db.query_one("SELECT email, company_name, sign_in_count FROM visitors WHERE email = ?", (company["email"],))
    assert row["company_name"] == "Prospect Ltd"
    assert row["sign_in_count"] == 1

    client.post("/api/logout")
    again = client.post("/api/login", json={"email": "prospect@northwind.test", "password": "correct-horse"})
    assert again.status_code == 200
    row = db.query_one("SELECT sign_in_count, first_sign_in_at, last_active_at FROM visitors WHERE email = ?", (company["email"],))
    assert row["sign_in_count"] == 2
    assert row["last_active_at"] >= row["first_sign_in_at"]
    assert client.get("/api/overview").json()["total_runs"] == 3


def test_visitors_view_is_owner_only(client):
    signup(client, email="prospect@northwind.test", name="Prospect Ltd")
    denied = client.get("/api/visitors")
    assert denied.status_code == 403
    client.post("/api/logout")

    anonymous = client.get("/api/visitors")
    assert anonymous.status_code == 401

    signup(client, email=OWNER_EMAIL, name="Owner Account")
    me = client.get("/api/me")
    assert me.status_code == 200
    assert me.json()["owner"] is True
    assert me.json()["owner_unlocked"] is False
    locked = client.get("/api/visitors")
    assert locked.status_code == 403
    bad = client.post("/api/owner/unlock", json={"password": "wrong-owner-password"})
    assert bad.status_code == 403
    unlocked = client.post("/api/owner/unlock", json={"password": "owner-password-for-tests"})
    assert unlocked.status_code == 200, unlocked.text
    allowed = client.get("/api/visitors")
    assert allowed.status_code == 200, allowed.text
    emails = {row["email"] for row in allowed.json()["visitors"]}
    assert "prospect@northwind.test" in emails
    assert OWNER_EMAIL in emails


def test_owner_email_is_not_shipped_in_app_files():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    needle = "keithnkiwane48" + "@gmail.com"
    public_contact_pages = {
        "privacy.html",
        "cookies.html",
        "terms.html",
        "disclaimer.html",
        "privacy-request.html",
    }
    for path in (root / "guardsuite").rglob("*"):
        if path.is_file() and path.suffix.lower() in {".py", ".js", ".html", ".css"}:
            text = path.read_text(encoding="utf-8")
            if path.name in public_contact_pages or path.name == "privacy.py":
                continue
            assert needle not in text, path
    visitors = (root / "guardsuite" / "visitors.py").read_text(encoding="utf-8")
    app_js = (root / "guardsuite" / "static" / "app.js").read_text(encoding="utf-8")
    assert needle not in visitors
    assert needle not in app_js


def test_mcp_http_stays_open_without_a_workspace_login(client, monkeypatch):
    monkeypatch.setenv("MCP_KEY", MCP_KEY)
    listed = client.post(
        f"/mcp/{MCP_KEY}",
        json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        headers={"Sec-Fetch-Site": "cross-site", "Origin": "https://claude.ai"},
    )
    assert listed.status_code == 200, listed.text
    names = [tool["name"] for tool in listed.json()["result"]["tools"]]
    assert "leakguard_run_audit" in names
    assert "guardsuite_correlate_engines" in names
