"""Business settings, their audit trail and the allowed models."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.engine import Connection

from backend import database as db
from backend import records
from backend.auth import current_handler, senior_handler
from backend.contracts import Money

router = APIRouter(prefix="/api")
IMPROVEMENT_KEYS = (
    "objectives",
    "noise",
    "tolerance",
    "round_limit",
    "improver_concurrency",
)


class RateSettings(BaseModel):
    accuracy: float = Field(ge=0, le=1, allow_inf_nan=False)
    grade: float = Field(ge=0, le=3, allow_inf_nan=False)
    model_cost_per_claim: float = Field(ge=0, le=10, allow_inf_nan=False)
    time_per_claim: float = Field(ge=0, le=10, allow_inf_nan=False)


class ObjectiveSettings(BaseModel):
    accuracy: float = Field(ge=0, le=1, allow_inf_nan=False)
    grade: float = Field(ge=0, le=3, allow_inf_nan=False)


class SettingsUpdate(BaseModel):
    payout_approval_limit: Money
    objectives: ObjectiveSettings
    noise: RateSettings
    tolerance: RateSettings
    round_limit: Money
    improver_concurrency: int = Field(ge=1, le=25)


def setting(conn: Connection, key: str):
    value = conn.scalar(select(db.settings.c.value).where(db.settings.c.key == key))
    if value is None:
        raise HTTPException(404, "Setting not found")
    return value


def values(conn: Connection) -> dict:
    return {
        "payout_approval_limit": records.reference(conn, "company")[
            "payout_approval_limit"
        ],
        **{key: setting(conn, key) for key in IMPROVEMENT_KEYS},
    }


def read_settings(conn: Connection) -> dict:
    history = [
        dict(row)
        for row in conn.execute(
            select(db.settings_history)
            .order_by(db.settings_history.c.id.desc())
            .limit(50)
        ).mappings()
    ]
    return {
        "values": values(conn),
        "models": records.reference(conn, "models"),
        "history": history,
    }


def update_settings(conn: Connection, body: SettingsUpdate, handler: dict) -> dict:
    old = values(conn)
    new = body.model_dump()
    for key, value in new.items():
        if old[key] == value:
            continue
        conn.execute(
            db.settings_history.insert().values(
                key=key,
                old_value=old[key],
                new_value=value,
                changed_by=handler["name"],
                changed_at=records.now(),
            )
        )
        if key == "payout_approval_limit":
            company = dict(records.reference(conn, "company"))
            company["payout_approval_limit"] = value
            conn.execute(
                db.references.update()
                .where(db.references.c.key == "company")
                .values(value=company)
            )
        else:
            conn.execute(
                db.settings.update().where(db.settings.c.key == key).values(value=value)
            )
    return read_settings(conn)


@router.get("/settings", operation_id="get_settings")
def settings(_: Annotated[dict, Depends(current_handler)]) -> dict:
    """Read business settings, allowed models and the change history."""
    with db.transaction() as conn:
        return read_settings(conn)


@router.put("/settings", operation_id="update_settings")
def update(
    body: SettingsUpdate,
    handler: Annotated[dict, Depends(senior_handler)],
) -> dict:
    """Update every business setting and append the changes to the audit trail."""
    with db.transaction(write=True) as conn:
        return update_settings(conn, body, handler)
