"""Run improvement rounds: baselines, the improver, reviews and verdicts."""

from collections.abc import Callable
from contextvars import copy_context

from langchain.agents.middleware.types import InputAgentState
from langchain_core.language_models import BaseChatModel
from langgraph.types import Command

from agent import improver_client
from agent.improver import build_improver
from agent.model import improver_model
from agent.tracing import improver_trace
from agent.worker import DispatchJob, Worker

BASELINE_RUNS = {"evaluation": 1, "held_out": 2}
CANDIDATE_RUNS = {"evaluation": 1, "held_out": 2}
INITIAL_MESSAGE: InputAgentState = {
    "messages": [
        {"role": "user", "content": "Please carry out one round of your recipe."}
    ]
}


def resume_value(decision: str, reason: str) -> dict:
    """Build the human-in-the-loop resume payload for a handler's review."""
    if decision == "approve":
        return {"decisions": [{"type": "approve"}]}
    message = reason.strip() or "Rejected by the handler."
    return {"decisions": [{"type": "reject", "message": message}]}


class RoundRunner:
    """Move one round through baseline work, the improver and review pauses."""

    def __init__(
        self,
        worker: Worker,
        *,
        llm_factory: Callable[[], BaseChatModel] | None = None,
    ):
        self.worker = worker
        self.llm_factory = llm_factory or improver_model

    def _record(self, round_id: str) -> dict:
        return improver_client.round_record(round_id)

    def _view(self, round_id: str) -> dict:
        return improver_client.round_view(round_id)

    def _budget_stopped(self, round_id: str) -> bool:
        try:
            state = improver_client.budget(round_id)
        except improver_client.Refused:
            return True
        return bool(state["stopped"] or state["exhausted"])

    def _finish_if_open(self, round_id: str, reason: str) -> None:
        try:
            detail = self._record(round_id)
        except improver_client.Refused:
            return
        if detail["status"] in ("finished", "stopped"):
            return
        try:
            improver_client.finish(round_id, reason)
        except improver_client.Refused:
            return

    def _run_evaluation(self, round_id: str, version: int, set_name: str) -> dict:
        created = improver_client.create_evaluation(round_id, version, set_name, "full")
        settings = self._record(round_id)["settings"]
        job = DispatchJob(
            run_id=created["run_id"],
            claims=created["claim_ids"],
            n=int(settings["improver_concurrency"]),
            model_name=created["model"],
            reasoning_effort=created["reasoning_effort"],
            version=created["version"],
            round_id=round_id,
            should_stop=lambda: self._budget_stopped(round_id),
            stop_run=improver_client.stop_run,
        )
        return copy_context().run(self.worker.dispatch, job)

    def baseline(self, round_id: str) -> bool:
        view = self._view(round_id)
        version = int(view["current_version"]["version"])
        for set_name, target in BASELINE_RUNS.items():
            have = int(view["scores"][set_name]["runs"])
            for _ in range(max(0, target - have)):
                if self._budget_stopped(round_id):
                    return False
                try:
                    result = self._run_evaluation(round_id, version, set_name)
                except improver_client.Refused as exc:
                    self._finish_if_open(
                        round_id, f"The baseline evaluation could not run: {exc}"
                    )
                    return False
                if result.get("status") != "finished":
                    return False
                if self._budget_stopped(round_id):
                    return False
        return True

    def _candidate_counts(self, detail: dict, version: int) -> dict[str, int]:
        return {
            set_name: sum(
                1
                for run in detail["runs"]
                if run["version_id"] == version
                and run["kind"] == "evaluation"
                and run["size"] == "full"
                and run["set_name"] == set_name
                and run["status"] == "finished"
            )
            for set_name in CANDIDATE_RUNS
        }

    def _run_missing(
        self, round_id: str, version: int, counts: dict[str, int]
    ) -> list[str]:
        errors: list[str] = []
        for set_name, target in CANDIDATE_RUNS.items():
            for _ in range(max(0, target - counts[set_name])):
                if self._budget_stopped(round_id):
                    return errors
                try:
                    result = self._run_evaluation(round_id, version, set_name)
                except improver_client.Refused as exc:
                    errors.append(str(exc))
                    break
                if result.get("status") != "finished":
                    errors.append("An evaluation was stopped before it finished.")
                    return errors
                if self._budget_stopped(round_id):
                    return errors
        return errors

    def evaluate_candidate(self, round_id: str) -> dict:
        detail = self._record(round_id)
        if detail["status"] == "stopped":
            return {"verdict": "not_applied", "why": detail["why"]}
        version = detail["version_id"]
        if version is None:
            return {
                "verdict": "not_applied",
                "why": "Approve a change before running an evaluation.",
            }
        if detail["verdict"]:
            return {
                "verdict": detail["verdict"],
                "why": detail["why"],
                "before_scores": detail["before_scores"],
                "after_scores": detail["after_scores"],
            }
        errors = self._run_missing(
            round_id, version, self._candidate_counts(detail, version)
        )
        try:
            verdict = improver_client.verdict(round_id)
        except improver_client.Refused as exc:
            return {"verdict": "not_applied", "why": str(exc), "errors": errors}
        return {**verdict, "errors": errors}

    def _invoke(self, round_id: str, value):
        graph = build_improver(
            round_id,
            llm=self.llm_factory(),
            checkpointer=self.worker.saver_factory(),
            evaluate_candidate=lambda: self.evaluate_candidate(round_id),
        )
        with improver_trace(round_id) as config:
            result = graph.invoke(value, config)
        if "__interrupt__" in result:
            return result
        detail = self._record(round_id)
        if detail["version_id"] is None:
            reason = "The improver finished without a tried version."
        else:
            reason = "The improver completed its recipe."
        self._finish_if_open(round_id, reason)
        return result

    def start(self, round_id: str) -> None:
        """Run the round's missing baselines, then start its improver thread."""
        if not self.baseline(round_id):
            self._finish_if_open(
                round_id, "The round could not complete its baseline evaluations."
            )
            return
        try:
            improver_client.stage(round_id, "running", "improver")
        except improver_client.Refused:
            return
        self._invoke(round_id, INITIAL_MESSAGE)

    def resume(self, round_id: str, decision: str, reason: str) -> None:
        """Resume a waiting round's durable thread with a handler's review."""
        try:
            improver_client.stage(round_id, "running", "improver")
        except improver_client.Refused:
            return
        self._invoke(round_id, Command(resume=resume_value(decision, reason)))
