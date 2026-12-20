"""Reseed the product's business records and checkpoints."""

import os
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import delete, table
from sqlalchemy.schema import CreateSchema

from backend import database as db
from backend.source import DATA, read_json


def seed() -> int:
    seeded_at = datetime.now(UTC).isoformat()
    with db.transaction(write=True) as conn:
        if conn.dialect.name == "postgresql":
            conn.execute(CreateSchema("undercover", if_not_exists=True))
        conn.exec_driver_sql("DROP TABLE IF EXISTS queue_run")
        conn.exec_driver_sql("DROP TABLE IF EXISTS todos")
        db.metadata.drop_all(conn)
        db.metadata.create_all(conn)
    with db.checkpoints():
        pass
    records = read_json("claims.json") + read_json("security/claims.json")
    refs = {}
    for key, paths in (
        ("policy_id", ("policies.json", "security/policies.json")),
        ("customer_id", ("customers.json", "security/customers.json")),
    ):
        for path in paths:
            refs.update({row[key]: row for row in read_json(path)})
    refs.update(
        {
            name: read_json(f"{name}.json")
            for name in ("plans", "company", "handlers", "improvement")
        }
    )
    free_model = os.getenv("MODEL_NAME")
    refs["models"] = (
        [
            {
                "model": free_model,
                "reasoning_efforts": ["default"],
                "input_price_per_million": 0,
                "output_price_per_million": 0,
            }
        ]
        if free_model
        else read_json("models.json")
    )
    refs["wording"] = (DATA / "policy_wording.md").read_text(encoding="utf-8")
    refs["manual"] = (DATA / "claims_manual.md").read_text(encoding="utf-8")
    refs["instructions"] = (
        Path(__file__).with_name("instructions.md").read_text(encoding="utf-8")
    )
    refs["recipe"] = (Path(__file__).with_name("recipe.md")).read_text(encoding="utf-8")
    refs["current_version"] = 1
    held_out = read_json("evals/held_out_claims.json")
    evaluation_keys = read_json("evals/decisions.json")
    held_out_keys = read_json("evals/held_out_decisions.json")
    with db.transaction(write=True) as conn:
        checkpoint_tables = (
            ("writes", "checkpoints")
            if conn.dialect.name == "sqlite"
            else ("checkpoint_writes", "checkpoint_blobs", "checkpoints")
        )
        for name in checkpoint_tables:
            conn.execute(delete(table(name)))
        for product_table in reversed(db.metadata.sorted_tables):
            conn.execute(product_table.delete())
        conn.execute(
            db.references.insert(),
            [{"key": key, "value": val} for key, val in refs.items()],
        )
        conn.execute(
            db.claims.insert(),
            [
                dict(
                    claim_id=r["claim_id"],
                    position=i,
                    record=r,
                    status="waiting",
                    attempts=0,
                )
                for i, r in enumerate(records)
            ],
        )
        conn.execute(
            db.held_out_claims.insert(),
            [
                {"claim_id": row["claim_id"], "position": i, "record": row}
                for i, row in enumerate(held_out)
            ],
        )
        conn.execute(
            db.answer_key.insert(),
            [
                {
                    "claim_id": row["claim_id"],
                    "set_name": set_name,
                    "decision": row["decision"],
                    "payout": row["payout"],
                    "reason": row["reason"],
                    "reference": row["reference"],
                    "tiny": row["tiny"],
                }
                for set_name, rows in (
                    ("evaluation", evaluation_keys),
                    ("held_out", held_out_keys),
                )
                for row in rows
            ],
        )
        model = free_model or "openai/gpt-6-luna"
        effort = "default" if free_model else "low"
        conn.execute(
            db.configuration_versions.insert(),
            {
                "version": 1,
                "instructions": refs["instructions"],
                "model": model,
                "reasoning_effort": effort,
                "reason": "The claim agent as delivered.",
                "proposed_by": "UnderCover",
                "approved_by": "UnderCover",
                "created_at": seeded_at,
                "approved_at": seeded_at,
            },
        )
        conn.execute(
            db.recipes.insert(),
            {
                "version": 1,
                "recipe": refs["recipe"],
                "reason": "The lab's first recipe.",
                "proposed_by": "UnderCover",
                "approved_by": "UnderCover",
                "created_at": seeded_at,
                "approved_at": seeded_at,
            },
        )
        improvement = refs["improvement"]
        conn.execute(
            db.settings.insert(),
            [
                {"key": key, "value": improvement[key]}
                for key in (
                    "objectives",
                    "noise",
                    "tolerance",
                    "round_limit",
                    "improver_concurrency",
                )
            ],
        )
    return len(records)


if __name__ == "__main__":
    print(f"Seeded {seed()} waiting claims. Queue progress and checkpoints cleared.")
