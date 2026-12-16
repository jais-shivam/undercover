"""Work one claim or a dispatched swarm of claims."""

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from threading import Lock
from uuid import uuid4

from langchain_core.exceptions import ModelRateLimitError, ModelTimeoutError
from langchain_core.language_models import BaseChatModel
from langgraph.checkpoint.base import BaseCheckpointSaver

from agent import api
from agent.dispatcher import dispatch as run_dispatcher
from agent.main import RunContext, continue_claim, run
from agent.model import model

MODEL_ERRORS = (ModelRateLimitError, ModelTimeoutError)


@dataclass(frozen=True)
class WorkOptions:
    run_id: str | None = None
    round_id: str | None = None
    llm: BaseChatModel | None = None
    version: int | None = None
    signed_only: bool = False


@dataclass(frozen=True)
class DispatchJob:
    run_id: str
    claims: list[str]
    n: int
    model_name: str
    reasoning_effort: str
    version: int = 1
    round_id: str | None = None
    should_stop: Callable[[], bool] | None = None
    stop_run: Callable[[str], dict] | None = None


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
        self.active: str | None = None
        self.resuming: set[str] = set()

    def work(self, claim_id: str, options: WorkOptions | None = None) -> dict:
        """Continue or start one claim and record failures other than model waits."""
        options = options or WorkOptions()
        with self.claim_locks[claim_id]:
            row = api.claim(claim_id)
            if row["status"] in ("decided", "waiting_for_sign_off"):
                return row
            if options.signed_only and (not row["sign_off"] or row["payment"]):
                return row
            thread = row["thread_id"] or uuid4().hex
            configuration = api.configuration(options.version)
            model_name = configuration["model"]
            version = options.version or configuration["version"]
            effort = configuration["reasoning_effort"]
            context = RunContext(
                run_id=options.run_id,
                round_id=options.round_id,
                model_name=model_name,
                version=version,
            )
            selected_llm = options.llm or self.llm
            if selected_llm is None:
                selected_llm = self.llm_factory(
                    name=model_name, reasoning_effort=effort
                )
            try:
                if row["thread_id"] and row["status"] != "waiting":
                    return continue_claim(
                        row,
                        selected_llm,
                        self.saver_factory(),
                        context=context,
                    )
                return run(
                    claim_id,
                    thread,
                    selected_llm,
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

    def work_once_more(self, claim_id: str, options: WorkOptions | None = None) -> dict:
        """Try a claim twice for ordinary failures in the same dispatch."""
        result = self.work(claim_id, options)
        if "error" not in result:
            return result
        return self.work(claim_id, options)

    def resume(self, claim_id: str) -> dict:
        """Resume a signed claim while keeping dispatches from selecting it."""
        self.resuming.add(claim_id)
        try:
            return self.work(claim_id, WorkOptions(signed_only=True))
        finally:
            self.resuming.discard(claim_id)

    def single(self, claim_id: str) -> dict:
        """Work one claim from the command line, with no run attribution."""
        return self.work_once_more(claim_id)

    def dispatch(self, job: DispatchJob) -> dict:
        """Work a run's claims with up to N claim agents, then store its summary."""
        llm = self.llm or self.llm_factory(
            name=job.model_name, reasoning_effort=job.reasoning_effort
        )
        halted = False

        def work_claim(claim_id: str) -> dict:
            nonlocal halted
            if job.should_stop is not None and job.should_stop():
                halted = True
                return {"claim_id": claim_id, "status": "stopped", "error": None}
            result = self.work_once_more(
                claim_id,
                WorkOptions(
                    run_id=job.run_id,
                    round_id=job.round_id,
                    llm=llm,
                    version=job.version,
                ),
            )
            return {
                "claim_id": claim_id,
                "status": result["status"],
                "error": result.get("error"),
            }

        run_dispatcher(job.claims, job.n, work_claim)
        if job.should_stop is not None and job.should_stop():
            halted = True
        if halted and job.stop_run is not None:
            return job.stop_run(job.run_id)
        return api.request("POST", f"runs/{job.run_id}/finish", {})
