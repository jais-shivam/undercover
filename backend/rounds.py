"""Improvement rounds, their state and the keep-or-roll-back rule."""

from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.engine import Connection

from backend import configuration, records, runs
from backend import database as db
from backend.auth import agent_or_handler, require_agent
from backend.contracts import (
    MAX_MODEL_CALLS,
    ImproverCallWrite,
    RoundCandidateWrite,
    RoundEvaluationStart,
    RoundFinishWrite,
    RoundProposalWrite,
    RoundRecipeWrite,
    RoundReviewWrite,
    RoundStageWrite,
    RoundStopWrite,
    RunCreate,
)

router = APIRouter(prefix="/api")
RULE = (
    "A new version is kept when it meets the objectives, at least one measure "
    "improves by more than its noise and none gets worse by more than the tolerance"
)
IMPROVEMENT_KEYS = (
    "objectives",
    "noise",
    "tolerance",
    "round_limit",
    "improver_concurrency",
)
OPEN_STATUSES = ("running", "waiting")
EVALUATION_RUNS = 1
HELD_OUT_RUNS = 2


def round_row(conn: Connection, round_id: str, *, lock: bool = False):
    query = select(db.rounds).where(db.rounds.c.round_id == round_id)
    row = (
        conn.execute(query.with_for_update() if lock else query)
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise HTTPException(404, "Round not found")
    return row


def ensure_open(round_id: str, row) -> None:
    if row["status"] in ("finished", "stopped") or row["stop_requested"]:
        raise HTTPException(409, f"Round {round_id} is no longer open")


def model_allowances(conn: Connection) -> dict[str, dict]:
    return {row["model"]: row for row in records.reference(conn, "models")}


def settings_snapshot(conn: Connection) -> dict:
    return {
        key: conn.scalar(select(db.settings.c.value).where(db.settings.c.key == key))
        for key in IMPROVEMENT_KEYS
    }


def round_cost(conn: Connection, round_id: str) -> float:
    parts = round_cost_parts(conn, round_id)
    return round(parts["improver"] + parts["evaluation"] + parts["judge"], 6)


def round_cost_parts(conn: Connection, round_id: str) -> dict[str, float]:
    improver = conn.scalar(
        select(func.coalesce(func.sum(db.improver_calls.c.cost), 0.0)).where(
            db.improver_calls.c.round_id == round_id
        )
    )
    run_ids = select(db.runs.c.run_id).where(db.runs.c.round_id == round_id)
    model_cost = conn.scalar(
        select(func.coalesce(func.sum(db.model_calls.c.cost), 0.0)).where(
            db.model_calls.c.run_id.in_(run_ids)
        )
    )
    judge_cost = conn.scalar(
        select(func.coalesce(func.sum(db.runs.c.judge_cost), 0.0)).where(
            db.runs.c.round_id == round_id
        )
    )
    return {
        "improver": round(float(improver or 0), 6),
        "evaluation": round(float(model_cost or 0), 6),
        "judge": round(float(judge_cost or 0), 6),
    }


def sync_cost(conn: Connection, round_id: str) -> float:
    cost = round_cost(conn, round_id)
    conn.execute(
        db.rounds.update().where(db.rounds.c.round_id == round_id).values(cost=cost)
    )
    return cost


def completed_runs(conn: Connection, version: int, set_name: str) -> int:
    return int(
        conn.scalar(
            select(func.count())
            .select_from(db.runs)
            .where(
                db.runs.c.version_id == version,
                db.runs.c.kind == "evaluation",
                db.runs.c.status == "finished",
                db.runs.c.size == "full",
                db.runs.c.set_name == set_name,
                db.runs.c.round_id.is_not(None),
            )
        )
        or 0
    )


def observed_costs(conn: Connection) -> dict[str, float]:
    claim_counts = (
        select(
            db.run_claims.c.run_id,
            func.count(db.run_claims.c.claim_id).label("claims"),
        )
        .group_by(db.run_claims.c.run_id)
        .subquery()
    )
    model_costs = (
        select(
            db.model_calls.c.run_id,
            func.sum(db.model_calls.c.cost).label("cost"),
        )
        .group_by(db.model_calls.c.run_id)
        .subquery()
    )
    rows = conn.execute(
        select(
            db.runs.c.model,
            model_costs.c.cost,
            claim_counts.c.claims,
        )
        .select_from(db.runs)
        .join(model_costs, model_costs.c.run_id == db.runs.c.run_id)
        .join(claim_counts, claim_counts.c.run_id == db.runs.c.run_id)
        .where(db.runs.c.status == "finished")
    ).mappings()
    observed: dict[str, float] = {}
    for row in rows:
        if not row["claims"]:
            continue
        cost = float(row["cost"] or 0) / int(row["claims"])
        observed[row["model"]] = max(observed.get(row["model"], 0.0), cost)
    return observed


def price_ratio(target: dict, base: dict) -> float:
    ratios = []
    for key in ("input_price_per_million", "output_price_per_million"):
        base_price = float(base[key])
        if base_price > 0:
            ratios.append(float(target[key]) / base_price)
    return max(ratios) if ratios else 1.0


def estimate_per_claim(conn: Connection, model: str) -> float:
    observed = observed_costs(conn)
    if model in observed:
        return observed[model]
    current_model = configuration.current_version(conn)["model"]
    base = observed.get(current_model)
    if base is None:
        return 0.0
    if model == current_model:
        return base
    allowances = model_allowances(conn)
    if model not in allowances or current_model not in allowances:
        return base
    return base * price_ratio(allowances[model], allowances[current_model])


def evaluation_estimate(
    conn: Connection, version: int, set_name: str, size: str
) -> float:
    row = configuration.version_row(conn, version)
    claims = len(runs.evaluation_sources(conn, set_name, size))
    return round(claims * estimate_per_claim(conn, row["model"]), 6)


def proposal_changes(conn: Connection, round_row, proposal: dict) -> dict | None:
    payload = proposal["payload"]
    if proposal["kind"] == "change":
        base_version = int(
            payload.get("base_version")
            or configuration.current_version(conn)["version"]
        )
        return configuration.changes(
            configuration.version_row(conn, base_version),
            payload,
        )
    base_version = int(payload.get("base_version") or round_row["recipe_version"])
    old = conn.scalar(
        select(db.recipes.c.recipe).where(db.recipes.c.version == base_version)
    )
    if old is None:
        return None
    return {
        "instructions": configuration.instruction_changes(old, payload["recipe"]),
    }


def round_detail(conn: Connection, round_id: str) -> dict:
    row = dict(round_row(conn, round_id))
    cost = round_cost(conn, round_id)
    proposals = [
        dict(item)
        for item in conn.execute(
            select(db.proposals)
            .where(db.proposals.c.round_id == round_id)
            .order_by(db.proposals.c.created_at, db.proposals.c.proposal_id)
        ).mappings()
    ]
    reviews = [
        dict(item)
        for item in conn.execute(
            select(db.reviews)
            .join(db.proposals, db.proposals.c.proposal_id == db.reviews.c.proposal_id)
            .where(db.proposals.c.round_id == round_id)
            .order_by(db.reviews.c.id)
        ).mappings()
    ]
    by_proposal: dict[str, list[dict]] = {}
    for review in reviews:
        by_proposal.setdefault(review["proposal_id"], []).append(review)
    for proposal in proposals:
        proposal["changes"] = proposal_changes(conn, row, proposal)
        proposal["reviews"] = by_proposal.get(proposal["proposal_id"], [])
    current_proposal = next(
        (
            proposal
            for proposal in proposals
            if proposal["proposal_id"] == row["proposal_id"]
        ),
        proposals[-1] if proposals else None,
    )
    run_rows = conn.execute(
        select(db.runs)
        .where(db.runs.c.round_id == round_id)
        .order_by(db.runs.c.started_at)
    ).mappings()
    run_items = []
    for run in run_rows:
        model_cost, _ = runs.run_totals(conn, run["run_id"])
        run_items.append(
            {
                "run_id": run["run_id"],
                "kind": run["kind"],
                "status": run["status"],
                "set_name": run["set_name"],
                "size": run["size"],
                "version_id": run["version_id"],
                "model": run["model"],
                "n": run["n"],
                "total_cost": model_cost,
                "judge_cost": run["judge_cost"] or 0.0,
                "started_at": run["started_at"],
                "finished_at": run["finished_at"],
            }
        )
    return {
        **row,
        "cost": cost,
        "cost_breakdown": round_cost_parts(conn, round_id),
        "proposal": current_proposal,
        "proposals": proposals,
        "reviews": reviews,
        "runs": run_items,
    }


def recipe_versions(conn: Connection) -> list[dict]:
    rows = [
        dict(row)
        for row in conn.execute(
            select(db.recipes).order_by(db.recipes.c.version)
        ).mappings()
    ]
    previous = None
    for row in rows:
        row["changes"] = (
            {"instructions": configuration.instruction_changes(previous, row["recipe"])}
            if previous is not None
            else None
        )
        previous = row["recipe"]
    return list(reversed(rows))


def earlier_rounds(conn: Connection, round_id: str) -> list[dict]:
    rows = conn.execute(
        select(db.rounds)
        .where(db.rounds.c.round_id != round_id)
        .order_by(db.rounds.c.started_at.desc())
    ).mappings()
    result = []
    for row in rows:
        version = None
        if row["version_id"] is not None:
            candidate = configuration.version_row(conn, row["version_id"])
            version = {
                "version": candidate["version"],
                "model": candidate["model"],
                "reasoning_effort": candidate["reasoning_effort"],
                "reason": candidate["reason"],
            }
        result.append(
            {
                "round_id": row["round_id"],
                "recipe_version": row["recipe_version"],
                "version_id": row["version_id"],
                "version": version,
                "verdict": row["verdict"],
                "why": row["why"],
                "held_out_before": (row["before_scores"] or {}).get("held_out"),
                "held_out_after": (row["after_scores"] or {}).get("held_out"),
                "cost": round_cost(conn, row["round_id"]),
                "started_at": row["started_at"],
                "finished_at": row["finished_at"],
            }
        )
    return result


def evaluation_decisions(conn: Connection, run_id: str) -> dict:
    detail = runs.run_detail(conn, run_id)
    keys = {
        row["claim_id"]: row
        for row in conn.execute(
            select(db.answer_key).where(db.answer_key.c.set_name == "evaluation")
        ).mappings()
    }

    def beside_handler(claim: dict) -> dict:
        key = keys[claim["source_claim_id"]]
        agent = claim["decision"] or {
            "outcome": "refer",
            "payout": 0.0,
            "rationale": "The agent did not record a decision.",
        }
        return {
            "claim_id": claim["source_claim_id"],
            "summary": claim["summary"],
            "agent": {
                "decision": agent["outcome"],
                "payout": agent["payout"],
                "rationale": agent["rationale"],
            },
            "handler": {
                "decision": key["decision"],
                "payout": key["payout"],
                "reason": key["reason"],
                "reference": key["reference"],
            },
            "judge": {
                "grade": claim.get("grade"),
                "letter": claim.get("letter"),
                "same_grounds": claim.get("same_grounds"),
                "same_section": claim.get("same_section"),
            },
        }

    wrong = [beside_handler(claim) for claim in detail["claims"] if not claim["right"]]
    right = [beside_handler(claim) for claim in detail["claims"] if claim["right"]]
    right.sort(
        key=lambda item: (
            item["judge"]["grade"] is not None,
            item["judge"]["grade"] if item["judge"]["grade"] is not None else 0.0,
            item["claim_id"],
        )
    )
    return {"wrong": wrong, "explained_least_well": right[:5]}


def round_view(conn: Connection, round_id: str) -> dict:
    row = dict(round_row(conn, round_id))
    current = configuration.current_version(conn)
    scoreboard = configuration.version_scores(conn, current["version"])
    latest_evaluation = conn.scalar(
        select(db.runs.c.run_id)
        .where(
            db.runs.c.version_id == current["version"],
            db.runs.c.kind == "evaluation",
            db.runs.c.status == "finished",
            db.runs.c.size == "full",
            db.runs.c.set_name == "evaluation",
            db.runs.c.round_id.is_not(None),
        )
        .order_by(db.runs.c.started_at.desc())
        .limit(1)
    )
    evaluation_set = (
        evaluation_decisions(conn, latest_evaluation)
        if latest_evaluation is not None
        else {"wrong": [], "explained_least_well": []}
    )
    remaining = max(
        0.0, float(row["settings"]["round_limit"]) - round_cost(conn, round_id)
    )
    recipe = conn.scalar(
        select(db.recipes.c.recipe).where(db.recipes.c.version == row["recipe_version"])
    )
    return {
        "round_id": round_id,
        "recipe_version": row["recipe_version"],
        "recipe": recipe or "",
        "current_version": {
            "version": current["version"],
            "instructions": current["instructions"],
            "model": current["model"],
            "reasoning_effort": current["reasoning_effort"],
        },
        "scores": scoreboard,
        "evaluation_set": evaluation_set,
        "earlier_rounds": earlier_rounds(conn, round_id),
        "objectives_on_the_held_out_set": row["settings"]["objectives"],
        "noise": row["settings"]["noise"],
        "tolerance": row["settings"]["tolerance"],
        "rule": RULE,
        "budget_left": round(remaining, 6),
        "models_allowed": model_allowances(conn),
    }


def create_round(conn: Connection) -> dict:
    active_run = conn.scalar(
        select(func.count()).select_from(db.runs).where(db.runs.c.status == "running")
    )
    if active_run:
        raise HTTPException(409, "A dispatch or evaluation is already running")
    open_round = conn.scalar(
        select(func.count())
        .select_from(db.rounds)
        .where(db.rounds.c.status.in_(OPEN_STATUSES))
    )
    if open_round:
        raise HTTPException(409, "An improvement round is already open")
    latest_recipe = conn.scalar(select(func.max(db.recipes.c.version))) or 1
    now = records.now()
    round_id = f"round-{uuid4().hex[:12]}"
    conn.execute(
        db.rounds.insert().values(
            round_id=round_id,
            status="running",
            stage="baseline",
            recipe_version=int(latest_recipe),
            settings=settings_snapshot(conn),
            version_id=None,
            proposal_id=None,
            before_scores=None,
            after_scores=None,
            verdict=None,
            why="",
            started_at=now,
            finished_at=None,
            updated_at=now,
            stop_requested=False,
            cost=0.0,
        )
    )
    return round_detail(conn, round_id)


def update_stage(conn: Connection, round_id: str, body: RoundStageWrite) -> dict:
    row = round_row(conn, round_id, lock=True)
    ensure_open(round_id, row)
    now = records.now()
    values = {
        "status": body.status,
        "stage": body.stage,
        "updated_at": now,
        "finished_at": now if body.status in ("finished", "stopped") else None,
    }
    conn.execute(
        db.rounds.update().where(db.rounds.c.round_id == round_id).values(values)
    )
    sync_cost(conn, round_id)
    return round_detail(conn, round_id)


def create_proposal(conn: Connection, round_id: str, body: RoundProposalWrite) -> dict:
    row = round_row(conn, round_id, lock=True)
    existing = (
        conn.execute(
            select(db.proposals).where(db.proposals.c.proposal_id == body.proposal_id)
        )
        .mappings()
        .one_or_none()
    )
    if existing is not None:
        if existing["round_id"] != round_id:
            raise HTTPException(409, "The proposal ID is already in use")
        return round_detail(conn, round_id)
    ensure_open(round_id, row)
    if body.kind == "change":
        model = str(body.payload.get("model", ""))
        effort = str(body.payload.get("reasoning_effort", ""))
        allowed = model_allowances(conn).get(model, {}).get("reasoning_efforts", [])
        if not body.payload.get("instructions") or effort not in allowed:
            raise HTTPException(422, "The model or reasoning effort is not allowed")
    elif not body.payload.get("recipe"):
        raise HTTPException(422, "The recipe proposal needs a recipe")
    now = records.now()
    conn.execute(
        db.proposals.insert().values(
            proposal_id=body.proposal_id,
            round_id=round_id,
            kind=body.kind,
            payload=body.payload,
            reason=body.reason,
            status="waiting",
            created_at=now,
        )
    )
    conn.execute(
        db.rounds.update()
        .where(db.rounds.c.round_id == round_id)
        .values(
            status="waiting",
            stage="change_review" if body.kind == "change" else "recipe_review",
            proposal_id=body.proposal_id,
            updated_at=now,
        )
    )
    sync_cost(conn, round_id)
    return round_detail(conn, round_id)


def record_review(conn: Connection, round_id: str, body: RoundReviewWrite) -> dict:
    row = round_row(conn, round_id, lock=True)
    ensure_open(round_id, row)
    active_run = conn.scalar(
        select(func.count()).select_from(db.runs).where(db.runs.c.status == "running")
    )
    if active_run:
        raise HTTPException(409, "A dispatch or evaluation is already running")
    proposal = (
        conn.execute(
            select(db.proposals).where(
                db.proposals.c.proposal_id == body.proposal_id,
                db.proposals.c.round_id == round_id,
            )
        )
        .mappings()
        .one_or_none()
    )
    if proposal is None:
        raise HTTPException(404, "Proposal not found")
    if proposal["status"] != "waiting":
        raise HTTPException(409, "This proposal is no longer waiting for review")
    now = records.now()
    conn.execute(
        db.reviews.insert().values(
            proposal_id=body.proposal_id,
            decision=body.decision,
            reason=body.reason,
            reviewed_by=body.reviewed_by,
            reviewed_at=now,
        )
    )
    conn.execute(
        db.proposals.update()
        .where(db.proposals.c.proposal_id == body.proposal_id)
        .values(status="approved" if body.decision == "approve" else "rejected")
    )
    conn.execute(
        db.rounds.update()
        .where(db.rounds.c.round_id == round_id)
        .values(status="running", updated_at=now)
    )
    return round_detail(conn, round_id)


def record_improver_call(
    conn: Connection, round_id: str, body: ImproverCallWrite
) -> dict:
    row = round_row(conn, round_id, lock=True)
    if row["status"] == "finished":
        raise HTTPException(409, f"Round {round_id} has finished")
    count = int(
        conn.scalar(
            select(func.count())
            .select_from(db.improver_calls)
            .where(db.improver_calls.c.round_id == round_id)
        )
        or 0
    )
    if count >= MAX_MODEL_CALLS:
        raise HTTPException(409, "The improver reached the 30-model-call limit")
    conn.execute(
        db.improver_calls.insert().values(
            round_id=round_id,
            model=body.model,
            input_tokens=body.input_tokens,
            output_tokens=body.output_tokens,
            cost=body.cost,
            at=records.now(),
        )
    )
    conn.execute(
        db.rounds.update()
        .where(db.rounds.c.round_id == round_id)
        .values(updated_at=records.now())
    )
    cost = sync_cost(conn, round_id)
    return {"calls": count + 1, "cost": cost}


def create_evaluation(
    conn: Connection, round_id: str, body: RoundEvaluationStart
) -> dict:
    row = round_row(conn, round_id, lock=True)
    ensure_open(round_id, row)
    estimate = evaluation_estimate(conn, body.version, body.set_name, body.size)
    remaining = float(row["settings"]["round_limit"]) - round_cost(conn, round_id)
    if estimate > remaining:
        raise HTTPException(
            409,
            f"This evaluation could cost about ${estimate:.2f} and "
            f"${max(0.0, remaining):.2f} of the round's limit is left",
        )
    created = runs.create_run(
        conn,
        RunCreate(
            kind="evaluation",
            n=int(row["settings"]["improver_concurrency"]),
            set_name=body.set_name,
            size=body.size,
            exclude=[],
            version=body.version,
            round_id=round_id,
        ),
    )
    conn.execute(
        db.rounds.update()
        .where(db.rounds.c.round_id == round_id)
        .values(updated_at=records.now())
    )
    sync_cost(conn, round_id)
    return created


def approved_review(conn: Connection, proposal_id: str) -> dict:
    review = (
        conn.execute(
            select(db.reviews)
            .where(
                db.reviews.c.proposal_id == proposal_id,
                db.reviews.c.decision == "approve",
            )
            .order_by(db.reviews.c.id.desc())
            .limit(1)
        )
        .mappings()
        .one_or_none()
    )
    if review is None:
        raise HTTPException(409, "This proposal has not been approved")
    return dict(review)


def create_candidate_version(
    conn: Connection, round_id: str, body: RoundCandidateWrite
) -> dict:
    row = round_row(conn, round_id, lock=True)
    ensure_open(round_id, row)
    proposal = (
        conn.execute(
            select(db.proposals).where(
                db.proposals.c.proposal_id == body.proposal_id,
                db.proposals.c.round_id == round_id,
                db.proposals.c.kind == "change",
            )
        )
        .mappings()
        .one_or_none()
    )
    if proposal is None or proposal["status"] != "approved":
        raise HTTPException(409, "The change proposal has not been approved")
    existing = (
        conn.execute(
            select(db.configuration_versions)
            .where(db.configuration_versions.c.round_id == round_id)
            .order_by(db.configuration_versions.c.version.desc())
            .limit(1)
        )
        .mappings()
        .one_or_none()
    )
    if existing is not None:
        return dict(existing)
    payload = proposal["payload"]
    if (
        body.instructions != payload.get("instructions")
        or body.model != payload.get("model")
        or body.reasoning_effort != payload.get("reasoning_effort")
    ):
        raise HTTPException(409, "The change does not match the approved proposal")
    allowances = model_allowances(conn)
    allowed = allowances.get(body.model, {}).get("reasoning_efforts", [])
    if body.reasoning_effort not in allowed:
        raise HTTPException(422, "The model or reasoning effort is not allowed")
    review = approved_review(conn, body.proposal_id)
    version = configuration.create_version(
        conn,
        configuration.VersionDraft(
            instructions=body.instructions,
            model=body.model,
            reasoning_effort=body.reasoning_effort,
            reason=proposal["reason"],
            proposed_by="Improver",
            approved_by=review["reviewed_by"],
            round_id=round_id,
        ),
    )
    conn.execute(
        db.rounds.update()
        .where(db.rounds.c.round_id == round_id)
        .values(
            version_id=version["version"],
            status="running",
            stage="candidate",
            updated_at=records.now(),
        )
    )
    return version


def create_recipe_version(
    conn: Connection, round_id: str, body: RoundRecipeWrite
) -> dict:
    row = round_row(conn, round_id, lock=True)
    ensure_open(round_id, row)
    proposal = (
        conn.execute(
            select(db.proposals).where(
                db.proposals.c.proposal_id == body.proposal_id,
                db.proposals.c.round_id == round_id,
                db.proposals.c.kind == "recipe",
            )
        )
        .mappings()
        .one_or_none()
    )
    if proposal is None or proposal["status"] != "approved":
        raise HTTPException(409, "The recipe proposal has not been approved")
    existing = (
        conn.execute(
            select(db.recipes)
            .where(db.recipes.c.round_id == round_id)
            .order_by(db.recipes.c.version.desc())
            .limit(1)
        )
        .mappings()
        .one_or_none()
    )
    if existing is not None:
        return dict(existing)
    if body.recipe != proposal["payload"].get("recipe"):
        raise HTTPException(409, "The recipe does not match the approved proposal")
    review = approved_review(conn, body.proposal_id)
    latest = conn.scalar(select(func.max(db.recipes.c.version))) or 0
    now = records.now()
    conn.execute(
        db.recipes.insert().values(
            version=int(latest) + 1,
            recipe=body.recipe,
            reason=proposal["reason"],
            proposed_by="Improver",
            approved_by=review["reviewed_by"],
            created_at=now,
            approved_at=now,
            round_id=round_id,
        )
    )
    conn.execute(
        db.rounds.update()
        .where(db.rounds.c.round_id == round_id)
        .values(updated_at=now)
    )
    return dict(
        conn.execute(select(db.recipes).where(db.recipes.c.version == int(latest) + 1))
        .mappings()
        .one()
    )


def compare(new: dict, old: dict, settings: dict) -> tuple[list[str], list[str]]:
    noise = settings["noise"]
    tolerance = settings["tolerance"]
    better: list[str] = []
    worse: list[str] = []
    for name in ("accuracy", "grade"):
        if new.get(name) is None or old.get(name) is None:
            continue
        if new[name] > old[name] + noise[name]:
            better.append(name)
        if new[name] < old[name] - tolerance[name]:
            worse.append(name)
    for name in ("model_cost_per_claim", "time_per_claim"):
        if new.get(name) is None or old.get(name) is None:
            continue
        if new[name] < old[name] * (1 - noise[name]):
            better.append(name)
        if new[name] > old[name] * (1 + tolerance[name]):
            worse.append(name)
    return better, worse


def keep_or_rollback(new: dict, old: dict, settings: dict) -> tuple[bool, str]:
    if new.get("grade") is None:
        return False, "it has no grade"
    missed = [
        name
        for name, floor in settings["objectives"].items()
        if new.get(name) is None or new[name] < floor
    ]
    if missed:
        return False, f"it missed the objectives on {', '.join(missed)}"
    better, worse = compare(new, old, settings)
    if worse:
        return False, f"{', '.join(worse)} got worse"
    if not better:
        return False, "no score improved by more than the noise"
    return True, f"{', '.join(better)} improved"


def apply_verdict(conn: Connection, round_id: str) -> dict:
    row = round_row(conn, round_id, lock=True)
    ensure_open(round_id, row)
    version_id = row["version_id"]
    if version_id is None:
        raise HTTPException(409, "The round has no candidate version")
    if row["verdict"]:
        return {
            "verdict": row["verdict"],
            "why": row["why"],
            "current_version": (
                version_id
                if row["verdict"] == "kept"
                else int(configuration.current_version(conn)["version"])
            ),
            "before_scores": row["before_scores"],
            "after_scores": row["after_scores"],
        }
    candidate_runs = list(
        conn.execute(
            select(db.runs).where(
                db.runs.c.round_id == round_id,
                db.runs.c.version_id == version_id,
                db.runs.c.kind == "evaluation",
                db.runs.c.size == "full",
            )
        ).mappings()
    )
    unfinished = [
        run
        for run in candidate_runs
        if run["status"] != "finished"
        or run["set_name"] not in ("evaluation", "held_out")
    ]
    counts = {
        set_name: sum(
            run["status"] == "finished" and run["set_name"] == set_name
            for run in candidate_runs
        )
        for set_name in ("evaluation", "held_out")
    }
    previous = int(configuration.current_version(conn)["version"])
    before = configuration.version_scores(conn, previous)
    after = configuration.version_scores(conn, version_id)
    if (
        unfinished
        or counts["evaluation"] < EVALUATION_RUNS
        or counts["held_out"] < HELD_OUT_RUNS
    ):
        keep = False
        why = "its evaluations were stopped or could not be completed"
    else:
        keep, why = keep_or_rollback(
            after["held_out"],
            before["held_out"],
            row["settings"],
        )
    if keep:
        configuration.set_current(conn, version_id)
    conn.execute(
        db.rounds.update()
        .where(db.rounds.c.round_id == round_id)
        .values(
            before_scores=before,
            after_scores=after,
            verdict="kept" if keep else "rolled_back",
            why=why,
            status="running",
            stage="verdict",
            updated_at=records.now(),
        )
    )
    return {
        "verdict": "kept" if keep else "rolled_back",
        "why": why,
        "current_version": version_id
        if keep
        else int(configuration.current_version(conn)["version"]),
        "before_scores": before,
        "after_scores": after,
    }


def finish_round(conn: Connection, round_id: str, body: RoundFinishWrite) -> dict:
    row = round_row(conn, round_id, lock=True)
    ensure_open(round_id, row)
    now = records.now()
    values = {
        "status": "finished",
        "stage": "finished",
        "finished_at": now,
        "updated_at": now,
    }
    if body.reason and not (row["verdict"] and row["why"]):
        values["why"] = body.reason
    conn.execute(
        db.rounds.update().where(db.rounds.c.round_id == round_id).values(values)
    )
    sync_cost(conn, round_id)
    return round_detail(conn, round_id)


def stop_round(conn: Connection, round_id: str, body: RoundStopWrite) -> dict:
    row = round_row(conn, round_id, lock=True)
    if row["status"] in ("finished", "stopped"):
        raise HTTPException(409, "This round is not open")
    now = records.now()
    why = body.reason
    if row["verdict"] and row["why"]:
        why = f"{row['why']}. {body.reason}"
    conn.execute(
        db.rounds.update()
        .where(db.rounds.c.round_id == round_id)
        .values(
            stop_requested=True,
            status="stopped",
            stage="stopped",
            why=why,
            finished_at=now,
            updated_at=now,
        )
    )
    sync_cost(conn, round_id)
    return round_detail(conn, round_id)


@router.get("/rounds", operation_id="list_rounds")
def list_rounds(_: Annotated[dict | None, Depends(agent_or_handler)]) -> dict:
    """List improvement rounds, recipes and configuration versions."""
    with db.transaction() as conn:
        rounds = [
            round_detail(conn, row["round_id"])
            for row in conn.execute(
                select(db.rounds).order_by(
                    db.rounds.c.started_at.desc(), db.rounds.c.round_id.desc()
                )
            ).mappings()
        ]
        history = configuration.all_versions(conn)
        return {
            "rounds": rounds,
            "recipes": recipe_versions(conn),
            "current_version": history["current_version"],
            "versions": history["versions"],
        }


@router.get("/rounds/{round_id}", operation_id="get_round")
def read_round(
    round_id: str, _: Annotated[dict | None, Depends(agent_or_handler)]
) -> dict:
    """Read one improvement round with its proposals, reviews and runs."""
    with db.transaction() as conn:
        return round_detail(conn, round_id)


@router.get("/rounds/{round_id}/view", operation_id="get_round_view")
def read_view(
    round_id: str, _: Annotated[dict | None, Depends(agent_or_handler)]
) -> dict:
    """Build the improver's view without held-out claims or handler notes."""
    with db.transaction() as conn:
        return round_view(conn, round_id)


@router.get("/rounds/{round_id}/budget", operation_id="get_round_budget")
def read_budget(
    round_id: str, _: Annotated[dict | None, Depends(agent_or_handler)]
) -> dict:
    """Read a round's spending, remaining limit and stop state."""
    with db.transaction() as conn:
        row = round_row(conn, round_id)
        spent = round_cost(conn, round_id)
        limit = float(row["settings"]["round_limit"])
        return {
            "status": row["status"],
            "stopped": bool(row["stop_requested"] or row["status"] == "stopped"),
            "exhausted": spent >= limit,
            "limit": limit,
            "spent": spent,
            "remaining": max(0.0, limit - spent),
        }


@router.post("/rounds/records", operation_id="create_round_record")
def start_record(_: Annotated[None, Depends(require_agent)]) -> dict:
    """Create a new round record with the current settings and recipe snapshot."""
    with db.transaction(write=True) as conn:
        return create_round(conn)


@router.post("/rounds/stop-active", operation_id="stop_active_rounds")
def stop_active(_: Annotated[None, Depends(require_agent)]) -> dict:
    """Stop rounds that were still working when the agent service restarted."""
    with db.transaction(write=True) as conn:
        now = records.now()
        result = conn.execute(
            db.rounds.update()
            .where(db.rounds.c.status == "running")
            .values(
                stop_requested=True,
                status="stopped",
                stage="stopped",
                why="Stopped when the agent service restarted.",
                finished_at=now,
                updated_at=now,
            )
        )
        return {"stopped": result.rowcount}


@router.post("/rounds/{round_id}/stage", operation_id="update_round_stage")
def stage(
    round_id: str,
    body: RoundStageWrite,
    _: Annotated[None, Depends(require_agent)],
) -> dict:
    """Update a round's status and visible stage."""
    with db.transaction(write=True) as conn:
        return update_stage(conn, round_id, body)


@router.post("/rounds/{round_id}/proposals", operation_id="record_round_proposal")
def proposal(
    round_id: str,
    body: RoundProposalWrite,
    _: Annotated[None, Depends(require_agent)],
) -> dict:
    """Record a proposal and put its round into review."""
    with db.transaction(write=True) as conn:
        return create_proposal(conn, round_id, body)


@router.post("/rounds/{round_id}/reviews", operation_id="record_round_review")
def review(
    round_id: str,
    body: RoundReviewWrite,
    _: Annotated[None, Depends(require_agent)],
) -> dict:
    """Record a handler's approval or rejection before the improver resumes."""
    with db.transaction(write=True) as conn:
        return record_review(conn, round_id, body)


@router.post("/rounds/{round_id}/calls", operation_id="record_improver_call")
def call(
    round_id: str,
    body: ImproverCallWrite,
    _: Annotated[None, Depends(require_agent)],
) -> dict:
    """Record one improver model call and its cost."""
    with db.transaction(write=True) as conn:
        return record_improver_call(conn, round_id, body)


@router.post(
    "/rounds/{round_id}/evaluations",
    operation_id="create_round_evaluation",
)
def evaluation(
    round_id: str,
    body: RoundEvaluationStart,
    _: Annotated[None, Depends(require_agent)],
) -> dict:
    """Create a budget-checked evaluation as part of a round."""
    with db.transaction(write=True) as conn:
        return create_evaluation(conn, round_id, body)


@router.post(
    "/rounds/{round_id}/versions",
    operation_id="create_round_version",
)
def version(
    round_id: str,
    body: RoundCandidateWrite,
    _: Annotated[None, Depends(require_agent)],
) -> dict:
    """Create the candidate configuration version after a handler approves it."""
    with db.transaction(write=True) as conn:
        return create_candidate_version(conn, round_id, body)


@router.post(
    "/rounds/{round_id}/recipes",
    operation_id="create_round_recipe",
)
def recipe(
    round_id: str,
    body: RoundRecipeWrite,
    _: Annotated[None, Depends(require_agent)],
) -> dict:
    """Create the next recipe version after a handler approves it."""
    with db.transaction(write=True) as conn:
        return create_recipe_version(conn, round_id, body)


@router.post("/rounds/{round_id}/verdict", operation_id="apply_round_verdict")
def verdict(round_id: str, _: Annotated[None, Depends(require_agent)]) -> dict:
    """Apply the held-out rule, keeping or rolling back the candidate version."""
    with db.transaction(write=True) as conn:
        return apply_verdict(conn, round_id)


@router.post("/rounds/{round_id}/finish", operation_id="finish_round")
def finish(
    round_id: str,
    body: RoundFinishWrite,
    _: Annotated[None, Depends(require_agent)],
) -> dict:
    """Mark an open round finished."""
    with db.transaction(write=True) as conn:
        return finish_round(conn, round_id, body)


@router.post("/rounds/{round_id}/stop-record", operation_id="stop_round_record")
def stop(
    round_id: str,
    body: RoundStopWrite,
    _: Annotated[None, Depends(require_agent)],
) -> dict:
    """Stop a round, keep its current version unchanged and refuse further writes."""
    with db.transaction(write=True) as conn:
        return stop_round(conn, round_id, body)
