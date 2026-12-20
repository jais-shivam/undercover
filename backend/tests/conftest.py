import pytest

from backend.auth import (
    agent_or_handler,
    current_handler,
    require_agent,
    senior_handler,
)
from backend.main import app

TEST_API_KEY = "test-agent-key"


@pytest.fixture(autouse=True)
def signed_in_as_dana(monkeypatch):
    monkeypatch.setenv("UNDERCOVER_API_KEY", TEST_API_KEY)
    handler = {
        "handler_id": "HND-01",
        "name": "Dana Whitfield",
        "role": "Senior Claims Handler",
        "email": "dana.whitfield@undercover.example",
        "can_approve_over_limit": True,
    }
    app.dependency_overrides[current_handler] = lambda: handler
    app.dependency_overrides[agent_or_handler] = lambda: handler
    app.dependency_overrides[senior_handler] = lambda: handler
    app.dependency_overrides[require_agent] = lambda: None
    yield handler
    app.dependency_overrides.clear()
