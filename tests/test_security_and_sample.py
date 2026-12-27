import asyncio
import time

from guardsuite import engines, seed
from guardsuite.app import UploadTooLarge, read_body_limited
from guardsuite.overlap import OVERLAP_ENTITIES
from tests.conftest import signup


def test_sample_workspace_loads_precomputed_engine_outputs(client, monkeypatch):
    seed._TEMPLATE = None

    def refuse_engine(*_args, **_kwargs):
        raise AssertionError("sample workspace must not run engines during the request")

    monkeypatch.setattr(engines, "run_workspace_sample", refuse_engine)
    monkeypatch.setattr(engines, "run_leakguard", refuse_engine)
    monkeypatch.setattr(engines, "run_kycguard_sample", refuse_engine)
    monkeypatch.setattr(engines, "run_amlguard_sample", refuse_engine)
    monkeypatch.setattr(seed, "_load_cached_template", lambda: None)

    started = time.perf_counter()
    response = client.post(
        "/api/signup",
        json={"company_name": "Northwind Risk", "email": "ops@northwind.test", "password": "correct-horse"},
    )
    elapsed = time.perf_counter() - started
    assert response.status_code == 200, response.text
    assert elapsed < 5, elapsed
    company = response.json()["company"]
    assert company["email"] == "ops@northwind.test"

    overview = client.get("/api/overview").json()
    assert overview["total_runs"] == 3
    for run in overview["recent_runs"]:
        detail = client.get(f"/api/runs/{run['id']}").json()
        assert detail["synthetic"] is True
        assert "SYNTHETIC DATA" in detail["result"]["notice"]

    correlation = client.get("/api/correlation").json()
    assert correlation["synthetic"] is True
    assert "SYNTHETIC DATA" in correlation["notice"]
    matched = {account for entity in correlation["entities"] for account in entity["account_ids"]}
    for overlap in OVERLAP_ENTITIES:
        assert overlap["account_id"] in matched
    three = [
        entity
        for entity in correlation["entities"]
        if entity["engine_count"] == 3 and any(account.startswith("GS-OVERLAP-") for account in entity["account_ids"])
    ]
    assert len(three) == 3


def test_duplicate_signup_does_not_reveal_registered_email(client):
    signup(client, email="taken@northwind.test")
    client.post("/api/logout")
    again = client.post(
        "/api/signup",
        json={"company_name": "Other Co", "email": "taken@northwind.test", "password": "correct-horse"},
    )
    assert again.status_code == 400
    message = again.json()["error"]
    lowered = message.lower()
    assert "already" not in lowered
    assert "exists" not in lowered
    assert "registered" not in lowered
    assert "taken@northwind.test" not in lowered
    assert client.get("/api/me").status_code == 401


def test_rate_limit_ignores_spoofed_forwarded_for(client):
    for index in range(10):
        failed = client.post(
            "/api/login",
            json={"email": "nobody@northwind.test", "password": "wrong-password"},
            headers={"X-Forwarded-For": f"203.0.113.{index}"},
        )
        assert failed.status_code == 401, failed.text
    blocked = client.post(
        "/api/login",
        json={"email": "nobody@northwind.test", "password": "wrong-password"},
        headers={"X-Forwarded-For": "198.51.100.20"},
    )
    assert blocked.status_code == 429


def test_trusted_proxy_may_use_forwarded_for(client, monkeypatch):
    monkeypatch.setenv("GUARDSUITE_TRUSTED_PROXIES", "testclient")
    for index in range(10):
        failed = client.post(
            "/api/login",
            json={"email": "nobody@northwind.test", "password": "wrong-password"},
            headers={"X-Forwarded-For": f"203.0.113.{index}"},
        )
        assert failed.status_code == 401, failed.text
    eleventh = client.post(
        "/api/login",
        json={"email": "nobody@northwind.test", "password": "wrong-password"},
        headers={"X-Forwarded-For": "198.51.100.20"},
    )
    assert eleventh.status_code == 401, eleventh.text


def test_oversized_uploads_are_rejected_before_engines_run(client, monkeypatch):
    signup(client)

    def refuse_engine(*_args, **_kwargs):
        raise AssertionError("oversized upload must be rejected before the engine runs")

    monkeypatch.setattr(engines, "run_leakguard", refuse_engine)
    monkeypatch.setattr(engines, "run_kycguard_csv", refuse_engine)
    monkeypatch.setattr(engines, "run_amlguard_upload", refuse_engine)

    leak = client.post(
        "/api/leakguard/run",
        data={"pack": "banking"},
        files={"events": ("events.csv", b"x" * (engines.LEAK_UPLOAD_BYTES + 1), "text/csv")},
    )
    assert leak.status_code == 413, leak.text

    kyc = client.post(
        "/api/kycguard/run",
        files={"file": ("applicants.csv", b"x" * (engines.KYC_UPLOAD_BYTES + 1), "text/csv")},
    )
    assert kyc.status_code == 413, kyc.text

    aml = client.post(
        "/api/amlguard/run",
        files={
            "customers": ("customers.csv", b"x" * (engines.AML_UPLOAD_BYTES // 2 + 1), "text/csv"),
            "transactions": ("transactions.csv", b"y" * (engines.AML_UPLOAD_BYTES // 2 + 1), "text/csv"),
        },
    )
    assert aml.status_code == 413, aml.text


def test_body_reader_stops_before_buffering_an_oversized_payload():
    class StreamRequest:
        def __init__(self):
            self.headers = {}
            self.yielded = 0

        async def stream(self):
            for _ in range(12):
                self.yielded += 1
                yield b"x" * 1024

    request = StreamRequest()

    async def read():
        try:
            await read_body_limited(request, 2500)
        except UploadTooLarge:
            return request.yielded
        raise AssertionError("expected the oversized body to be rejected")

    yielded = asyncio.run(read())
    assert yielded < 12
    assert yielded <= 3
