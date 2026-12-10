"""Start or continue one durable claim attempt."""

from contextlib import nullcontext

from langchain_core.language_models import BaseChatModel
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.types import Command

from agent import api
from agent.graph import ClaimState, build_graph
from agent.tracing import claim_trace
from backend.database import checkpoints


def run(
    claim_id: str,
    thread_id: str,
    llm: BaseChatModel | None = None,
    *,
    saver: BaseCheckpointSaver | None = None,
) -> dict:
    """Run one claim from its last checkpoint and return its current business record."""
    claim = api.change(claim_id, "attempt", thread_id=thread_id)
    return continue_claim(claim, llm, saver)


def continue_claim(
    claim: dict, llm: BaseChatModel | None, saver: BaseCheckpointSaver | None
) -> dict:
    claim_id, thread_id = claim["claim_id"], claim["thread_id"]
    storage = nullcontext(saver) if saver is not None else checkpoints()
    with storage as checkpointer, claim_trace(claim_id, thread_id) as config:
        graph = build_graph(llm, checkpointer)
        snapshot = graph.get_state(config)
        if snapshot.interrupts and claim["sign_off"]:
            graph.invoke(Command(resume=claim["sign_off"]), config, durability="sync")
            return api.claim(claim_id)
        initial: ClaimState = {
            "claim_id": claim_id,
            "thread_id": thread_id,
            "calls": 0,
            "proposed": {},
            "status": claim["status"],
            "messages": [],
        }
        if not snapshot.values and claim["decision"] is None:
            graph.invoke(initial, config, durability="sync")
        elif snapshot.next and not snapshot.interrupts:
            graph.invoke(None, config, durability="sync")
        if graph.get_state(config).interrupts:
            claim = api.claim(claim_id)
            if claim["sign_off"]:
                graph.invoke(
                    Command(resume=claim["sign_off"]), config, durability="sync"
                )
        return api.claim(claim_id)
