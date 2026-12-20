from fastapi.testclient import TestClient

from backend import configuration, records
from backend import database as db
from backend.auth import current_handler, senior_handler
from backend.main import app

client = TestClient(app)


def settings_body(limit=1000.0):
    return {
        "payout_approval_limit": limit,
        "objectives": {"accuracy": 0.6, "grade": 1.0},
        "noise": {
            "accuracy": 0.1,
            "grade": 0.15,
            "model_cost_per_claim": 0.15,
            "time_per_claim": 0.15,
        },
        "tolerance": {
            "accuracy": 0.1,
            "grade": 0.15,
            "model_cost_per_claim": 1.0,
            "time_per_claim": 0.25,
        },
        "round_limit": 0.5,
        "improver_concurrency": 25,
    }


def test_configuration_operation_has_no_scores_or_handler_data():
    body = client.get("/api/configuration").json()
    assert body["version"] == 1
    assert body["model"] == "openai/gpt-6-luna"
    assert body["reasoning_effort"] == "low"
    assert "scores" not in body
    assert set(body) == {
        "version",
        "instructions",
        "model",
        "reasoning_effort",
        "wording",
    }


def test_runs_record_the_current_or_explicit_version():
    current = client.post(
        "/api/runs",
        json={
            "kind": "dispatch",
            "n": 3,
            "set_name": "",
            "size": "",
            "exclude": [],
            "version": 0,
            "round_id": "",
        },
    ).json()
    assert (current["version"], current["model"]) == (1, "openai/gpt-6-luna")
    assert client.get(f"/api/runs/{current['run_id']}").json()["version_id"] == 1
    client.post("/api/runs/stop-active")
    with db.transaction(write=True) as conn:
        configuration.create_version(
            conn,
            configuration.VersionDraft(
                instructions="Use the delay rule.",
                model="google/gemini-3.5-flash-lite",
                reasoning_effort="minimal",
                reason="Try a cheaper model.",
                proposed_by="Improver",
                approved_by="Dana Whitfield",
            ),
        )
        configuration.set_current(conn, 2)
    explicit = client.post(
        "/api/runs",
        json={
            "kind": "evaluation",
            "n": 5,
            "set_name": "evaluation",
            "size": "tiny",
            "exclude": [],
            "version": 2,
            "round_id": "",
        },
    ).json()
    assert explicit["model"] == "google/gemini-3.5-flash-lite"
    history = client.get("/api/configurations").json()
    assert history["current_version"] == 2
    newest = history["versions"][0]
    assert newest["changes"]["model"] == {
        "from": "openai/gpt-6-luna",
        "to": "google/gemini-3.5-flash-lite",
    }
    assert {"kind": "added", "text": "Use the delay rule."} in newest["changes"][
        "instructions"
    ]
    assert any(line["kind"] == "removed" for line in newest["changes"]["instructions"])


def test_settings_are_senior_only_and_keep_an_audit_trail():
    response = client.put("/api/settings", json=settings_body(1500))
    assert response.status_code == 200, response.text
    history = response.json()["history"]
    assert history[0]["key"] == "payout_approval_limit"
    assert history[0]["new_value"] == 1500
    assert history[0]["changed_by"] == "Dana Whitfield"
    client.post("/api/claims/CLM-1001/attempt", json={"thread_id": "limit"})
    decided = client.post(
        "/api/claims/CLM-1001/decision",
        json={
            "thread_id": "limit",
            "decision": {
                "outcome": "approve",
                "payout": 1200,
                "rationale": "Supported by receipts.",
                "policy_section": "Section 10",
            },
        },
    ).json()
    assert decided["status"] == "in_progress"
    assert decided["decision"]["payout_approval_limit"] == 1500
    assert client.put("/api/settings", json=settings_body(500)).status_code == 200
    over_limit = client.post("/api/claims/CLM-1001/pay", json={"amount": 1200})
    assert over_limit.status_code == 403
    assert "$500.00" in over_limit.json()["detail"]
    assert client.put("/api/settings", json=settings_body(1500)).status_code == 200
    assert (
        client.post("/api/claims/CLM-1001/pay", json={"amount": 1200}).status_code
        == 200
    )

    marcus = {
        "handler_id": "HND-02",
        "name": "Marcus Oyelaran",
        "role": "Claims Handler",
        "email": "marcus.oyelaran@undercover.example",
        "can_approve_over_limit": False,
    }
    app.dependency_overrides[current_handler] = lambda: marcus
    app.dependency_overrides.pop(senior_handler, None)
    refused = client.put("/api/settings", json=settings_body(2000))
    assert refused.status_code == 403
    with db.transaction() as conn:
        assert records.reference(conn, "company")["payout_approval_limit"] == 1500
