from pathlib import Path

from tests.conftest import signup

OWNER_EMAIL = "owner@guardsuite.test"
STATIC = Path(__file__).resolve().parents[1] / "guardsuite" / "static"
LEGAL_PAGES = {
    "/privacy": "privacy.html",
    "/cookies": "cookies.html",
    "/terms": "terms.html",
    "/disclaimer": "disclaimer.html",
    "/privacy-request": "privacy-request.html",
}


def test_legal_pages_are_public_and_linked(client):
    home = client.get("/")
    assert home.status_code == 200
    for href in ("/privacy", "/cookies", "/terms", "/disclaimer", "/privacy-request"):
        assert href in home.text
    assert "consent.js" in home.text
    assert "Cookie preferences" in home.text

    for path, filename in LEGAL_PAGES.items():
        response = client.get(path)
        assert response.status_code == 200, path
        text = response.text
        assert "GuardSuite" in text
        assert "keithnkiwane48@gmail.com" in text or path == "/cookies"
        assert "demo" not in text.lower()
        assert "\u2014" not in text
        assert "\u2013" not in text
        assert text == (STATIC / filename).read_text(encoding="utf-8")
        for href in ("/privacy", "/cookies", "/terms", "/disclaimer", "/privacy-request"):
            assert href in text


def test_legal_copy_matches_the_live_system(client):
    privacy = client.get("/privacy").text
    cookies = client.get("/cookies").text
    terms = client.get("/terms").text
    disclaimer = client.get("/disclaimer").text
    blob = "\n".join([privacy, cookies, terms, disclaimer]).lower()
    assert "live system" in blob
    assert "synthetic data" in blob
    assert "human review" in blob
    assert "not legal" in blob
    assert "guardsuite_session" in cookies
    assert "guardsuite_consent" in cookies
    assert "duplicate invoice" in terms.lower() or "duplicate invoices" in disclaimer.lower()
    assert "does not" in disclaimer.lower()
    assert "monrovia" in privacy.lower()
    assert "keith nkiwane" in privacy.lower()
    assert "full compliance" not in blob
    assert "gdpr certified" not in blob
    assert "iso 27001" not in blob


def test_consent_script_has_equal_accept_and_reject():
    text = (STATIC / "consent.js").read_text(encoding="utf-8")
    assert 'id="consent-accept"' in text
    assert 'id="consent-reject"' in text
    assert "Accept" in text
    assert "Reject" in text
    assert "localStorage" in text
    assert "guardsuite_consent" in text
    assert "gtag" not in text.lower()
    assert "googletagmanager" not in text.lower()
    css = (STATIC / "styles.css").read_text(encoding="utf-8")
    assert ".consent-actions button" in css


def test_private_responses_are_not_stored_in_shared_caches(client):
    session = client.get("/api/session")
    assert session.status_code == 200
    assert session.headers["cache-control"] == "private, no-store"

    signup(client)
    overview = client.get("/api/overview")
    assert overview.status_code == 200
    assert overview.headers["cache-control"] == "private, no-store"
    app_page = client.get("/app")
    assert app_page.status_code == 200
    assert app_page.headers["cache-control"] == "private, no-store"
    export = client.get("/api/privacy/export")
    assert export.status_code == 200
    assert export.headers["cache-control"] == "private, no-store"


def test_login_still_sets_the_session_cookie(client):
    response = client.post(
        "/api/signup",
        json={"company_name": "Northwind Risk", "email": "cookie@northwind.test", "password": "correct-horse"},
    )
    assert response.status_code == 200
    cookie = response.cookies.get("guardsuite_session")
    assert cookie
    set_cookie = response.headers.get("set-cookie", "")
    assert "guardsuite_session=" in set_cookie
    assert "HttpOnly" in set_cookie
    assert "SameSite=lax" in set_cookie or "samesite=lax" in set_cookie.lower()
    me = client.get("/api/me")
    assert me.status_code == 200


def test_public_privacy_request_is_stored_without_revealing_accounts(client):
    response = client.post(
        "/api/privacy/requests",
        json={"email": "person@northwind.test", "request_type": "access", "details": "Please send my records."},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["ok"] is True
    assert "person@northwind.test" not in str(body)
    listed = client.get("/api/privacy/requests")
    assert listed.status_code == 401


def test_signed_in_export_and_owner_privacy_list(client):
    signup(client, email="export@northwind.test", name="Export Co")
    export = client.get("/api/privacy/export")
    assert export.status_code == 200
    payload = export.json()
    assert payload["company"]["email"] == "export@northwind.test"
    assert "password_hash" not in str(payload)
    assert len(payload["runs"]) == 3

    denied = client.get("/api/privacy/requests")
    assert denied.status_code == 403
    client.post("/api/logout")

    client.post(
        "/api/privacy/requests",
        json={"email": "export@northwind.test", "request_type": "deletion", "details": "Please delete."},
    )
    signup(client, email=OWNER_EMAIL, name="Owner Account")
    locked = client.get("/api/privacy/requests")
    assert locked.status_code == 403
    unlocked = client.post("/api/owner/unlock", json={"password": "owner-password-for-tests"})
    assert unlocked.status_code == 200, unlocked.text
    allowed = client.get("/api/privacy/requests")
    assert allowed.status_code == 200, allowed.text
    emails = {row["email"] for row in allowed.json()["requests"]}
    assert "export@northwind.test" in emails


def test_account_deletion_requires_password_and_removes_workspace(client):
    signup(client, email="gone@northwind.test", name="Gone Co")
    bad = client.post("/api/privacy/delete", json={"password": "wrong-password"})
    assert bad.status_code == 400
    assert client.get("/api/me").status_code == 200

    gone = client.post("/api/privacy/delete", json={"password": "correct-horse"})
    assert gone.status_code == 200, gone.text
    assert client.get("/api/me").status_code == 401
    login = client.post("/api/login", json={"email": "gone@northwind.test", "password": "correct-horse"})
    assert login.status_code == 401


def test_owner_unlock_stays_closed_without_the_owner_password(client, monkeypatch):
    signup(client, email="prospect@northwind.test", name="Prospect Ltd")
    denied = client.post("/api/owner/unlock", json={"password": "owner-password-for-tests"})
    assert denied.status_code == 403
    client.post("/api/logout")

    signup(client, email=OWNER_EMAIL, name="Owner Account")
    monkeypatch.delenv("GUARDSUITE_OWNER_PASSWORD", raising=False)
    missing = client.post("/api/owner/unlock", json={"password": "owner-password-for-tests"})
    assert missing.status_code == 403
    assert client.get("/api/visitors").status_code == 403
    assert client.get("/api/privacy/requests").status_code == 403


def test_workspace_pages_include_upload_and_review_notices():
    app_js = (STATIC / "app.js").read_text(encoding="utf-8")
    app_html = (STATIC / "app.html").read_text(encoding="utf-8")
    assert "uploadNotice" in app_js
    assert "human review" in app_js
    assert "/privacy" in app_html
    assert "consent.js" in app_html
