"""Persist the queue's ordered work and acknowledge one completed item at a time."""

from uuid import uuid4

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from backend import database as db

router = APIRouter(prefix="/api/runs")


class QueueLimit(BaseModel):
    limit: int = Field(
        ge=0, description="Maximum distinct claims, or zero for the whole queue"
    )


class Advance(BaseModel):
    claim_id: str


@router.get("/current", operation_id="get_current_run")
def current() -> dict:
    """Read the saved queue run and its next position."""
    with db.transaction() as conn:
        return dict(conn.execute(select(db.queue)).mappings().one())


@router.post("/queue", operation_id="open_queue_run")
def begin(body: QueueLimit) -> dict:
    """Continue the unfinished run or select the next ordered batch."""
    with db.transaction(write=True) as conn:
        run = dict(conn.execute(select(db.queue).with_for_update()).mappings().one())
        if run["cursor"] < len(run["work"]):
            return run
        query = (
            select(db.claims.c.claim_id)
            .where(db.claims.c.status.in_(("in_progress", "waiting")))
            .order_by(
                (db.claims.c.status == "in_progress").desc(), db.claims.c.position
            )
        )
        work = list(conn.scalars(query.limit(body.limit) if body.limit else query))
        run.update(run_id=uuid4().hex, work=work, cursor=0)
        conn.execute(db.queue.update().values(**run))
        return run


@router.post("/{run_id}/advance", operation_id="advance_queue_run")
def advance(run_id: str, body: Advance) -> dict:
    """Acknowledge a completed queue item once in the saved run."""
    with db.transaction(write=True) as conn:
        run = dict(conn.execute(select(db.queue).with_for_update()).mappings().one())
        cursor, work = run["cursor"], run["work"]
        if run["run_id"] != run_id:
            raise HTTPException(409, "This run has finished")
        if body.claim_id in work[:cursor]:
            return run
        if cursor >= len(work) or work[cursor] != body.claim_id:
            raise HTTPException(409, "Unexpected claim for this position")
        run["cursor"] += 1
        conn.execute(db.queue.update().values(cursor=run["cursor"]))
        return run
