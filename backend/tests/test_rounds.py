import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend import agent_service, configuration, records, rounds, runs
from backend import database as db
from backend.auth import current_handler, senior_handler
from backend.main import app
from backend.seed import seed

client = TestClient(app)


@pytest.fixture(autouse=True)
def fresh_database():
    seed()


@pytest.fixture(scope="module", autouse=True)
def restore_database():
    yield
    seed()


def settings_body(values: dict) -> dict:
    return {
        "payout_approval_limit": values["payout_approval_limit"],
        "objectives": values["objectives"],
        "noise": values["noise"],
        "tolerance": values["tolerance"],
        "round_limit": values["round_limit"],
        "improver_concurrency": values["improver_concurrency"],
    }


def start_round() -> dict:
    response = client.post("/api/rounds/records")
    assert response.status_code == 200, response.text
    return response.json()


def propose(round_id: str, **values) -> dict:
    proposal_id = values.get("proposal_id", "proposal-1")
    kind = values.get("kind", "change")
    instructions = values.get("instructions", "Add a rule for delayed baggage.")
    model = values.get("model", "openai/gpt-6-luna")
    effort = values.get("effort", "medium")
    recipe = values.get("recipe", "1. Read the results and improve the recipe.")
    reason = values.get("reason", "The evaluation set missed delayed baggage.")
    payload = (
        {
            "instructions": instructions,
            "model": model,
            "reasoning_effort": effort,
            "base_version": 1,
        }
        if kind == "change"
        else {"recipe": recipe, "base_version": 1}
    )
    return client.post(
        f"/api/rounds/{round_id}/proposals",
        json={
            "proposal_id": proposal_id,
            "kind": kind,
            "payload": payload,
            "reason": reason,
        },
    ).json()


