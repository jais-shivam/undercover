from contextlib import contextmanager
from typing import Any, cast

import psycopg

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
