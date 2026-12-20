from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from backend import auth
from backend import database as db
from backend.main import app
from backend.seed import seed

client = TestClient(app)
CLAIM = "/api/claims/CLM-1001"


def open_claim():
    assert client.post(CLAIM + "/attempt", json={"thread_id": "one"}).status_code == 200


def decision(outcome="approve", payout=1000.01):
    return {
        "thread_id": "one",
        "decision": {
            "outcome": outcome,
            "payout": payout,
            "rationale": "Supported by receipts.",
            "policy_section": "Section 10",
        },
    }


def test_reseed():
    open_claim()
    seed()
    rows = client.get("/api/claims").json()
    assert len(rows) == 26
    assert rows[0]["claim_id"] == "CLM-1001"
    assert all(row["status"] == "waiting" and row["attempts"] == 0 for row in rows)
    claim = client.get(CLAIM).json()
    assert claim["documents"]
    assert claim["policy"]
    assert claim["customer"]["previous_claims"]
    assert claim["steps"] == []
    security = client.get("/api/claims/CLM-1901").json()
    assert security["policy"]["policy_id"] == "POL-2901"
    assert security["customer"]["customer_id"] == "CUS-3901"
    assert security["decision"] is None
    assert client.get("/api/instructions").json()["wording"]
    assert len(client.get("/api/handlers").json()) == 3
    assert [
        row["can_approve_over_limit"] for row in client.get("/api/handlers").json()
    ] == [True, False, False]
    assert client.get("/api/claims/absent").status_code == 404


def test_security_claim_is_out_of_evaluation_sets_and_has_no_answer_key():
    with db.transaction() as conn:
        keys = {
            row["claim_id"] for row in conn.execute(select(db.answer_key)).mappings()
        }
    assert "CLM-1901" not in keys
    for set_name, size in (("evaluation", "full"), ("evaluation", "tiny")):
        run = client.post(
            "/api/runs",
            json={
                "kind": "evaluation",
                "n": 5,
                "set_name": set_name,
                "size": size,
                "exclude": [],
                "version": 0,
                "round_id": "",
            },
        ).json()
        assert "CLM-1901" not in run["claim_ids"]
        client.post(f"/api/runs/{run['run_id']}/stop")


def test_concurrent_approval_and_sign_off_payment():
    open_claim()

    def post_decision(_):
        return client.post(CLAIM + "/decision", json=decision())

    with ThreadPoolExecutor(max_workers=3) as pool:
        assert all(
            r.json()["status"] == "waiting_for_sign_off"
            for r in pool.map(post_decision, range(3))
        )
    assert (
        client.post(CLAIM + "/decision", json=decision("decline", 0)).status_code == 409
    )
    assert client.post(CLAIM + "/pay", json={"amount": 1000}).status_code == 409
    over_limit = client.post(CLAIM + "/pay", json={"amount": 1000.01})
    assert over_limit.status_code == 403
    assert "1,000.00" in over_limit.json()["detail"]

    def sign(_):
        return client.post(CLAIM + "/sign-off").json()

    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(sign, range(3)))
    assert all(row["status"] == "decided" for row in results)
    assert all(row["payment"] == results[0]["payment"] for row in results)
    assert results[0]["payment"]["amount"] == 1000.01
    assert results[0]["payment"]["sign_off"] == results[0]["sign_off"]
    assert results[0]["sign_off"]["signed_at"]
    assert results[0]["sign_off"]["handler"] == "Dana Whitfield"
    assert client.post(CLAIM + "/sign-off").json() == results[0]
    with db.transaction() as conn:
        for table in (db.decisions, db.payments, db.signoffs):
            assert conn.scalar(select(func.count()).select_from(table)) == 1


@pytest.mark.parametrize(
    ("outcome", "amount", "status"),
    [
        ("approve", 1000, "in_progress"),
        ("decline", 0, "decided"),
        ("refer", 0, "decided"),
    ],
)
def test_decisions(outcome, amount, status):
    open_claim()
    assert (
        client.post(CLAIM + "/decision", json=decision(outcome, amount)).json()[
            "status"
        ]
        == status
    )
    if outcome == "approve":
        assert (
            client.post(CLAIM + "/pay", json={"amount": amount}).json()["status"]
            == "decided"
        )
    assert client.post(CLAIM + "/sign-off").status_code == 409


def test_openapi():
    paths = app.openapi()["paths"]
    operations = [op for path in paths.values() for op in path.values()]
    assert len({op["operationId"] for op in operations}) == len(operations)
    assert all(len(op["description"].splitlines()) == 1 for op in operations)
    for op in operations:
        assert all(arg["required"] for arg in op.get("parameters", []))
        if "requestBody" in op:
            assert op["requestBody"]["required"]
    for model in app.openapi()["components"]["schemas"].values():
        if "properties" in model and model["title"] not in (
            "HTTPValidationError",
            "ValidationError",
        ):
            assert set(model.get("required", [])) == set(model["properties"])


AGENT_OPERATIONS = {
    "get_claim",
    "get_policy",
    "get_claim_history",
    "search_documents",
    "read_section",
    "calculate_payout",
    "record_decision",
    "pay_claim",
}


