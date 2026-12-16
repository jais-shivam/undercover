"""Backend operations for improvement rounds, kept apart from the claim agent."""

import os

import httpx


class Refused(ValueError):
    """The backend refused an improver operation."""


def backend() -> httpx.Client:
    return httpx.Client(
        base_url=os.getenv("UNDERCOVER_BACKEND", "http://127.0.0.1:8000"), timeout=30
    )


def request(method: str, path: str, body: dict | None = None):
    with backend() as client:
        response = client.request(method, "/api/" + path, json=body)
    if response.status_code in (404, 409, 422):
        raise Refused(f"Request refused: {response.json()['detail']}")
    response.raise_for_status()
    return response.json()


def overview() -> dict:
    return request("GET", "rounds")


def round_record(round_id: str) -> dict:
    return request("GET", f"rounds/{round_id}")


def round_view(round_id: str) -> dict:
    return request("GET", f"rounds/{round_id}/view")


def budget(round_id: str) -> dict:
    return request("GET", f"rounds/{round_id}/budget")


def create_round() -> dict:
    return request("POST", "rounds/records", {})


def stop_active() -> dict:
    return request("POST", "rounds/stop-active", {})


def stop(round_id: str, reason: str) -> dict:
    return request("POST", f"rounds/{round_id}/stop-record", {"reason": reason})


def stop_run(run_id: str) -> dict:
    return request("POST", f"runs/{run_id}/stop", {})


def stage(round_id: str, status: str, stage_name: str) -> dict:
    return request(
        "POST",
        f"rounds/{round_id}/stage",
        {"status": status, "stage": stage_name},
    )


def propose(
    round_id: str,
    proposal_id: str,
    kind: str,
    payload: dict,
    reason: str,
) -> dict:
    return request(
        "POST",
        f"rounds/{round_id}/proposals",
        {
            "proposal_id": proposal_id,
            "kind": kind,
            "payload": payload,
            "reason": reason,
        },
    )


def review(
    round_id: str,
    proposal_id: str,
    decision: str,
    reason: str,
    reviewed_by: str,
) -> dict:
    return request(
        "POST",
        f"rounds/{round_id}/reviews",
        {
            "proposal_id": proposal_id,
            "decision": decision,
            "reason": reason,
            "reviewed_by": reviewed_by,
        },
    )


def record_call(
    round_id: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
    cost: float,
) -> dict:
    return request(
        "POST",
        f"rounds/{round_id}/calls",
        {
            "model": model,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cost": cost,
        },
    )


def create_evaluation(round_id: str, version: int, set_name: str, size: str) -> dict:
    return request(
        "POST",
        f"rounds/{round_id}/evaluations",
        {"version": version, "set_name": set_name, "size": size},
    )


def create_version(
    round_id: str,
    proposal_id: str,
    instructions: str,
    model: str,
    reasoning_effort: str,
) -> dict:
    return request(
        "POST",
        f"rounds/{round_id}/versions",
        {
            "proposal_id": proposal_id,
            "instructions": instructions,
            "model": model,
            "reasoning_effort": reasoning_effort,
        },
    )


def create_recipe(round_id: str, proposal_id: str, recipe: str) -> dict:
    return request(
        "POST",
        f"rounds/{round_id}/recipes",
        {"proposal_id": proposal_id, "recipe": recipe},
    )


def verdict(round_id: str) -> dict:
    return request("POST", f"rounds/{round_id}/verdict", {})


def finish(round_id: str, reason: str) -> dict:
    return request("POST", f"rounds/{round_id}/finish", {"reason": reason})
