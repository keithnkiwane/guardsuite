import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from guardsuite import db
from guardsuite.app import _hits, create_app


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db_path = tmp_path / "test.sqlite"
    monkeypatch.setenv("GUARDSUITE_SQLITE", str(db_path))
    monkeypatch.setenv("GUARDSUITE_OWNER_EMAIL", "owner@guardsuite.test")
    monkeypatch.setenv("GUARDSUITE_OWNER_PASSWORD", "owner-password-for-tests")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    db.reset_for_tests()
    _hits.clear()
    from guardsuite import seed

    seed._TEMPLATE = None
    app = create_app(skip_seed=True)
    with TestClient(app, headers={"Sec-Fetch-Site": "same-origin"}) as test_client:
        yield test_client
    db.reset_for_tests()


def signup(client, email="ops@northwind.test", name="Northwind Risk", password="correct-horse"):
    response = client.post("/api/signup", json={"company_name": name, "email": email, "password": password})
    assert response.status_code == 200, response.text
    return response.json()["company"]
