"""Apply the payout rules in section 10 of the policy wording."""

from math import ceil, inf
from typing import Literal

from pydantic import BaseModel, Field

type Benefit = Literal[
    "trip_cancellation",
    "trip_interruption",
    "trip_delay",
    "baggage_delay",
    "baggage",
    "passport",
    "emergency_medical",
]


class Line(BaseModel):
    description: str
    amount: float = Field(
        ge=0, allow_inf_nan=False, description="Total for the line in USD"
    )
    quantity: int = Field(
        ge=1, description="Number of items. Count a pair or set as one."
    )
    kind: Literal[
        "item", "electronics", "cash", "expense", "hotel", "meals_without_receipts"
    ] = Field(
        description=(
            "Use item for a belonging. Electronics are phones, tablets, laptops, "
            "cameras and lenses, e-readers or smartwatches. Use cash for lost cash. "
            "Use expense for receipted costs such as medical bills, meals, taxis, "
            "fees or prepaid trip costs. Hotel and meals_without_receipts are "
            "trip-delay allowances."
        )
    )
    nights: int = Field(ge=0, description="Hotel nights, zero for other lines")
    hours: float = Field(
        ge=0,
        allow_inf_nan=False,
        description="Delay hours for meals without receipts, otherwise zero",
    )


class Calculation(BaseModel):
    policy_id: str
    benefit: Benefit
    lines: list[Line]
    paid_by_others: float = Field(
        ge=0,
        allow_inf_nan=False,
        description="Third-party payments or refunds, otherwise zero",
    )


def line_limit(line: Line, policy: dict, plan: dict, electronics: float) -> float:
    travelers = len(policy["travelers"])
    match line.kind:
        case "electronics" if "electronics_plus" in policy["add_ons"]:
            return electronics * line.quantity
        case "item" | "electronics":
            return plan["per_item_limit"] * line.quantity
        case "hotel":
            return 350 * ceil(travelers / 2) * line.nights
        case "meals_without_receipts":
            return 35 * travelers * ceil(line.hours / 24)
        case _:
            return inf


def benefit_maximum(benefit: Benefit, policy: dict, plan: dict) -> float:
    if benefit in ("trip_cancellation", "trip_interruption"):
        return min(plan["trip_cancellation_max"], policy["trip"]["trip_cost"])
    return plan[f"{benefit}_max"]


def calculate(
    request: Calculation, policy: dict, plans: dict, approval_limit: float
) -> dict:
    plan = next(row for row in plans["plans"] if row["plan"] == policy["plan"])
    electronics = next(
        row["electronics_per_item_limit"]
        for row in plans["add_ons"]
        if row["add_on"] == "electronics_plus"
    )
    steps = []

    def record(label: str, amount: float) -> None:
        steps.append({"step": label, "amount": round(amount, 2)})

    cash = 0.0
    for line in request.lines:
        if line.kind == "cash":
            cash += line.amount
            continue
        limit = line_limit(line, policy, plan, electronics)
        label = line.description
        if line.amount > limit:
            label += f", limited to ${limit:,.2f}"
        record(label, min(line.amount, limit))
    if cash:
        record("Cash, up to $100 in all", min(cash, 100))
    if request.paid_by_others:
        record("Less what others have paid or refunded", -request.paid_by_others)

    total = round(sum(row["amount"] for row in steps), 2)
    deductible = min(plan["deductible"], total)
    if request.benefit in plans["deductible_applies_to"] and deductible > 0:
        record("Less the deductible", -deductible)
        total -= deductible
    maximum = benefit_maximum(request.benefit, policy, plan)
    if total > maximum:
        record(f"Less the amount over the maximum of ${maximum:,.2f}", maximum - total)
    if total < 0:
        record("Nothing is left to pay", -total)
    payout = round(max(0.0, min(total, maximum)), 2)
    return {
        "calculation": steps,
        "payout": payout,
        "needs_sign_off": payout > approval_limit,
    }
