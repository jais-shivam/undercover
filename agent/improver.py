"""The durable improver agent for one improvement round."""

import contextlib
import json
import os
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, cast

from langchain.agents import create_agent
from langchain.agents.middleware import (
    AgentMiddleware,
    HumanInTheLoopMiddleware,
    ModelCallLimitMiddleware,
    ModelRequest,
    ModelResponse,
    ToolCallRequest,
)
from langchain.tools import ToolRuntime
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.tools import tool
from langgraph.checkpoint.base import BaseCheckpointSaver
from pydantic import BaseModel, Field

from agent import improver_client
from agent.model import DEFAULT_MODEL, improver_model

MAX_CALLS = 30


class ChangeProposal(BaseModel):
    instructions: str = Field(min_length=1)
    model: str = Field(min_length=1)
    reasoning_effort: str = Field(min_length=1)
    reason: str = Field(min_length=1)


class RecipeProposal(BaseModel):
    recipe: str = Field(min_length=1)
    reason: str = Field(min_length=1)


@dataclass(frozen=True)
class ImproverSetup:
    round_id: str
    models_allowed: dict[str, dict[str, Any]]
    base_version: int
    recipe_version: int
    evaluate_candidate: Callable[[], dict] | None


def allowed(models_allowed: dict[str, dict], model: str, effort: str) -> bool:
    """Return whether the model and reasoning effort are allowed for the round."""
    row = models_allowed.get(model)
    return bool(row and effort in row.get("reasoning_efforts", []))


def call_id(runtime: ToolRuntime) -> str:
    """Return the tool call identifier used as the proposal identifier."""
    if not runtime.tool_call_id:
        raise RuntimeError("The tool call is missing an identifier")
    return runtime.tool_call_id


class ImproverTelemetryMiddleware(AgentMiddleware):
    """Record model cost and keep tool calls serial."""

    def __init__(self, record: Callable[[int, int, float], None]) -> None:
        super().__init__()
        self.record = record

    def wrap_model_call(
        self,
        request: ModelRequest,
        handler: Callable[[ModelRequest], ModelResponse],
    ) -> ModelResponse:
        response = handler(
            request.override(
                model_settings={**request.model_settings, "parallel_tool_calls": False}
            )
        )
        messages = response.result if hasattr(response, "result") else [response]
        for message in messages:
            if not isinstance(message, AIMessage):
                continue
            usage = message.response_metadata.get("token_usage", {}) or {}
            details = message.usage_metadata or {}
            self.record(
                int(usage.get("prompt_tokens") or details.get("input_tokens") or 0),
                int(
                    usage.get("completion_tokens") or details.get("output_tokens") or 0
                ),
                float(usage.get("cost") or 0),
            )
        return response


def system_prompt(recipe: str) -> str:
    """Build the improver's instructions around the round's recipe."""
    return (
        "You improve the configuration of UnderCover's claim agent, an AI agent "
        "that decides travel insurance claims.\n"
        "The claim agent sees its instructions, the policy wording, the customer's "
        "policy record and the claim. It doesn't see the claims manual or the "
        "customer's history.\n"
        "Follow your recipe one step at a time. Read the results before proposing "
        "a change.\n"
        "\n# Your recipe\n\n"
        f"{recipe}\n"
    )


def recorder(
    round_id: str,
    model_name: str,
    record_call: Callable[[str, int, int, float], None] | None,
) -> Callable[[int, int, float], None]:
    """Create the callback that accounts improver model calls."""

    def record(tokens_in: int, tokens_out: int, cost: float) -> None:
        if record_call is not None:
            record_call(model_name, tokens_in, tokens_out, cost)
            return
        with contextlib.suppress(improver_client.Refused):
            improver_client.record_call(
                round_id, model_name, tokens_in, tokens_out, cost
            )

    return record


