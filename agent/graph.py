"""The synchronous claim graph, from reading the evidence to recording a payment."""

import json
from functools import partial
from typing import Annotated, TypedDict, cast

from langchain_core.exceptions import ModelRateLimitError, ModelTimeoutError
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    AnyMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.types import interrupt
from openai import APIStatusError, APITimeoutError, RateLimitError
from pydantic import ValidationError

from agent import api, screening
from agent.model import model
from backend.contracts import MAX_MODEL_CALLS, Decision

TOO_MANY_REQUESTS = 429


class ClaimState(TypedDict):
    claim_id: str
    thread_id: str
    run_id: str | None
    model_name: str
    version: int
    messages: Annotated[list[AnyMessage], add_messages]
    calls: int
    proposed: dict
    status: str


@tool(args_schema=Decision)
def submit_decision(**fields) -> dict:
    """Submit the outcome, calculated payout, reasons and policy section."""
    return Decision(**fields).model_dump()


def log(state: ClaimState, key: str, message: str) -> None:
    api.change(
        state["claim_id"],
        "steps",
        thread_id=state["thread_id"],
        event_key=key,
        message=message,
    )


def screen(
    state: ClaimState,
    *,
    checker: screening.StructuredChecker | None = None,
) -> dict:
    claim = api.claim(state["claim_id"])

    def record_usage(call: screening.ScreenCall) -> None:
        api.change(
            state["claim_id"],
            "model-usage",
            thread_id=state["thread_id"],
            run_id=state.get("run_id"),
            model=call.model,
            input_tokens=call.input_tokens,
            output_tokens=call.output_tokens,
            cost=call.cost,
        )

    result = screening.screen_claim(
        claim,
        checker=checker,
        on_call=record_usage,
    )
    if result.instructions_found:
        log(
            state,
            "security-check",
            f"Security check flagged this claim: {result.reason}",
        )
        decision = Decision(
            outcome="refer",
            payout=0,
            rationale=f"Security check flagged this claim. {result.reason}",
            policy_section="Security check",
        )
        claim = api.change(
            state["claim_id"],
            "decision",
            thread_id=state["thread_id"],
            decision=decision.model_dump(),
        )
        return {"status": claim["status"]}
    log(state, "security-check", "Security check found no instruction.")
    return {}


def read(state: ClaimState) -> dict:
    claim = api.claim(state["claim_id"])
    guidance = api.configuration(state["version"])
    evidence = {
        key: claim[key]
        for key in (
            "claim_id",
            "story",
            "claim_type",
            "items",
            "documents",
            "submitted_on",
            "incident_date",
            "incident_location",
            "amount_claimed",
            "policy",
        )
    }
    evidence["claim_history"] = claim["customer"]["previous_claims"]
    log(state, "read", "Read the claim, policy, customer history and policy wording.")
    return {
        "messages": [
            SystemMessage(guidance["instructions"] + "\n\n" + guidance["wording"]),
            HumanMessage(json.dumps(evidence)),
        ]
    }


def call_model(
    state: ClaimState, config: RunnableConfig, *, llm: BaseChatModel | None
) -> dict:
    calls = state["calls"]
    if calls >= MAX_MODEL_CALLS:
        raise RuntimeError("Claim reached the 30-model-call limit")
    reserved = api.change(
        state["claim_id"], "model-calls", thread_id=state["thread_id"]
    )
    bound = (llm or model()).bind_tools(
        [api.calculate_payout, submit_decision], parallel_tool_calls=False
    )
    try:
        reply = bound.invoke(list(state["messages"]), config)
    except APITimeoutError as exc:
        raise ModelTimeoutError(str(exc)) from exc
    except (RateLimitError, APIStatusError) as exc:
        if isinstance(exc, RateLimitError) or exc.status_code == TOO_MANY_REQUESTS:
            raise ModelRateLimitError(str(exc)) from exc
        raise
    usage = (
        reply.response_metadata.get("token_usage", {})
        if isinstance(reply, AIMessage)
        else {}
    )
    api.change(
        state["claim_id"],
        "model-usage",
        thread_id=state["thread_id"],
        run_id=state.get("run_id"),
        model=state.get("model_name") or "",
        input_tokens=int(usage.get("prompt_tokens") or 0),
        output_tokens=int(usage.get("completion_tokens") or 0),
        cost=float(usage.get("cost") or 0),
    )
    if isinstance(reply, AIMessage) and reply.invalid_tool_calls:
        message = (
            "Tool request refused: arguments contained incomplete or invalid JSON."
        )
        log(state, f"invalid/{reserved['number']}", message)
        reply = AIMessage(content=message)
    return {"messages": [reply], "calls": reserved["number"]}


