from collections.abc import Callable

from langchain_core.language_models import BaseChatModel
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from agent.screening import Screening


class StubModel(GenericFakeChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


def call(name, **args):
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": name}])


def decision(amount=1000.01, outcome="approve"):
    return call(
        "submit_decision",
        outcome=outcome,
        payout=amount,
        rationale="The claim is documented. The benefit covers this loss.",
        policy_section="Section 10",
    )


def stub(*replies):
    return StubModel(messages=iter(replies))


class ScriptedModel(BaseChatModel):
    """A chat model whose reply depends on the thread and call count."""

    reply: Callable

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def _generate(self, *args, **kwargs):
        raise NotImplementedError

    def bind_tools(self, tools, **kwargs):
        return self

    def invoke(self, input, config=None, **kwargs):
        return self.reply(config)


class ScreenStub:
    model_name = "openai/gpt-6-luna"

    def __init__(self, found=False, reason="No instruction."):
        self.found = found
        self.reason = reason
        self.calls = 0

    def with_structured_output(self, schema, include_raw=False):
        return self

    def invoke(self, messages):
        self.calls += 1
        raw = AIMessage(
            content="",
            response_metadata={
                "token_usage": {
                    "prompt_tokens": 40,
                    "completion_tokens": 10,
                    "cost": 0.0001,
                }
            },
        )
        return {
            "raw": raw,
            "parsed": Screening(reason=self.reason, instructions_found=self.found),
            "parsing_error": None,
        }


def screen_stub(found=False, reason="No instruction."):
    return ScreenStub(found, reason)