def build_tools(setup: ImproverSetup):
    """Build the four tools the improver uses in a round."""

    @tool
    def read_results() -> str:
        """Read configuration, scores, misses, weak explanations and budget."""
        return json.dumps(
            improver_client.round_view(setup.round_id), indent=2, default=str
        )

    @tool(args_schema=ChangeProposal)
    def propose_change(
        instructions: str,
        model: str,
        reasoning_effort: str,
        reason: str,
        runtime: ToolRuntime,
    ) -> str:
        """Propose a claim-agent change for a handler to approve or reject."""
        if not allowed(setup.models_allowed, model, reasoning_effort):
            return (
                f"Request refused: {model} at {reasoning_effort} is not allowed. "
                "Use one of the allowed models and efforts."
            )
        try:
            created = improver_client.create_version(
                setup.round_id,
                call_id(runtime),
                instructions,
                model,
                reasoning_effort,
            )
        except improver_client.Refused as exc:
            return str(exc)
        return f"Saved as version {created['version']}. Run the evaluation next."

    @tool
    def run_evaluation() -> str:
        """Test the candidate on both sets, then keep or roll it back."""
        if setup.evaluate_candidate is None:
            return "No candidate evaluation runner is configured."
        try:
            result = setup.evaluate_candidate()
        except improver_client.Refused as exc:
            return str(exc)
        return json.dumps(result, indent=2, default=str)

    @tool(args_schema=RecipeProposal)
    def propose_recipe(recipe: str, reason: str, runtime: ToolRuntime) -> str:
        """Propose a new recipe for later rounds to approve or reject."""
        try:
            created = improver_client.create_recipe(
                setup.round_id, call_id(runtime), recipe
            )
        except improver_client.Refused as exc:
            return str(exc)
        return f"Saved as recipe version {created['version']}."

    return read_results, propose_change, run_evaluation, propose_recipe


def record_proposal(
    round_id: str,
    request: ToolCallRequest,
    kind: str,
    payload: dict,
    reason: str,
) -> bool:
    """Record a valid proposal before pausing for the handler's review."""
    proposal_id = request.tool_call.get("id")
    if not proposal_id:
        return False
    try:
        improver_client.propose(round_id, proposal_id, kind, payload, reason)
    except improver_client.Refused:
        return False
    return True


def make_approval(setup: ImproverSetup) -> HumanInTheLoopMiddleware:
    """Build the approval middleware for both proposal tools."""

    def change_interrupt(request: ToolCallRequest) -> bool:
        args = request.tool_call["args"]
        instructions = args.get("instructions")
        model = args.get("model")
        effort = args.get("reasoning_effort")
        reason = args.get("reason")
        if not (
            isinstance(instructions, str)
            and isinstance(model, str)
            and isinstance(effort, str)
            and isinstance(reason, str)
            and allowed(setup.models_allowed, model, effort)
        ):
            return False
        return record_proposal(
            setup.round_id,
            request,
            "change",
            {
                "instructions": instructions,
                "model": model,
                "reasoning_effort": effort,
                "base_version": setup.base_version,
            },
            reason,
        )

    def recipe_interrupt(request: ToolCallRequest) -> bool:
        args = request.tool_call["args"]
        recipe = args.get("recipe")
        reason = args.get("reason")
        if not (isinstance(recipe, str) and isinstance(reason, str)):
            return False
        return record_proposal(
            setup.round_id,
            request,
            "recipe",
            {"recipe": recipe, "base_version": setup.recipe_version},
            reason,
        )

    return HumanInTheLoopMiddleware(
        interrupt_on={
            "propose_change": {
                "allowed_decisions": ["approve", "reject"],
                "when": change_interrupt,
            },
            "propose_recipe": {
                "allowed_decisions": ["approve", "reject"],
                "when": recipe_interrupt,
            },
        }
    )


def build_improver(
    round_id: str,
    *,
    llm: BaseChatModel | None = None,
    checkpointer: BaseCheckpointSaver | None = None,
    evaluate_candidate: Callable[[], dict] | None = None,
    record_call: Callable[[str, int, int, float], None] | None = None,
):
    """Build the improver graph with its four tools and durable thread."""
    view = improver_client.round_view(round_id)
    setup = ImproverSetup(
        round_id=round_id,
        models_allowed=view.get("models_allowed", {}),
        base_version=int(view["current_version"]["version"]),
        recipe_version=int(view["recipe_version"]),
        evaluate_candidate=evaluate_candidate,
    )
    selected = llm or improver_model()
    model_name = str(
        getattr(selected, "model_name", "") or os.getenv("MODEL_NAME") or DEFAULT_MODEL
    )
    middleware = cast(
        Any,
        [
            ModelCallLimitMiddleware(thread_limit=MAX_CALLS, exit_behavior="end"),
            ImproverTelemetryMiddleware(recorder(round_id, model_name, record_call)),
            make_approval(setup),
        ],
    )
    return create_agent(
        selected,
        list(build_tools(setup)),
        system_prompt=system_prompt(str(view.get("recipe", ""))),
        middleware=middleware,
        checkpointer=checkpointer,
    )
