import time
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from backend import judge
from backend.main import app

client = TestClient(app)


def create_evaluation(size="tiny", n=5):
    response = client.post(
        "/api/runs",
        json={
            "kind": "evaluation",
            "n": n,
            "set_name": "evaluation",
            "size": size,
            "exclude": [],
            "version": 0,
            "round_id": "",
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def decide(claim_id, rationale):
    assert (
        client.post(
            f"/api/claims/{claim_id}/attempt", json={"thread_id": f"thread-{claim_id}"}
        ).status_code
        == 200
    )
    response = client.post(
        f"/api/claims/{claim_id}/decision",
        json={
            "thread_id": f"thread-{claim_id}",
            "decision": {
                "outcome": "approve",
                "payout": 50,
                "rationale": rationale,
                "policy_section": "Section 10",
            },
        },
    )
    assert response.status_code == 200, response.text


def finish(run_id):
    response = client.post(f"/api/runs/{run_id}/finish")
    assert response.status_code == 200, response.text
    return response.json()


def test_grade_keeps_jev_score_and_most_likely_letter(monkeypatch):
    calls = {}

    class Decisions:
        def create(self, **kwargs):
            calls.update(kwargs)
            return SimpleNamespace(
                answers={
                    "grade": SimpleNamespace(
                        score=2.37,
                        probabilities={"0": 0.1, "1": 0.2, "2": 0.6, "3": 0.1},
                    ),
                    "same_grounds": SimpleNamespace(noul=0.9),
                    "same_section": SimpleNamespace(noul=0.4),
                },
                usage=SimpleNamespace(cost=0.0003),
            )

    class FakeOpenRouter:
        alpha = SimpleNamespace(decisions=Decisions())

        def __init__(self, **kwargs):
            calls["client"] = kwargs

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

    monkeypatch.setattr(judge, "OpenRouter", FakeOpenRouter)
    monkeypatch.setenv("OPENROUTER_DECISIONS_URL", "http://judge.example")

    result = judge.grade(
        "Within the limit.",
        "approve",
        {
            "decision": "approve",
            "reason": "Within the per-item limit.",
            "reference": "Section 10",
        },
    )

    assert result == {
        "grade": 2.37,
        "letter": "B",
        "same_grounds": 0.9,
        "same_section": 0.4,
        "judge_cost": 0.0003,
    }
    assert calls["model"] == "typesafe/jev-1.13"
    assert calls["server_url"] == "http://judge.example"
    assert calls["retries"].strategy == "none"
    assert calls["timeout_ms"] == 10_000
    assert calls["state"]["handler"]["reference"] == "Section 10"
    assert set(calls["questions"]) == {"grade", "same_grounds", "same_section"}


def test_undecided_claims_are_graded_f_without_a_judge_call(monkeypatch):
    calls = []
    monkeypatch.setattr(judge, "grade", lambda *args: calls.append(args))

    run = create_evaluation()
    detail = finish(run["run_id"])

    assert calls == []
    assert detail["grade"] == 0.0
    assert detail["judge_cost"] == 0.0
    assert {row["letter"] for row in detail["claims"]} == {"F"}
    assert all(row["grade"] == 0.0 for row in detail["claims"])


def test_free_model_is_not_graded(monkeypatch):
    calls = []
    monkeypatch.setattr(judge, "grade", lambda *args: calls.append(args))
    monkeypatch.setenv("MODEL_NAME", "openrouter/free")

    run = create_evaluation()
    for claim_id in run["claim_ids"]:
        decide(claim_id, "The records support this decision.")
    detail = finish(run["run_id"])

    assert calls == []
    assert detail["judge_cost"] == 0.0
    assert detail["grade"] is None
    assert all("grade" not in row for row in detail["claims"])


def test_failed_judge_call_is_ungraded_and_excluded(monkeypatch):
    run = create_evaluation()
    for index, claim_id in enumerate(run["claim_ids"]):
        decide(claim_id, f"Rationale {index}")

    def flaky(rationale, decision, expected):
        if rationale == "Rationale 0":
            raise httpx.HTTPError("judge failed")
        return {
            "grade": 2.0,
            "letter": "B",
            "same_grounds": 0.8,
            "same_section": 0.7,
            "judge_cost": 0.0002,
        }

    monkeypatch.setattr(judge, "grade", flaky)
    detail = finish(run["run_id"])

    failed = detail["claims"][0]
    assert "grade" not in failed
    assert detail["grade"] == pytest.approx(2.0)
    assert detail["judge_cost"] == pytest.approx(0.0008)
    assert detail["total_cost"] == 0.0


def test_grade_average_is_hand_computed(monkeypatch):
    run = create_evaluation()
    for index, claim_id in enumerate(run["claim_ids"]):
        decide(claim_id, f"Rationale {index}")
    grades = {
        f"Rationale {index}": value for index, value in enumerate([3, 2, 1, 0, 2])
    }

    monkeypatch.setattr(
        judge,
        "grade",
        lambda rationale, decision, expected: {
            "grade": grades[rationale],
            "letter": judge.GRADES[int(grades[rationale])],
            "same_grounds": 0.5,
            "same_section": 0.49,
            "judge_cost": 0.0001,
        },
    )
    detail = finish(run["run_id"])

    assert detail["grade"] == pytest.approx(1.6)
    assert detail["judge_cost"] == pytest.approx(0.0005)
    assert [row["letter"] for row in detail["claims"]] == ["A", "B", "C", "F", "B"]


def test_grading_25_claims_runs_in_parallel(monkeypatch):
    run = create_evaluation(size="full")
    assert len(run["claim_ids"]) == 25
    for index, claim_id in enumerate(run["claim_ids"]):
        decide(claim_id, f"Rationale {index}")

    def slow(rationale, decision, expected):
        time.sleep(0.2)
        return {
            "grade": 2.0,
            "letter": "B",
            "same_grounds": 0.8,
            "same_section": 0.7,
            "judge_cost": 0.0001,
        }

    monkeypatch.setattr(judge, "grade", slow)
    started = time.perf_counter()
    detail = finish(run["run_id"])
    elapsed = time.perf_counter() - started

    assert len([row for row in detail["claims"] if row.get("letter") == "B"]) == 25
    assert elapsed < 3.0
