import jwt
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend import auth
from backend.main import app

client = TestClient(app)


def test_missing_token_is_refused():
    app.dependency_overrides.clear()
    assert client.get("/api/me").status_code == 401
    assert (
        client.post(
            "/api/dispatches",
            json={"n": 1, "model": "openai/gpt-6-luna", "reasoning_effort": "low"},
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
    client.post("/api/claims/CLM-1001/attempt", json={"thread_id": "auth"})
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
    )
    monkeypatch.setattr(
        auth, "authenticate", lambda token: "marcus.oyelaran@undercover.example"
    )
    refused = client.post(
        "/api/claims/CLM-1001/sign-off", headers={"Authorization": "Bearer token"}
    )
    assert refused.status_code == 403
    assert "senior handler" in refused.json()["detail"]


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
