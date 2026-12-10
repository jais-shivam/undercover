"""Notify the agent of a committed sign-off."""

import logging
import os

import httpx

DEFAULT_AGENT = "http://127.0.0.1:8002"
logger = logging.getLogger(__name__)


def notify(claim_id: str) -> None:
    address = os.getenv("UNDERCOVER_AGENT", DEFAULT_AGENT)
    try:
        response = httpx.post(f"{address}/claims/{claim_id}/resume", timeout=3)
        response.raise_for_status()
    except httpx.HTTPError:
        logger.warning(
            "Agent unavailable. Claim %s will resume on its next run.", claim_id
        )
