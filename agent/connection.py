"""Shared backend HTTP connection and agent API-key handling."""

import os

import httpx

AGENT_KEY_ENV = "UNDERCOVER_API_KEY"
AGENT_KEY_HEADER = "X-API-Key"
DEFAULT_BACKEND = "http://127.0.0.1:8000"


def backend() -> httpx.Client:
    """Build a client for the UnderCover backend."""
    return httpx.Client(
        base_url=os.getenv("UNDERCOVER_BACKEND", DEFAULT_BACKEND), timeout=30
    )


def agent_key() -> str:
    """Return the configured agent API key, refusing to send without one."""
    key = os.getenv(AGENT_KEY_ENV, "")
    if not key:
        raise RuntimeError(f"{AGENT_KEY_ENV} is not set")
    return key


def send(
    client: httpx.Client,
    method: str,
    path: str,
    body: dict | None = None,
) -> httpx.Response:
    """Send one backend request with the current agent API key."""
    return client.request(
        method,
        "/api/" + path,
        json=body,
        headers={AGENT_KEY_HEADER: agent_key()},
    )
