"""Forward dashboard starts to the separate agent service."""

import os
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException

from backend.auth import current_handler, senior_handler
from backend.contracts import DispatchStart, EvaluationStart, RoundReview
from backend.notify import DEFAULT_AGENT

router = APIRouter(prefix="/api")


def forward(path: str, body: dict) -> dict:
    address = os.getenv("UNDERCOVER_AGENT", DEFAULT_AGENT)
    try:
        response = httpx.post(f"{address}{path}", json=body, timeout=10)
    except httpx.HTTPError as exc:
        raise HTTPException(503, "The agent service is not running") from exc
    if response.status_code in (404, 409, 422):
        detail = "This action is not available right now"
        if "application/json" in response.headers.get("content-type", ""):
            detail = response.json().get("detail", detail)
        raise HTTPException(response.status_code, detail)
    response.raise_for_status()
    return response.json()


@router.post("/dispatches", operation_id="start_dispatch", status_code=202)
def dispatch(
    body: DispatchStart, handler: Annotated[dict, Depends(current_handler)]
) -> dict:
    """Ask the agent service to start a dispatch."""
    return forward("/dispatches", body.model_dump())


@router.post("/evaluations", operation_id="start_evaluation", status_code=202)
def evaluation(
    body: EvaluationStart, handler: Annotated[dict, Depends(current_handler)]
) -> dict:
    """Ask the agent service to start an evaluation."""
    return forward("/evaluations", body.model_dump())


@router.post("/rounds", operation_id="start_improvement_round", status_code=202)
def start_round(handler: Annotated[dict, Depends(senior_handler)]) -> dict:
    """Ask the agent service to start one improvement round."""
    return forward("/rounds", {})


@router.post(
    "/rounds/{round_id}/review",
    operation_id="request_round_review",
)
def review_round(
    round_id: str,
    body: RoundReview,
    handler: Annotated[dict, Depends(senior_handler)],
) -> dict:
    """Pass a handler's proposal review to the agent service."""
    return forward(
        f"/rounds/{round_id}/review",
        {**body.model_dump(), "reviewed_by": handler["name"]},
    )


@router.post(
    "/rounds/{round_id}/stop",
    operation_id="request_round_stop",
)
def stop_round(
    round_id: str,
    handler: Annotated[dict, Depends(senior_handler)],
) -> dict:
    """Pass a handler's request to stop an open round to the agent service."""
    return forward(f"/rounds/{round_id}/stop", {"stopped_by": handler["name"]})
