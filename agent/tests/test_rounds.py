from collections.abc import Callable
from contextvars import ContextVar
from typing import Any

import pytest
from fastapi.testclient import TestClient
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from pydantic import Field

from agent import api, improver_client, service
from agent.improver import build_improver
from agent.rounds import INITIAL_MESSAGE, RoundRunner, resume_value
from agent.tests.stubs import ScriptedModel, decision
from agent.worker import DispatchJob, Worker
from backend.contracts import RunCreate


class ConversationModel(BaseChatModel):
    """A chat model whose reply depends on the visible conversation."""

    reply: Callable[[list[Any]], AIMessage]
    seen: list[list[Any]] = Field(default_factory=list)

    @property
    def _llm_type(self) -> str:
        return "conversation"

    def _generate(self, *args, **kwargs):
        raise NotImplementedError

    def bind_tools(self, tools, **kwargs):
        return self

    def invoke(self, input, config=None, **kwargs):
        messages = input["messages"] if isinstance(input, dict) else list(input)
        self.seen.append(messages)
        return self.reply(messages)


def ai(name: str, args: dict, call_id: str) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[{"name": name, "args": args, "id": call_id}],
    )


def change_call(call_id: str = "p1", instructions: str = "Add the delay rule."):
    return ai(
        "propose_change",
        {
            "instructions": instructions,
            "model": "openai/gpt-6-luna",
            "reasoning_effort": "medium",
            "reason": "The delay claim was missed.",
        },
        call_id,
    )


def tool_messages(messages: list[Any]) -> list[ToolMessage]:
    return [message for message in messages if isinstance(message, ToolMessage)]


def thread_config(round_id: str) -> RunnableConfig:
    return {"configurable": {"thread_id": round_id}}


@pytest.mark.parametrize(
    ("model", "effort"),
    [("unknown/model", "low"), ("openai/gpt-6-luna", "high")],
)
def test_invalid_proposal_returns_to_the_improver_without_a_record(model, effort):
    round_id = improver_client.create_round()["round_id"]
    refusals: list[Any] = []

    def reply(messages):
        tools = tool_messages(messages)
        if tools:
            refusals.append(tools[-1].content)
            return AIMessage(content="I will use an allowed model.")
        return ai(
            "propose_change",
            {
                "instructions": "Try this rule.",
                "model": model,
                "reasoning_effort": effort,
                "reason": "Try a change.",
            },
            "bad-1",
        )

    graph = build_improver(
        round_id,
        llm=ConversationModel(reply=reply),
        checkpointer=InMemorySaver(),
    )
    result = graph.invoke(INITIAL_MESSAGE, thread_config(round_id))
    assert "__interrupt__" not in result
    assert refusals
    assert "not allowed" in str(refusals[0])
    detail = improver_client.round_record(round_id)
    assert detail["proposals"] == []
    assert detail["version_id"] is None
    assert len(api.request("GET", "configurations")["versions"]) == 1


def test_proposal_waits_and_rejection_text_returns_to_the_improver():
    round_id = improver_client.create_round()["round_id"]
    seen: list[ToolMessage] = []

    def reply(messages):
        tools = tool_messages(messages)
        if not tools:
            return change_call("p1", "First rule.")
        last = tools[-1]
        seen.append(last)
        if "sharper rule" in str(last.content):
            return change_call("p2", "First rule.\nAdd the delay rule explicitly.")
        return AIMessage(content="Done.")

    graph = build_improver(
        round_id,
        llm=ConversationModel(reply=reply),
        checkpointer=InMemorySaver(),
    )
    config = thread_config(round_id)
    first = graph.invoke(INITIAL_MESSAGE, config)
    assert "__interrupt__" in first
    waiting = improver_client.round_record(round_id)
    assert waiting["status"] == "waiting"
    assert waiting["stage"] == "change_review"
    assert waiting["proposal"]["proposal_id"] == "p1"
    assert len(api.request("GET", "configurations")["versions"]) == 1

    improver_client.review(
        round_id, "p1", "reject", "Needs a sharper rule.", "Dana Whitfield"
    )
    second = graph.invoke(
        Command(resume=resume_value("reject", "Needs a sharper rule.")),
        config,
    )
    assert "__interrupt__" in second
    rejected = improver_client.round_record(round_id)
    assert [item["status"] for item in rejected["proposals"]] == [
        "rejected",
        "waiting",
    ]
    assert len(api.request("GET", "configurations")["versions"]) == 1
    assert any("sharper rule" in str(item.content) for item in seen)

    improver_client.review(round_id, "p2", "approve", "", "Dana Whitfield")
    graph.invoke(Command(resume=resume_value("approve", "")), config)
    approved = improver_client.round_record(round_id)
    assert approved["version_id"] == 2
    assert approved["proposals"][-1]["status"] == "approved"
    history = api.request("GET", "configurations")
    assert history["versions"][0]["approved_by"] == "Dana Whitfield"
    assert any("Saved as version 2" in str(item.content) for item in seen)


