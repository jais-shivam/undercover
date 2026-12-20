"""Start or continue one durable claim attempt."""

from contextlib import nullcontext
from dataclasses import dataclass

from langchain_core.language_models import BaseChatModel
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.types import Command

from agent import api, screening
from agent.graph import ClaimState, build_graph
from agent.model import resolve
from agent.tracing import claim_trace
from backend.database import checkpoints


@dataclass(frozen=True)
class RunContext:
    run_id: str | None = None
    round_id: str | None = None
    model_name: str | None = None
    version: int | None = None
    checker: screening.StructuredChecker | None = None


def run(
    claim_id: str,
    thread_id: str,
    llm: BaseChatModel | None = None,
    *,
    saver: BaseCheckpointSaver | None = None,
    context: RunContext | None = None,
) -> dict:
    """Run one claim from its last checkpoint and return its current business record."""
    claim = api.change(claim_id, "attempt", thread_id=thread_id)
    return continue_claim(claim, llm, saver, context=context)


def continue_claim(
    claim: dict,
    llm: BaseChatModel | None,
    saver: BaseCheckpointSaver | None,
    *,
    context: RunContext | None = None,
) -> dict:
    claim_id, thread_id = claim["claim_id"], claim["thread_id"]
    storage = nullcontext(saver) if saver is not None else checkpoints()
    run_id = context.run_id if context else None
    resolved_name = (context.model_name if context else None) or resolve()[0]
    work = api.change(claim_id, "work-start", thread_id=thread_id, run_id=run_id)
    try:
        with (
            storage as checkpointer,
            claim_trace(
                claim_id,
                thread_id,
                run_id,
                context.round_id if context else None,
            ) as config,
        ):
            graph = build_graph(
                llm, checkpointer, checker=context.checker if context else None
            )
            snapshot = graph.get_state(config)
            if snapshot.interrupts and claim["sign_off"]:
                graph.invoke(
                    Command(resume=claim["sign_off"]), config, durability="sync"
                )
                return api.claim(claim_id)
            initial: ClaimState = {
                "claim_id": claim_id,
                "thread_id": thread_id,
                "run_id": run_id,
                "model_name": resolved_name,
                "version": context.version if context and context.version else 1,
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
    finally:
        api.change(
            claim_id, "work-finish", thread_id=thread_id, work_id=work["work_id"]
        )
