"""Versioned claim-agent configurations and their held-out scores."""

from dataclasses import dataclass
from difflib import ndiff
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.engine import Connection

from backend import database as db
from backend import records
from backend.auth import agent_or_handler, current_handler

router = APIRouter(prefix="/api")
MEASURES = (
    "decision_accuracy",
    "accuracy",
    "cost_of_mistakes",
    "straight_through",
    "model_cost_per_claim",
    "time_per_claim",
    "grade",
)


def current_version(conn: Connection) -> dict:
    version = records.reference(conn, "current_version")
    return version_row(conn, int(version))


def version_row(conn: Connection, version: int) -> dict:
    row = (
        conn.execute(
            select(db.configuration_versions).where(
                db.configuration_versions.c.version == version
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise HTTPException(404, "Configuration version not found")
    return dict(row)


def configuration(conn: Connection, version: int | None = None) -> dict:
    row = current_version(conn) if version is None else version_row(conn, version)
    return {
        "version": row["version"],
        "instructions": row["instructions"],
        "model": row["model"],
        "reasoning_effort": row["reasoning_effort"],
        "wording": records.reference(conn, "wording"),
    }


def instruction_changes(old: str, new: str) -> list[dict[str, str]]:
    return [
        {"kind": "added" if line.startswith("+ ") else "removed", "text": line[2:]}
        for line in ndiff(old.splitlines(), new.splitlines())
        if line.startswith(("+ ", "- "))
    ]


def changes(old: dict | None, new: dict) -> dict | None:
    if old is None:
        return None
    return {
        "instructions": instruction_changes(old["instructions"], new["instructions"]),
        "model": {"from": old["model"], "to": new["model"]},
        "reasoning_effort": {
            "from": old["reasoning_effort"],
            "to": new["reasoning_effort"],
        },
    }


def version_scores(conn: Connection, version: int) -> dict:
    from backend.runs import run_detail  # noqa: PLC0415

    run_ids = list(
        conn.scalars(
            select(db.runs.c.run_id)
            .where(
                db.runs.c.version_id == version,
                db.runs.c.kind == "evaluation",
                db.runs.c.status == "finished",
                db.runs.c.size == "full",
                db.runs.c.round_id.is_not(None),
            )
            .order_by(db.runs.c.started_at)
        )
    )
    result: dict[str, dict] = {}
    for set_name in ("evaluation", "held_out"):
        rows = []
        for run_id in run_ids:
            run = dict(
                conn.execute(select(db.runs).where(db.runs.c.run_id == run_id))
                .mappings()
                .one()
            )
            if run["set_name"] != set_name:
                continue
            rows.append(run_detail(conn, run_id))
        result[set_name] = {
            "runs": len(rows),
            **{
                name: (
                    round(
                        sum(row[name] for row in rows if row.get(name) is not None)
                        / max(1, sum(row.get(name) is not None for row in rows)),
                        4,
                    )
                    if any(row.get(name) is not None for row in rows)
                    else None
                )
                for name in MEASURES
            },
        }
    return result


def all_versions(conn: Connection) -> dict:
    rows = [
        dict(row)
        for row in conn.execute(
            select(db.configuration_versions).order_by(
                db.configuration_versions.c.version.desc()
            )
        ).mappings()
    ]
    versions = []
    previous = None
    for row in reversed(rows):
        if previous is not None:
            row["changes"] = changes(previous, row)
        else:
            row["changes"] = None
        row["scores"] = version_scores(conn, row["version"])
        versions.append(row)
        previous = row
    current = records.reference(conn, "current_version")
    return {"current_version": current, "versions": list(reversed(versions))}


@dataclass(frozen=True)
class VersionDraft:
    instructions: str
    model: str
    reasoning_effort: str
    reason: str
    proposed_by: str
    approved_by: str
    round_id: str | None = None


def create_version(conn: Connection, draft: VersionDraft) -> dict:
    latest = conn.scalar(select(func.max(db.configuration_versions.c.version))) or 0
    version = int(latest) + 1
    now = records.now()
    conn.execute(
        db.configuration_versions.insert().values(
            version=version,
            instructions=draft.instructions,
            model=draft.model,
            reasoning_effort=draft.reasoning_effort,
            reason=draft.reason,
            proposed_by=draft.proposed_by,
            approved_by=draft.approved_by,
            created_at=now,
            approved_at=now,
            round_id=draft.round_id,
        )
    )
    return version_row(conn, version)


def set_current(conn: Connection, version: int) -> None:
    conn.execute(
        db.references.update()
        .where(db.references.c.key == "current_version")
        .values(value=version)
    )


@router.get("/configuration", operation_id="get_current_configuration")
def current(_: Annotated[dict | None, Depends(agent_or_handler)]) -> dict:
    """Read the current claim-agent configuration without any scores."""
    with db.transaction() as conn:
        return configuration(conn)


@router.get("/configurations", operation_id="list_configurations")
def history(_: Annotated[dict, Depends(current_handler)]) -> dict:
    """List configuration versions, their changes and held-out scores."""
    with db.transaction() as conn:
        return all_versions(conn)


@router.get("/configurations/{version}", operation_id="get_configuration")
def read(version: int, _: Annotated[dict | None, Depends(agent_or_handler)]) -> dict:
    """Read one claim-agent configuration without any scores."""
    with db.transaction() as conn:
        return configuration(conn, version)