def test_round_runner_finishes_without_a_tried_version(monkeypatch):
    round_id = improver_client.create_round()["round_id"]
    monkeypatch.setattr(RoundRunner, "baseline", lambda self, _round_id: True)
    worker = Worker(saver=InMemorySaver())
    runner = RoundRunner(
        worker,
        llm_factory=lambda: ConversationModel(
            reply=lambda messages: AIMessage(content="No change is needed.")
        ),
    )
    runner.start(round_id)
    detail = improver_client.round_record(round_id)
    assert detail["status"] == "finished"
    assert detail["stage"] == "finished"
    assert detail["version_id"] is None
    assert detail["verdict"] is None
    assert detail["proposals"] == []


@pytest.mark.parametrize(
    ("evaluation", "held_out", "expected"),
    [
        (1, 1, ["held_out"]),
        (0, 2, ["evaluation"]),
        (1, 2, []),
        (0, 0, ["evaluation", "held_out", "held_out"]),
    ],
)
def test_baseline_fills_only_missing_whole_set_runs(
    monkeypatch, evaluation, held_out, expected
):
    round_id = improver_client.create_round()["round_id"]
    view = {
        "current_version": {"version": 1},
        "scores": {
            "evaluation": {"runs": evaluation},
            "held_out": {"runs": held_out},
        },
    }
    monkeypatch.setattr(improver_client, "round_view", lambda _round: view)
    monkeypatch.setattr(
        improver_client,
        "round_record",
        lambda _round: {"settings": {"improver_concurrency": 25}},
    )
    monkeypatch.setattr(
        improver_client,
        "budget",
        lambda _round: {"stopped": False, "exhausted": False, "remaining": 0.5},
    )
    runner = RoundRunner(Worker(saver=InMemorySaver()))
    calls = []
    monkeypatch.setattr(
        runner,
        "_run_evaluation",
        lambda _round, version, set_name: (
            calls.append((version, set_name)) or {"status": "finished"}
        ),
    )
    assert runner.baseline(round_id) is True
    assert calls == [(1, set_name) for set_name in expected]


def test_candidate_evaluations_run_once_and_twice_then_apply_verdict(monkeypatch):
    round_id = improver_client.create_round()["round_id"]
    detail = {"status": "running", "version_id": 2, "verdict": None, "runs": []}
    runner = RoundRunner(Worker(saver=InMemorySaver()))
    monkeypatch.setattr(runner, "_record", lambda _round: detail)
    monkeypatch.setattr(runner, "_budget_stopped", lambda _round: False)
    calls = []
    monkeypatch.setattr(
        runner,
        "_run_evaluation",
        lambda _round, version, set_name: (
            calls.append((version, set_name)) or {"status": "finished"}
        ),
    )
    verdicts = []
    monkeypatch.setattr(
        improver_client,
        "verdict",
        lambda _round: (
            verdicts.append(_round) or {"verdict": "kept", "why": "accuracy improved"}
        ),
    )
    result = runner.evaluate_candidate(round_id)
    assert calls == [(2, "evaluation"), (2, "held_out"), (2, "held_out")]
    assert verdicts == [round_id]
    assert result["verdict"] == "kept"


