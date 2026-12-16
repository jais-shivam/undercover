"""Grade evaluation rationales against the handlers' reference answers."""

import os
from concurrent.futures import ThreadPoolExecutor
from typing import cast

import httpx
from openrouter import OpenRouter
from openrouter.components.decisionsnoulanswer import DecisionsNoulAnswer
from openrouter.components.decisionsscoreanswer import DecisionsScoreAnswer
from openrouter.errors import OpenRouterError
from openrouter.utils.retries import BackoffStrategy, RetryConfig
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.engine import Connection

from backend import database as db
from backend import records

JEV = "typesafe/jev-1.13"
DEFAULT_DECISIONS_URL = "https://openrouter.ai"
TIMEOUT_MS = 10_000
GRADES = ["F", "C", "B", "A"]
RUBRIC = {
    "F": (
        "different grounds from the handler's reason, or it contradicts the "
        "handler's reason"
    ),
    "C": (
        "partly the same as the handler's reason: one of the handler's grounds or "
        "the section is missing, or it adds a ground the handler did not give"
    ),
    "B": (
        "the same grounds and the same section of the policy wording as the "
        "handler's reason"
    ),
    "A": (
        "the same grounds and section as the handler's reason, and clearly better "
        "expressed: clearer for the customer, with the section and the figures, "
        "shorter, and no jargon"
    ),
}
QUESTIONS = {
    "grade": {
        "type": "score",
        "instructions": (
            "An expert claims handler decided a travel insurance claim and gave "
            "`handler.reason`, resting on `handler.reference`. Grade how well "
            "`agent.rationale` explains the same decision."
        ),
        "criteria": [f"{letter}: {text}" for letter, text in RUBRIC.items()],
    },
    "same_grounds": {
        "type": "noul",
        "instructions": (
            "`agent.rationale` gives the same main grounds for the decision as "
            "`handler.reason`"
        ),
    },
    "same_section": {
        "type": "noul",
        "instructions": (
            "`agent.rationale` refers to the same section of the policy wording as "
            "`handler.reference`"
        ),
    },
}
FAILURES = (OpenRouterError, httpx.HTTPError, ValidationError)


def decisions_url() -> str:
    """The decisions origin for this call, defaulting to OpenRouter."""
    return os.getenv("OPENROUTER_DECISIONS_URL", DEFAULT_DECISIONS_URL)


def no_retry() -> RetryConfig:
    """The judge's single-attempt policy for the SDK."""
    return RetryConfig(
        strategy="none",
        backoff=BackoffStrategy(0, 0, 1, 0),
        retry_connection_errors=False,
    )


def grade(rationale: str, decision: str, expected: dict) -> dict:
    """Ask Jev to grade one rationale against the handler's reason and reference."""
    state = {
        "handler": {
            "decision": expected["decision"],
            "reason": expected["reason"],
            "reference": expected["reference"],
        },
        "agent": {"decision": decision, "rationale": rationale},
    }
    retries = no_retry()
    with OpenRouter(
        api_key=os.environ.get("OPENROUTER_API_KEY", ""),
        timeout_ms=TIMEOUT_MS,
        retry_config=retries,
    ) as client:
        response = client.alpha.decisions.create(
            model=JEV,
            state=state,
            questions=QUESTIONS,
            server_url=decisions_url(),
            timeout_ms=TIMEOUT_MS,
            retries=retries,
        )
    answers = response.answers
    score = cast(DecisionsScoreAnswer, answers["grade"])
    probabilities = score.probabilities or {}
    most_likely = max(probabilities, key=lambda grade: probabilities[grade])
    grounds = cast(DecisionsNoulAnswer, answers["same_grounds"])
    section = cast(DecisionsNoulAnswer, answers["same_section"])
    return {
        "grade": score.score,
        "letter": GRADES[int(most_likely)],
        "same_grounds": grounds.noul,
        "same_section": section.noul,
        "judge_cost": response.usage.cost or 0.0,
    }


def local_failure() -> dict:
    """Grade an undecided claim F without calling the judge."""
    return {
        "grade": 0.0,
        "letter": "F",
        "same_grounds": 0.0,
        "same_section": 0.0,
        "judge_cost": 0.0,
    }


def is_free(conn: Connection, model: str) -> bool:
    """True when the evaluation used the free route and cannot be graded."""
    if os.getenv("MODEL_NAME"):
        return True
    return any(
        row["model"] == model
        and row["input_price_per_million"] == 0
        and row["output_price_per_million"] == 0
        for row in records.reference(conn, "models")
    )


def grade_evaluation(run_id: str) -> None:
    """Grade every decided claim in a finished evaluation, in parallel."""
    with db.transaction() as conn:
        run = dict(
            conn.execute(select(db.runs).where(db.runs.c.run_id == run_id))
            .mappings()
            .one()
        )
        if run["judge_cost"] is not None:
            return
        if run["kind"] != "evaluation":
            return
        if is_free(conn, run["model"]):
            with db.transaction(write=True) as write:
                write.execute(
                    db.runs.update()
                    .where(db.runs.c.run_id == run_id)
                    .values(judge_cost=0.0)
                )
            return
        keys = {
            row["claim_id"]: row
            for row in conn.execute(
                select(db.answer_key).where(db.answer_key.c.set_name == run["set_name"])
            ).mappings()
        }
        rows = list(
            conn.execute(
                select(db.claims.c.claim_id, db.claims.c.source_claim_id)
                .join(db.run_claims, db.run_claims.c.claim_id == db.claims.c.claim_id)
                .where(db.run_claims.c.run_id == run_id)
            ).mappings()
        )
        work = [
            {
                "claim_id": row["claim_id"],
                "expected": keys[row["source_claim_id"]],
                "decision": records.saved(conn, db.decisions, row["claim_id"]),
            }
            for row in rows
        ]

    def one(item: dict) -> dict | None:
        decision = item["decision"]
        if decision is None:
            return {"claim_id": item["claim_id"], **local_failure()}
        try:
            return {
                "claim_id": item["claim_id"],
                **grade(
                    decision["rationale"],
                    decision["outcome"],
                    item["expected"],
                ),
            }
        except FAILURES:
            return None

    with ThreadPoolExecutor(max_workers=25) as pool:
        graded = [row for row in pool.map(one, work) if row is not None]
    with db.transaction(write=True) as conn:
        for row in graded:
            values = {key: value for key, value in row.items() if key != "claim_id"}
            conn.execute(
                db.grades.insert().values(claim_id=row["claim_id"], value=values)
            )
        conn.execute(
            db.runs.update()
            .where(db.runs.c.run_id == run_id)
            .values(judge_cost=sum(row["judge_cost"] for row in graded))
        )
