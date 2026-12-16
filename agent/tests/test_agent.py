from datetime import datetime

import httpx2 as httpx
import pytest
from langchain_core.exceptions import ModelRateLimitError, ModelTimeoutError
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableConfig
from openai import APITimeoutError, RateLimitError
from sqlalchemy import func, select

from agent import api, graph, main
from agent.model import model
from agent.tests.stubs import ScriptedModel, call, decision, stub
from backend import database as db
from backend.database import checkpoints

CLAIM = "CLM-1001"


@pytest.mark.parametrize(
    ("outcome", "amount"), [("approve", 1000), ("decline", 0), ("refer", 0)]
)
def test_terminal_routes(outcome, amount):
    result = main.run(CLAIM, "one", stub(decision(amount, outcome)))
    assert result["status"] == "decided"
    assert result["decision"]["outcome"] == outcome
    if outcome == "approve":
        assert result["payment"]["amount"] == amount
    else:
        assert result["payment"] is None


def test_hold_and_resume():
    result = main.run(CLAIM, "one", stub(decision()))
    assert result["status"] == "waiting_for_sign_off"
    assert result["payment"] is None
    assert main.run(CLAIM, "other", stub())["thread_id"] == "one"
    signed = api.request("POST", f"claims/{CLAIM}/sign-off", {})
    paid = main.run(CLAIM, "one", stub())
    assert paid["payment"]["sign_off"] == signed["sign_off"]
    assert main.run(CLAIM, "one", stub())["payment"] == paid["payment"]
    assert paid["attempts"] == 1


def test_refusals_reach_model():
    bad_policy = call(
        "calculate_payout",
        policy_id="missing",
        benefit="baggage",
        lines=[],
        paid_by_others=0,
    )
    result = main.run(
        CLAIM, "one", stub(bad_policy, decision(20, "decline"), decision(0, "refer"))
    )
    assert result["decision"]["outcome"] == "refer"
    assert sum("Request refused" in step["message"] for step in result["steps"]) == 2


def test_model_limit_across_restart(monkeypatch):
    original = graph.call_model

    def stop(state, config, *, llm):
        if state["calls"] == 29:
            raise KeyboardInterrupt
        return original(state, config, llm=llm)

    monkeypatch.setattr(graph, "call_model", stop)
    wrong = call("other_tool")
    with pytest.raises(KeyboardInterrupt):
        main.run(CLAIM, "one", stub(*(call("other_tool") for _ in range(29))))
    monkeypatch.setattr(graph, "call_model", original)
    with pytest.raises(RuntimeError, match="30-model-call"):
        main.run(CLAIM, "one", stub(wrong))
    assert sum("model call" in s["message"] for s in api.claim(CLAIM)["steps"]) == 30


def test_model_name(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "stub")
    monkeypatch.delenv("MODEL_NAME", raising=False)
    assert model().model_name == "openai/gpt-6-luna"
    assert model().reasoning_effort == "low"
    assert model().max_tokens == 1600
    assert model(output_tokens=256).max_tokens == 256
    monkeypatch.setenv("MODEL_NAME", "openrouter/free")
    assert model().model_name == "openrouter/free"
    assert model().reasoning_effort == "none"


def test_model_usage_cost_is_stored(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "stub")
    reply = decision(0, "refer")
    reply.response_metadata = {
        "token_usage": {
            "prompt_tokens": 120,
            "completion_tokens": 30,
            "cost": 0.0042,
        }
    }
    main.run(CLAIM, "one", stub(reply))
    with db.transaction() as conn:
        row = conn.execute(select(db.model_calls)).mappings().one()
    assert row["input_tokens"] == 120
    assert row["output_tokens"] == 30
    assert row["cost"] == pytest.approx(0.0042)
    assert row["run_id"] is None
    assert row["model"] == "openai/gpt-6-luna"


def test_work_time_excludes_the_sign_off_wait():
    main.run(CLAIM, "one", stub(decision()))
    api.request("POST", f"claims/{CLAIM}/sign-off", {})
    with db.transaction() as conn:
        assert conn.scalar(select(func.count()).select_from(db.claim_work)) == 1
    main.run(CLAIM, "one", stub())
    with db.transaction() as conn:
        rows = conn.execute(
            select(db.claim_work).order_by(db.claim_work.c.id)
        ).mappings()
        rows = list(rows)
    assert len(rows) == 2
    assert all(row["seconds"] and row["seconds"] >= 0 for row in rows)
    paused = datetime.fromisoformat(rows[1]["started_at"]) - datetime.fromisoformat(
        rows[0]["finished_at"]
    )
    assert paused.total_seconds() > 0


def test_failed_invocation_records_work_time():
    def broken(config):
        raise ValueError("bad response")

    with pytest.raises(ValueError, match="bad response"):
        main.run(CLAIM, "one", ScriptedModel(reply=broken))
    with db.transaction() as conn:
        row = conn.execute(select(db.claim_work)).mappings().one()
    assert row["seconds"] is not None


def test_provider_rate_limit_and_timeout_become_model_errors():
    request = httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions")
    limited = RateLimitError(
        "rate limited", response=httpx.Response(429, request=request), body=None
    )
    timed_out = APITimeoutError(request=request)

    with pytest.raises(ModelRateLimitError):
        main.run(CLAIM, "one", ScriptedModel(reply=lambda config: raise_error(limited)))
    with pytest.raises(ModelTimeoutError):
        main.run(
            CLAIM, "two", ScriptedModel(reply=lambda config: raise_error(timed_out))
        )


def raise_error(error):
    raise error


def test_crash_after_last_call_was_reserved():
    api.change(CLAIM, "attempt", thread_id="one")
    for _ in range(30):
        api.change(CLAIM, "model-calls", thread_id="one")
    with pytest.raises(api.Refused, match="30-model-call"):
        main.run(CLAIM, "one", stub())
    assert (
        len([s for s in api.claim(CLAIM)["steps"] if "model call" in s["message"]])
        == 30
    )


def test_malformed_tool_call_is_not_replayed_to_the_provider():
    bad = AIMessage(
        content="",
        additional_kwargs={
            "tool_calls": [
                {
                    "id": "partial",
                    "type": "function",
                    "function": {"name": "calculate_payout", "arguments": '{"lines":['},
                }
            ]
        },
    )
    assert bad.invalid_tool_calls
    with checkpoints() as saver:
        result = main.run(CLAIM, "one", stub(bad, decision(0, "refer")), saver=saver)
        config: RunnableConfig = {"configurable": {"thread_id": "one"}}
        messages = graph.build_graph(None, saver).get_state(config).values["messages"]
    assert result["status"] == "decided"
    assert any("invalid JSON" in step["message"] for step in result["steps"])
    for reply in (msg for msg in messages if isinstance(msg, AIMessage)):
        assert not reply.invalid_tool_calls
        assert "partial" not in str(reply.additional_kwargs)


def test_claim_client_has_no_score_or_round_operations():
    names = {name for name in dir(api) if not name.startswith("_")}
    forbidden = {
        "overview",
        "round_record",
        "round_view",
        "budget",
        "create_round",
        "review",
        "verdict",
        "stop",
        "scores",
        "answer_key",
    }
    assert names.isdisjoint(forbidden)