def review(round_id: str, proposal_id: str, decision: str = "approve") -> dict:
    response = client.post(
        f"/api/rounds/{round_id}/reviews",
        json={
            "proposal_id": proposal_id,
            "decision": decision,
            "reason": "Needs a sharper rule." if decision == "reject" else "",
            "reviewed_by": "Dana Whitfield",
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def insert_run(conn, run_id: str, **values) -> None:
    kind = values.get("kind", "evaluation")
    status = values.get("status", "finished")
    set_name = values.get("set_name", "evaluation")
    size = values.get("size", "full")
    version_id = values.get("version_id", 1)
    round_id = values.get("round_id")
    model = values.get("model", "openai/gpt-6-luna")
    judge_cost = values.get("judge_cost", 0.0)
    now = records.now()
    conn.execute(
        db.runs.insert().values(
            run_id=run_id,
            kind=kind,
            status=status,
            n=5,
            model=model,
            reasoning_effort="low",
            version_id=version_id,
            round_id=round_id,
            judge_cost=judge_cost,
            set_name=set_name,
            size=size,
            started_at=now,
            finished_at=now if status == "finished" else None,
            summary=None,
        )
    )


def test_a_proposal_changes_nothing_until_it_is_approved():
    round_record = start_round()
    round_id = round_record["round_id"]
    assert client.get("/api/configurations").json()["current_version"] == 1

    proposed = propose(round_id)
    assert proposed["status"] == "waiting"
    assert proposed["stage"] == "change_review"
    changes = client.get(f"/api/rounds/{round_id}").json()["proposal"]["changes"]
    assert {"kind": "added", "text": "Add a rule for delayed baggage."} in changes[
        "instructions"
    ]
    assert changes["reasoning_effort"] == {"from": "low", "to": "medium"}
    assert len(client.get("/api/configurations").json()["versions"]) == 1

    review(round_id, "proposal-1", "reject")
    refused = client.post(
        f"/api/rounds/{round_id}/versions",
        json={
            "proposal_id": "proposal-1",
            "instructions": "Add a rule for delayed baggage.",
            "model": "openai/gpt-6-luna",
            "reasoning_effort": "medium",
        },
    )
    assert refused.status_code == 409

    propose(round_id, proposal_id="proposal-2", instructions="Delay rule.")
    review(round_id, "proposal-2")
    created = client.post(
        f"/api/rounds/{round_id}/versions",
        json={
            "proposal_id": "proposal-2",
            "instructions": "Delay rule.",
            "model": "openai/gpt-6-luna",
            "reasoning_effort": "medium",
        },
    )
    assert created.status_code == 200, created.text
    assert created.json()["version"] == 2
    history = client.get("/api/configurations").json()
    assert history["current_version"] == 1
    assert history["versions"][0]["proposed_by"] == "Improver"
    assert history["versions"][0]["approved_by"] == "Dana Whitfield"


@pytest.mark.parametrize(
    "payload",
    [
        {
            "instructions": "Rule.",
            "model": "unknown/model",
            "reasoning_effort": "low",
        },
        {
            "instructions": "Rule.",
            "model": "openai/gpt-6-luna",
            "reasoning_effort": "high",
        },
        {
            "instructions": "",
            "model": "openai/gpt-6-luna",
            "reasoning_effort": "low",
        },
    ],
)
def test_invalid_change_proposals_are_refused_without_records(payload):
    round_id = start_round()["round_id"]
    response = client.post(
        f"/api/rounds/{round_id}/proposals",
        json={
            "proposal_id": "bad",
            "kind": "change",
            "payload": payload,
            "reason": "Try it.",
        },
    )
    assert response.status_code == 422
    detail = client.get(f"/api/rounds/{round_id}").json()
    assert detail["proposals"] == []
    assert len(client.get("/api/configurations").json()["versions"]) == 1


def test_round_start_and_review_are_refused_while_a_run_is_active():
    client.post(
        "/api/runs",
        json={
            "kind": "dispatch",
            "n": 3,
            "set_name": "",
            "size": "",
            "exclude": [],
            "version": 0,
            "round_id": "",
        },
    ).json()
    refused = client.post("/api/rounds/records")
    assert refused.status_code == 409
    assert client.get("/api/rounds").json()["rounds"] == []
    client.post("/api/runs/stop-active")

    round_id = start_round()["round_id"]
    propose(round_id)
    active = client.post(
        "/api/runs",
        json={
            "kind": "evaluation",
            "n": 5,
            "set_name": "evaluation",
            "size": "tiny",
            "exclude": [],
            "version": 0,
            "round_id": "",
        },
    )
    assert active.status_code == 200
    review_refused = client.post(
        f"/api/rounds/{round_id}/reviews",
        json={
            "proposal_id": "proposal-1",
            "decision": "approve",
            "reason": "",
            "reviewed_by": "Dana Whitfield",
        },
    )
    assert review_refused.status_code == 409
    detail = client.get(f"/api/rounds/{round_id}").json()
    assert detail["proposal"]["status"] == "waiting"
    assert detail["reviews"] == []
    client.post("/api/runs/stop-active")


def test_waiting_round_releases_the_run_slot_and_only_one_round_is_open():
    round_id = start_round()["round_id"]
    propose(round_id)
    assert client.post("/api/rounds/records").status_code == 409
    dispatch = client.post(
        "/api/runs",
        json={
            "kind": "dispatch",
            "n": 3,
            "set_name": "",
            "size": "",
            "exclude": [],
            "version": 0,
            "round_id": "",
        },
    )
    assert dispatch.status_code == 200
    client.post("/api/runs/stop-active")


def test_a_round_snapshots_its_improvement_settings():
    original = client.get("/api/settings").json()["values"]
    round_id = start_round()["round_id"]
    changed = {
        **original,
        "objectives": {"accuracy": 0.9, "grade": 2.0},
        "round_limit": 2.0,
        "improver_concurrency": 10,
    }
    saved = client.put("/api/settings", json=settings_body(changed))
    assert saved.status_code == 200
    snapshot = client.get(f"/api/rounds/{round_id}").json()["settings"]
    assert snapshot["objectives"] == original["objectives"]
    assert snapshot["round_limit"] == original["round_limit"]
    assert snapshot["improver_concurrency"] == original["improver_concurrency"]


def test_version_scores_count_only_whole_set_round_evaluations(monkeypatch):
    with db.transaction(write=True) as conn:
        insert_run(conn, "round-eval", round_id="round-1", set_name="evaluation")
        insert_run(conn, "round-held", round_id="round-1", set_name="held_out")
        insert_run(conn, "outside", round_id=None, set_name="evaluation")
        insert_run(conn, "tiny", round_id="round-1", set_name="evaluation", size="tiny")
        insert_run(
            conn, "running", round_id="round-1", set_name="evaluation", status="running"
        )
        insert_run(
            conn,
            "dispatch",
            round_id="round-1",
            kind="dispatch",
            set_name="",
            size="",
        )
    seen = []

    def detail(conn, run_id):
        seen.append(run_id)
        value = 0.8 if run_id == "round-eval" else 0.7
        return {
            "run_id": run_id,
            "decision_accuracy": value,
            "accuracy": value,
            "cost_of_mistakes": 10.0,
            "straight_through": value,
            "model_cost_per_claim": 0.01,
            "time_per_claim": 2.0,
            "grade": 2.0 if run_id == "round-eval" else 1.5,
        }

    monkeypatch.setattr(runs, "run_detail", detail)
    with db.transaction() as conn:
        scores = configuration.version_scores(conn, 1)
    assert set(seen) == {"round-eval", "round-held"}
    assert scores["evaluation"]["runs"] == 1
    assert scores["evaluation"]["accuracy"] == pytest.approx(0.8)
    assert scores["evaluation"]["grade"] == pytest.approx(2.0)
    assert scores["held_out"]["runs"] == 1
    assert scores["held_out"]["accuracy"] == pytest.approx(0.7)


def test_the_round_view_keeps_held_out_scores_only(monkeypatch):
    round_id = start_round()["round_id"]
    with db.transaction(write=True) as conn:
        insert_run(conn, "latest-evaluation", round_id=round_id, set_name="evaluation")
        held_ids = list(
            conn.scalars(
                select(db.answer_key.c.claim_id).where(
                    db.answer_key.c.set_name == "held_out"
                )
            )
        )
        evaluation_keys = list(
            conn.execute(
                select(db.answer_key).where(db.answer_key.c.set_name == "evaluation")
            ).mappings()
        )
        held_keys = list(
            conn.execute(
                select(db.answer_key).where(db.answer_key.c.set_name == "held_out")
            ).mappings()
        )
    unique_held = next(
        key
        for key in held_keys
        if key["reason"] not in {row["reason"] for row in evaluation_keys}
        and key["reference"] not in {row["reference"] for row in evaluation_keys}
    )
    monkeypatch.setattr(
        configuration,
        "version_scores",
        lambda conn, version: {
            "evaluation": {
                "runs": 1,
                "decision_accuracy": 0.8,
                "accuracy": 0.7,
                "cost_of_mistakes": 100.0,
                "straight_through": 0.8,
                "model_cost_per_claim": 0.01,
                "time_per_claim": 2.0,
                "grade": 2.0,
            },
            "held_out": {
                "runs": 2,
                "decision_accuracy": 0.75,
                "accuracy": 0.72,
                "cost_of_mistakes": 50.0,
                "straight_through": 0.8,
                "model_cost_per_claim": 0.02,
                "time_per_claim": 3.0,
                "grade": 1.8,
            },
        },
    )
    first, second = evaluation_keys[:2]
    monkeypatch.setattr(
        runs,
        "run_detail",
        lambda conn, run_id: {
            "claims": [
                {
                    "source_claim_id": first["claim_id"],
                    "summary": "Wrong claim",
                    "decision": {
                        "outcome": "refer",
                        "payout": 0.0,
                        "rationale": "Needs more evidence.",
                    },
                    "right": False,
                    "grade": 1.0,
                    "letter": "C",
                    "same_grounds": 0.4,
                    "same_section": 0.5,
                },
                {
                    "source_claim_id": second["claim_id"],
                    "summary": "Right claim",
                    "decision": {
                        "outcome": "approve",
                        "payout": 50.0,
                        "rationale": "Covered by the policy.",
                    },
                    "right": True,
                    "grade": 2.0,
                    "letter": "B",
                    "same_grounds": 0.9,
                    "same_section": 0.9,
                },
            ]
        },
    )
    view = client.get(f"/api/rounds/{round_id}/view").json()
    serialized = str(view)
    assert view["scores"]["held_out"]["accuracy"] == pytest.approx(0.72)
    assert view["evaluation_set"]["wrong"][0]["handler"]["reason"] == first["reason"]
    assert unique_held["claim_id"] not in serialized
    assert unique_held["reason"] not in serialized
    assert unique_held["reference"] not in serialized
    assert all(claim_id not in serialized for claim_id in held_ids)
    assert "held_out_claims" not in view


SETTINGS = {
    "objectives": {"accuracy": 0.6, "grade": 1.0},
    "noise": {
        "accuracy": 0.1,
        "grade": 0.15,
        "model_cost_per_claim": 0.15,
        "time_per_claim": 0.15,
    },
    "tolerance": {
        "accuracy": 0.1,
        "grade": 0.15,
        "model_cost_per_claim": 1.0,
        "time_per_claim": 0.25,
    },
}


@pytest.mark.parametrize(
    ("new", "keep", "why"),
    [
        (
            {
                "accuracy": 0.85,
                "grade": 1.8,
                "model_cost_per_claim": 0.01,
                "time_per_claim": 10.0,
            },
            True,
            "accuracy, grade, model_cost_per_claim improved",
        ),
        (
            {
                "accuracy": 0.55,
                "grade": 1.8,
                "model_cost_per_claim": 0.01,
                "time_per_claim": 10.0,
            },
            False,
            "it missed the objectives on accuracy",
        ),
        (
            {
                "accuracy": 0.9,
                "grade": 1.8,
                "model_cost_per_claim": 0.06,
                "time_per_claim": 10.0,
            },
            False,
            "model_cost_per_claim got worse",
        ),
        (
            {
                "accuracy": 0.75,
                "grade": 1.6,
                "model_cost_per_claim": 0.019,
                "time_per_claim": 9.8,
            },
            False,
            "no score improved by more than the noise",
        ),
        (
            {
                "accuracy": 0.9,
                "grade": None,
                "model_cost_per_claim": 0.01,
                "time_per_claim": 10.0,
            },
            False,
            "it has no grade",
        ),
        (
            {
                "accuracy": 0.7,
                "grade": 1.5,
                "model_cost_per_claim": 0.016,
                "time_per_claim": 10.0,
            },
            True,
            "model_cost_per_claim improved",
        ),
    ],
)
def test_keep_or_rollback_is_hand_computed(new, keep, why):
    old = {
        "accuracy": 0.7,
        "grade": 1.5,
        "model_cost_per_claim": 0.02,
        "time_per_claim": 10.0,
    }
    assert rounds.keep_or_rollback(new, old, SETTINGS) == (keep, why)


def test_apply_verdict_rolls_back_incomplete_candidate_evaluations(monkeypatch):
    round_id = start_round()["round_id"]
    propose(round_id)
    review(round_id, "proposal-1")
    client.post(
        f"/api/rounds/{round_id}/versions",
        json={
            "proposal_id": "proposal-1",
            "instructions": "Add a rule for delayed baggage.",
            "model": "openai/gpt-6-luna",
            "reasoning_effort": "medium",
        },
    )
    with db.transaction(write=True) as conn:
        insert_run(
            conn,
            "only-candidate-run",
            version_id=2,
            round_id=round_id,
            set_name="evaluation",
        )
    monkeypatch.setattr(
        configuration,
        "version_scores",
        lambda conn, version: {
            "evaluation": {"runs": 0},
            "held_out": {"runs": 0},
        },
    )
    result = client.post(f"/api/rounds/{round_id}/verdict")
    assert result.status_code == 200, result.text
    assert result.json()["verdict"] == "rolled_back"
    assert "stopped or could not be completed" in result.json()["why"]
    assert client.get("/api/configurations").json()["current_version"] == 1


def test_estimates_use_observed_cost_or_the_larger_price_ratio():
    claim_ids = [row["claim_id"] for row in client.get("/api/claims").json()[:25]]
    with db.transaction(write=True) as conn:
        for run_id, cost, count in (
            ("observed-luna-1", 0.5, 5),
            ("observed-luna-2", 0.25, 5),
            ("observed-deepseek", 0.6, 5),
        ):
            model = (
                "deepseek/deepseek-v4.1-flash"
                if "deepseek" in run_id
                else "openai/gpt-6-luna"
            )
            insert_run(conn, run_id, kind="dispatch", set_name="", size="", model=model)
            conn.execute(
                db.run_claims.insert(),
                [
                    {"run_id": run_id, "claim_id": claim_id, "position": index}
                    for index, claim_id in enumerate(claim_ids[:count])
                ],
            )
            conn.execute(
                db.model_calls.insert(),
                {
                    "claim_id": claim_ids[0],
                    "thread_id": run_id,
                    "run_id": run_id,
                    "model": model,
                    "input_tokens": 100,
                    "output_tokens": 20,
                    "cost": cost,
                    "at": records.now(),
                },
            )
        assert rounds.estimate_per_claim(conn, "openai/gpt-6-luna") == pytest.approx(
            0.1
        )
        assert rounds.estimate_per_claim(
            conn, "deepseek/deepseek-v4.1-flash"
        ) == pytest.approx(0.12)
        assert rounds.evaluation_estimate(
            conn, 1, "evaluation", "full"
        ) == pytest.approx(2.5)
        assert rounds.price_ratio(
            rounds.model_allowances(conn)["google/gemini-3.5-flash-lite"],
            rounds.model_allowances(conn)["openai/gpt-6-luna"],
        ) == pytest.approx(5.0)


def test_budgets_cover_calls_runs_and_judge_and_refuse_overspend():
    round_id = start_round()["round_id"]
    client.post(
        f"/api/rounds/{round_id}/calls",
        json={
            "model": "openai/gpt-6-luna",
            "input_tokens": 10,
            "output_tokens": 5,
            "cost": 0.1,
        },
    )
    claim_ids = [row["claim_id"] for row in client.get("/api/claims").json()[:25]]
    with db.transaction(write=True) as conn:
        insert_run(
            conn,
            "round-cost",
            round_id=round_id,
            judge_cost=0.1,
        )
        insert_run(
            conn,
            "observed-cost",
            kind="dispatch",
            set_name="",
            size="",
        )
        conn.execute(
            db.run_claims.insert(),
            [
                {"run_id": "observed-cost", "claim_id": claim_id, "position": index}
                for index, claim_id in enumerate(claim_ids)
            ],
        )
        conn.execute(
            db.model_calls.insert(),
            [
                {
                    "claim_id": claim_ids[0],
                    "thread_id": "round-cost",
                    "run_id": "round-cost",
                    "model": "openai/gpt-6-luna",
                    "input_tokens": 10,
                    "output_tokens": 5,
                    "cost": 0.2,
                    "at": records.now(),
                },
                {
                    "claim_id": claim_ids[0],
                    "thread_id": "observed-cost",
                    "run_id": "observed-cost",
                    "model": "openai/gpt-6-luna",
                    "input_tokens": 10,
                    "output_tokens": 5,
                    "cost": 5.0,
                    "at": records.now(),
                },
            ],
        )
    budget = client.get(f"/api/rounds/{round_id}/budget").json()
    assert budget["spent"] == pytest.approx(0.4)
    assert budget["remaining"] == pytest.approx(0.1)
    refused = client.post(
        f"/api/rounds/{round_id}/evaluations",
        json={"version": 1, "set_name": "evaluation", "size": "full"},
    )
    assert refused.status_code == 409
    assert "$0.10" in refused.json()["detail"]
    detail = client.get(f"/api/rounds/{round_id}").json()
    assert [item["run_id"] for item in detail["runs"]] == ["round-cost"]


def test_stopping_before_a_verdict_leaves_the_current_version_unchanged():
    round_id = start_round()["round_id"]
    propose(round_id)
    review(round_id, "proposal-1")
    client.post(
        f"/api/rounds/{round_id}/versions",
        json={
            "proposal_id": "proposal-1",
            "instructions": "Add a rule for delayed baggage.",
            "model": "openai/gpt-6-luna",
            "reasoning_effort": "medium",
        },
    )
    stopped = client.post(
        f"/api/rounds/{round_id}/stop-record",
        json={"reason": "Stopped by Dana Whitfield."},
    )
    assert stopped.status_code == 200
    assert stopped.json()["status"] == "stopped"
    assert client.get("/api/configurations").json()["current_version"] == 1
    assert client.post(f"/api/rounds/{round_id}/verdict").status_code == 409


def test_stopping_after_a_verdict_keeps_the_new_version(monkeypatch):
    round_id = start_round()["round_id"]
    propose(round_id)
    review(round_id, "proposal-1")
    client.post(
        f"/api/rounds/{round_id}/versions",
        json={
            "proposal_id": "proposal-1",
            "instructions": "Add a rule for delayed baggage.",
            "model": "openai/gpt-6-luna",
            "reasoning_effort": "medium",
        },
    )
    with db.transaction(write=True) as conn:
        for run_id, set_name in (
            ("candidate-evaluation", "evaluation"),
            ("candidate-held-1", "held_out"),
            ("candidate-held-2", "held_out"),
        ):
            insert_run(
                conn,
                run_id,
                version_id=2,
                round_id=round_id,
                set_name=set_name,
            )

    def scores(conn, version):
        held = (
            {
                "accuracy": 0.7,
                "grade": 1.5,
                "model_cost_per_claim": 0.01,
                "time_per_claim": 10.0,
            }
            if version == 1
            else {
                "accuracy": 0.85,
                "grade": 1.8,
                "model_cost_per_claim": 0.011,
                "time_per_claim": 10.1,
            }
        )
        return {"evaluation": {"runs": 1, **held}, "held_out": {"runs": 2, **held}}

    monkeypatch.setattr(configuration, "version_scores", scores)
    verdict = client.post(f"/api/rounds/{round_id}/verdict")
    assert verdict.status_code == 200, verdict.text
    assert verdict.json()["verdict"] == "kept"
    assert client.get("/api/configurations").json()["current_version"] == 2
    stopped = client.post(
        f"/api/rounds/{round_id}/stop-record",
        json={"reason": "Stopped after verdict."},
    )
    assert stopped.status_code == 200
    assert client.get("/api/configurations").json()["current_version"] == 2


def test_a_round_with_no_proposal_finishes_without_a_version():
    round_id = start_round()["round_id"]
    finished = client.post(
        f"/api/rounds/{round_id}/finish",
        json={"reason": "The improver finished without a proposal."},
    )
    assert finished.status_code == 200
    detail = finished.json()
    assert detail["status"] == "finished"
    assert detail["stage"] == "finished"
    assert detail["version_id"] is None
    assert len(client.get("/api/configurations").json()["versions"]) == 1


def test_approved_recipe_creates_the_next_recipe_version():
    round_id = start_round()["round_id"]
    propose(
        round_id,
        proposal_id="recipe-1",
        kind="recipe",
        recipe="1. Read results.\n2. Propose a better change.",
        reason="The last recipe made one broad change.",
    )
    review(round_id, "recipe-1")
    refused = client.post(
        f"/api/rounds/{round_id}/recipes",
        json={"proposal_id": "recipe-1", "recipe": "Different."},
    )
    assert refused.status_code == 409
    created = client.post(
        f"/api/rounds/{round_id}/recipes",
        json={
            "proposal_id": "recipe-1",
            "recipe": "1. Read results.\n2. Propose a better change.",
        },
    )
    assert created.status_code == 200, created.text
    assert created.json()["version"] == 2
    assert created.json()["approved_by"] == "Dana Whitfield"
    listed = client.get("/api/rounds").json()
    assert listed["recipes"][0]["version"] == 2
    assert listed["recipes"][0]["changes"]["instructions"]


def test_non_senior_handlers_cannot_use_round_actions(monkeypatch):
    marcus = {
        "handler_id": "HND-02",
        "name": "Marcus Oyelaran",
        "role": "Claims Handler",
        "email": "marcus.oyelaran@undercover.example",
        "can_approve_over_limit": False,
    }
    app.dependency_overrides[current_handler] = lambda: marcus
    app.dependency_overrides.pop(senior_handler, None)

    def unexpected(*args, **kwargs):
        raise AssertionError("refused action reached the agent service")

    monkeypatch.setattr(agent_service.httpx, "post", unexpected)
    assert client.post("/api/rounds").status_code == 403
    assert (
        client.post(
            "/api/rounds/round-1/review",
            json={"proposal_id": "p", "decision": "approve", "reason": ""},
        ).status_code
        == 403
    )
    assert client.post("/api/rounds/round-1/stop").status_code == 403
