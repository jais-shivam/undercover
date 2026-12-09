"""Trace each execution of a claim in its persistent Langfuse session."""

import os
from collections.abc import Iterator
from contextlib import contextmanager

from langchain_core.runnables import RunnableConfig
from langfuse import get_client, propagate_attributes
from langfuse.langchain import CallbackHandler


@contextmanager
def claim_trace(claim_id: str, thread_id: str) -> Iterator[RunnableConfig]:
    session_id = f"{claim_id}/{thread_id}"
    config: RunnableConfig = {
        "configurable": {"thread_id": thread_id},
        "metadata": {"langfuse_session_id": session_id},
        "run_name": claim_id,
        "recursion_limit": 150,
    }
    if not (os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY")):
        yield config
        return
    config["callbacks"] = [CallbackHandler()]
    with propagate_attributes(session_id=session_id):
        try:
            yield config
        finally:
            get_client().flush()
