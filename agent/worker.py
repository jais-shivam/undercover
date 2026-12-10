"""Run the queue in order and serialize starts and resumes for each claim."""

from collections import defaultdict
from threading import Lock
from uuid import uuid4

from langchain.agents import create_agent
from langchain.agents.middleware import wrap_model_call
from langchain_core.language_models import BaseChatModel
from langchain_core.tools import tool
from langgraph.checkpoint.base import BaseCheckpointSaver

from agent import api
from agent.main import continue_claim, run
from agent.model import model


@wrap_model_call
def dispatch(request, handler):
    return handler(request.override(tool_choice="work_queue"))


class Worker:
    def __init__(
        self,
        saver: BaseCheckpointSaver,
        llm: BaseChatModel | None = None,
        queue_llm: BaseChatModel | None = None,
    ):
        self.saver = saver
        self.llm = llm
        self.queue_llm = queue_llm
        self.claim_locks = defaultdict(Lock)
        self.queue_lock = Lock()

    def work(self, claim_id: str, *, signed_only: bool = False) -> dict:
        with self.claim_locks[claim_id]:
            row = api.claim(claim_id)
            if signed_only and (not row["sign_off"] or row["payment"]):
                return row
            thread = row["thread_id"] or uuid4().hex
            try:
                if row["thread_id"] and row["status"] != "waiting":
                    return continue_claim(row, self.llm, self.saver)
                return run(claim_id, thread, self.llm, saver=self.saver)
            except Exception as exc:
                message = f"Execution failed ({type(exc).__name__})."
                failed = api.change(
                    claim_id, "failure", thread_id=thread, message=message
                )
                return {**failed, "error": message}

    def recover(self, excluded: list[str]) -> None:
        for row in api.request("GET", "claims"):
            if row["status"] == "in_progress" and row["claim_id"] not in excluded:
                self.work(row["claim_id"])

    def finish_batch(self, batch: dict) -> dict:
        errors = {}
        work = batch["work"]
        remainder = work[batch["cursor"] :]
        recovered = {}
        for row in api.request("GET", "claims"):
            claim_id = row["claim_id"]
            active = claim_id in work and row["status"] == "in_progress"
            already_started = claim_id in remainder and row["status"] != "waiting"
            if active or already_started:
                recovered[claim_id] = self.work(claim_id)

        def acknowledge(claim_id: str, row: dict) -> None:
            if "error" in row:
                errors[claim_id] = row["error"]
            api.request(
                "POST", f"runs/{batch['run_id']}/advance", {"claim_id": claim_id}
            )

        while remainder and remainder[0] in recovered:
            claim_id = remainder.pop(0)
            acknowledge(claim_id, recovered.pop(claim_id))
        if not remainder:
            return {"run_id": batch["run_id"], "claims": work, "errors": errors}

        @tool(return_direct=True)
        def work_queue() -> str:
            """Work the remaining claims in the saved queue order."""
            for claim_id in remainder:
                acknowledge(claim_id, recovered.get(claim_id) or self.work(claim_id))
            return "Queue run finished."

        agent = create_agent(
            self.queue_llm or model(output_tokens=256),
            tools=[work_queue],
            middleware=[dispatch],
            system_prompt="Start the saved claims queue by calling work_queue once.",
        )
        agent.invoke(
            {"messages": [{"role": "user", "content": "Work the saved queue."}]}
        )
        current = api.request("GET", "runs/current")
        if current["cursor"] != len(work):
            raise RuntimeError("Queue agent stopped before finishing its saved batch")
        return {"run_id": batch["run_id"], "claims": work, "errors": errors}

    def resume_queue(self) -> dict | None:
        batch = api.request("GET", "runs/current")
        if batch["cursor"] == len(batch["work"]):
            return None
        self.recover(batch["work"])
        return self.finish_batch(batch)

    def queue(self, limit: int) -> dict:
        with self.queue_lock:
            return self.resume_queue() or self.finish_batch(
                api.request("POST", "runs/queue", {"limit": limit})
            )

    def single(self, claim_id: str) -> dict:
        with self.queue_lock:
            self.resume_queue()
            self.recover([claim_id])
            return self.work(claim_id)
