"""Create, read and finish dispatches and evaluations."""

from datetime import datetime
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.engine import Connection

from backend import database as db
from backend import records
from backend.auth import current_handler, require_agent
from backend.configuration import current_version, version_row
from backend.contracts import RunCreate
from backend.judge import grade_evaluation

router = APIRouter(prefix="/api")
WRONGFUL_DECLINE = 1500.0
NEEDLESS_REFERRAL = 50.0


def run_row(conn: Connection, run_id: str, *, lock: bool = False):
    query = select(db.runs).where(db.runs.c.run_id == run_id)
    row = (
        conn.execute(query.with_for_update() if lock else query)
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise HTTPException(404, "Run not found")
    return row


def evaluation_sources(conn: Connection, set_name: str, size: str) -> list[dict]:
    if set_name == "held_out":
        rows = conn.execute(
            select(db.held_out_claims).order_by(db.held_out_claims.c.position)
        ).mappings()
    else:
        rows = conn.execute(
            select(db.claims)
            .where(db.claims.c.source_claim_id.is_(None))
            .order_by(db.claims.c.position)
        ).mappings()
    keys = {
        row["claim_id"]: row
        for row in conn.execute(select(db.answer_key)).mappings()
        if row["set_name"] == set_name and (size == "full" or row["tiny"])
    }
    return [
        {"claim_id": row["claim_id"], "record": row["record"]}
        for row in rows
        if row["claim_id"] in keys
    ]


def dispatch_sources(conn: Connection, exclude: list[str]) -> list[str]:
    rows = conn.execute(
        select(db.claims)
        .where(
            db.claims.c.source_claim_id.is_(None),
            db.claims.c.status.in_(("waiting", "in_progress")),
        )
        .order_by(db.claims.c.position)
    ).mappings()
    selected = [row for row in rows if row["claim_id"] not in exclude]
    selected.sort(key=lambda row: (row["record"]["submitted_on"], row["position"]))
    return [row["claim_id"] for row in selected]


def create_run(conn: Connection, body: RunCreate) -> dict:
    running = conn.scalar(
        select(func.count()).select_from(db.runs).where(db.runs.c.status == "running")
    )
    if running:
        raise HTTPException(409, "A dispatch or evaluation is already running")
    run_id = uuid4().hex
    started_at = records.now()
    configuration = (
        current_version(conn) if body.version == 0 else version_row(conn, body.version)
    )
    if body.kind == "dispatch":
        claim_ids = dispatch_sources(conn, body.exclude)
        work = [(claim_id, position) for position, claim_id in enumerate(claim_ids)]
        conn.execute(
            db.claims.update()
            .where(db.claims.c.claim_id.in_(claim_ids))
            .values(run_id=run_id)
        )
    else:
        if body.set_name not in ("evaluation", "held_out") or body.size not in (
            "full",
            "tiny",
        ):
            raise HTTPException(422, "Choose an evaluation set and size")
        sources = evaluation_sources(conn, body.set_name, body.size)
        work = []
        for position, source in enumerate(sources):
            copy_id = f"EVAL-{run_id[:8]}-{source['claim_id']}"
            record = {**source["record"], "claim_id": copy_id}
            conn.execute(
                db.claims.insert().values(
                    claim_id=copy_id,
                    position=100_000 + position,
                    record=record,
                    status="waiting",
                    attempts=0,
                    run_id=run_id,
                    source_claim_id=source["claim_id"],
                )
            )
            work.append((copy_id, position))
    conn.execute(
        db.runs.insert().values(
            run_id=run_id,
            kind=body.kind,
            status="running",
            n=body.n,
            model=configuration["model"],
            reasoning_effort=configuration["reasoning_effort"],
            version_id=configuration["version"],
            round_id=body.round_id or None,
            set_name=body.set_name or None,
            size=body.size or None,
            started_at=started_at,
        )
    )
    conn.execute(
        db.run_claims.insert(),
        [
            {"run_id": run_id, "claim_id": claim_id, "position": position}
            for claim_id, position in work
        ],
    )
    return {
        "run_id": run_id,
        "claim_ids": [claim_id for claim_id, _ in work],
        "version": configuration["version"],
        "model": configuration["model"],
        "reasoning_effort": configuration["reasoning_effort"],
    }


def run_totals(conn: Connection, run_id: str) -> tuple[float, float]:
    cost = conn.scalar(
        select(func.coalesce(func.sum(db.model_calls.c.cost), 0.0)).where(
            db.model_calls.c.run_id == run_id
        )
    )
    seconds = conn.scalar(
        select(func.coalesce(func.sum(db.claim_work.c.seconds), 0.0)).where(
            db.claim_work.c.run_id == run_id
        )
    )
    return float(cost or 0), float(seconds or 0)


def run_seconds(conn: Connection, run: dict) -> float:
    starts = list(
        conn.scalars(
            select(db.claim_work.c.started_at).where(
                db.claim_work.c.run_id == run["run_id"]
            )
        )
    )
    finishes = list(
        conn.scalars(
            select(db.claim_work.c.finished_at).where(
                db.claim_work.c.run_id == run["run_id"],
                db.claim_work.c.finished_at.is_not(None),
            )
        )
    )
    if not starts:
        return 0.0
    start = min(datetime.fromisoformat(value) for value in starts)
    if finishes:
        finish = max(datetime.fromisoformat(value) for value in finishes)
    else:
        finish = datetime.fromisoformat(run["finished_at"] or records.now())
    return max(0.0, (finish - start).total_seconds())


def run_claims(conn: Connection, run_id: str) -> list[dict]:
    rows = conn.execute(
        select(db.claims, db.run_claims.c.position)
        .join(db.run_claims, db.run_claims.c.claim_id == db.claims.c.claim_id)
        .where(db.run_claims.c.run_id == run_id)
        .order_by(db.run_claims.c.position)
    ).mappings()
    result = []
    for row in rows:
        claim_id = row["claim_id"]
        decision = records.saved(conn, db.decisions, claim_id)
        cost = conn.scalar(
            select(func.coalesce(func.sum(db.model_calls.c.cost), 0.0)).where(
                db.model_calls.c.run_id == run_id,
                db.model_calls.c.claim_id == claim_id,
            )
        )
        seconds = conn.scalar(
            select(func.coalesce(func.sum(db.claim_work.c.seconds), 0.0)).where(
                db.claim_work.c.run_id == run_id,
                db.claim_work.c.claim_id == claim_id,
            )
        )
        grade = conn.scalar(
            select(db.grades.c.value).where(db.grades.c.claim_id == claim_id)
        )
        result.append(
            {
                "claim_id": claim_id,
                "source_claim_id": row["source_claim_id"],
                "summary": row["record"]["summary"],
                "status": row["status"],
                "attempts": row["attempts"],
                "thread_id": row["thread_id"],
                "decision": decision,
                "cost": float(cost or 0),
                "seconds": float(seconds or 0),
                **(grade or {}),
            }
        )
    return result


def scores(
    conn: Connection, run: dict, claims: list[dict], cost: float, seconds: float
):
    keys = {
        row["claim_id"]: row
        for row in conn.execute(
            select(db.answer_key).where(db.answer_key.c.set_name == run["set_name"])
        ).mappings()
    }
    rows = []
    for claim in claims:
        key = keys[claim["source_claim_id"]]
        agent = claim["decision"] or {
            "outcome": "refer",
            "payout": 0.0,
            "rationale": "The agent did not record a decision.",
        }
        handler = {"decision": key["decision"], "payout": key["payout"]}
        right = (
            agent["outcome"] == key["decision"]
            and abs(agent["payout"] - key["payout"]) <= 1
        )
        if agent["outcome"] == key["decision"]:
            mistake = (
                abs(agent["payout"] - key["payout"])
                if agent["outcome"] == "approve"
                else 0.0
            )
        elif agent["outcome"] == "decline":
            mistake = WRONGFUL_DECLINE
        elif agent["outcome"] == "approve":
            mistake = agent["payout"]
        else:
            mistake = NEEDLESS_REFERRAL
        rows.append(
            {
                **claim,
                "handler": handler,
                "agent": agent,
                "right": right,
                "mistake_cost": float(mistake),
            }
        )
    count = len(rows) or 1
    graded = [row for row in rows if row.get("grade") is not None]
    return {
        "claims": rows,
        "decision_accuracy": sum(
            r["agent"]["outcome"] == r["handler"]["decision"] for r in rows
        )
        / count,
        "accuracy": sum(r["right"] for r in rows) / count,
        "cost_of_mistakes": sum(r["mistake_cost"] for r in rows),
        "straight_through": sum(r["agent"]["outcome"] != "refer" for r in rows) / count,
        "model_cost_per_claim": cost / count,
        "time_per_claim": seconds / count,
        "grade": (
            round(sum(row["grade"] for row in graded) / len(graded), 4)
            if graded
            else None
        ),
        "judge_cost": run["judge_cost"] or 0.0,
        "run_seconds": run_seconds(conn, run),
        "total_cost": cost,
        "total_seconds": seconds,
    }


def run_detail(conn: Connection, run_id: str) -> dict:
    run = dict(run_row(conn, run_id))
    claims = run_claims(conn, run_id)
    cost, seconds = run_totals(conn, run_id)
    result = {
        **run,
        "claims": claims,
        "total_cost": cost,
        "total_seconds": seconds,
    }
    if run["kind"] == "evaluation":
        result.update(scores(conn, run, claims, cost, seconds))
    return result


def summary(conn: Connection, run_id: str) -> dict:
    claims = run_claims(conn, run_id)
    decided = [claim for claim in claims if claim["decision"]]
    held = [
        claim["claim_id"]
        for claim in decided
        if claim["decision"]["outcome"] == "approve"
        and claim["status"] == "waiting_for_sign_off"
    ]
    left = [
        claim["claim_id"]
        for claim in claims
        if not claim["decision"] and claim["status"] == "waiting"
    ]
    active = [claim["claim_id"] for claim in claims if claim["status"] == "in_progress"]
    cost, seconds = run_totals(conn, run_id)
    return {
        "claims": len(claims),
        "approved": sum(claim["decision"]["outcome"] == "approve" for claim in decided),
        "declined": sum(claim["decision"]["outcome"] == "decline" for claim in decided),
        "referred": sum(claim["decision"]["outcome"] == "refer" for claim in decided),
        "waiting_for_sign_off": held,
        "left_for_handler": left,
        "still_in_progress": active,
        "total_cost": cost,
        "total_seconds": seconds,
    }


def finish_run(conn: Connection, run_id: str) -> dict:
    run_row(conn, run_id, lock=True)
    stored = summary(conn, run_id)
    conn.execute(
        db.runs.update()
        .where(db.runs.c.run_id == run_id)
        .values(status="finished", finished_at=records.now(), summary=stored)
    )
    return run_detail(conn, run_id)


@router.post("/runs", operation_id="create_run")
def create(body: RunCreate, _: Annotated[None, Depends(require_agent)]) -> dict:
    """Create one dispatch or evaluation and return its ordered claim IDs."""
    with db.transaction(write=True) as conn:
        return create_run(conn, body)


@router.get("/runs/current", operation_id="get_current_run")
def current(_: Annotated[dict, Depends(current_handler)]) -> dict:
    """Read the active run, or the most recent run when none is active."""
    with db.transaction() as conn:
        running = conn.execute(
            select(db.runs.c.run_id)
            .where(db.runs.c.status == "running")
            .order_by(db.runs.c.started_at.desc())
            .limit(1)
        ).scalar()
        latest = (
            running
            or conn.execute(
                select(db.runs.c.run_id).order_by(db.runs.c.started_at.desc()).limit(1)
            ).scalar()
        )
        if latest is None:
            raise HTTPException(404, "No runs yet")
        return run_detail(conn, latest)


@router.post("/runs/stop-active", operation_id="stop_active_runs")
def stop_active(_: Annotated[None, Depends(require_agent)]) -> dict:
    """Mark every run still marked running as stopped."""
    with db.transaction(write=True) as conn:
        result = conn.execute(
            db.runs.update()
            .where(db.runs.c.status == "running")
            .values(status="stopped", finished_at=records.now())
        )
    return {"stopped": result.rowcount}


@router.get("/dispatch", operation_id="get_dispatch")
def dispatch(_: Annotated[dict, Depends(current_handler)]) -> dict:
    """Read the most recent dispatch and its claims."""
    with db.transaction() as conn:
        run_id = conn.execute(
            select(db.runs.c.run_id)
            .where(db.runs.c.kind == "dispatch")
            .order_by(db.runs.c.started_at.desc())
            .limit(1)
        ).scalar()
        if run_id is None:
            raise HTTPException(404, "No dispatch has been started")
        return run_detail(conn, run_id)


@router.get("/evaluations", operation_id="list_evaluations")
def evaluations(_: Annotated[dict, Depends(current_handler)]) -> list[dict]:
    """List evaluations newest first with their claim comparisons and scores."""
    with db.transaction() as conn:
        run_ids = list(
            conn.scalars(
                select(db.runs.c.run_id)
                .where(db.runs.c.kind == "evaluation")
                .order_by(db.runs.c.started_at.desc())
            )
        )
        return [run_detail(conn, run_id) for run_id in run_ids]


@router.get("/runs/{run_id}", operation_id="get_run")
def read(run_id: str, _: Annotated[dict, Depends(current_handler)]) -> dict:
    """Read one dispatch or evaluation with its claims, totals and summary."""
    with db.transaction() as conn:
        return run_detail(conn, run_id)


@router.post("/runs/{run_id}/finish", operation_id="finish_run")
def finish(run_id: str, _: Annotated[None, Depends(require_agent)]) -> dict:
    """Store the record-built summary and finish a run."""
    grade_evaluation(run_id)
    with db.transaction(write=True) as conn:
        result = finish_run(conn, run_id)
        threads = [
            claim["thread_id"]
            for claim in result["claims"]
            if claim["source_claim_id"] and claim["thread_id"]
        ]
    if result["kind"] == "evaluation":
        with db.checkpoints() as saver:
            for thread in threads:
                saver.delete_thread(thread)
    return result


@router.post("/runs/{run_id}/stop", operation_id="stop_run")
def stop(run_id: str, _: Annotated[None, Depends(require_agent)]) -> dict:
    """Stop one run without grading its remaining work."""
    with db.transaction(write=True) as conn:
        run_row(conn, run_id, lock=True)
        conn.execute(
            db.runs.update()
            .where(db.runs.c.run_id == run_id)
            .values(status="stopped", finished_at=records.now())
        )
        return run_detail(conn, run_id)
