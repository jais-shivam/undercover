from contextlib import nullcontext
from unittest.mock import Mock

from langchain_core.callbacks import BaseCallbackHandler

from agent import api, main, tracing
from agent.tests.stubs import call, decision, stub


class Recorder(BaseCallbackHandler):
    def __init__(self):
        self.sessions = []
        self.tags = []
        self.tools = []
        self.model_calls = 0

    def on_chain_start(
        self, serialized, inputs, *, parent_run_id=None, metadata=None, **kwargs
    ):
        if parent_run_id is None and metadata is not None:
            self.sessions.append(metadata["langfuse_session_id"])
            self.tags.append(metadata.get("langfuse_tags"))

    def on_tool_start(self, serialized, input_str, **kwargs):
        self.tools.append(serialized["name"])

    def on_chat_model_start(self, serialized, messages, **kwargs):
        self.model_calls += 1


def test_traces_on_start_and_resume(monkeypatch):
    recorder = Recorder()
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "stub")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "stub")
    monkeypatch.setattr(tracing, "CallbackHandler", lambda: recorder)
    monkeypatch.setattr(tracing, "propagate_attributes", lambda **kwargs: nullcontext())
    monkeypatch.setattr(tracing, "get_client", Mock())
    calc = call(
        "calculate_payout",
        policy_id="POL-2001",
        benefit="passport",
        lines=[],
        paid_by_others=0,
    )
    main.run("CLM-1001", "one", stub(calc, decision()))
    api.request("POST", "claims/CLM-1001/sign-off", {})
    main.run("CLM-1001", "one", stub())
    main.run("CLM-1002", "two", stub(decision(0, "decline")))
    assert recorder.sessions == ["CLM-1001/one", "CLM-1001/one", "CLM-1002/two"]
    assert recorder.tools == ["calculate_payout"]
    assert recorder.model_calls == 3


def test_trace_keeps_claim_session_and_adds_run_tag(monkeypatch):
    recorder = Recorder()
    attributes = {}

    def propagate(**kwargs):
        attributes.update(kwargs)
        return nullcontext()

    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "stub")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "stub")
    monkeypatch.setattr(tracing, "CallbackHandler", lambda: recorder)
    monkeypatch.setattr(tracing, "propagate_attributes", propagate)
    monkeypatch.setattr(tracing, "get_client", Mock())
    main.run(
        "CLM-1001",
        "one",
        stub(decision(0, "refer")),
        context=main.RunContext(run_id="run-123"),
    )
    assert recorder.sessions == ["CLM-1001/one"]
    assert recorder.tags == [["run-123"]]
    assert attributes["tags"] == ["run-123"]


def test_round_evaluation_claim_is_tagged_with_round_and_run(monkeypatch):
    recorder = Recorder()
    attributes = {}

    def propagate(**kwargs):
        attributes.update(kwargs)
        return nullcontext()

    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "stub")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "stub")
    monkeypatch.setattr(tracing, "CallbackHandler", lambda: recorder)
    monkeypatch.setattr(tracing, "propagate_attributes", propagate)
    monkeypatch.setattr(tracing, "get_client", Mock())
    main.run(
        "CLM-1001",
        "round-thread",
        stub(decision(0, "refer")),
        context=main.RunContext(run_id="run-123", round_id="round-456"),
    )
    assert recorder.sessions == ["CLM-1001/round-thread"]
    assert recorder.tags == [["run-123", "round-456"]]
    assert attributes == {
        "session_id": "CLM-1001/round-thread",
        "tags": ["run-123", "round-456"],
    }


def test_improver_work_uses_one_round_session(monkeypatch):
    attributes = {}

    def propagate(**kwargs):
        attributes.update(kwargs)
        return nullcontext()

    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "stub")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "stub")
    monkeypatch.setattr(tracing, "CallbackHandler", Recorder)
    monkeypatch.setattr(tracing, "propagate_attributes", propagate)
    monkeypatch.setattr(tracing, "get_client", Mock())
    with tracing.improver_trace("round-456") as config:
        assert config.get("metadata") == {
            "langfuse_session_id": "round/round-456",
            "langfuse_tags": ["round-456"],
        }
    assert attributes == {
        "session_id": "round/round-456",
        "tags": ["round-456"],
    }
