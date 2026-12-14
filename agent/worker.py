"""Work one claim or a dispatched swarm of claims."""

from collections import defaultdict
from threading import Lock
from uuid import uuid4

from langchain_core.exceptions import ModelRateLimitError, ModelTimeoutError
from langchain_core.language_models import BaseChatModel
from langgraph.checkpoint.base import BaseCheckpointSaver

from agent import api
from agent.dispatcher import dispatch as run_dispatcher
from agent.main import RunContext, continue_claim, run
from agent.model import model, resolve

MODEL_ERRORS = (ModelRateLimitError, ModelTimeoutError)


class Worker:
    """Share checkpoint connections while serializing work on each claim."""

    def __init__(
        self,
        saver: BaseCheckpointSaver | None = None,
        llm: BaseChatModel | None = None,
        *,
        saver_factory=None,
        llm_factory=None,
    ):
        self.saver = saver
        self.llm = llm
        self.saver_factory = saver_factory or (lambda: saver)
        self.llm_factory = llm_factory or model
        self.claim_locks = defaultdict(Lock)
        self.run_lock = Lock()
        self.resuming: set[str] = set()

    def work(
        self,
        claim_id: str,
        *,
        run_id: str | None = None,
        llm: BaseChatModel | None = None,
        model_name: str | None = None,
        signed_only: bool = False,
    ) -> dict:
        """Continue or start one claim and record failures other than model waits."""
        with self.claim_locks[claim_id]:
            row = api.claim(claim_id)
            if row["status"] in ("decided", "waiting_for_sign_off"):
                return row
            if signed_only and (not row["sign_off"] or row["payment"]):
                return row
            thread = row["thread_id"] or uuid4().hex
            model_name = model_name or resolve()[0]
            context = RunContext(run_id=run_id, model_name=model_name)
            try:
                if row["thread_id"] and row["status"] != "waiting":
                    return continue_claim(
                        row,
                        llm or self.llm,
                        self.saver_factory(),
                        context=context,
                    )
                return run(
                    claim_id,
                    thread,
                    llm or self.llm,
                    saver=self.saver_factory(),
                    context=context,
                )
            except MODEL_ERRORS:
                raise
            except Exception as exc:
                message = f"Execution failed ({type(exc).__name__})."
                failed = api.change(
                    claim_id, "failure", thread_id=thread, message=message
                )
                return {**failed, "error": message}

    def work_once_more(self, claim_id: str, **options) -> dict:
        """Try a claim twice for ordinary failures in the same dispatch."""
        result = self.work(claim_id, **options)
        if "error" not in result:
            return result
        return self.work(claim_id, **options)

    def resume(self, claim_id: str) -> dict:
        """Resume a signed claim while keeping dispatches from selecting it."""
        self.resuming.add(claim_id)
        try:
            return self.work(claim_id, signed_only=True)
        finally:
            self.resuming.discard(claim_id)

    def single(self, claim_id: str) -> dict:
        """Work one claim from the command line, with no run attribution."""
        return self.work_once_more(claim_id)

    def dispatch(
        self,
        run_id: str,
        claims: list[str],
        n: int,
        model_name: str,
        reasoning_effort: str,
    ) -> dict:
        """Work a run's claims with up to N claim agents, then store its summary."""
        llm = self.llm or self.llm_factory(
            name=model_name, reasoning_effort=reasoning_effort
        )

        def work_claim(claim_id: str) -> dict:
            result = self.work_once_more(
                claim_id,
                run_id=run_id,
                llm=llm,
                model_name=model_name,
            )
            return {
                "claim_id": claim_id,
                "status": result["status"],
                "error": result.get("error"),
            }

        run_dispatcher(claims, n, work_claim)
        return api.request("POST", f"runs/{run_id}/finish", {})
