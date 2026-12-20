"""HTTP entry point for dispatches, evaluations and committed sign-offs."""

import logging
import os
import time
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

import uvicorn
from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from openai import APIStatusError

from agent import api, improver_client
from agent.connection import agent_key
from agent.rounds import RoundRunner
from agent.worker import DispatchJob, Worker
from backend.contracts import (
    DispatchStart,
    EvaluationStart,
    RoundReviewWrite,
    RoundStopRequest,
)
from backend.database import checkpoint_store
from backend.notify import DEFAULT_AGENT

logger = logging.getLogger(__name__)
STARTUP_ATTEMPTS = 10


def stop_stale_runs() -> None:
    """Mark runs and rounds left working by an earlier process as stopped."""
    for attempt in range(STARTUP_ATTEMPTS):
        try:
            api.request("POST", "runs/stop-active", {})
            improver_client.stop_active()
            return
        except Exception as exc:
            if attempt == STARTUP_ATTEMPTS - 1:
                logger.warning("Could not stop stale work at startup: %s", exc)
            else:
                time.sleep(0.5)


def acquire_work(worker: Worker, label: str) -> None:
    """Reserve the worker's single active slot with a readable refusal."""
    if worker.run_lock.acquire(blocking=False):
        worker.active = label
        return
    running = worker.active
    if running:
        article = "An" if running[0].lower() in "aeiou" else "A"
        raise HTTPException(409, f"{article} {running} is already running")
    raise HTTPException(409, "A dispatch or evaluation is already running")


def release_work(worker: Worker) -> None:
    """Release the single active slot after background work ends."""
    worker.active = None
    worker.run_lock.release()


@asynccontextmanager
async def lifespan(app: FastAPI):
    agent_key()
    with checkpoint_store(4) as saver_factory:
        app.state.worker = Worker(saver_factory=saver_factory)
        stop_stale_runs()
        yield


app = FastAPI(title="UnderCover Agent", lifespan=lifespan)


@app.exception_handler(APIStatusError)
def provider_error(request: Request, exc: APIStatusError) -> JSONResponse:
    detail = f"OpenRouter returned HTTP {exc.status_code}. The run is saved."
    return JSONResponse(status_code=exc.status_code, content={"detail": detail})


@app.get("/health", operation_id="agent_health")
def health() -> dict:
    """Check that the agent service is ready."""
    return {"status": "ok"}


def start_run(
    tasks: BackgroundTasks,
    request: Request,
    body: DispatchStart | EvaluationStart,
    kind: str,
) -> dict:
    worker = request.app.state.worker
    acquire_work(worker, kind)
    try:
        created = api.request(
            "POST",
            "runs",
            {
                "kind": kind,
                "n": body.n,
                "set_name": getattr(body, "set_name", ""),
                "size": getattr(body, "size", ""),
                "exclude": sorted(worker.resuming),
                "version": 0,
                "round_id": "",
            },
        )
    except api.Refused as exc:
        release_work(worker)
        raise HTTPException(409, str(exc)) from exc
    except Exception:
        release_work(worker)
        raise

    def finish() -> None:
        try:
            worker.dispatch(
                DispatchJob(
                    run_id=created["run_id"],
                    claims=created["claim_ids"],
                    n=body.n,
                    model_name=created["model"],
                    reasoning_effort=created["reasoning_effort"],
                    version=created["version"],
                )
            )
        finally:
            release_work(worker)

    tasks.add_task(finish)
    return created


@app.post("/dispatches", operation_id="run_dispatch", status_code=202)
def dispatch(body: DispatchStart, tasks: BackgroundTasks, request: Request) -> dict:
    """Create a dispatch through the backend and work it in the background."""
    return start_run(tasks, request, body, "dispatch")


@app.post("/evaluations", operation_id="run_evaluation", status_code=202)
def evaluation(body: EvaluationStart, tasks: BackgroundTasks, request: Request) -> dict:
    """Create an evaluation through the backend and work it in the background."""
    return start_run(tasks, request, body, "evaluation")


@app.post("/rounds", operation_id="run_round", status_code=202)
def start_round(tasks: BackgroundTasks, request: Request) -> dict:
    """Create an improvement round and run it in the background."""
    worker = request.app.state.worker
    acquire_work(worker, "improvement round")
    try:
        created = improver_client.create_round()
    except improver_client.Refused as exc:
        release_work(worker)
        raise HTTPException(409, str(exc)) from exc
    except Exception:
        release_work(worker)
        raise

    def finish() -> None:
        try:
            RoundRunner(worker).start(created["round_id"])
        finally:
            release_work(worker)

    tasks.add_task(finish)
    return created


@app.post("/rounds/{round_id}/review", operation_id="review_round")
def review_round(
    round_id: str,
    body: RoundReviewWrite,
    tasks: BackgroundTasks,
    request: Request,
) -> dict:
    """Record a handler's review and resume the round's durable thread."""
    worker = request.app.state.worker
    acquire_work(worker, "improvement round")
    try:
        reviewed = improver_client.review(
            round_id,
            body.proposal_id,
            body.decision,
            body.reason,
            body.reviewed_by,
        )
    except improver_client.Refused as exc:
        release_work(worker)
        raise HTTPException(409, str(exc)) from exc
    except Exception:
        release_work(worker)
        raise

    def finish() -> None:
        try:
            RoundRunner(worker).resume(round_id, body.decision, body.reason)
        finally:
            release_work(worker)

    tasks.add_task(finish)
    return reviewed


@app.post("/rounds/{round_id}/stop", operation_id="stop_round")
def stop_round(round_id: str, body: RoundStopRequest) -> dict:
    """Stop an open round and keep its current version unchanged."""
    try:
        return improver_client.stop(round_id, f"Stopped by {body.stopped_by}.")
    except improver_client.Refused as exc:
        raise HTTPException(409, str(exc)) from exc


@app.post("/runs/claims/{claim_id}", operation_id="run_claim")
def claim(claim_id: str, request: Request) -> dict:
    """Run the requested claim, resuming its saved attempt when present."""
    return request.app.state.worker.single(claim_id)


@app.post(
    "/claims/{claim_id}/resume", operation_id="resume_signed_claim", status_code=202
)
def resume(claim_id: str, tasks: BackgroundTasks, request: Request) -> dict:
    """Schedule a signed claim for immediate continuation."""
    worker = request.app.state.worker
    worker.resuming.add(claim_id)
    tasks.add_task(worker.resume, claim_id)
    return {"claim_id": claim_id}


if __name__ == "__main__":
    address = urlsplit(os.getenv("UNDERCOVER_AGENT", DEFAULT_AGENT))
    uvicorn.run(app, host=address.hostname or "127.0.0.1", port=address.port or 80)
