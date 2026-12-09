"""The UnderCover backend."""

from fastapi import FastAPI, HTTPException

from backend.payout import Calculation, calculate
from backend.source import read_json

app = FastAPI(title="UnderCover")


@app.get("/api/health", operation_id="health")
def health() -> dict[str, str]:
    """Check that the backend is running."""
    return {"status": "ok"}


@app.post("/api/payouts/calculate", operation_id="calculate_payout")
def payout(request: Calculation) -> dict:
    """Calculate a payout using the customer's policy and the company approval limit."""
    policies = {row["policy_id"]: row for row in read_json("policies.json")}
    if request.policy_id not in policies:
        raise HTTPException(404, "Unknown policy")
    return calculate(
        request,
        policies[request.policy_id],
        read_json("plans.json"),
        read_json("company.json")["payout_approval_limit"],
    )
