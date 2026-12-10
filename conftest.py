"""Run every product test against a freshly seeded, private SQLite file."""
import pytest

from backend import database
from backend.seed import seed


@pytest.fixture(autouse=True)
def isolated_storage(tmp_path, monkeypatch):
    for name in ("DATABASE_URL", "OPENROUTER_API_KEY", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGSMITH_TRACING"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("UNDERCOVER_SQLITE", str(tmp_path / "claims.sqlite3"))
    monkeypatch.setattr("backend.main.notify", lambda claim_id: None)
    seed()
    yield
    database.engine().dispose()
    database.make_engine.cache_clear()
