import pytest
from fastapi.testclient import TestClient

from agent import api
from backend.auth import current_handler, senior_handler
from backend.main import app


@pytest.fixture(autouse=True)
def backend_client(monkeypatch):
    monkeypatch.setattr(api, "backend", lambda: TestClient(app))


@pytest.fixture(autouse=True)
def signed_in():
    handler = {
        "handler_id": "HND-01",
        "name": "Dana Whitfield",
        "role": "Senior Claims Handler",
        "email": "dana.whitfield@undercover.example",
        "can_approve_over_limit": True,
    }
    app.dependency_overrides[current_handler] = lambda: handler
    app.dependency_overrides[senior_handler] = lambda: handler
    yield
    app.dependency_overrides.clear()
