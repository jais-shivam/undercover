import json

import requests
from pydantic import SecretStr
from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.utils.function_calling import convert_to_openai_tool


def _message_to_api_dict(message: BaseMessage) -> dict:
    role = {"human": "user", "ai": "assistant"}.get(message.type, message.type)
    payload = {"role": role, "content": message.content}

    if isinstance(message, AIMessage) and message.tool_calls:
        payload["tool_calls"] = [
            {
                "id": call["id"],
                "type": "function",
                "function": {
                    "name": call["name"],
                    "arguments": json.dumps(call["args"]),
                },
            }
            for call in message.tool_calls
        ]
    elif isinstance(message, ToolMessage):
        payload["tool_call_id"] = message.tool_call_id
        if message.name:
            payload["name"] = message.name

    return payload


class AgentRouterChatModel(BaseChatModel):
    model_name: str
    api_key: SecretStr
    base_url: str
    timeout: int = 120
    reasoning_effort: str = "none"

    @property
    def _llm_type(self) -> str:
        return "agentrouter-chat"

    def bind_tools(self, tools, *, tool_choice=None, **kwargs):
        bound_kwargs = {
            "tools": [convert_to_openai_tool(item) for item in tools],
            **kwargs,
        }
        if tool_choice is not None:
            bound_kwargs["tool_choice"] = tool_choice
        return self.bind(**bound_kwargs)

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs,
    ) -> ChatResult:
        payload = {
            "model": self.model_name,
            "messages": [_message_to_api_dict(message) for message in messages],
            "reasoning_effort": self.reasoning_effort,
            **kwargs,
        }
        if stop:
            payload["stop"] = stop

        response = requests.post(
            f"{self.base_url.rstrip('/')}/chat/completions",
            headers={
                "Authorization": f"Bearer {self.api_key.get_secret_value()}",
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=self.timeout,
        )
        response.raise_for_status()
        result = response.json()
        answer = result["choices"][0]["message"]
        tool_calls = []
        for call in answer.get("tool_calls", []):
            arguments = call["function"]["arguments"]
            if isinstance(arguments, str):
                arguments = json.loads(arguments)
            tool_calls.append(
                {
                    "name": call["function"]["name"],
                    "args": arguments,
                    "id": call["id"],
                    "type": "tool_call",
                }
            )

        message = AIMessage(
            content=answer.get("content") or "",
            tool_calls=tool_calls,
        )
        return ChatResult(
            generations=[ChatGeneration(message=message)],
            llm_output={
                "model_name": self.model_name,
                "token_usage": result.get("usage", {}),
            },
        )
