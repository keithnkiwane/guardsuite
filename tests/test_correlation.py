from guardsuite import correlation, engines
from guardsuite.mcp.server import handle
from guardsuite.overlap import OVERLAP_ENTITIES
from tests.conftest import signup


def test_correlation_matches_shared_account_and_sums_leak_exposure():
    leak = {
        "findings": [
            {
                "id": "F1",
                "rule_id": "BNK-01",
                "rule": "Unapplied fees",
                "counterparty": "GS-OVERLAP-01",
                "estimated_loss_usd": 25.0,
                "affected_ids": ["E-OVERLAP-01"],
                "category": "recoverable",
            }
        ]
    }
    kyc = {
        "results": [
            {
                "applicant_id": "GS-OVERLAP-01",
                "full_name": "Nia Okonkwo",
                "decision": "REVIEW",
                "priority": 2,
                "findings": [{"check": "expired_document", "summary": "Document expired."}],
            }
        ]
    }
    aml = {
        "queue": [
            {
                "alert_id": 9,
                "customer_id": 4000,
                "action": "ESCALATE",
                "rule": "LARGE_TX",
                "score": 0.91,
                "trigger_amount": 15000,
                "customer": {"account_id": "GS-OVERLAP-01", "full_name": "Nia Okonkwo"},
                "network": {"nodes": [{"id": 4000, "kind": "subject"}, {"id": 7, "kind": "ring"}]},
            }
        ]
    }
    result = correlation.correlate_runs(leak, kyc, aml, synthetic=True)
    assert result["three_engine_matches"] == 1
    entity = result["entities"][0]
    assert entity["combined_tier"] == "CRITICAL"
    assert entity["leakguard_exposure_usd"] == 25.0
    assert entity["kycguard"][0]["reasons"] == ["Document expired."]
    assert entity["amlguard"][0]["ring_members"] == 1
    assert "SYNTHETIC DATA" in result["notice"]


def test_sample_workspace_overlap_is_flagged_by_all_three_engines(client):
    signup(client)
    opened = client.get("/api/overview")
    assert opened.status_code == 200, opened.text
    response = client.get("/api/correlation")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["synthetic"] is True
    assert "SYNTHETIC DATA" in body["notice"]
    matched = {account for entity in body["entities"] for account in entity["account_ids"]}
    for overlap in OVERLAP_ENTITIES:
        assert overlap["account_id"] in matched
    three = [entity for entity in body["entities"] if entity["engine_count"] == 3]
    assert len(three) >= 3
    for entity in three:
        if not any(account.startswith("GS-OVERLAP-") for account in entity["account_ids"]):
            continue
        assert entity["leakguard_exposure_usd"] == round(sum(row["estimated_loss_usd"] for row in entity["leakguard"]), 2)
        assert entity["leakguard"]
        assert entity["kycguard"]
        assert entity["amlguard"]
        assert all(row["action"] != "AUTO_CLEAR" for row in entity["amlguard"])


def test_correlation_requires_sign_in(client):
    response = client.get("/api/correlation")
    assert response.status_code == 401


def test_mcp_correlate_sample_matches_engine_outputs():
    leak = engines.run_workspace_sample("leakguard")
    kyc = engines.run_workspace_sample("kycguard")
    aml = engines.run_workspace_sample("amlguard")
    direct = correlation.correlate_runs(leak["result"], kyc["result"], aml["result"], synthetic=True)
    response = handle({
        "jsonrpc": "2.0",
        "id": 7,
        "method": "tools/call",
        "params": {"name": "guardsuite_correlate_engines", "arguments": {"sample": True}},
    })
    payload = __import__("json").loads(response["result"]["content"][0]["text"])
    assert response["result"]["isError"] is False
    assert payload["three_engine_matches"] == direct["three_engine_matches"]
    assert payload["matched_entities"] == direct["matched_entities"]
    assert payload["entities"][0]["leakguard_exposure_usd"] == direct["entities"][0]["leakguard_exposure_usd"]
    assert "SYNTHETIC DATA" in payload["notice"]


def test_company_correlation_stays_inside_the_workspace(client):
    signup(client, email="a@alpha.test", name="Alpha Ltd")
    first = client.get("/api/correlation")
    assert first.status_code == 200
    first_runs = set(first.json()["runs"].values())
    client.post("/api/logout")

    signup(client, email="b@beta.test", name="Beta Ltd")
    second = client.get("/api/correlation")
    assert second.status_code == 200
    second_runs = set(second.json()["runs"].values())
    assert first_runs.isdisjoint(second_runs)
