"""Fan claims out to claim agents with no model in the dispatcher."""

import operator
from collections.abc import Callable
from typing import Annotated, Any, TypedDict, cast

from langchain_core.exceptions import ModelRateLimitError, ModelTimeoutError
from langgraph.graph import END, START, StateGraph
from langgraph.types import RetryPolicy, Send


class DispatchState(TypedDict):
    claims: list[str]
    results: Annotated[list[dict], operator.add]


def list_claims(state: DispatchState) -> dict:
    """Return the run's claims selected by the backend."""
    return {"claims": state["claims"]}


def fan_out(state: DispatchState):
    """Send each claim to its own claim agent."""
    return [Send("work_claim", claim_id) for claim_id in state["claims"]]


def exhausted(state: str) -> dict:
    """Keep an exhausted rate-limited claim in progress without stopping the run."""
    return {
        "results": [
            {
                "claim_id": state,
                "status": "in_progress",
                "error": "Model retries exhausted; the claim stays in progress.",
            }
        ]
    }


def build_dispatcher(
    work_claim: Callable[[str], dict],
    *,
    retry_policy: RetryPolicy | None = None,
):
    """Build the model-free graph that works one run's claims."""

    def work(claim_id: str) -> dict:
        return {"results": [work_claim(claim_id)]}

    builder = StateGraph(DispatchState)
    builder.add_node("list_claims", list_claims)
    builder.add_node(
        "work_claim",
        cast(Any, work),
        retry_policy=retry_policy
        or RetryPolicy(
            max_attempts=3,
            initial_interval=0.5,
            backoff_factor=2.0,
            retry_on=(ModelRateLimitError, ModelTimeoutError),
        ),
        error_handler=cast(Any, exhausted),
    )
    builder.add_edge(START, "list_claims")
    builder.add_conditional_edges("list_claims", fan_out, ["work_claim"])
    builder.add_edge("work_claim", END)
    return builder.compile()


def dispatch(
    claims: list[str],
    n: int,
    work_claim: Callable[[str], dict],
    *,
    retry_policy: RetryPolicy | None = None,
) -> list[dict]:
    """Work a run's claims with at most N claim agents."""
    graph = build_dispatcher(work_claim, retry_policy=retry_policy)
    result = graph.invoke(
        DispatchState(claims=claims, results=[]), {"max_concurrency": n}
    )
    return result["results"]
