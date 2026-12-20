"""The UnderCover claims API."""

from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.exception_handlers import http_exception_handler
from mangum import Mangum
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend import dashboard, documents, records
from backend import database as db
from backend.agent_api import document as agent_document
from backend.agent_service import router as agent_service_router
from backend.auth import (
    agent_or_handler,
    current_handler,
    require_agent,
    senior_handler,
)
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
def payout(request: Calculation, _: Annotated[None, Depends(require_agent)]) -> dict:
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
def claims(_: Annotated[dict, Depends(current_handler)]) -> list[dict]:
    """List claims in queue order."""
    with db.transaction() as conn:
        return records.list_claims(conn)


@app.get("/api/claims/{claim_id}", operation_id="get_claim")
def claim(claim_id: str, _: Annotated[dict | None, Depends(agent_or_handler)]) -> dict:
    """Read a claim, related records, payment and timeline."""
    with db.transaction() as conn:
        return records.detail(conn, claim_id)


@app.get("/api/handlers", operation_id="list_handlers")
def handlers(_: Annotated[dict, Depends(current_handler)]) -> list[dict]:
    """List the handlers who can sign off a payout."""
    with db.transaction() as conn:
        return records.reference(conn, "handlers")


@app.get("/api/instructions", operation_id="get_instructions")
def instructions(_: Annotated[dict, Depends(current_handler)]) -> dict[str, str]:
    """Read the claim agent's instructions and policy wording."""
    with db.transaction() as conn:
        return {
            key: records.reference(conn, key) for key in ("instructions", "wording")
        }


@app.get("/api/policies/{policy_id}", operation_id="get_policy")
def get_policy(policy_id: str, _: Annotated[None, Depends(require_agent)]) -> dict:
    """Read a policy: plan, add-ons, purchase date, trip and travelers."""
    with db.transaction() as conn:
        policy = records.reference(conn, policy_id)
        if not isinstance(policy, dict) or policy.get("policy_id") != policy_id:
            raise HTTPException(404, "Policy not found")
        return policy


@app.get("/api/customers/{customer_id}/claims", operation_id="get_claim_history")
def get_claim_history(
    customer_id: str, _: Annotated[None, Depends(require_agent)]
) -> list[dict]:
    """Read a customer's earlier claims with their outcomes and amounts paid."""
    with db.transaction() as conn:
        customer = records.reference(conn, customer_id)
        if not isinstance(customer, dict) or customer.get("customer_id") != customer_id:
            raise HTTPException(404, "Customer not found")
        return customer["previous_claims"]


@app.get("/api/documents/search", operation_id="search_documents")
def search_documents(
    query: Annotated[str, Query(min_length=1)],
    _: Annotated[None, Depends(require_agent)],
) -> list[dict]:
    """Search the policy wording and claims manual for sections mentioning a phrase."""
    with db.transaction() as conn:
        return documents.search(conn, query)


@app.get(
    "/api/documents/{document}/sections/{number}",
    operation_id="read_section",
)
def read_section(
    document: str,
    number: int,
    _: Annotated[None, Depends(require_agent)],
) -> dict:
    """Read one numbered section of the policy wording or claims manual."""
    if document not in ("wording", "manual"):
        raise HTTPException(404, "Document not found")
    with db.transaction() as conn:
        try:
            return documents.section(conn, document, number)  # type: ignore[arg-type]
        except KeyError as exc:
            raise HTTPException(404, "Section not found") from exc


@app.get("/api/agent/openapi.json", operation_id="get_agent_api")
def get_agent_api(_: Annotated[dict | None, Depends(agent_or_handler)]) -> dict:
    """Return the claim agent's OpenAPI document for the Gateway."""
    return agent_document(app)


@app.post("/api/claims/{claim_id}/attempt", operation_id="start_attempt")
def start(
    claim_id: str,
    body: Attempt,
    _: Annotated[None, Depends(require_agent)],
) -> dict:
    """Start a waiting claim or return the existing attempt."""
    with db.transaction(write=True) as conn:
        records.start(conn, claim_id, body.thread_id)
        return records.detail(conn, claim_id)


