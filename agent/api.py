"""HTTP tools for the UnderCover agent."""

from langchain_core.tools import tool

from agent.connection import backend, send
from backend.payout import Calculation


class Refused(ValueError):
    """The backend refused this requested claim operation."""


def request(method: str, path: str, body: dict | None = None):
    with backend() as client:
        response = send(client, method, path, body)
    if response.status_code in (404, 409, 422):
        raise Refused(f"Request refused: {response.json()['detail']}")
    response.raise_for_status()
    return response.json()


def claim(claim_id: str) -> dict:
    return request("GET", f"claims/{claim_id}")


def configuration(version: int | None = None) -> dict:
    path = "configuration" if version is None else f"configurations/{version}"
    return request("GET", path)


def change(claim_id: str, action: str, **fields) -> dict:
    return request("POST", f"claims/{claim_id}/{action}", fields)


@tool(args_schema=Calculation)
def calculate_payout(**fields) -> dict:
    """Calculate an approved benefit using covered lines, policy limits and refunds."""
    return request("POST", "payouts/calculate", Calculation(**fields).model_dump())
