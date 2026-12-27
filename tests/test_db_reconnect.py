from tests.conftest import signup


def test_signup_and_sample_workspace_survive_a_dropped_connection(client):
    signup(client)
    from guardsuite import db

    db.connect().close()

    me = client.get("/api/me")
    assert me.status_code == 200, me.text
    assert me.json()["company"]["email"] == "ops@northwind.test"

    created = client.post(
        "/api/signup",
        json={"company_name": "Second Co", "email": "second@northwind.test", "password": "correct-horse"},
    )
    assert created.status_code == 200, created.text
    assert created.json()["company"]["email"] == "second@northwind.test"

    db.connect().close()
    opened = client.post("/api/login", json={"email": "ops@northwind.test", "password": "correct-horse"})
    assert opened.status_code == 200, opened.text
    overview = client.get("/api/overview")
    assert overview.status_code == 200, overview.text
    assert overview.json()["total_runs"] == 3
