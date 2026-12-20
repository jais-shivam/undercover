import httpx
import pytest
from fastapi.testclient import TestClient

from agent import api, improver_client, service


class RecordingClient:
    def __init__(self):
        self.calls = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def request(self, method, path, *, json=None, headers=None):
        self.calls.append((method, path, headers))
        return httpx.Response(
            200,
            json={},
            request=httpx.Request(method, "http://test"),
        )


@pytest.mark.parametrize("module", [api, improver_client])
def test_clients_read_the_key_for_each_request(module, monkeypatch):
    client = RecordingClient()
    monkeypatch.setattr(module, "backend", lambda: client)
    monkeypatch.setenv("UNDERCOVER_API_KEY", "first")
    module.request("GET", "claims/CLM-1001")
    monkeypatch.setenv("UNDERCOVER_API_KEY", "second")
    module.request("GET", "claims/CLM-1001")

    assert [call[2]["X-API-Key"] for call in client.calls] == ["first", "second"]


@pytest.mark.parametrize("module", [api, improver_client])
def test_clients_refuse_without_the_key(module, monkeypatch):
    monkeypatch.delenv("UNDERCOVER_API_KEY", raising=False)
    monkeypatch.setattr(module, "backend", RecordingClient)

    with pytest.raises(RuntimeError, match="UNDERCOVER_API_KEY"):
        module.request("GET", "claims/CLM-1001")


def test_agent_service_refuses_to_start_without_the_key(monkeypatch):
    monkeypatch.delenv("UNDERCOVER_API_KEY", raising=False)

    with (
        pytest.raises(RuntimeError, match="UNDERCOVER_API_KEY"),
        TestClient(service.app),
    ):
        pass
