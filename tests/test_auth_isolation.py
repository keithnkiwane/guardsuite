from tests.conftest import signup


def test_signup_login_and_session(client):
    company = signup(client)
    me = client.get("/api/me")
    assert me.status_code == 200
    assert me.json()["company"]["id"] == company["id"]
    client.post("/api/logout")
    assert client.get("/api/me").status_code == 401
    bad = client.post("/api/login", json={"email": "ops@northwind.test", "password": "wrong-password"})
    assert bad.status_code == 401
    good = client.post("/api/login", json={"email": "ops@northwind.test", "password": "correct-horse"})
    assert good.status_code == 200
    assert client.get("/api/overview").status_code == 200


def test_password_is_hashed(client):
    signup(client)
    from guardsuite import db

    row = db.query_one("SELECT password_hash FROM companies WHERE email = ?", ("ops@northwind.test",))
    assert row["password_hash"].startswith("scrypt$")
    assert "correct-horse" not in row["password_hash"]


def test_company_isolation(client):
    signup(client, email="a@alpha.test", name="Alpha Ltd")
    run = client.post("/api/leakguard/run", data={"sample": "1", "pack": "banking"})
    assert run.status_code == 200, run.text
    run_id = run.json()["id"]
    client.post("/api/logout")

    signup(client, email="b@beta.test", name="Beta Ltd")
    hidden = client.get(f"/api/runs/{run_id}")
    assert hidden.status_code == 404
    overview = client.get("/api/overview").json()
    assert overview["total_runs"] == 3
    stolen = client.post(f"/api/runs/{run_id}/review", json={"item_id": "x", "decision": "REVIEWED"})
    assert stolen.status_code == 404


def test_cross_site_write_is_refused(client):
    response = client.post(
        "/api/login",
        json={"email": "ops@northwind.test", "password": "correct-horse"},
        headers={"Sec-Fetch-Site": "cross-site"},
    )
    assert response.status_code == 403


def test_anonymous_sample_workspace_is_closed(client):
    response = client.post("/api/sample-workspace")
    assert response.status_code == 401
    workspace = client.get("/app", follow_redirects=False)
    assert workspace.status_code == 302
    assert workspace.headers["location"] == "/"


def test_signed_in_workspaces_are_isolated(client):
    signup(client, email="a@alpha.test", name="Alpha Ltd")
    first_run = client.get("/api/overview").json()["recent_runs"][0]["id"]
    client.post("/api/logout")

    signup(client, email="b@beta.test", name="Beta Ltd")
    hidden = client.get(f"/api/runs/{first_run}")
    assert hidden.status_code == 404
    overview = client.get("/api/overview").json()
    assert overview["total_runs"] == 3
    assert all(run["id"] != first_run for run in overview["recent_runs"])
