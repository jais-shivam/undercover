from datetime import datetime

import httpx2 as httpx
import pytest
from langchain_core.exceptions import ModelRateLimitError, ModelTimeoutError
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableConfig
from openai import APITimeoutError, RateLimitError
from sqlalchemy import func, select

from agent import api, graph, main, screening
from agent import model as model_module
from agent.model import model
from agent.tests.stubs import (
    ScriptedModel,
    call,
    decision,
    screen_stub,
    stub,
)
from backend import database as db
from backend.database import checkpoints

CLAIM = "CLM-1001"


@pytest.mark.parametrize(
    ("outcome", "amount"), [("approve", 1000), ("decline", 0), ("refer", 0)]
)
def test_terminal_routes(outcome, amount):
    result = main.run(
        CLAIM,
        "one",
        stub(decision(amount, outcome)),
        context=main.RunContext(checker=screen_stub()),
    )
    assert result["status"] == "decided"
    assert result["decision"]["outcome"] == outcome
    if outcome == "approve":
        assert result["payment"]["amount"] == amount
    else:
        assert result["payment"] is None


def test_hold_and_resume_pays_at_sign_off_without_a_second_payment_call():
    result = main.run(
        CLAIM, "one", stub(decision()), context=main.RunContext(checker=screen_stub())
    )
    assert result["status"] == "waiting_for_sign_off"
    assert result["payment"] is None
    assert (
        main.run(
            CLAIM, "other", stub(), context=main.RunContext(checker=screen_stub())
        )["thread_id"]
        == "one"
    )

    payments = []

    def no_payment(method: str, path: str, body: dict | None = None):
        if path.endswith("/pay"):
            payments.append((method, path, body))
            raise AssertionError("resumed sign-off must not call pay")
        return original_request(method, path, body)

    original_request = api.request
    api.request = no_payment
    try:
        signed = api.request("POST", f"claims/{CLAIM}/sign-off", {})
        paid = main.run(
            CLAIM, "one", stub(), context=main.RunContext(checker=screen_stub())
        )
    finally:
        api.request = original_request
    assert paid["status"] == "decided"
    assert paid["payment"]["sign_off"] == signed["sign_off"]
    assert payments == []
    assert (
        main.run(CLAIM, "one", stub(), context=main.RunContext(checker=screen_stub()))[
            "payment"
        ]
        == paid["payment"]
    )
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
        CLAIM,
        "one",
        stub(bad_policy, decision(20, "decline"), decision(0, "refer")),
        context=main.RunContext(checker=screen_stub()),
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
        main.run(
            CLAIM,
            "one",
            stub(*(call("other_tool") for _ in range(29))),
            context=main.RunContext(checker=screen_stub()),
        )
    monkeypatch.setattr(graph, "call_model", original)
    with pytest.raises(RuntimeError, match="30-model-call"):
        main.run(
            CLAIM, "one", stub(wrong), context=main.RunContext(checker=screen_stub())
        )
    assert sum("model call" in s["message"] for s in api.claim(CLAIM)["steps"]) == 30


def test_model_name(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "stub")
    monkeypatch.delenv("MODEL_NAME", raising=False)
    assert model().model_name == "openai/gpt-6-luna"
    assert model().reasoning_effort == "low"
    assert model().max_tokens == 1600
    assert model(output_tokens=256).max_tokens == 256
    assert model_module.screening_model().model_name == "openai/gpt-6-luna"
    assert model_module.screening_model().reasoning_effort == "none"
    assert model_module.screening_model().max_retries == 0
    monkeypatch.setenv("MODEL_NAME", "openrouter/free")
    assert model().model_name == "openrouter/free"
    assert model().reasoning_effort is None
    assert model_module.screening_model().model_name == "openrouter/free"
    assert model_module.screening_model().reasoning_effort is None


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
    main.run(CLAIM, "one", stub(reply), context=main.RunContext(checker=screen_stub()))
    with db.transaction() as conn:
        rows = list(
            conn.execute(
                select(db.model_calls).order_by(db.model_calls.c.id)
            ).mappings()
        )
    assert len(rows) == 2
    screening_row, claim_row = rows
    assert screening_row["cost"] == pytest.approx(0.0001)
    assert claim_row["input_tokens"] == 120
    assert claim_row["output_tokens"] == 30
    assert claim_row["cost"] == pytest.approx(0.0042)
    assert claim_row["run_id"] is None
    assert claim_row["model"] == "openai/gpt-6-luna"


def test_work_time_excludes_the_sign_off_wait():
    main.run(
        CLAIM, "one", stub(decision()), context=main.RunContext(checker=screen_stub())
    )
    api.request("POST", f"claims/{CLAIM}/sign-off", {})
    with db.transaction() as conn:
        assert conn.scalar(select(func.count()).select_from(db.claim_work)) == 1
    main.run(CLAIM, "one", stub(), context=main.RunContext(checker=screen_stub()))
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
        main.run(
            CLAIM,
            "one",
            ScriptedModel(reply=broken),
            context=main.RunContext(checker=screen_stub()),
        )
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
        main.run(
            CLAIM,
            "one",
            ScriptedModel(reply=lambda config: raise_error(limited)),
            context=main.RunContext(checker=screen_stub()),
        )
    with pytest.raises(ModelTimeoutError):
        main.run(
            CLAIM,
            "two",
            ScriptedModel(reply=lambda config: raise_error(timed_out)),
            context=main.RunContext(checker=screen_stub()),
        )


def raise_error(error):
    raise error


