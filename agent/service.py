"""HTTP entry point for queue runs and committed sign-offs."""

import os
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

import uvicorn
from fastapi import BackgroundTasks, FastAPI, Request
from fastapi.responses import JSONResponse
from openai import APIStatusError

from agent.worker import Worker
from backend.database import checkpoints
from backend.notify import DEFAULT_AGENT
from backend.runs import QueueLimit


@asynccontextmanager
async def lifespan(app: FastAPI):
    with checkpoints() as saver:
        app.state.worker = Worker(saver)
        yield


app = FastAPI(title="UnderCover Agent", lifespan=lifespan)


@app.exception_handler(APIStatusError)
def provider_error(request: Request, exc: APIStatusError) -> JSONResponse:
    detail = f"OpenRouter returned HTTP {exc.status_code}. The queue run is saved."
    return JSONResponse(status_code=exc.status_code, content={"detail": detail})


@app.get("/health", operation_id="agent_health")
def health() -> dict:
    """Check that the agent service is ready."""
    return {"status": "ok"}


@app.post("/runs/queue", operation_id="run_queue")
def queue(body: QueueLimit, request: Request) -> dict:
    """Run or resume the saved queue batch."""
    return request.app.state.worker.queue(body.limit)


@app.post("/runs/claims/{claim_id}", operation_id="run_claim")
def claim(claim_id: str, request: Request) -> dict:
    """Recover interrupted work and run the requested claim."""
    return request.app.state.worker.single(claim_id)


@app.post(
    "/claims/{claim_id}/resume", operation_id="resume_signed_claim", status_code=202
)
def resume(claim_id: str, tasks: BackgroundTasks, request: Request) -> dict:
    """Schedule a signed claim for immediate continuation."""
    tasks.add_task(request.app.state.worker.work, claim_id, signed_only=True)
    return {"claim_id": claim_id}


if __name__ == "__main__":
    address = urlsplit(os.getenv("UNDERCOVER_AGENT", DEFAULT_AGENT))
    uvicorn.run(app, host=address.hostname or "127.0.0.1", port=address.port or 80)
