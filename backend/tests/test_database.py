from contextlib import contextmanager
from typing import Any, cast

import psycopg
from sqlalchemy.pool import NullPool

from backend import database
from backend.database import ConnectionPool, PooledSaver


class FakeConnection:
    closed = False

    def close(self) -> None:
        self.closed = True


def test_pooled_saver_retries_a_dropped_connection(monkeypatch):
    calls = 0
    expected = {"checkpoint": "saved"}

    @contextmanager
    def flaky(self):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise psycopg.OperationalError("connection dropped")
        yield type("Saver", (), {"get_tuple": lambda self, config: expected})()

    monkeypatch.setattr(PooledSaver, "_saver", flaky)
    saver = PooledSaver(cast(Any, None))
    assert saver.get_tuple({"configurable": {"thread_id": "one"}}) == expected
    assert calls == 2


def test_pool_discards_a_connection_after_an_error(monkeypatch):
    connection = FakeConnection()
    pool = ConnectionPool("", 1)
    monkeypatch.setattr(pool, "_connect", lambda: connection)

    try:
        with pool.connection():
            raise RuntimeError("operation failed")
    except RuntimeError:
        pass

    assert connection.closed
    pool.close()


def test_lambda_uses_null_pool_and_disables_prepared_statements(monkeypatch):
    captured = {}
    sentinel = object()

    def fake_create_engine(url, **kwargs):
        captured["url"] = url
        captured["kwargs"] = kwargs
        return sentinel

    original = database.create_engine
    monkeypatch.setattr(database, "create_engine", fake_create_engine)
    try:
        monkeypatch.setenv(
            "DATABASE_URL", "postgresql://user:pass@localhost:6543/postgres"
        )
        monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "undercover-test")
        database.make_engine.cache_clear()

        assert database.engine() is sentinel
        assert captured["kwargs"]["poolclass"] is NullPool
        assert captured["kwargs"]["connect_args"]["prepare_threshold"] is None

        captured.clear()
        monkeypatch.delenv("AWS_LAMBDA_FUNCTION_NAME")
        database.make_engine.cache_clear()
        assert database.engine() is sentinel
        assert "poolclass" not in captured["kwargs"]
        assert captured["kwargs"]["pool_size"] == 3
        assert "prepare_threshold" not in captured["kwargs"]["connect_args"]
    finally:
        database.make_engine.cache_clear()
        monkeypatch.setattr(database, "create_engine", original)


def test_lambda_psycopg_connections_disable_prepared_statements(monkeypatch):
    captured = []

    class FakeConnection:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    class FakeSaver:
        def __init__(self, connection):
            self.connection = connection

        def setup(self):
            return None

    def connect(url, **kwargs):
        captured.append(kwargs)
        return FakeConnection()

    monkeypatch.setattr(database.psycopg.Connection, "connect", connect)
    monkeypatch.setattr(database, "PostgresSaver", FakeSaver)
    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost:6543/postgres")
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "undercover-test")
    with database.checkpoints():
        pass
    assert captured[-1]["prepare_threshold"] is None

    captured.clear()
    monkeypatch.delenv("AWS_LAMBDA_FUNCTION_NAME")
    with database.checkpoints():
        pass
    assert captured[-1]["prepare_threshold"] == 0
