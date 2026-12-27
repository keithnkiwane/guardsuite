from tests.conftest import signup


def _payload(**overrides):
    body = {
        "company_name": "Northwind Risk",
        "contact_name": "Ama Mensah",
        "work_email": "ama@northwind.test",
        "tier": "single",
        "engine": "leakguard",
        "payment_method": "bank_wire",
    }
    body.update(overrides)
    return body


def test_pilot_request_requires_sign_in(client):
    response = client.post("/api/pilot/requests", json=_payload())
    assert response.status_code == 401


def test_pilot_request_persists_and_invoice_is_plain(client):
    signup(client)
    created = client.post("/api/pilot/requests", json=_payload())
    assert created.status_code == 200, created.text
    saved = created.json()
    assert saved["amount_usd"] == 1000
    assert saved["tier_name"] == "Single-Engine Pilot"
    assert saved["engine_label"] == "LeakGuard"
    assert saved["payment_label"] == "Bank Wire"
    assert saved["billed_by"] == "Keith Nkiwane, Independent Consultant (ClientForge Systems)"

    listed = client.get("/api/pilot/requests")
    assert listed.status_code == 200
    assert listed.json()["requests"][0]["id"] == saved["id"]

    reloaded = client.get(f"/api/pilot/requests/{saved['id']}")
    assert reloaded.status_code == 200
    assert reloaded.json()["invoice_number"] == saved["invoice_number"]

    invoice = client.get(f"/api/pilot/requests/{saved['id']}/invoice")
    assert invoice.status_code == 200
    text = invoice.text
    assert "Keith Nkiwane, Independent Consultant (ClientForge Systems)" in text
    assert "USD 1,000" in text
    assert "Bank Wire" in text
    assert "LeakGuard" in text
    lowered = text.lower()
    assert "demo" not in lowered
    assert "tax id" not in lowered
    assert "registration" not in lowered
    assert "license" not in lowered
    assert "\u2014" not in text
    assert "\u2013" not in text


def test_full_pilot_uses_the_1500_tier(client):
    signup(client)
    created = client.post("/api/pilot/requests", json=_payload(tier="full", engine="", payment_method="airtm"))
    assert created.status_code == 200, created.text
    saved = created.json()
    assert saved["amount_usd"] == 1500
    assert saved["engine"] == "all"
    assert "cross-engine correlation" in saved["engine_label"]
    invoice = client.get(f"/api/pilot/requests/{saved['id']}/invoice?format=print")
    assert invoice.status_code == 200
    assert "USD 1,500" in invoice.text
    assert "Airtm" in invoice.text


def test_pilot_requests_stay_inside_the_company(client):
    signup(client, email="a@alpha.test", name="Alpha Ltd")
    created = client.post("/api/pilot/requests", json=_payload(company_name="Alpha Ltd", work_email="a@alpha.test"))
    assert created.status_code == 200, created.text
    request_id = created.json()["id"]
    client.post("/api/logout")

    signup(client, email="b@beta.test", name="Beta Ltd")
    hidden = client.get(f"/api/pilot/requests/{request_id}")
    assert hidden.status_code == 404
    invoice = client.get(f"/api/pilot/requests/{request_id}/invoice")
    assert invoice.status_code == 404
    listed = client.get("/api/pilot/requests")
    assert listed.json()["requests"] == []


def test_pilot_request_rejects_unknown_tier_or_payment(client):
    signup(client)
    bad_tier = client.post("/api/pilot/requests", json=_payload(tier="enterprise"))
    assert bad_tier.status_code == 400
    bad_pay = client.post("/api/pilot/requests", json=_payload(payment_method="card"))
    assert bad_pay.status_code == 400
    missing_engine = client.post("/api/pilot/requests", json=_payload(engine=""))
    assert missing_engine.status_code == 400


def test_pilot_copy_avoids_dashes_and_demo():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "guardsuite" / "static"
    for path in root.rglob("*"):
        if path.is_file() and path.suffix.lower() in {".html", ".js", ".css"}:
            text = path.read_text(encoding="utf-8")
            assert "demo" not in text.lower(), path
            assert "\u2014" not in text, path
            assert "\u2013" not in text, path
