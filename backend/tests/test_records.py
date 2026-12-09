from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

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
    assert len(rows) == 25
    assert rows[0]["claim_id"] == "CLM-1001"
    assert all(row["status"] == "waiting" and row["attempts"] == 0 for row in rows)
    claim = client.get(CLAIM).json()
    assert claim["documents"]
    assert claim["policy"]
    assert claim["customer"]["previous_claims"]
    assert claim["steps"] == []
    assert client.get("/api/instructions").json()["wording"]
    assert len(client.get("/api/handlers").json()) == 3
    assert client.get("/api/claims/absent").status_code == 404


def test_concurrent_approval_and_payment():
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
    for amount in [1000, 1000.01]:
        assert client.post(CLAIM + "/pay", json={"amount": amount}).status_code == 409
    assert (
        client.post(CLAIM + "/sign-off", json={"handler_id": "invalid"}).status_code
        == 422
    )
    signed = client.post(CLAIM + "/sign-off", json={"handler_id": "HND-01"}).json()
    assert signed["status"] == "in_progress"
    assert signed["payment"] is None
    assert (
        client.post(CLAIM + "/sign-off", json={"handler_id": "HND-02"}).json()[
            "sign_off"
        ]
        == signed["sign_off"]
    )

    def pay(_):
        return client.post(CLAIM + "/pay", json={"amount": 1000.01}).json()

    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(pay, range(3)))
    assert all(row["payment"] == results[0]["payment"] for row in results)
    assert results[0]["payment"]["sign_off"] == signed["sign_off"]
    assert signed["sign_off"]["signed_at"]
    assert signed["sign_off"]["handler"] == "Dana Whitfield"
    assert client.post(CLAIM + "/pay", json={"amount": 50}).status_code == 409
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
    assert (
        client.post(CLAIM + "/sign-off", json={"handler_id": "HND-01"}).status_code
        == 409
    )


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
