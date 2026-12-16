"""The UnderCover claims API."""

from typing import Annotated

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException

from backend import database as db
from backend import records
from backend.agent_service import router as agent_service_router
from backend.auth import current_handler, senior_handler
from backend.configuration import router as configuration_router
from backend.contracts import (
    Attempt,
    DecisionWrite,
    Failure,
    ModelUsage,
    Payment,
    Step,
    WorkFinish,
    WorkStart,
)
from backend.notify import notify
from backend.payout import Calculation, calculate
from backend.rounds import router as rounds_router
from backend.runs import router
from backend.settings import router as settings_router

app = FastAPI(title="UnderCover")
app.include_router(router)
app.include_router(agent_service_router)
app.include_router(configuration_router)
app.include_router(settings_router)
app.include_router(rounds_router)


@app.get("/api/health", operation_id="health")
def health() -> dict[str, str]:
    """Check that the backend is running."""
    return {"status": "ok"}


@app.get("/api/me", operation_id="get_current_handler")
def me(handler: Annotated[dict, Depends(current_handler)]) -> dict:
    """Return the handler signed in to the dashboard."""
    return handler


@app.post("/api/payouts/calculate", operation_id="calculate_payout")
def payout(request: Calculation) -> dict:
    """Calculate a payout using the customer's policy and company approval limit."""
    with db.transaction() as conn:
        policy = records.reference(conn, request.policy_id)
        if not isinstance(policy, dict) or policy.get("policy_id") != request.policy_id:
            raise HTTPException(404, "Policy not found")
        return calculate(
            request,
            policy,
            records.reference(conn, "plans"),
            records.reference(conn, "company")["payout_approval_limit"],
        )


@app.get("/api/claims", operation_id="list_claims")
def claims() -> list[dict]:
    """List claims in queue order."""
    with db.transaction() as conn:
        return records.list_claims(conn)


@app.get("/api/claims/{claim_id}", operation_id="get_claim")
def claim(claim_id: str) -> dict:
    """Read a claim, related records, payment and timeline."""
    with db.transaction() as conn:
        return records.detail(conn, claim_id)


@app.get("/api/handlers", operation_id="list_handlers")
def handlers() -> list[dict]:
    """List the handlers who can sign off a payout."""
    with db.transaction() as conn:
        return records.reference(conn, "handlers")


@app.get("/api/instructions", operation_id="get_instructions")
def instructions() -> dict[str, str]:
    """Read the claim agent's instructions and policy wording."""
    with db.transaction() as conn:
        return {
            key: records.reference(conn, key) for key in ("instructions", "wording")
        }


@app.post("/api/claims/{claim_id}/attempt", operation_id="start_attempt")
def start(claim_id: str, body: Attempt) -> dict:
    """Start a waiting claim or return the existing attempt."""
    with db.transaction(write=True) as conn:
        records.start(conn, claim_id, body.thread_id)
        return records.detail(conn, claim_id)


@app.post("/api/claims/{claim_id}/model-calls", operation_id="reserve_model_call")
def model_call(claim_id: str, body: Attempt) -> dict[str, int]:
    """Reserve and log one model call before the provider can receive it."""
    with db.transaction(write=True) as conn:
        return {"number": records.reserve_model_call(conn, claim_id, body.thread_id)}


@app.post("/api/claims/{claim_id}/model-usage", operation_id="record_model_usage")
def model_usage(claim_id: str, body: ModelUsage) -> dict:
    """Record one model reply's tokens and reported cost."""
    with db.transaction(write=True) as conn:
        records.record_model_usage(conn, claim_id, body)
    return {"recorded": True}


@app.post("/api/claims/{claim_id}/work-start", operation_id="start_claim_work")
def work_start(claim_id: str, body: WorkStart) -> dict[str, int]:
    """Start timing one invocation of the claim agent."""
    with db.transaction(write=True) as conn:
        return {
            "work_id": records.start_work(conn, claim_id, body.thread_id, body.run_id)
        }


@app.post("/api/claims/{claim_id}/work-finish", operation_id="finish_claim_work")
def work_finish(claim_id: str, body: WorkFinish) -> dict:
    """Finish timing one claim-agent invocation, including failures."""
    with db.transaction(write=True) as conn:
        records.finish_work(conn, claim_id, body.work_id)
    return {"recorded": True}


@app.post("/api/claims/{claim_id}/steps", operation_id="record_step")
def step(claim_id: str, body: Step) -> dict:
    """Append a claim step once within the current attempt."""
    with db.transaction(write=True) as conn:
        records.current(conn, claim_id, body.thread_id)
        records.timeline(conn, claim_id, body)
    return {"recorded": True}


@app.post("/api/claims/{claim_id}/decision", operation_id="record_decision")
def decide(claim_id: str, body: DecisionWrite) -> dict:
    """Record a claim decision and determine whether payment needs sign-off."""
    with db.transaction(write=True) as conn:
        records.decide(conn, claim_id, body)
        return records.detail(conn, claim_id)


@app.post("/api/claims/{claim_id}/sign-off", operation_id="sign_off")
def sign_off(
    claim_id: str,
    tasks: BackgroundTasks,
    handler: Annotated[dict, Depends(senior_handler)],
) -> dict:
    """Save the handler's sign-off on a held claim."""
    with db.transaction(write=True) as conn:
        changed = records.sign(conn, claim_id, handler)
        claim = records.detail(conn, claim_id)
    if changed:
        tasks.add_task(notify, claim_id)
    return claim


@app.post("/api/claims/{claim_id}/pay", operation_id="pay_claim")
def pay(claim_id: str, body: Payment) -> dict:
    """Pay the recorded approval at its approved amount."""
    with db.transaction(write=True) as conn:
        records.pay(conn, claim_id, body.amount)
        return records.detail(conn, claim_id)


@app.post("/api/claims/{claim_id}/failure", operation_id="fail_attempt")
def fail(claim_id: str, body: Failure) -> dict:
    """Record an execution error and release an undecided claim for a fresh attempt."""
    with db.transaction(write=True) as conn:
        records.fail(conn, claim_id, body.thread_id, body.message)
        return records.detail(conn, claim_id)