def test_budget_limit_mid_run_stops_with_no_further_claims():
    run = api.request(
        "POST",
        "runs",
        RunCreate(
            kind="evaluation",
            n=1,
            set_name="evaluation",
            size="tiny",
            exclude=[],
            version=0,
            round_id="",
        ).model_dump(),
    )
    checks = 0

    def should_stop() -> bool:
        nonlocal checks
        checks += 1
        return checks > 1

    worker = Worker(saver=InMemorySaver())
    worker.llm = ScriptedModel(reply=lambda config: decision(0, "refer"))
    job = DispatchJob(
        run_id=run["run_id"],
        claims=run["claim_ids"],
        n=1,
        model_name=run["model"],
        reasoning_effort=run["reasoning_effort"],
        version=run["version"],
        should_stop=should_stop,
        stop_run=lambda run_id: api.request("POST", f"runs/{run_id}/stop", {}),
    )
    result = worker.dispatch(job)
    assert result["status"] == "stopped"
    detail = api.request("GET", f"runs/{run['run_id']}")
    assert detail["status"] == "stopped"
    assert sum(claim["decision"] is not None for claim in detail["claims"]) == 1
    assert detail["judge_cost"] == 0.0


def test_nested_evaluation_runs_in_a_fresh_context(monkeypatch):
    round_id = improver_client.create_round()["round_id"]
    marker = ContextVar("marker", default="unset")
    worker = Worker(saver=InMemorySaver())
    seen: dict[str, Any] = {}

    def dispatch(job):
        seen["round_id"] = job.round_id
        seen["before"] = marker.get()
        marker.set("child")
        return {"status": "finished"}

    monkeypatch.setattr(worker, "dispatch", dispatch)
    monkeypatch.setattr(
        improver_client,
        "create_evaluation",
        lambda *_args: {
            "run_id": "run-1",
            "claim_ids": ["claim-1"],
            "model": "openai/gpt-6-luna",
            "reasoning_effort": "low",
            "version": 1,
        },
    )
    runner = RoundRunner(worker)
    monkeypatch.setattr(
        runner,
        "_record",
        lambda _round: {"settings": {"improver_concurrency": 3}},
    )
    monkeypatch.setattr(runner, "_budget_stopped", lambda _round: False)
    marker.set("parent")
    result = runner._run_evaluation(round_id, 1, "evaluation")
    assert result["status"] == "finished"
    assert seen == {"round_id": round_id, "before": "parent"}
    assert marker.get() == "parent"


def test_service_waits_for_review_and_releases_the_work_slot(monkeypatch):
    def reply(messages):
        tools = tool_messages(messages)
        if tools and "Saved as version" in str(tools[-1].content):
            return AIMessage(content="Done.")
        return change_call("p1")

    monkeypatch.setattr(
        "agent.rounds.improver_model", lambda: ConversationModel(reply=reply)
    )
    monkeypatch.setattr(RoundRunner, "baseline", lambda self, _round_id: True)
    with TestClient(service.app) as client:
        response = client.post("/rounds")
        assert response.status_code == 202, response.text
        round_id = response.json()["round_id"]
        worker = service.app.state.worker
        assert not worker.run_lock.locked()
        assert improver_client.round_record(round_id)["status"] == "waiting"

        reviewed = client.post(
            f"/rounds/{round_id}/review",
            json={
                "proposal_id": "p1",
                "decision": "approve",
                "reason": "",
                "reviewed_by": "Dana Whitfield",
            },
        )
        assert reviewed.status_code == 200, reviewed.text
        detail = improver_client.round_record(round_id)
        assert detail["status"] == "finished"
        assert detail["version_id"] == 2
        assert not worker.run_lock.locked()


