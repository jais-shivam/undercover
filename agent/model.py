"""The configured OpenRouter chat model."""

import os

from langchain_openai import ChatOpenAI
from pydantic import SecretStr

DEFAULT_MODEL = "openai/gpt-6-luna"


def model(*, output_tokens: int = 1600) -> ChatOpenAI:
    name = os.getenv("MODEL_NAME")
    return ChatOpenAI(
        model=name or DEFAULT_MODEL,
        base_url="https://openrouter.ai/api/v1",
        api_key=SecretStr(os.environ["OPENROUTER_API_KEY"]),
        reasoning_effort=None if name else "low",
        max_completion_tokens=output_tokens,
        timeout=120,
        max_retries=2,
    )
