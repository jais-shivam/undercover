"""Verify Supabase sign-ins and resolve the signed-in handler."""

import os
import secrets
from functools import lru_cache
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from backend import database as db
from backend import records

bearer = HTTPBearer(auto_error=False)
AGENT_KEY_ENV = "UNDERCOVER_API_KEY"
AGENT_KEY_HEADER = "X-API-Key"


def agent_key_matches(request: Request) -> bool:
    """True when the request carries the configured agent API key."""
    expected = os.getenv(AGENT_KEY_ENV)
    provided = request.headers.get(AGENT_KEY_HEADER, "")
    if not expected or not provided:
        return False
    return secrets.compare_digest(provided, expected)


def require_agent(request: Request) -> None:
    """Allow only a request carrying the agent's API key."""
    if not agent_key_matches(request):
        raise HTTPException(401, "A valid agent API key is required")


def agent_or_handler(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> dict | None:
    """Allow either the agent key or a signed-in handler for shared reads."""
    if agent_key_matches(request):
        return None
    return current_handler(credentials)


@lru_cache(maxsize=4)
def jwks(origin: str) -> jwt.PyJWKClient:
    return jwt.PyJWKClient(f"{origin.rstrip('/')}/auth/v1/.well-known/jwks.json")


def authenticate(token: str) -> str:
    """Verify a Supabase access token and return its email claim."""
    origin = os.getenv("VITE_SUPABASE_URL")
    if not origin:
        raise HTTPException(503, "Supabase sign-in is not configured")
    try:
        key = jwks(origin).get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token,
            key.key,
            algorithms=["RS256", "ES256"],
            audience="authenticated",
        )
    except jwt.PyJWTError as exc:
        raise HTTPException(401, "Sign in again to continue") from exc
    email = claims.get("email")
    if not isinstance(email, str) or not email:
        raise HTTPException(401, "Sign in again to continue")
    return email


def current_handler(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> dict:
    """Return the handler named by a valid Supabase access token."""
    if credentials is None:
        raise HTTPException(401, "Sign in to continue")
    email = authenticate(credentials.credentials)
    with db.transaction() as conn:
        handler = next(
            (
                row
                for row in records.reference(conn, "handlers")
                if row["email"].casefold() == email.casefold()
            ),
            None,
        )
    if handler is None:
        raise HTTPException(403, "This account is not an UnderCover handler")
    return handler


def senior_handler(handler: Annotated[dict, Depends(current_handler)]) -> dict:
    """Require a handler who can approve payouts over the company limit."""
    if not handler["can_approve_over_limit"]:
        raise HTTPException(403, "Only a senior handler can perform this action")
    return handler
