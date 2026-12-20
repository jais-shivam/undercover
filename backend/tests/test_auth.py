import jwt
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend import auth
from backend.main import app
from backend.seed import seed

client = TestClient(app)
AGENT_HEADERS = {"X-API-Key": "test-agent-key"}


def sign_in_dana(monkeypatch):
    monkeypatch.setattr(
        auth,
        "authenticate",
        lambda token: "dana.whitfield@undercover.example",
    )


def test_missing_token_is_refused():
    app.dependency_overrides.clear()
    assert client.get("/api/me").status_code == 401
    assert (
        client.post(
            "/api/dispatches",
            json={"n": 1},
        ).status_code
        == 401
    )


def test_known_handler_is_resolved_from_token(monkeypatch):
    app.dependency_overrides.clear()
    monkeypatch.setattr(
        auth, "authenticate", lambda token: "marcus.oyelaran@undercover.example"
    )
    response = client.get("/api/me", headers={"Authorization": "Bearer token"})
    assert response.status_code == 200
    assert response.json()["name"] == "Marcus Oyelaran"
    assert response.json()["can_approve_over_limit"] is False


def test_unknown_account_is_refused(monkeypatch):
    app.dependency_overrides.clear()
    monkeypatch.setattr(auth, "authenticate", lambda token: "other@example.com")
    response = client.get("/api/me", headers={"Authorization": "Bearer token"})
    assert response.status_code == 403


def test_senior_only_sign_off(monkeypatch):
    app.dependency_overrides.clear()
    seed()
    client.post(
        "/api/claims/CLM-1001/attempt",
        json={"thread_id": "auth"},
        headers=AGENT_HEADERS,
    )
    client.post(
        "/api/claims/CLM-1001/decision",
        json={
            "thread_id": "auth",
            "decision": {
                "outcome": "approve",
                "payout": 1200,
                "rationale": "Supported by receipts.",
                "policy_section": "Section 10",
            },
        },
        headers=AGENT_HEADERS,
    )
    monkeypatch.setattr(
        auth, "authenticate", lambda token: "marcus.oyelaran@undercover.example"
    )
    refused = client.post(
        "/api/claims/CLM-1001/sign-off", headers={"Authorization": "Bearer token"}
    )
    assert refused.status_code == 403
    assert "senior handler" in refused.json()["detail"]


def test_agent_route_requires_key():
    app.dependency_overrides.clear()
    seed()
    path = "/api/claims/CLM-1001/attempt"
    body = {"thread_id": "auth"}
    assert client.post(path, json=body).status_code == 401
    assert (
        client.post(path, json=body, headers={"X-API-Key": "wrong"}).status_code == 401
    )
    assert client.post(path, json=body, headers=AGENT_HEADERS).status_code == 200


@pytest.mark.parametrize(
    "path",
    [
        "/api/claims/CLM-1001",
        "/api/configuration",
        "/api/configurations/1",
        "/api/rounds",
        "/api/agent/openapi.json",
    ],
)
def test_shared_read_accepts_key_or_handler(monkeypatch, path):
    app.dependency_overrides.clear()
    seed()
    assert client.get(path).status_code == 401
    assert client.get(path, headers=AGENT_HEADERS).status_code == 200
    sign_in_dana(monkeypatch)
    assert (
        client.get(path, headers={"Authorization": "Bearer token"}).status_code == 200
    )


@pytest.mark.parametrize(
    "path",
    [
        "/api/me",
        "/api/claims",
        "/api/handlers",
        "/api/instructions",
        "/api/configurations",
        "/api/settings",
        "/api/dispatch",
        "/api/evaluations",
        "/api/runs/current",
        "/api/runs/absent",
    ],
)
def test_handler_reads_refuse_agent_key_only(path):
    app.dependency_overrides.clear()
    assert client.get(path, headers=AGENT_HEADERS).status_code == 401


def test_handler_actions_refuse_agent_key_only():
    app.dependency_overrides.clear()
    settings = {
        "payout_approval_limit": 1000,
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
    actions = [
        ("post", "/api/dispatches", {"n": 1}),
        (
            "post",
            "/api/evaluations",
            {"n": 5, "set_name": "evaluation", "size": "tiny"},
        ),
        ("post", "/api/rounds", {}),
        (
            "post",
            "/api/rounds/round-id/review",
            {"proposal_id": "p1", "decision": "approve", "reason": ""},
        ),
        ("post", "/api/rounds/round-id/stop", {"stopped_by": "Dana Whitfield"}),
        ("put", "/api/settings", settings),
        ("post", "/api/claims/CLM-1001/sign-off", {}),
    ]
    for method, path, body in actions:
        response = client.request(method, path, json=body, headers=AGENT_HEADERS)
        assert response.status_code == 401, (method, path, response.text)


def test_agent_only_operations_refuse_a_handler_token(monkeypatch):
    app.dependency_overrides.clear()
    seed()
    sign_in_dana(monkeypatch)
    headers = {"Authorization": "Bearer token"}
    paths = [
        "/api/policies/POL-2001",
        "/api/customers/CUS-3001/claims",
        "/api/documents/search?query=unattended",
        "/api/documents/wording/sections/5",
    ]
    for path in paths:
        assert client.get(path, headers=headers).status_code == 401
    assert (
        client.post(
            "/api/claims/CLM-1001/attempt",
            json={"thread_id": "auth"},
            headers=headers,
        ).status_code
        == 401
    )


def test_backend_without_key_serves_handler_and_refuses_agent_routes(monkeypatch):
    app.dependency_overrides.clear()
    monkeypatch.delenv("UNDERCOVER_API_KEY", raising=False)
    seed()
    sign_in_dana(monkeypatch)
    headers = {"Authorization": "Bearer token"}
    assert client.get("/api/claims", headers=headers).status_code == 200
    assert client.get("/api/claims/CLM-1001", headers=headers).status_code == 200
    assert (
        client.post(
            "/api/claims/CLM-1001/attempt",
            json={"thread_id": "auth"},
            headers=headers,
        ).status_code
        == 401
    )


def test_wrong_audience_is_refused(monkeypatch):
    class Key:
        key = "key"

    class Keys:
        def get_signing_key_from_jwt(self, token):
            return Key()

    monkeypatch.setenv("VITE_SUPABASE_URL", "http://127.0.0.1:8004")
    monkeypatch.setattr(auth, "jwks", lambda origin: Keys())

    def wrong_audience(*args, **kwargs):
        raise jwt.InvalidAudienceError("wrong audience")

    monkeypatch.setattr(auth.jwt, "decode", wrong_audience)
    with pytest.raises(HTTPException, match="Sign in again") as caught:
        auth.authenticate("token")
    assert caught.value.status_code == 401


@pytest.mark.parametrize(
    "error",
    [jwt.DecodeError("malformed"), jwt.ExpiredSignatureError("expired")],
)
def test_malformed_or_expired_token_is_refused(monkeypatch, error):
    class Key:
        key = "key"

    class Keys:
        def get_signing_key_from_jwt(self, token):
            return Key()

    monkeypatch.setenv("VITE_SUPABASE_URL", "http://127.0.0.1:8004")
    monkeypatch.setattr(auth, "jwks", lambda origin: Keys())

    def refused(*args, **kwargs):
        raise error

    monkeypatch.setattr(auth.jwt, "decode", refused)
    with pytest.raises(HTTPException) as caught:
        auth.authenticate("token")
    assert caught.value.status_code == 401