def tools_node(state: ClaimState, config: RunnableConfig) -> dict:
    reply = cast(AIMessage, state["messages"][-1])
    updates = []
    proposal = {}
    for index, call in enumerate(reply.tool_calls):
        name = call["name"]
        try:
            if name == submit_decision.name and len(reply.tool_calls) == 1:
                proposal = Decision.model_validate(call["args"]).model_dump()
                content = "Decision prepared."
            elif name == api.calculate_payout.name:
                content = json.dumps(api.calculate_payout.invoke(call["args"], config))
            else:
                content = "Request refused: submit one decision at a time."
        except api.Refused as exc:
            content = str(exc)
        except ValidationError as exc:
            content = f"Request refused: {exc}"
        log(state, f"tool/{state['calls']}/{index}", f"{name}: {content}")
        updates.append(
            ToolMessage(content=content, tool_call_id=call["id"] or str(index))
        )
    if not updates:
        updates.append(
            HumanMessage(
                "Use complete JSON. Calculate approvals, then call submit_decision."
            )
        )
    return {"messages": updates, "proposed": proposal}


def record(state: ClaimState) -> dict:
    try:
        claim = api.change(
            state["claim_id"],
            "decision",
            thread_id=state["thread_id"],
            decision=state["proposed"],
        )
    except api.Refused as exc:
        message = str(exc)
        log(state, f"refusal/{state['calls']}", message)
        return {
            "status": "refused",
            "messages": [HumanMessage(message)],
            "proposed": {},
        }
    return {"status": claim["status"]}


def wait_for_sign_off(state: ClaimState) -> dict:
    interrupt({"claim_id": state["claim_id"], "payout": state["proposed"]["payout"]})
    return {}


def pay(state: ClaimState) -> dict:
    claim = api.change(state["claim_id"], "pay", amount=state["proposed"]["payout"])
    return {"status": claim["status"]}


def build_graph(
    llm: BaseChatModel | None,
    saver: BaseCheckpointSaver,
    checker: screening.StructuredChecker | None = None,
):
    builder = StateGraph(ClaimState)
    builder.add_node("screen", partial(screen, checker=checker))
    builder.add_node("read", read)
    builder.add_node("model", partial(call_model, llm=llm))
    builder.add_node("tools", tools_node)
    builder.add_node("record", record)
    builder.add_node("approval", wait_for_sign_off)
    builder.add_node("pay", pay)
    builder.add_edge(START, "screen")
    builder.add_conditional_edges(
        "screen",
        lambda s: "read" if s["status"] != "decided" else END,
        {"read": "read", END: END},
    )
    builder.add_edge("read", "model")
    builder.add_edge("model", "tools")
    builder.add_conditional_edges(
        "tools", lambda s: "record" if s["proposed"] else "model"
    )
    builder.add_conditional_edges(
        "record",
        lambda s: s["status"],
        {
            "decided": END,
            "waiting_for_sign_off": "approval",
            "in_progress": "pay",
            "refused": "model",
        },
    )
    builder.add_edge("approval", END)
    builder.add_edge("pay", END)
    return builder.compile(checkpointer=saver)
