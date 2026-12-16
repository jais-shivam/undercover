"""Trace each execution of a claim in its persistent Langfuse session."""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from langchain_core.runnables import RunnableConfig
from langfuse import get_client, propagate_attributes
from langfuse.langchain import CallbackHandler


@contextmanager
def claim_trace(
    claim_id: str,
    thread_id: str,
    run_id: str | None = None,
    round_id: str | None = None,
) -> Iterator[RunnableConfig]:
    session_id = f"{claim_id}/{thread_id}"
    metadata: dict[str, Any] = {"langfuse_session_id": session_id}
    tags = [value for value in (run_id, round_id) if value]
    if tags:
        metadata["langfuse_tags"] = tags
    config: RunnableConfig = {
        "configurable": {"thread_id": thread_id},
        "metadata": metadata,
        "run_name": claim_id,
        "recursion_limit": 150,
    }
    if not (os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY")):
        yield config
        return
    config["callbacks"] = [CallbackHandler()]
    with propagate_attributes(session_id=session_id, tags=tags or None):
        try:
            yield config
        finally:
            get_client().flush()


@contextmanager
def improver_trace(round_id: str) -> Iterator[RunnableConfig]:
    session_id = f"round/{round_id}"
    config: RunnableConfig = {
        "configurable": {"thread_id": round_id},
        "metadata": {
            "langfuse_session_id": session_id,
            "langfuse_tags": [round_id],
        },
        "run_name": f"Improver {round_id}",
        "recursion_limit": 100,
    }
    if not (os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY")):
        yield config
        return
    config["callbacks"] = [CallbackHandler()]
    with propagate_attributes(session_id=session_id, tags=[round_id]):
        try:
            yield config
        finally:
            get_client().flush()