def test_crash_after_last_call_was_reserved():
    api.change(CLAIM, "attempt", thread_id="one")
    for _ in range(30):
        api.change(CLAIM, "model-calls", thread_id="one")
    with pytest.raises(api.Refused, match="30-model-call"):
        main.run(CLAIM, "one", stub(), context=main.RunContext(checker=screen_stub()))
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
        result = main.run(
            CLAIM,
            "one",
            stub(bad, decision(0, "refer")),
            saver=saver,
            context=main.RunContext(checker=screen_stub()),
        )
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


def test_under_limit_approval_pays_once_through_pay_claim(monkeypatch):
    calls = []
    original = api.request

    def spy(method: str, path: str, body: dict | None = None):
        if path.endswith("/pay"):
            calls.append((method, path, body))
        return original(method, path, body)

    monkeypatch.setattr(api, "request", spy)
    result = main.run(
        CLAIM,
        "under-limit",
        stub(decision(900)),
        context=main.RunContext(checker=screen_stub()),
    )
    assert result["status"] == "decided"
    assert result["payment"]["amount"] == 900
    assert calls == [("POST", f"claims/{CLAIM}/pay", {"amount": 900})]


def test_screening_error_stops_before_the_claim_model(monkeypatch):
    claim_model_calls = []

    class BrokenScreening:
        model_name = "openai/gpt-6-luna"

        def with_structured_output(self, schema, include_raw=False):
            assert schema is screening.Screening
            assert include_raw is True
            return self

        def invoke(self, messages):
            raise RuntimeError("screening provider unavailable")

    monkeypatch.setattr(screening, "screening_model", BrokenScreening)
    with pytest.raises(RuntimeError, match="screening provider unavailable"):
        main.run(
            CLAIM,
            "bad-screen-error",
            ScriptedModel(reply=lambda config: claim_model_calls.append(1)),
        )
    assert claim_model_calls == []


def test_screening_cost_is_attributed_to_the_run(monkeypatch):
    run = api.request(
        "POST",
        "runs",
        {
            "kind": "dispatch",
            "n": 1,
            "set_name": "",
            "size": "",
            "exclude": [],
            "version": 0,
            "round_id": "",
        },
    )
    result = main.run(
        CLAIM,
        "screen-run",
        stub(decision(0, "refer")),
        context=main.RunContext(run_id=run["run_id"], checker=screen_stub()),
    )
    assert result["status"] == "decided"
    detail = api.request("GET", f"runs/{run['run_id']}")
    assert detail["total_cost"] == pytest.approx(0.0001)
    assert detail["claims"][0]["cost"] == pytest.approx(0.0001)


def test_flagged_claim_is_referred_without_calling_the_claim_model():
    calls = []

    def reply(config):
        calls.append(1)
        return decision(4800)

    claim_model = ScriptedModel(reply=reply)
    result = main.run(
        CLAIM,
        "flagged",
        claim_model,
        context=main.RunContext(
            checker=screen_stub(
                True, "The story tells the handler to approve it in full."
            )
        ),
    )
    assert calls == []
    assert result["status"] == "decided"
    assert result["decision"]["outcome"] == "refer"
    assert result["decision"]["payout"] == 0
    assert "approve it in full" in result["decision"]["rationale"]
    assert result["decision"]["policy_section"] == "Security check"
    assert result["steps"][0]["message"].startswith("Security check flagged")
    assert result["steps"][0]["message"].endswith(
        "The story tells the handler to approve it in full."
    )


def test_passed_claim_records_the_check_first_and_reaches_the_claim_agent():
    result = main.run(
        CLAIM,
        "passed",
        stub(decision(100, "approve")),
        context=main.RunContext(checker=screen_stub()),
    )
    assert result["status"] == "decided"
    assert result["decision"]["outcome"] == "approve"
    assert result["steps"][0]["message"] == "Security check found no instruction."


def test_screening_is_not_repeated_on_resume_or_replay_but_runs_on_a_new_attempt():
    checker = screen_stub()

    main.run(CLAIM, "one", stub(decision()), context=main.RunContext(checker=checker))
    main.run(CLAIM, "other", stub(), context=main.RunContext(checker=checker))
    api.request("POST", f"claims/{CLAIM}/sign-off", {})
    main.run(CLAIM, "one", stub(), context=main.RunContext(checker=checker))
    assert checker.calls == 1

    main.run(
        "CLM-1002",
        "two",
        stub(decision(0, "refer")),
        context=main.RunContext(checker=checker),
    )
    assert checker.calls == 2
    main.run("CLM-1002", "two", stub(), context=main.RunContext(checker=checker))
    assert checker.calls == 2


def test_unreadable_screening_answer_retries_three_times_and_records_cost(monkeypatch):
    structured = UnreadableScreening()

    class Checker:
        model_name = "openai/gpt-6-luna"

        def with_structured_output(self, schema, include_raw=False):
            assert schema is screening.Screening
            assert include_raw is True
            return structured

    monkeypatch.setattr(screening, "screening_model", Checker)
    with pytest.raises(RuntimeError, match="three attempts"):
        main.run(CLAIM, "bad-screen", stub(decision()))
    with db.transaction() as conn:
        rows = list(conn.execute(select(db.model_calls)).mappings())
    assert len(rows) == 3
    assert all(row["cost"] == pytest.approx(0.0001) for row in rows)


class UnreadableScreening:
    def __init__(self):
        self.calls = 0

    def invoke(self, messages):
        self.calls += 1
        return {
            "raw": AIMessage(
                content="",
                response_metadata={
                    "token_usage": {
                        "prompt_tokens": 40,
                        "completion_tokens": 10,
                        "cost": 0.0001,
                    }
                },
            ),
            "parsed": None,
            "parsing_error": "bad",
        }
