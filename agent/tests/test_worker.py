import time
from threading import Lock
from typing import Literal

import pytest
from fastapi.testclient import TestClient
from langchain_core.exceptions import ModelRateLimitError

from agent import __main__ as command
from agent import api, dispatcher, service
from agent.__main__ import main as cli
from agent.tests.stubs import ScriptedModel, decision, stub
from agent.worker import Worker
from backend.contracts import RunCreate
from backend.database import checkpoints

CLAIM = "CLM-1001"


def create_run(kind: Literal["dispatch", "evaluation"] = "dispatch", n=3):
    return api.request(
        "POST",
        "runs",
        RunCreate(
            kind=kind,
            n=n,
            model="openai/gpt-6-luna",
            reasoning_effort="low",
            set_name="",
            size="",
            exclude=[],
        ).model_dump(),
    )


def test_dispatcher_never_exceeds_n():
    active = 0
    highest = 0
    lock = Lock()

    def work(claim_id):
        nonlocal active, highest
        with lock:
            active += 1
            highest = max(highest, active)
        time.sleep(0.03)
        with lock:
            active -= 1
        return {"claim_id": claim_id, "status": "decided"}

    results = dispatcher.dispatch([f"CLM-{i}" for i in range(8)], 3, work)
    assert len(results) == 8
    assert highest == 3


def test_rate_limit_retries_same_attempt_and_thread():
    run = create_run()
    calls = 0

    def reply(config):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise ModelRateLimitError("rate limited")
        return decision(0, "refer")

    with checkpoints() as saver:
        worker = Worker(saver_factory=lambda: saver)
        worker.llm = ScriptedModel(reply=reply)
        worker.dispatch(run["run_id"], [CLAIM], 1, "openai/gpt-6-luna", "low")
    claim = api.claim(CLAIM)
    assert calls == 2
    assert claim["attempts"] == 1
    assert claim["status"] == "decided"
    assert claim["decision"]["outcome"] == "refer"


def test_exhausted_rate_limit_stays_in_progress_and_finishes_run():
    run = create_run()

    def limited(config):
        raise ModelRateLimitError("rate limited")

    with checkpoints() as saver:
        worker = Worker(saver_factory=lambda: saver)
        worker.llm = ScriptedModel(reply=limited)
        result = worker.dispatch(
            run["run_id"],
            [CLAIM],
            1,
            "openai/gpt-6-luna",
            "low",
        )
    claim = api.claim(CLAIM)
    assert result["status"] == "finished"
    assert claim["status"] == "in_progress"
    assert claim["decision"] is None
    assert claim["attempts"] == 1
    assert not any("Execution failed" in step["message"] for step in claim["steps"])


def test_other_failure_is_tried_once_more():
    run = create_run()
    calls = 0

    def reply(config):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise ValueError("bad reply")
        return decision(0, "refer")

    with checkpoints() as saver:
        worker = Worker(saver_factory=lambda: saver)
        worker.llm = ScriptedModel(reply=reply)
        worker.dispatch(run["run_id"], [CLAIM], 1, "openai/gpt-6-luna", "low")
    claim = api.claim(CLAIM)
    assert calls == 2
    assert claim["attempts"] == 2
    assert claim["status"] == "decided"
    assert claim["decision"]["outcome"] == "refer"


def test_second_other_failure_is_left_for_a_handler():
    run = create_run()

    def reply(config):
        raise ValueError("bad reply")

    with checkpoints() as saver:
        worker = Worker(saver_factory=lambda: saver)
        worker.llm = ScriptedModel(reply=reply)
        result = worker.dispatch(run["run_id"], [CLAIM], 1, "openai/gpt-6-luna", "low")
    claim = api.claim(CLAIM)
    assert result["status"] == "finished"
    assert claim["attempts"] == 2
    assert claim["status"] == "waiting"
    assert claim["decision"] is None
    assert sum("Execution failed" in step["message"] for step in claim["steps"]) == 2


def test_replaying_a_finished_claim_does_not_decide_twice():
    run = create_run()
    with checkpoints() as saver:
        worker = Worker(saver_factory=lambda: saver)
        worker.llm = ScriptedModel(reply=lambda config: decision(0, "refer"))
        worker.dispatch(run["run_id"], [CLAIM], 1, "openai/gpt-6-luna", "low")
        worker.work(CLAIM, llm=stub(decision(10, "approve")))
    claim = api.claim(CLAIM)
    assert sum("Recorded decision" in step["message"] for step in claim["steps"]) == 1
    assert claim["decision"]["outcome"] == "refer"


def test_cli_and_service(monkeypatch):
    with TestClient(service.app) as client:
        worker = service.app.state.worker
        worker.llm = ScriptedModel(reply=lambda config: decision(0, "refer"))

        def post(url, **kwargs):
            return client.post(url.split("8002", 1)[1], json=kwargs.get("json"))

        monkeypatch.setenv("UNDERCOVER_AGENT", "http://127.0.0.1:8002")
        monkeypatch.setattr(command.httpx, "post", post)
        assert client.get("/health").status_code == 200
        assert cli([CLAIM]) == 0
        response = client.post(
            "/dispatches",
            json={
                "n": 3,
                "model": "openai/gpt-6-luna",
                "reasoning_effort": "low",
            },
        )
        assert response.status_code == 202
        assert response.json()["claim_ids"]
    assert api.request("GET", "dispatch")["status"] == "finished"


def test_service_start_marks_stale_runs_stopped():
    create_run()
    with TestClient(service.app):
        current = api.request("GET", "runs/current")
    assert current["status"] == "stopped"


def test_service_refuses_a_second_start():
    with TestClient(service.app) as client:
        worker = service.app.state.worker
        worker.run_lock.acquire()
        try:
            response = client.post(
                "/dispatches",
                json={
                    "n": 3,
                    "model": "openai/gpt-6-luna",
                    "reasoning_effort": "low",
                },
            )
        finally:
            worker.run_lock.release()
    assert response.status_code == 409


def test_cli_requires_a_claim_and_rejects_limit(capsys):
    with pytest.raises(SystemExit):
        cli([])
    with pytest.raises(SystemExit):
        cli(["--limit", "5"])
    assert "required" in capsys.readouterr().err
