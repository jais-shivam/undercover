"""Claim transactions and the handler's view of the queue."""

from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import Table, func, select
from sqlalchemy.engine import Connection

from backend import database as db
from backend.contracts import MAX_MODEL_CALLS, DecisionWrite, ModelUsage, Step


def now() -> str:
    return datetime.now(UTC).isoformat()


def reference(conn: Connection, key: str):
    value = conn.scalar(select(db.references.c.value).where(db.references.c.key == key))
    if value is None:
        raise HTTPException(404, "Record not found")
    return value


def claim_row(conn: Connection, claim_id: str, *, lock: bool = False):
    query = select(db.claims).where(db.claims.c.claim_id == claim_id)
    row = (
        conn.execute(query.with_for_update() if lock else query)
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise HTTPException(404, "Claim not found")
    return row


def saved(conn: Connection, table: Table, claim_id: str):
    return conn.scalar(select(table.c.value).where(table.c.claim_id == claim_id))


def list_claims(conn: Connection) -> list[dict]:
    rows = conn.execute(
        select(db.claims)
        .where(db.claims.c.source_claim_id.is_(None))
        .order_by(db.claims.c.position)
    ).mappings()
    return [
        dict(
            claim_id=r["claim_id"],
            summary=r["record"]["summary"],
            amount_claimed=r["record"]["amount_claimed"],
            claim_type=r["record"]["claim_type"],
            status=r["status"],
            thread_id=r["thread_id"],
            attempts=r["attempts"],
        )
        for r in rows
    ]


def detail(conn: Connection, claim_id: str) -> dict:
    claims = db.claims
    policy = db.references.alias("policy")
    customer = db.references.alias("customer")
    joined = (
        claims.join(policy, policy.c.key == claims.c.record["policy_id"].as_string())
        .join(customer, customer.c.key == claims.c.record["customer_id"].as_string())
        .outerjoin(db.decisions)
        .outerjoin(db.signoffs)
        .outerjoin(db.payments)
    )
    snapshot = (
        select(
            claims.c.record,
            claims.c.status,
            claims.c.attempts,
            claims.c.thread_id,
            claims.c.run_id,
            claims.c.source_claim_id,
            policy.c.value.label("policy"),
            customer.c.value.label("customer"),
            db.decisions.c.value.label("decision"),
            db.signoffs.c.value.label("sign_off"),
            db.payments.c.value.label("payment"),
        )
        .select_from(joined)
        .where(claims.c.claim_id == claim_id)
    )
    row = conn.execute(snapshot).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "Claim not found")
    values = dict(row)
    record = values.pop("record")
    query = (
        select(db.steps.c.thread_id, db.steps.c.message, db.steps.c.at)
        .where(db.steps.c.claim_id == claim_id)
        .order_by(db.steps.c.id)
    )
    return {
        **record,
        **values,
        "steps": [dict(r) for r in conn.execute(query).mappings()],
    }


def update(conn: Connection, claim_id: str, **values) -> None:
    conn.execute(
        db.claims.update().where(db.claims.c.claim_id == claim_id).values(**values)
    )


def timeline(conn: Connection, claim_id: str, step: Step) -> None:
    prior = select(db.steps.c.id).where(
        db.steps.c.claim_id == claim_id,
        db.steps.c.thread_id == step.thread_id,
        db.steps.c.event_key == step.event_key,
    )
    if conn.scalar(prior) is None:
        conn.execute(
            db.steps.insert().values(claim_id=claim_id, at=now(), **step.model_dump())
        )


def start(conn: Connection, claim_id: str, thread_id: str) -> None:
    row = claim_row(conn, claim_id, lock=True)
    if row["status"] == "waiting":
        update(
            conn,
            claim_id,
            status="in_progress",
            attempts=row["attempts"] + 1,
            thread_id=thread_id,
        )


def current(conn: Connection, claim_id: str, thread_id: str):
    row = claim_row(conn, claim_id, lock=True)
    if row["thread_id"] != thread_id:
        raise HTTPException(409, "This attempt is no longer current")
    return row


def reserve_model_call(conn: Connection, claim_id: str, thread_id: str) -> int:
    current(conn, claim_id, thread_id)
    used = conn.execute(
        select(func.count())
        .select_from(db.steps)
        .where(
            db.steps.c.claim_id == claim_id,
            db.steps.c.thread_id == thread_id,
            db.steps.c.event_key.startswith("model/"),
        )
    ).scalar_one()
    if used >= MAX_MODEL_CALLS:
        raise HTTPException(409, "Claim reached the 30-model-call limit")
    number = used + 1
    timeline(
        conn,
        claim_id,
        Step(
            thread_id=thread_id,
            event_key=f"model/{number}",
            message=f"Reviewing the evidence (model call {number}).",
        ),
    )
    return number


