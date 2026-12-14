"""Request bodies shared by the HTTP API and its clients."""

from typing import Annotated, Literal

from pydantic import BaseModel, Field

MAX_MODEL_CALLS = 30

type Money = Annotated[float, Field(ge=0, multiple_of=0.01, allow_inf_nan=False)]
type Text = Annotated[str, Field(min_length=1)]


class Decision(BaseModel):
    outcome: Literal["approve", "decline", "refer"]
    payout: Money
    rationale: Text
    policy_section: Text


class Attempt(BaseModel):
    thread_id: Text


class DecisionWrite(Attempt):
    decision: Decision


class Payment(BaseModel):
    amount: Money


class SignOff(BaseModel):
    handler_id: Text


class Step(Attempt):
    event_key: Text
    message: Text


class Failure(Attempt):
    message: Text


class ModelUsage(Attempt):
    run_id: str | None
    model: Text
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    cost: float = Field(ge=0, allow_inf_nan=False)


class WorkStart(Attempt):
    run_id: str | None


class WorkFinish(Attempt):
    work_id: int = Field(ge=1)


class RunCreate(BaseModel):
    kind: Literal["dispatch", "evaluation"]
    n: int = Field(ge=1, le=25)
    model: Text
    reasoning_effort: Literal["none", "low", "medium", "high"]
    set_name: Literal["", "evaluation", "held_out"]
    size: Literal["", "full", "tiny"]
    exclude: list[str]


class DispatchStart(BaseModel):
    n: int = Field(ge=1, le=25)
    model: Text
    reasoning_effort: Literal["none", "low", "medium", "high"]


class EvaluationStart(DispatchStart):
    set_name: Literal["evaluation", "held_out"]
    size: Literal["full", "tiny"]
