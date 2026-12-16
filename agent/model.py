"""The configured OpenRouter chat model."""

import os

from langchain_openai import ChatOpenAI
from pydantic import SecretStr

DEFAULT_MODEL = "openai/gpt-6-luna"
FREE_MODEL = "openrouter/free"


def resolve(name: str | None = None, reasoning_effort: str | None = None):
    """Resolve the model and effort for a run, the CLI or the environment."""
    configured = name or os.getenv("MODEL_NAME")
    resolved_name = configured or DEFAULT_MODEL
    if reasoning_effort is None:
        reasoning_effort = "low" if resolved_name == DEFAULT_MODEL else "none"
    return resolved_name, reasoning_effort


def model(
    *,
    name: str | None = None,
    reasoning_effort: str | None = None,
    output_tokens: int = 1600,
    timeout: int = 120,
) -> ChatOpenAI:
    resolved_name, resolved_effort = resolve(name, reasoning_effort)
    return ChatOpenAI(
        model=resolved_name,
        base_url="https://openrouter.ai/api/v1",
        api_key=SecretStr(os.environ["OPENROUTER_API_KEY"]),
        reasoning_effort=resolved_effort,
        max_completion_tokens=output_tokens,
        timeout=timeout,
        max_retries=2,
    )


def improver_model() -> ChatOpenAI:
    """Resolve the improver model: Luna at medium, or the free route when set."""
    configured = os.getenv("MODEL_NAME")
    if configured:
        resolved_name, resolved_effort = resolve(configured)
        return model(
            name=resolved_name,
            reasoning_effort=resolved_effort,
            output_tokens=2400,
            timeout=300,
        )
    return model(
        name=DEFAULT_MODEL,
        reasoning_effort="medium",
        output_tokens=2400,
        timeout=300,
    )
