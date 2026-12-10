from concurrent.futures import ThreadPoolExecutor

import httpx2
import pytest
from fastapi.testclient import TestClient
from openai import APIStatusError

from agent import __main__ as command
from agent import api, graph, service
from agent.__main__ import main as cli
from agent.tests.stubs import call, decision, stub
from agent.worker import Worker
from backend.database import checkpoints


class PowerLoss(BaseException):
    """Simulate a lost process without running the normal exception handler."""


def test_stopped_queue_finishes_original_five(monkeypatch):
    original = graph.call_model

    def stop(state, config, *, llm):
        raise PowerLoss

    monkeypatch.setattr(graph, "call_model", stop)
    with checkpoints() as saver, pytest.raises(PowerLoss):
        Worker(saver, stub(), stub(call("work_queue"))).queue(5)
    first = api.claim("CLM-1001")
    assert first["attempts"] == 1
    assert first["status"] == "in_progress"
    batch = api.request("GET", "runs/current")
    monkeypatch.setattr(graph, "call_model", original)
    with checkpoints() as saver:
        worker = Worker(
            saver,
            stub(*(decision(0, "refer") for _ in range(5))),
            stub(call("work_queue")),
        )
        result = worker.queue(0)
    assert result == {"run_id": batch["run_id"], "claims": batch["work"], "errors": {}}
    assert len(result["claims"]) == 5
    resumed = api.claim("CLM-1001")
    assert resumed["thread_id"] == first["thread_id"]
    assert resumed["attempts"] == 1
    assert sum("Read the claim" in step["message"] for step in resumed["steps"]) == 1
    assert api.claim("CLM-1006")["attempts"] == 0


@pytest.mark.parametrize("action", ["decision", "pay"])
def test_replay_after_committed_write(monkeypatch, action):
    original = api.change

    def crash(claim_id, operation, **fields):
        row = original(claim_id, operation, **fields)
        if action == operation:
            raise PowerLoss
        return row

    monkeypatch.setattr(api, "change", crash)
    with checkpoints() as saver, pytest.raises(PowerLoss):
        Worker(saver, stub(decision(950))).single("CLM-1001")
    before = api.claim("CLM-1001")
    monkeypatch.setattr(api, "change", original)
    with checkpoints() as saver:
        result = Worker(saver, stub()).single("CLM-1001")
    assert result["payment"]["amount"] == 950
    assert result["attempts"] == 1
    assert result["thread_id"] == before["thread_id"]
    assert sum("Paid $" in step["message"] for step in result["steps"]) == 1


def test_failed_attempt_gets_new_thread():
    with checkpoints() as saver:
        worker = Worker(saver, stub())
        failed = worker.single("CLM-1001")
        assert failed["status"] == "waiting"
        worker.llm = stub(decision(0, "refer"))
        retried = worker.single("CLM-1001")
    assert retried["attempts"] == 2
    assert retried["steps"][0]["thread_id"] != retried["thread_id"]


def test_signed_during_interrupt(monkeypatch):
    original = api.change

    def sign_immediately(claim_id, action, **fields):
        row = original(claim_id, action, **fields)
        if action == "decision":
            original(claim_id, "sign-off", handler_id="HND-01")
        return row

    monkeypatch.setattr(api, "change", sign_immediately)
    with checkpoints() as saver:
        result = Worker(saver, stub(decision())).work("CLM-1001")
    assert result["payment"]["sign_off"]["handler_id"] == "HND-01"


def test_two_callbacks_and_queue_recovery():
    with checkpoints() as saver:
        worker = Worker(saver, stub(decision()), stub(call("work_queue")))
        worker.work("CLM-1001")
        api.change("CLM-1001", "sign-off", handler_id="HND-02")
        with ThreadPoolExecutor(max_workers=3) as pool:
            results = [
                pool.submit(worker.work, "CLM-1001", signed_only=True) for _ in range(2)
            ]
            recovered = pool.submit(worker.single, "CLM-1001")
            paid = recovered.result()["payment"]
            assert all(future.result()["payment"] == paid for future in results)
    assert paid["sign_off"]["handler_id"] == "HND-02"


def test_cli_and_service(monkeypatch):
    with TestClient(service.app) as client:
        worker = service.app.state.worker
        worker.llm = stub(*(decision(0, "refer") for _ in range(25)))
        worker.queue_llm = stub(call("work_queue"), call("work_queue"))

        def post(url, **kwargs):
            return client.post(url.split("8002", 1)[1], json=kwargs.get("json"))

        monkeypatch.setenv("UNDERCOVER_AGENT", "http://127.0.0.1:8002")
        monkeypatch.setattr(command.httpx, "post", post)
        assert client.get("/health").status_code == 200
        assert cli(["CLM-1001"]) == 0
        assert cli(["--limit", "5"]) == 0
        assert cli([]) == 0
        assert client.post("/claims/CLM-1001/resume").status_code == 202
    assert api.claim("CLM-1025")["status"] == "decided"


def test_signed_offline_recovered_before_dispatch():
    with checkpoints() as first:
        Worker(first, stub(decision())).work("CLM-1001")
    api.change("CLM-1001", "sign-off", handler_id="HND-03")
    with checkpoints() as reopened:
        result = Worker(reopened, stub(), stub()).queue(1)
    assert result["claims"] == ["CLM-1001"]
    assert api.claim("CLM-1001")["payment"]["sign_off"]["handler_id"] == "HND-03"
    assert api.claim("CLM-1002")["attempts"] == 0


def test_restart_pays_prior_signoff_before_finishing_saved_batch():
    held_id, next_id = "CLM-1001", "CLM-1002"
    with checkpoints() as saver:
        Worker(saver, stub(decision())).work(held_id)
    batch = api.request("POST", "runs/queue", {"limit": 1})
    assert batch["work"] == [next_id]
    api.change(held_id, "sign-off", handler_id="HND-01")

    with checkpoints() as saver:
        worker = Worker(saver, stub(decision(0, "refer")), stub(call("work_queue")))
        result = worker.queue(5)

    assert result == {"run_id": batch["run_id"], "claims": [next_id], "errors": {}}
    held = api.claim(held_id)
    assert held["attempts"] == 1
    assert held["payment"]["paid_at"] <= api.claim(next_id)["steps"][0]["at"]
    assert api.claim("CLM-1003")["attempts"] == 0


def test_queue_provider_failure_is_actionable(monkeypatch, capsys):
    with TestClient(service.app) as client:

        def reject(limit):
            reply = httpx2.Response(
                402, request=httpx2.Request("POST", "https://openrouter.ai")
            )
            raise APIStatusError("Insufficient credits", response=reply, body=None)

        monkeypatch.setattr(service.app.state.worker, "queue", reject)
        monkeypatch.setattr(
            command.httpx,
            "post",
            lambda url, **kwargs: client.post("/runs/queue", json=kwargs["json"]),
        )
        assert cli(["--limit", "5"]) == 1
    assert (
        "OpenRouter returned HTTP 402. The queue run is saved."
        in capsys.readouterr().out
    )