def decide(conn: Connection, claim_id: str, body: DecisionWrite) -> None:
    current(conn, claim_id, body.thread_id)
    decision = body.decision
    existing = saved(conn, db.decisions, claim_id)
    if existing:
        if {
            key: value
            for key, value in existing.items()
            if key != "payout_approval_limit"
        } == decision.model_dump():
            return
        raise HTTPException(409, "A different decision is already recorded")
    if decision.outcome != "approve" and decision.payout:
        raise HTTPException(409, "A decline or referral must have a zero payout")
    status = "decided"
    limit = reference(conn, "company")["payout_approval_limit"]
    if decision.outcome == "approve":
        status = "waiting_for_sign_off" if decision.payout > limit else "in_progress"
    conn.execute(
        db.decisions.insert().values(
            claim_id=claim_id,
            value={**decision.model_dump(), "payout_approval_limit": limit},
        )
    )
    update(conn, claim_id, status=status)
    timeline(
        conn,
        claim_id,
        Step(
            thread_id=body.thread_id,
            event_key="decision",
            message=f"Recorded decision: {decision.outcome}.",
        ),
    )
    if status == "waiting_for_sign_off":
        timeline(
            conn,
            claim_id,
            Step(
                thread_id=body.thread_id,
                event_key="hold",
                message="Waiting for handler sign-off.",
            ),
        )


def sign(conn: Connection, claim_id: str, handler: dict) -> bool:
    row = claim_row(conn, claim_id, lock=True)
    if row["source_claim_id"]:
        raise HTTPException(409, "An evaluation copy cannot be signed off")
    existing = saved(conn, db.signoffs, claim_id)
    if existing:
        return False
    if row["status"] != "waiting_for_sign_off":
        raise HTTPException(409, "This claim is not waiting for sign-off")
    if not handler["can_approve_over_limit"]:
        raise HTTPException(403, "Only a senior handler can sign off this payout")
    decision = saved(conn, db.decisions, claim_id)
    if not decision or decision["outcome"] != "approve" or decision["payout"] <= 0:
        raise HTTPException(409, "This claim has no approved payout to pay")
    value = {
        "handler_id": handler["handler_id"],
        "handler": handler["name"],
        "signed_at": now(),
    }
    conn.execute(db.signoffs.insert().values(claim_id=claim_id, value=value))
    conn.execute(
        db.payments.insert().values(
            claim_id=claim_id,
            value={
                "amount": decision["payout"],
                "paid_at": now(),
                "sign_off": value,
            },
        )
    )
    update(conn, claim_id, status="decided")
    timeline(
        conn,
        claim_id,
        Step(
            thread_id=row["thread_id"],
            event_key="signed",
            message=f"Signed off by {handler['name']}.",
        ),
    )
    timeline(
        conn,
        claim_id,
        Step(
            thread_id=row["thread_id"],
            event_key="paid",
            message=f"Paid ${decision['payout']:,.2f}.",
        ),
    )
    return True


def pay(conn: Connection, claim_id: str, amount: float) -> None:
    limit = reference(conn, "company")["payout_approval_limit"]
    if amount > limit:
        raise HTTPException(
            403,
            f"A payment over the approval limit of ${limit:,.2f} needs a "
            "handler's sign-off",
        )
    row = claim_row(conn, claim_id, lock=True)
    decision = saved(conn, db.decisions, claim_id)
    if not decision or decision["outcome"] != "approve" or amount != decision["payout"]:
        raise HTTPException(409, "Payment must match the recorded approval")
    if saved(conn, db.payments, claim_id):
        return
    approval = saved(conn, db.signoffs, claim_id)
    if amount > limit and not approval:
        raise HTTPException(403, "Handler sign-off is required")
    conn.execute(
        db.payments.insert().values(
            claim_id=claim_id,
            value={"amount": amount, "paid_at": now(), "sign_off": approval},
        )
    )
    update(conn, claim_id, status="decided")
    timeline(
        conn,
        claim_id,
        Step(
            thread_id=row["thread_id"],
            event_key="paid",
            message=f"Paid ${amount:,.2f}.",
        ),
    )


def fail(conn: Connection, claim_id: str, thread_id: str, message: str) -> None:
    current(conn, claim_id, thread_id)
    timeline(
        conn, claim_id, Step(thread_id=thread_id, event_key="error", message=message)
    )
    if not saved(conn, db.decisions, claim_id):
        update(conn, claim_id, status="waiting", thread_id=None)


def record_model_usage(conn: Connection, claim_id: str, body: ModelUsage) -> None:
    current(conn, claim_id, body.thread_id)
    conn.execute(
        db.model_calls.insert().values(
            claim_id=claim_id,
            thread_id=body.thread_id,
            run_id=body.run_id,
            model=body.model,
            input_tokens=body.input_tokens,
            output_tokens=body.output_tokens,
            cost=body.cost,
            at=now(),
        )
    )


def start_work(
    conn: Connection, claim_id: str, thread_id: str, run_id: str | None
) -> int:
    claim_row(conn, claim_id)
    result = conn.execute(
        db.claim_work.insert().values(
            claim_id=claim_id,
            thread_id=thread_id,
            run_id=run_id,
            started_at=now(),
        )
    )
    primary_key = result.inserted_primary_key
    if primary_key is None:
        raise RuntimeError("Work interval was not created")
    return int(primary_key[0])


def finish_work(conn: Connection, claim_id: str, work_id: int) -> None:
    row = (
        conn.execute(
            select(db.claim_work.c.started_at).where(
                db.claim_work.c.id == work_id,
                db.claim_work.c.claim_id == claim_id,
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise HTTPException(404, "Work interval not found")
    finished = datetime.now(UTC)
    started = datetime.fromisoformat(row["started_at"])
    conn.execute(
        db.claim_work.update()
        .where(db.claim_work.c.id == work_id)
        .values(
            finished_at=finished.isoformat(),
            seconds=(finished - started).total_seconds(),
        )
    )
