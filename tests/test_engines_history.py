from guardsuite import engines
from tests.conftest import signup


def test_leakguard_metrics_match_engine(client):
    signup(client)
    direct = engines.run_leakguard(pack="banking", sample=True)
    response = client.post("/api/leakguard/run", data={"sample": "1", "pack": "banking"})
    assert response.status_code == 200, response.text
    saved = response.json()
    assert saved["summary"]["total_findings"] == direct["summary"]["total_findings"]
    assert saved["summary"]["total_estimated_loss_usd"] == direct["summary"]["total_estimated_loss_usd"]
    assert saved["result"]["findings"][0]["affected_ids"]
    assert saved["result"]["deterministic"] is True


def test_kycguard_metrics_match_engine(client):
    signup(client)
    direct = engines.run_kycguard_sample()
    response = client.post("/api/kycguard/run", json={"mode": "sample"})
    assert response.status_code == 200, response.text
    saved = response.json()
    assert saved["summary"]["count"] == direct["summary"]["count"]
    assert saved["summary"]["queue_size"] == direct["summary"]["queue_size"]
    assert saved["result"]["results"][0]["decision"] in {"APPROVE", "REVIEW", "REJECT_RECOMMENDED"}


def test_kycguard_single_applicant_form(client):
    signup(client)
    response = client.post("/api/kycguard/run", json={
        "mode": "form",
        "applicant": {
            "full_name": "Ama Mensah",
            "dob": "1990-04-12",
            "nationality": "GHA",
            "country_of_residence": "GHA",
            "id_number": "G1234567",
            "id_issue_date": "2020-01-01",
            "id_expiry_date": "2030-01-01",
            "phone": "233200000001",
            "address": "1 Market Rd Accra",
            "selfie_match": "0.91",
            "doc_ocr_confidence": "0.94",
        },
    })
    assert response.status_code == 200, response.text
    assert response.json()["summary"]["count"] == 1


def test_amlguard_queue_comes_from_engine(client):
    signup(client)
    direct = engines.run_amlguard_sample()
    response = client.post("/api/amlguard/run", data={"sample": "1"})
    assert response.status_code == 200, response.text
    saved = response.json()
    assert saved["summary"]["alerts"] == direct["summary"]["alerts"]
    assert saved["summary"]["escalate"] == direct["summary"]["escalate"]
    assert saved["summary"]["review"] == direct["summary"]["review"]
    assert saved["summary"]["auto_clear"] == direct["summary"]["auto_clear"]
    actions = {row["action"] for row in saved["result"]["queue"]}
    assert actions <= {"ESCALATE", "REVIEW", "AUTO_CLEAR"}
    queued = next(row for row in saved["result"]["queue"] if row["action"] != "AUTO_CLEAR")
    assert queued["explanation"]["headline"]
    assert queued["network"]["nodes"]


def test_history_persists_reviews_and_reports(client):
    signup(client)
    created = client.post("/api/kycguard/run", json={"mode": "sample"}).json()
    flagged = next(row for row in created["result"]["results"] if row["decision"] != "APPROVE")
    reviewed = client.post(
        f"/api/runs/{created['id']}/review",
        json={"item_id": flagged["applicant_id"], "decision": "ESCALATE", "note": "Needs a second look", "analyst": "A. Analyst"},
    )
    assert reviewed.status_code == 200, reviewed.text
    client.post("/api/logout")
    client.post("/api/login", json={"email": "ops@northwind.test", "password": "correct-horse"})
    loaded = client.get(f"/api/runs/{created['id']}")
    assert loaded.status_code == 200
    body = loaded.json()
    assert body["summary"]["count"] == created["summary"]["count"]
    assert any(row["item_id"] == flagged["applicant_id"] and row["decision"] == "ESCALATE" for row in body["reviews"])
    report = client.get(f"/api/runs/{created['id']}/report?format=csv")
    assert report.status_code == 200
    assert flagged["applicant_id"] in report.text
    overview = client.get("/api/overview").json()
    assert overview["total_runs"] == 4
    audit = client.get("/api/audit").json()
    assert audit["verification"]["ok"] is True
    assert audit["verification"]["entries"] >= 2


def test_engine_runs_are_rate_limited(client, monkeypatch):
    monkeypatch.setenv("GUARDSUITE_ENGINE_COMPANY_LIMIT", "2")
    monkeypatch.setenv("GUARDSUITE_ENGINE_IP_LIMIT", "20")
    signup(client)
    first = client.post("/api/kycguard/run", json={"mode": "sample"})
    second = client.post("/api/kycguard/run", json={"mode": "sample"})
    third = client.post("/api/kycguard/run", json={"mode": "sample"})
    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert third.status_code == 429
    login = client.post("/api/login", json={"email": "ops@northwind.test", "password": "correct-horse"})
    assert login.status_code == 200


def test_ui_copy_avoids_forbidden_word():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "guardsuite" / "static"
    for path in root.rglob("*"):
        if path.is_file() and path.suffix.lower() in {".html", ".js", ".css"}:
            text = path.read_text(encoding="utf-8")
            assert "demo" not in text.lower(), path
