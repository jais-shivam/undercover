from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage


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
