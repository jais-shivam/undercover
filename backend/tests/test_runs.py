from datetime import UTC, datetime, timedelta
from typing import Literal

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from agent import api as agent_api
from agent import main as agent_main
from agent.tests.stubs import decision, screen_stub, stub
from backend import agent_service, records
from backend import database as db
from backend.contracts import RunCreate
from backend.database import checkpoints
from backend.main import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def stub_judge(monkeypatch):
    monkeypatch.setattr(
        "backend.judge.grade",
        lambda *args, **kwargs: {
            "grade": 2.0,
            "letter": "B",
            "same_grounds": 0.8,
            "same_section": 0.7,
            "judge_cost": 0.0002,
        },
    )


def run_body(
    kind: Literal["dispatch", "evaluation"] = "dispatch",
    n=3,
    set_name: Literal["", "evaluation", "held_out"] = "",
    size: Literal["", "full", "tiny"] = "",
    exclude=None,
):
    return RunCreate(
        kind=kind,
        n=n,
        set_name=set_name,
        size=size,
        exclude=exclude or [],
        version=0,
        round_id="",
    ).model_dump()


def create_run(**options):
    response = client.post("/api/runs", json=run_body(**options))
    assert response.status_code == 200, response.text
    return response.json()


def decide(claim_id, thread_id, outcome="refer", payout=0):
    assert (
        client.post(
            f"/api/claims/{claim_id}/attempt", json={"thread_id": thread_id}
        ).status_code
        == 200
    )
    response = client.post(
        f"/api/claims/{claim_id}/decision",
        json={
            "thread_id": thread_id,
            "decision": {
                "outcome": outcome,
                "payout": payout,
                "rationale": "The records support this decision.",
                "policy_section": "Section 10",
            },
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_dispatch_selection_and_one_active_run():
    client.post("/api/claims/CLM-1003/attempt", json={"thread_id": "active"})
    run = create_run(exclude=["CLM-1008"])
    claims = run["claim_ids"]
    assert claims[0] == "CLM-1001"
    assert "CLM-1008" not in claims
    assert "CLM-1003" in claims
    assert len(claims) == 25
    assert client.post("/api/runs", json=run_body()).status_code == 409
    assert client.get("/api/runs/current").json()["run_id"] == run["run_id"]


def test_summary_cost_and_time_come_from_records():
    run = create_run()
    run_id = run["run_id"]
    decide("CLM-1001", "a", "approve", 100)
    client.post("/api/claims/CLM-1001/pay", json={"amount": 100})
    decide("CLM-1008", "b", "decline")
    decide("CLM-1011", "c", "refer")
    decide("CLM-1018", "d", "approve", 1200)
    client.post("/api/claims/CLM-1010/attempt", json={"thread_id": "e"})
    with db.transaction(write=True) as conn:
        conn.execute(
            db.model_calls.insert(),
            [
                {
                    "claim_id": "CLM-1001",
                    "thread_id": "a",
                    "run_id": run_id,
                    "model": "openai/gpt-6-luna",
                    "input_tokens": 100,
                    "output_tokens": 20,
                    "cost": 0.01,
                    "at": records.now(),
                },
                {
                    "claim_id": "CLM-1008",
                    "thread_id": "b",
                    "run_id": run_id,
                    "model": "openai/gpt-6-luna",
                    "input_tokens": 100,
                    "output_tokens": 20,
                    "cost": 0.005,
                    "at": records.now(),
                },
            ],
        )
        conn.execute(
            db.claim_work.insert(),
            {
                "claim_id": "CLM-1001",
                "thread_id": "a",
                "run_id": run_id,
                "started_at": records.now(),
                "finished_at": records.now(),
                "seconds": 3.5,
            },
        )
    detail = client.post(f"/api/runs/{run_id}/finish").json()
    summary = detail["summary"]
    assert summary["claims"] == 26
    assert summary["approved"] == 2
    assert summary["declined"] == 1
    assert summary["referred"] == 1
    assert summary["waiting_for_sign_off"] == ["CLM-1018"]
    assert summary["still_in_progress"] == ["CLM-1010"]
    assert "CLM-1025" in summary["left_for_handler"]
    assert detail["total_cost"] == pytest.approx(0.015)
    assert detail["total_seconds"] == pytest.approx(3.5)


def test_evaluation_copies_are_isolated_and_checkpoints_are_cleared(monkeypatch):
    before = len(client.get("/api/claims").json())
    run = create_run(kind="evaluation", set_name="evaluation", size="tiny")
    run_id = run["run_id"]
    copy_id = run["claim_ids"][0]
    source_id = copy_id.removeprefix(f"EVAL-{run_id[:8]}-")
    assert copy_id == f"EVAL-{run_id[:8]}-{source_id}"
    assert len(run["claim_ids"]) == 5
    assert len(client.get("/api/claims").json()) == before
    copy = client.get(f"/api/claims/{copy_id}").json()
    assert copy["source_claim_id"] == source_id
    assert copy["decision"] is None
    assert "handler" not in copy
    assert "handler_id" not in copy

    monkeypatch.setattr(agent_api, "backend", lambda: client)
    held = agent_main.run(
        copy_id,
        "eval-thread",
        stub(decision(1200)),
        context=agent_main.RunContext(checker=screen_stub()),
    )
    assert held["status"] == "waiting_for_sign_off"
    assert client.post(f"/api/claims/{copy_id}/sign-off").status_code == 409
    detail = client.post(f"/api/runs/{run_id}/finish").json()
    assert detail["status"] == "finished"
    assert detail["summary"]["waiting_for_sign_off"] == [copy_id]
    with checkpoints() as saver:
        assert saver.get_tuple({"configurable": {"thread_id": "eval-thread"}}) is None


def test_held_out_tiny_selection():
    run = create_run(kind="evaluation", set_name="held_out", size="tiny", n=5)
    sources = {
        claim_id.removeprefix(f"EVAL-{run['run_id'][:8]}-")
        for claim_id in run["claim_ids"]
    }
    assert sources == {"CLM-1104", "CLM-1106", "CLM-1110", "CLM-1112", "CLM-1114"}


def test_scores_are_hand_computed():
    run = create_run(kind="evaluation", set_name="evaluation", size="tiny", n=5)
    assert len(run["claim_ids"]) == 5
    agents = {
        "CLM-1007": ("approve", 50),
        "CLM-1015": ("decline", 0),
        "CLM-1017": ("refer", 0),
        "CLM-1020": ("decline", 0),
        "CLM-1021": ("approve", 835),
    }
    with db.transaction() as conn:
        sources = {
            row["claim_id"]: row["source_claim_id"]
            for row in conn.execute(
                select(db.claims).where(db.claims.c.source_claim_id.is_not(None))
            ).mappings()
        }
    assert set(sources.values()) == set(agents)
    start = datetime(2026, 12, 1, tzinfo=UTC)
    for index, claim_id in enumerate(run["claim_ids"]):
        outcome, payout = agents[sources[claim_id]]
        decide(claim_id, f"eval-{index}", outcome, payout)
        seconds = 2 * (index + 1)
        with db.transaction(write=True) as conn:
            conn.execute(
                db.model_calls.insert(),
                {
                    "claim_id": claim_id,
                    "thread_id": f"eval-{index}",
                    "run_id": run["run_id"],
                    "model": "openai/gpt-6-luna",
                    "input_tokens": 10,
                    "output_tokens": 5,
                    "cost": 0.01,
                    "at": records.now(),
                },
            )
            conn.execute(
                db.claim_work.insert(),
                {
                    "claim_id": claim_id,
                    "thread_id": f"eval-{index}",
                    "run_id": run["run_id"],
                    "started_at": start.isoformat(),
                    "finished_at": (start + timedelta(seconds=seconds)).isoformat(),
                    "seconds": seconds,
                },
            )
    client.post(f"/api/runs/{run['run_id']}/finish")
    evaluation = client.get("/api/evaluations").json()[0]
    assert evaluation["decision_accuracy"] == pytest.approx(0.8)
    assert evaluation["accuracy"] == pytest.approx(0.6)
    assert evaluation["cost_of_mistakes"] == pytest.approx(1510)
    assert evaluation["straight_through"] == pytest.approx(0.8)
    assert evaluation["model_cost_per_claim"] == pytest.approx(0.01)
    assert evaluation["time_per_claim"] == pytest.approx(6)
    assert evaluation["run_seconds"] == pytest.approx(10)
    assert evaluation["grade"] == pytest.approx(2.0)
    assert evaluation["judge_cost"] == pytest.approx(0.001)
    assert all(row["letter"] == "B" for row in evaluation["claims"])
    assert all(
        row["same_grounds"] == pytest.approx(0.8) for row in evaluation["claims"]
    )
    assert all(
        row["same_section"] == pytest.approx(0.7) for row in evaluation["claims"]
    )
    misses = [row for row in evaluation["claims"] if not row["right"]]
    assert {row["source_claim_id"] for row in misses} == {"CLM-1020", "CLM-1021"}


def test_agent_service_unavailable_is_reported(monkeypatch):
    def offline(*args, **kwargs):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(agent_service.httpx, "post", offline)
    response = client.post(
        "/api/dispatches",
        json={
            "n": 3,
        },
    )
    assert response.status_code == 503
    assert response.json()["detail"] == "The agent service is not running"


def test_no_claim_operation_reads_the_answer_key():
    run = create_run(kind="evaluation", set_name="evaluation", size="tiny")
    body = client.get(f"/api/claims/{run['claim_ids'][0]}").text
    assert "handler_id" not in body
    assert "over_approval_limit" not in body
    with db.transaction() as conn:
        assert conn.scalar(select(func.count()).select_from(db.answer_key)) == 50
