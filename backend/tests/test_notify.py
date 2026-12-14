import asyncio
from threading import Event

import httpx
from fastapi import BackgroundTasks

from backend import main
from backend.contracts import Attempt, Decision, DecisionWrite
from backend.notify import notify


def test_notification_only_after_commit(monkeypatch):
    claim_id = "CLM-1001"
    main.start(claim_id, Attempt(thread_id="one"))
    decision = Decision(
        outcome="approve", payout=1200, rationale="Documented.", policy_section="10"
    )
    main.decide(claim_id, DecisionWrite(thread_id="one", decision=decision))
    tasks = BackgroundTasks()
    called = Event()

    def unreachable(*args, **kwargs):
        assert main.claim(claim_id)["sign_off"]["handler_id"] == "HND-01"
        called.set()
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(httpx, "post", unreachable)
    monkeypatch.setattr(main, "notify", notify)
    result = main.sign_off(
        claim_id,
        tasks,
        {
            "handler_id": "HND-01",
            "name": "Dana Whitfield",
            "can_approve_over_limit": True,
        },
    )
    assert result["status"] == "in_progress"
    assert not called.is_set()
    assert len(tasks.tasks) == 1
    asyncio.run(tasks())
    assert called.is_set()
    assert main.claim(claim_id)["payment"] is None
