from contextlib import nullcontext
from unittest.mock import Mock

from fastapi.testclient import TestClient
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage

from agent import api, main, tracing
from agent.tests.test_agent import StubModel
from backend.main import app


class Recorder(BaseCallbackHandler):
    def __init__(self):
        self.sessions = set()
        self.tool_calls = []
        self.model_calls = 0

    def on_tool_start(self, serialized, input_str, **kwargs):
        self.tool_calls.append(serialized["name"])
        self.sessions.add(kwargs["metadata"]["langfuse_session_id"])

    def on_chat_model_start(self, serialized, messages, **kwargs):
        self.model_calls += 1


def test_tool_and_session(monkeypatch):
    recorder = Recorder()
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "stub")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "stub")
    monkeypatch.setattr(tracing, "CallbackHandler", lambda: recorder)
    monkeypatch.setattr(tracing, "propagate_attributes", lambda **kwargs: nullcontext())
    monkeypatch.setattr(tracing, "get_client", Mock())
    monkeypatch.setattr(api, "backend", lambda: TestClient(app))
    for thread in ["one", "one", "two"]:
        args = dict(
            policy_id="POL-2007", benefit="passport", lines=[], paid_by_others=0
        )
        replies = [
            AIMessage(
                content="",
                tool_calls=[{"name": "calculate_payout", "args": args, "id": "calc"}],
            ),
            AIMessage(content="Calculated"),
        ]
        assert (
            main.run("CLM-1001", thread, StubModel(messages=iter(replies)))
            == "Calculated"
        )
    assert recorder.tool_calls == ["calculate_payout"] * 3
    assert recorder.model_calls == 6
    assert recorder.sessions == {"CLM-1001/one", "CLM-1001/two"}
