"""HTTP tools for the UnderCover agent."""

import os

import httpx
from langchain_core.tools import tool

from backend.payout import Calculation


def backend() -> httpx.Client:
    return httpx.Client(
        base_url=os.getenv("UNDERCOVER_BACKEND", "http://127.0.0.1:8000"), timeout=20
    )


@tool(args_schema=Calculation)
def calculate_payout(**fields) -> dict:
    """Calculate an approved benefit using covered lines, policy limits and refunds."""
    with backend() as client:
        response = client.post(
            "/api/payouts/calculate", json=Calculation(**fields).model_dump()
        )
    response.raise_for_status()
    return response.json()
