from contextlib import nullcontext
from unittest.mock import Mock

from langchain_core.callbacks import BaseCallbackHandler

from agent import api, main, tracing
from agent.tests.stubs import call, decision, stub


class Recorder(BaseCallbackHandler):
    def __init__(self):
        self.sessions = []
        self.tools = []
        self.model_calls = 0

    def on_chain_start(
        self, serialized, inputs, *, parent_run_id=None, metadata=None, **kwargs
    ):
        if parent_run_id is None and metadata is not None:
            self.sessions.append(metadata["langfuse_session_id"])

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
    api.change("CLM-1001", "sign-off", handler_id="HND-01")
    main.run("CLM-1001", "one", stub())
    main.run("CLM-1002", "two", stub(decision(0, "decline")))
    assert recorder.sessions == ["CLM-1001/one", "CLM-1001/one", "CLM-1002/two"]
    assert recorder.tools == ["calculate_payout"]
    assert recorder.model_calls == 3
