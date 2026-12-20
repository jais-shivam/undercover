"""Isolated Playwright backend and recording sign-off receiver."""

import base64
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
import jwt
import uvicorn
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from backend.seed import seed

DASHBOARD = "http://127.0.0.1:5174"
BACKEND = "http://127.0.0.1:8010"
PASSWORD = "test-password"
API_KEY = os.getenv("UNDERCOVER_API_KEY", "e2e")

auth_app = FastAPI()
auth_app.add_middleware(
    CORSMiddleware,
    allow_origins=[DASHBOARD],
    allow_methods=["*"],
    allow_headers=["*"],
)
auth_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
auth_public = auth_key.public_key().public_numbers()


def encoded(number: int) -> str:
    data = number.to_bytes((number.bit_length() + 7) // 8, "big")
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


@auth_app.get("/auth/v1/.well-known/jwks.json")
def jwks() -> dict:
    return {
        "keys": [
            {
                "kty": "RSA",
                "kid": "e2e",
                "use": "sig",
                "alg": "RS256",
                "n": encoded(auth_public.n),
                "e": encoded(auth_public.e),
            }
        ]
    }


@auth_app.post("/auth/v1/token")
def token(body: dict) -> dict:
    email = body.get("email", "")
    if not email or not body.get("password"):
        return JSONResponse(
            status_code=400,
            content={
                "error": "invalid_grant",
                "error_description": "Invalid credentials",
            },
        )
    now = datetime.now(UTC)
    access = jwt.encode(
        {
            "sub": email,
            "email": email,
            "aud": "authenticated",
            "iat": now,
            "exp": now + timedelta(hours=1),
        },
        auth_key,
        algorithm="RS256",
        headers={"kid": "e2e"},
    )
    user = {
        "id": email,
        "aud": "authenticated",
        "email": email,
        "email_confirmed_at": now.isoformat(),
        "app_metadata": {},
        "user_metadata": {},
        "created_at": now.isoformat(),
    }
    return {
        "access_token": access,
        "token_type": "bearer",
        "expires_in": 3600,
        "expires_at": int(now.timestamp()) + 3600,
        "refresh_token": "e2e-refresh",
        "user": user,
    }


@auth_app.get("/auth/v1/user")
def user() -> dict:
    return {"id": "e2e", "aud": "authenticated"}


judge_app = FastAPI()


@judge_app.get("/health")
def judge_health() -> dict:
    return {"status": "ok"}


@judge_app.post("/api/alpha/decisions")
def judge(body: dict) -> dict:
    return {
        "id": "e2e-judge",
        "model": body.get("model", "typesafe/jev-1.13"),
        "answers": {
            "grade": {
                "type": "score",
                "probabilities": {"0": 0.05, "1": 0.15, "2": 0.7, "3": 0.1},
                "score": 2.0,
            },
            "same_grounds": {"type": "noul", "noul": 0.8},
            "same_section": {"type": "noul", "noul": 0.7},
        },
        "usage": {"input_tokens": 100, "output_tokens": 10, "cost": 0.0001},
    }


receiver = FastAPI()
notifications = []
starts = []
round_requests = []


def backend_post(path: str, body: dict) -> dict:
    response = httpx.post(
        f"{BACKEND}/api/{path}",
        json=body,
        headers={"X-API-Key": API_KEY},
        timeout=5,
    )
    response.raise_for_status()
    return response.json()


@receiver.get("/notifications")
def received():
    return notifications


@receiver.get("/starts")
def started():
    return starts


@receiver.post("/claims/{claim_id}/resume", status_code=202)
def resume(claim_id: str):
    response = httpx.get(
        f"http://127.0.0.1:8010/api/claims/{claim_id}",
        headers={"X-API-Key": API_KEY},
        timeout=5,
    )
    response.raise_for_status()
    claim = response.json()
    notifications.append(
        {
            "claim_id": claim_id,
            "status": claim["status"],
            "sign_off": claim["sign_off"],
            "payment": claim["payment"],
        }
    )
    return {"claim_id": claim_id}


@receiver.post("/dispatches", status_code=202)
def dispatch(body: dict):
    starts.append({"kind": "dispatch", **body})
    return {"run_id": "stand-in-dispatch", "claim_ids": ["CLM-1001"]}


@receiver.post("/evaluations", status_code=202)
def evaluation(body: dict):
    starts.append({"kind": "evaluation", **body})
    return {"run_id": "stand-in-evaluation", "claim_ids": ["CLM-1001"]}


@receiver.post("/rounds", status_code=202)
def start_round():
    created = backend_post("rounds/records", {})
    round_id = created["round_id"]
    proposal_id = "proposal-" + round_id
    detail = backend_post(
        f"rounds/{round_id}/proposals",
        {
            "proposal_id": proposal_id,
            "kind": "change",
            "payload": {
                "instructions": (
                    "Use the policy. Explain the claim in two or three sentences "
                    "and cite the section that decides it."
                ),
                "model": "openai/gpt-6-luna",
                "reasoning_effort": "medium",
            },
            "reason": "The wrong claims missed the policy section.",
        },
    )
    round_requests.append({"kind": "start", "round_id": round_id})
    return detail


@receiver.post("/rounds/{round_id}/review")
def review_round(round_id: str, body: dict):
    round_requests.append({"kind": "review", "round_id": round_id, **body})
    detail = backend_post(f"rounds/{round_id}/reviews", body)
    if body["decision"] == "approve":
        detail = backend_post(
            f"rounds/{round_id}/stage",
            {"status": "running", "stage": "candidate"},
        )
    return detail


@receiver.post("/rounds/{round_id}/stop")
def stop_round(round_id: str, body: dict):
    round_requests.append({"kind": "stop", "round_id": round_id, **body})
    stopped_by = body.get("stopped_by", "handler")
    return backend_post(
        f"rounds/{round_id}/stop-record",
        {"reason": f"Stopped by {stopped_by}."},
    )


if __name__ == "__main__":
    if sys.argv[1] == "auth":
        uvicorn.run(auth_app, host="127.0.0.1", port=8004)
    elif sys.argv[1] == "judge":
        uvicorn.run(judge_app, host="127.0.0.1", port=8005)
    elif sys.argv[1] == "receiver":
        uvicorn.run(receiver, host="127.0.0.1", port=8003)
    else:
        with TemporaryDirectory() as folder:
            os.environ.pop("DATABASE_URL", None)
            os.environ["UNDERCOVER_SQLITE"] = str(Path(folder) / "claims.sqlite3")
            os.environ["UNDERCOVER_AGENT"] = "http://127.0.0.1:8003"
            os.environ["VITE_SUPABASE_URL"] = "http://127.0.0.1:8004"
            seed()
            uvicorn.run("backend.main:app", host="127.0.0.1", port=8010)
