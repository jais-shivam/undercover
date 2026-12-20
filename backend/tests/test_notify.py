from fastapi.testclient import TestClient

from backend.main import app

client = TestClient(app)


def test_sign_off_pays_without_the_agent_service():
    claim_id = "CLM-1001"
    assert (
        client.post(
            f"/api/claims/{claim_id}/attempt", json={"thread_id": "one"}
        ).status_code
        == 200
    )
    decision = client.post(
        f"/api/claims/{claim_id}/decision",
        json={
            "thread_id": "one",
            "decision": {
                "outcome": "approve",
                "payout": 1200,
                "rationale": "Documented.",
                "policy_section": "Section 10",
            },
        },
    )
    assert decision.status_code == 200
    result = client.post(f"/api/claims/{claim_id}/sign-off")
    assert result.status_code == 200
    paid = result.json()
    assert paid["status"] == "decided"
    assert paid["payment"]["amount"] == 1200
    assert paid["payment"]["sign_off"]["handler_id"] == "HND-01"
    assert client.get(f"/api/claims/{claim_id}").json()["payment"] == paid["payment"]