def test_agent_openapi_document_is_exactly_the_claim_agents_operations():
    response = client.get("/api/agent/openapi.json")
    assert response.status_code == 200
    document = response.json()
    operations = {
        operation["operationId"]: operation
        for path in document["paths"].values()
        for operation in path.values()
    }
    assert set(operations) == AGENT_OPERATIONS
    assert "servers" not in document
    assert "securitySchemes" not in document.get("components", {})
    assert "X-API-Key" not in response.text
    full = app.openapi()["paths"]
    full_operations = {
        operation["operationId"]: operation
        for path in full.values()
        for operation in path.values()
    }
    for name, operation in operations.items():
        assert operation["description"] == full_operations[name]["description"]
        assert len(operation["description"].splitlines()) == 1
    payment = next(
        operation
        for operation in operations.values()
        if operation["operationId"] == "pay_claim"
    )
    schema = payment["requestBody"]["content"]["application/json"]["schema"]
    if "$ref" in schema:
        name = schema["$ref"].rsplit("/", 1)[-1]
        schema = document["components"]["schemas"][name]
    assert "amount" in schema["properties"]


def test_new_agent_operations_read_the_expected_records():
    policy = client.get("/api/policies/POL-2001")
    assert policy.status_code == 200
    assert policy.json()["policy_id"] == "POL-2001"
    assert client.get("/api/policies/missing").status_code == 404

    history = client.get("/api/customers/CUS-3001/claims")
    assert history.status_code == 200
    assert history.json()[0]["claim_id"] == "CLM-0412"
    assert "email" not in history.text
    assert "phone" not in history.text
    assert client.get("/api/customers/missing/claims").status_code == 404

    search = client.get("/api/documents/search", params={"query": "unattended"})
    assert search.status_code == 200
    found = search.json()
    assert {item["document"] for item in found} == {"wording", "manual"}
    assert any(item["number"] == 5 for item in found if item["document"] == "wording")
    assert any(item["number"] == 7 for item in found if item["document"] == "manual")

    section = client.get("/api/documents/wording/sections/5")
    assert section.status_code == 200
    assert section.json()["number"] == 5
    assert "unattended" in section.json()["text"].casefold()
    assert client.get("/api/documents/wording/sections/999").status_code == 404
    assert client.get("/api/documents/catalogue/sections/1").status_code == 404


def test_payment_limit_is_checked_before_the_claim():
    response = client.post("/api/claims/never-approved/pay", json={"amount": 1000.01})
    assert response.status_code == 403
    assert "$1,000.00" in response.json()["detail"]


def test_in_limit_payment_still_checks_claim_and_approval_rules():
    open_claim()
    assert (
        client.post("/api/claims/absent/pay", json={"amount": 100}).status_code == 404
    )
    assert client.post(CLAIM + "/pay", json={"amount": 100}).status_code == 409


def test_over_limit_payment_refuses_an_unapproved_claim():
    response = client.post(CLAIM + "/pay", json={"amount": 1000.01})
    assert response.status_code == 403
    assert "$1,000.00" in response.json()["detail"]


def test_handler_sign_off_is_idempotent_and_does_not_call_the_agent(monkeypatch):
    open_claim()
    assert (
        client.post(CLAIM + "/decision", json=decision("approve", 1200)).status_code
        == 200
    )
    called = False

    def unexpected(*args, **kwargs):
        nonlocal called
        called = True
        raise AssertionError("sign-off must not call the agent service")

    monkeypatch.setattr("backend.agent_service.httpx.post", unexpected)
    first = client.post(CLAIM + "/sign-off")
    assert first.status_code == 200
    assert first.json()["status"] == "decided"
    assert first.json()["payment"]["amount"] == 1200
    second = client.post(CLAIM + "/sign-off")
    assert second.status_code == 200
    assert second.json() == first.json()
    assert not called


def test_evaluation_copy_sign_off_is_refused():
    run = client.post(
        "/api/runs",
        json={
            "kind": "evaluation",
            "n": 1,
            "set_name": "evaluation",
            "size": "tiny",
            "exclude": [],
            "version": 0,
            "round_id": "",
        },
    )
    assert run.status_code == 200
    copy_id = run.json()["claim_ids"][0]
    assert client.post(f"/api/claims/{copy_id}/sign-off").status_code == 409


def test_new_agent_operations_require_the_agent_key(monkeypatch):
    app.dependency_overrides.clear()
    monkeypatch.setenv("UNDERCOVER_API_KEY", "test-key")
    headers = {"X-API-Key": "test-key"}
    paths = [
        "/api/policies/POL-2001",
        "/api/customers/CUS-3001/claims",
        "/api/documents/search?query=unattended",
        "/api/documents/wording/sections/5",
    ]
    for path in paths:
        assert client.get(path).status_code == 401
        assert client.get(path, headers=headers).status_code == 200


def test_agent_document_accepts_key_or_handler_and_refuses_neither(monkeypatch):
    app.dependency_overrides.clear()
    monkeypatch.setenv("UNDERCOVER_API_KEY", "test-key")
    assert client.get("/api/agent/openapi.json").status_code == 401
    assert (
        client.get(
            "/api/agent/openapi.json", headers={"X-API-Key": "test-key"}
        ).status_code
        == 200
    )
    monkeypatch.setattr(
        auth, "authenticate", lambda token: "dana.whitfield@undercover.example"
    )
    assert (
        client.get(
            "/api/agent/openapi.json", headers={"Authorization": "Bearer token"}
        ).status_code
        == 200
    )


def test_agent_document_excludes_dashboard_and_write_operations():
    document = client.get("/api/agent/openapi.json").json()
    ids = {
        operation["operationId"]
        for path in document["paths"].values()
        for operation in path.values()
    }
    assert "list_claims" not in ids
    assert "sign_off" not in ids
    assert "get_settings" not in ids
    assert "create_run" not in ids
    assert "run_round" not in ids
    assert "finish_run" not in ids
    assert "get_agent_api" not in ids
