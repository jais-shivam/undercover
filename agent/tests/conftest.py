import pytest
from fastapi.testclient import TestClient

from agent import api
from backend.main import app


@pytest.fixture(autouse=True)
def backend_client(monkeypatch):
    monkeypatch.setattr(api, "backend", lambda: TestClient(app))
