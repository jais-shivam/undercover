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
    claim_id: str, thread_id: str, run_id: str | None = None
) -> Iterator[RunnableConfig]:
    session_id = f"{claim_id}/{thread_id}"
    metadata: dict[str, Any] = {"langfuse_session_id": session_id}
    if run_id:
        metadata["langfuse_tags"] = [run_id]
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
    with propagate_attributes(session_id=session_id, tags=[run_id] if run_id else None):
        try:
            yield config
        finally:
            get_client().flush()
