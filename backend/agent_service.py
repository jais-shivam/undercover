"""Forward dashboard starts to the separate agent service."""

import os
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException

from backend.auth import current_handler
from backend.contracts import DispatchStart, EvaluationStart
from backend.notify import DEFAULT_AGENT

router = APIRouter(prefix="/api")
CONFLICT = 409


def forward(path: str, body: DispatchStart | EvaluationStart) -> dict:
    address = os.getenv("UNDERCOVER_AGENT", DEFAULT_AGENT)
    try:
        response = httpx.post(f"{address}{path}", json=body.model_dump(), timeout=10)
    except httpx.HTTPError as exc:
        raise HTTPException(503, "The agent service is not running") from exc
    if response.status_code == CONFLICT:
        raise HTTPException(409, "A dispatch or evaluation is already running")
    response.raise_for_status()
    return response.json()


@router.post("/dispatches", operation_id="start_dispatch", status_code=202)
def dispatch(
    body: DispatchStart, handler: Annotated[dict, Depends(current_handler)]
) -> dict:
    """Ask the agent service to start a dispatch."""
    return forward("/dispatches", body)


@router.post("/evaluations", operation_id="start_evaluation", status_code=202)
def evaluation(
    body: EvaluationStart, handler: Annotated[dict, Depends(current_handler)]
) -> dict:
    """Ask the agent service to start an evaluation."""
    return forward("/evaluations", body)