@app.post("/api/claims/{claim_id}/model-calls", operation_id="reserve_model_call")
def model_call(
    claim_id: str,
    body: Attempt,
    _: Annotated[None, Depends(require_agent)],
) -> dict[str, int]:
    """Reserve and log one model call before the provider can receive it."""
    with db.transaction(write=True) as conn:
        return {"number": records.reserve_model_call(conn, claim_id, body.thread_id)}


@app.post("/api/claims/{claim_id}/model-usage", operation_id="record_model_usage")
def model_usage(
    claim_id: str,
    body: ModelUsage,
    _: Annotated[None, Depends(require_agent)],
) -> dict:
    """Record one model reply's tokens and reported cost."""
    with db.transaction(write=True) as conn:
        records.record_model_usage(conn, claim_id, body)
    return {"recorded": True}


@app.post("/api/claims/{claim_id}/work-start", operation_id="start_claim_work")
def work_start(
    claim_id: str,
    body: WorkStart,
    _: Annotated[None, Depends(require_agent)],
) -> dict[str, int]:
    """Start timing one invocation of the claim agent."""
    with db.transaction(write=True) as conn:
        return {
            "work_id": records.start_work(conn, claim_id, body.thread_id, body.run_id)
        }


@app.post("/api/claims/{claim_id}/work-finish", operation_id="finish_claim_work")
def work_finish(
    claim_id: str,
    body: WorkFinish,
    _: Annotated[None, Depends(require_agent)],
) -> dict:
    """Finish timing one claim-agent invocation, including failures."""
    with db.transaction(write=True) as conn:
        records.finish_work(conn, claim_id, body.work_id)
    return {"recorded": True}


@app.post("/api/claims/{claim_id}/steps", operation_id="record_step")
def step(
    claim_id: str,
    body: Step,
    _: Annotated[None, Depends(require_agent)],
) -> dict:
    """Append a claim step once within the current attempt."""
    with db.transaction(write=True) as conn:
        records.current(conn, claim_id, body.thread_id)
        records.timeline(conn, claim_id, body)
    return {"recorded": True}


@app.post("/api/claims/{claim_id}/decision", operation_id="record_decision")
def decide(
    claim_id: str,
    body: DecisionWrite,
    _: Annotated[None, Depends(require_agent)],
) -> dict:
    """Record a claim decision and determine whether payment needs sign-off."""
    with db.transaction(write=True) as conn:
        records.decide(conn, claim_id, body)
        return records.detail(conn, claim_id)


@app.post("/api/claims/{claim_id}/sign-off", operation_id="sign_off")
def sign_off(
    claim_id: str,
    handler: Annotated[dict, Depends(senior_handler)],
) -> dict:
    """Save the handler's sign-off and pay the held claim once."""
    with db.transaction(write=True) as conn:
        records.sign(conn, claim_id, handler)
        return records.detail(conn, claim_id)


@app.post("/api/claims/{claim_id}/pay", operation_id="pay_claim")
def pay(
    claim_id: str,
    body: Payment,
    _: Annotated[None, Depends(require_agent)],
) -> dict:
    """Pay the recorded approval at its approved amount."""
    with db.transaction(write=True) as conn:
        records.pay(conn, claim_id, body.amount)
        return records.detail(conn, claim_id)


@app.post("/api/claims/{claim_id}/failure", operation_id="fail_attempt")
def fail(
    claim_id: str,
    body: Failure,
    _: Annotated[None, Depends(require_agent)],
) -> dict:
    """Record an execution error and release an undecided claim for a fresh attempt."""
    with db.transaction(write=True) as conn:
        records.fail(conn, claim_id, body.thread_id, body.message)
        return records.detail(conn, claim_id)


@app.exception_handler(404)
async def dashboard_page(request: Request, exc: StarletteHTTPException) -> object:
    """Serve built dashboard routes, or the API's JSON 404 for unknown routes."""
    path = request.url.path
    if request.method == "GET" and not (path == "/api" or path.startswith("/api/")):
        page = dashboard.response(path.lstrip("/"))
        if page is not None:
            return page
    return await http_exception_handler(request, exc)


handler = Mangum(app, lifespan="off")
