import pytest

from agent import api, graph, main
from agent.model import model
from agent.tests.stubs import call, decision, stub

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
    signed = api.change(CLAIM, "sign-off", handler_id="HND-01")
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
    monkeypatch.setenv("MODEL_NAME", "openrouter/free")
    assert model().model_name == "openrouter/free"