def test_service_refuses_round_start_and_review_while_work_runs(monkeypatch):
    monkeypatch.setattr(
        "agent.rounds.improver_model",
        lambda: ConversationModel(reply=lambda messages: change_call("p1")),
    )
    monkeypatch.setattr(RoundRunner, "baseline", lambda self, _round_id: True)
    with TestClient(service.app) as client:
        round_id = client.post("/rounds").json()["round_id"]
        worker = service.app.state.worker
        assert worker.run_lock.acquire(blocking=False)
        worker.active = "dispatch"
        try:
            refused_start = client.post("/rounds")
            refused_review = client.post(
                f"/rounds/{round_id}/review",
                json={
                    "proposal_id": "p1",
                    "decision": "approve",
                    "reason": "",
                    "reviewed_by": "Dana Whitfield",
                },
            )
        finally:
            worker.active = None
            worker.run_lock.release()
        assert refused_start.status_code == 409
        assert "dispatch" in refused_start.json()["detail"]
        assert refused_review.status_code == 409
        detail = improver_client.round_record(round_id)
        assert detail["proposal"]["status"] == "waiting"
        assert detail["reviews"] == []


def test_restart_preserves_waiting_round_and_resumes_its_thread(monkeypatch):
    def reply(messages):
        tools = tool_messages(messages)
        if tools and "Saved as version" in str(tools[-1].content):
            return AIMessage(content="Done.")
        return change_call("p1")

    monkeypatch.setattr(
        "agent.rounds.improver_model", lambda: ConversationModel(reply=reply)
    )
    monkeypatch.setattr(RoundRunner, "baseline", lambda self, _round_id: True)
    with TestClient(service.app) as client:
        round_id = client.post("/rounds").json()["round_id"]
        assert improver_client.round_record(round_id)["status"] == "waiting"

    with TestClient(service.app) as client:
        assert improver_client.round_record(round_id)["status"] == "waiting"
        response = client.post(
            f"/rounds/{round_id}/review",
            json={
                "proposal_id": "p1",
                "decision": "approve",
                "reason": "",
                "reviewed_by": "Dana Whitfield",
            },
        )
        assert response.status_code == 200, response.text
        detail = improver_client.round_record(round_id)
        assert detail["status"] == "finished"
        assert detail["version_id"] == 2


def test_restart_stops_a_running_round():
    with TestClient(service.app):
        detail = improver_client.create_round()
        round_id = detail["round_id"]
        assert detail["status"] == "running"
    with TestClient(service.app):
        stopped = improver_client.round_record(round_id)
        assert stopped["status"] == "stopped"
        assert "restarted" in stopped["why"]


def test_stop_endpoint_stops_an_open_round():
    with TestClient(service.app) as client:
        detail = improver_client.create_round()
        response = client.post(
            f"/rounds/{detail['round_id']}/stop",
            json={"stopped_by": "Dana Whitfield"},
        )
        assert response.status_code == 200
        assert response.json()["status"] == "stopped"
        assert "Dana Whitfield" in response.json()["why"]


def test_improver_records_model_cost_and_caps_calls_at_30():
    round_id = improver_client.create_round()["round_id"]
    usage = AIMessage(
        content="Done.",
        response_metadata={
            "token_usage": {
                "prompt_tokens": 100,
                "completion_tokens": 20,
                "cost": 0.0007,
            }
        },
    )
    model = ConversationModel(reply=lambda messages: usage)
    graph = build_improver(round_id, llm=model, checkpointer=InMemorySaver())
    graph.invoke(INITIAL_MESSAGE, thread_config(round_id))
    detail = improver_client.round_record(round_id)
    assert detail["cost_breakdown"]["improver"] == pytest.approx(0.0007)

    improver_client.stop(round_id, "Completed the cost check.")
    limited_round = improver_client.create_round()["round_id"]
    counter = 0

    def keep_reading(messages):
        nonlocal counter
        counter += 1
        return ai("read_results", {}, f"read-{counter}")

    limited = ConversationModel(reply=keep_reading)
    graph = build_improver(limited_round, llm=limited, checkpointer=InMemorySaver())
    result = graph.invoke(INITIAL_MESSAGE, thread_config(limited_round))
    assert "__interrupt__" not in result
    assert len(limited.seen) == 30
    assert "limit" in str(result["messages"][-1].content).lower()
