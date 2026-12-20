"""Product storage and synchronous LangGraph checkpoint connections."""

import os
import queue
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from threading import Lock, Semaphore
from typing import Any, TypeVar

import psycopg
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.checkpoint.sqlite import SqliteSaver
from psycopg.rows import DictRow, dict_row
from sqlalchemy import (
    JSON,
    URL,
    Boolean,
    Column,
    Float,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    create_engine,
)
from sqlalchemy.engine import Connection, Engine, make_url
from sqlalchemy.pool import NullPool

T = TypeVar("T")

metadata = MetaData()
claims = Table(
    "claims",
    metadata,
    Column("claim_id", String, primary_key=True),
    Column("position", Integer, nullable=False),
    Column("record", JSON, nullable=False),
    Column("status", String, nullable=False),
    Column("attempts", Integer, nullable=False),
    Column("thread_id", String, unique=True),
    Column("run_id", String),
    Column("source_claim_id", String),
)
references = Table(
    "reference_records",
    metadata,
    Column("key", String, primary_key=True),
    Column("value", JSON, nullable=False),
)


def claim_record(name: str) -> Table:
    return Table(
        name,
        metadata,
        Column("claim_id", String, ForeignKey("claims.claim_id"), primary_key=True),
        Column("value", JSON, nullable=False),
    )


decisions = claim_record("decisions")
signoffs = claim_record("signoffs")
payments = claim_record("payments")
steps = Table(
    "claim_steps",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("claim_id", String, ForeignKey("claims.claim_id"), nullable=False),
    Column("event_key", String, nullable=False),
    Column("thread_id", String, nullable=False),
    Column("message", String, nullable=False),
    Column("at", String, nullable=False),
)
runs = Table(
    "runs",
    metadata,
    Column("run_id", String, primary_key=True),
    Column("kind", String, nullable=False),
    Column("status", String, nullable=False),
    Column("n", Integer, nullable=False),
    Column("model", String, nullable=False),
    Column("reasoning_effort", String, nullable=False),
    Column("version_id", Integer),
    Column("round_id", String),
    Column("judge_cost", Float),
    Column("set_name", String),
    Column("size", String),
    Column("started_at", String, nullable=False),
    Column("finished_at", String),
    Column("summary", JSON),
)
run_claims = Table(
    "run_claims",
    metadata,
    Column("run_id", String, ForeignKey("runs.run_id"), primary_key=True),
    Column("claim_id", String, ForeignKey("claims.claim_id"), primary_key=True),
    Column("position", Integer, nullable=False),
)
model_calls = Table(
    "model_calls",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("claim_id", String, ForeignKey("claims.claim_id"), nullable=False),
    Column("thread_id", String, nullable=False),
    Column("run_id", String),
    Column("model", String, nullable=False),
    Column("input_tokens", Integer, nullable=False),
    Column("output_tokens", Integer, nullable=False),
    Column("cost", Float, nullable=False),
    Column("at", String, nullable=False),
)
claim_work = Table(
    "claim_work",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("claim_id", String, ForeignKey("claims.claim_id"), nullable=False),
    Column("thread_id", String, nullable=False),
    Column("run_id", String),
    Column("started_at", String, nullable=False),
    Column("finished_at", String),
    Column("seconds", Float),
)
held_out_claims = Table(
    "held_out_claims",
    metadata,
    Column("claim_id", String, primary_key=True),
    Column("position", Integer, nullable=False),
    Column("record", JSON, nullable=False),
)
answer_key = Table(
    "answer_key",
    metadata,
    Column("claim_id", String, primary_key=True),
    Column("set_name", String, nullable=False),
    Column("decision", String, nullable=False),
    Column("payout", Float, nullable=False),
    Column("reason", String, nullable=False),
    Column("reference", String, nullable=False),
    Column("tiny", Boolean, nullable=False),
)
configuration_versions = Table(
    "configuration_versions",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("version", Integer, nullable=False, unique=True),
    Column("instructions", Text, nullable=False),
    Column("model", String, nullable=False),
    Column("reasoning_effort", String, nullable=False),
    Column("reason", Text, nullable=False),
    Column("proposed_by", String, nullable=False),
    Column("approved_by", String),
    Column("created_at", String, nullable=False),
    Column("approved_at", String),
    Column("round_id", String),
)
recipes = Table(
    "recipes",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("version", Integer, nullable=False, unique=True),
    Column("recipe", Text, nullable=False),
    Column("reason", Text, nullable=False),
    Column("proposed_by", String, nullable=False),
    Column("approved_by", String),
    Column("created_at", String, nullable=False),
    Column("approved_at", String),
    Column("round_id", String),
)
settings = Table(
    "settings",
    metadata,
    Column("key", String, primary_key=True),
    Column("value", JSON, nullable=False),
)
settings_history = Table(
    "settings_history",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("key", String, nullable=False),
    Column("old_value", JSON),
    Column("new_value", JSON, nullable=False),
    Column("changed_by", String, nullable=False),
    Column("changed_at", String, nullable=False),
)
rounds = Table(
    "rounds",
    metadata,
    Column("round_id", String, primary_key=True),
    Column("status", String, nullable=False),
    Column("stage", String, nullable=False),
    Column("recipe_version", Integer, nullable=False),
    Column("settings", JSON, nullable=False),
    Column("version_id", Integer),
    Column("proposal_id", String),
    Column("before_scores", JSON),
    Column("after_scores", JSON),
    Column("verdict", String),
    Column("why", Text),
    Column("started_at", String, nullable=False),
    Column("finished_at", String),
    Column("updated_at", String, nullable=False),
    Column("stop_requested", Boolean, nullable=False),
    Column("cost", Float, nullable=False),
)
proposals = Table(
    "proposals",
    metadata,
    Column("proposal_id", String, primary_key=True),
    Column("round_id", String, ForeignKey("rounds.round_id"), nullable=False),
    Column("kind", String, nullable=False),
    Column("payload", JSON, nullable=False),
    Column("reason", Text, nullable=False),
    Column("status", String, nullable=False),
    Column("created_at", String, nullable=False),
)
reviews = Table(
    "reviews",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("proposal_id", String, ForeignKey("proposals.proposal_id"), nullable=False),
    Column("decision", String, nullable=False),
    Column("reason", Text),
    Column("reviewed_by", String, nullable=False),
    Column("reviewed_at", String, nullable=False),
)
improver_calls = Table(
    "improver_calls",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("round_id", String, nullable=False),
    Column("model", String, nullable=False),
    Column("input_tokens", Integer, nullable=False),
    Column("output_tokens", Integer, nullable=False),
    Column("cost", Float, nullable=False),
    Column("at", String, nullable=False),
)
grades = Table(
    "grades",
    metadata,
    Column("claim_id", String, ForeignKey("claims.claim_id"), primary_key=True),
    Column("value", JSON, nullable=False),
)


def sqlite_path() -> str:
    return os.getenv("UNDERCOVER_SQLITE") or str(
        Path(__file__).resolve().parents[1] / "undercover.sqlite3"
    )


def on_lambda() -> bool:
    """True when the process is running inside an AWS Lambda function."""
    return bool(os.getenv("AWS_LAMBDA_FUNCTION_NAME"))


@lru_cache(maxsize=4)
def make_engine(url: str, path: str, lambda_mode: bool = False) -> Engine:
    if url:
        options: dict[str, Any] = {
            "connect_args": {
                "options": "-c search_path=undercover",
                **({"prepare_threshold": None} if lambda_mode else {}),
            },
        }
        if lambda_mode:
            options["poolclass"] = NullPool
        else:
            options.update(
                pool_size=3,
                max_overflow=0,
                pool_pre_ping=True,
            )
        return create_engine(
            make_url(url).set(drivername="postgresql+psycopg"),
            **options,
        )
    return create_engine(
        URL.create("sqlite", database=path),
        connect_args={"check_same_thread": False, "timeout": 20},
    )


def engine() -> Engine:
    return make_engine(
        os.getenv("DATABASE_URL", ""),
        sqlite_path(),
        on_lambda() and bool(os.getenv("DATABASE_URL")),
    )


@contextmanager
def transaction(*, write: bool = False) -> Iterator[Connection]:
    with engine().begin() as conn:
        if write and conn.dialect.name == "sqlite":
            conn.exec_driver_sql("BEGIN IMMEDIATE")
        yield conn


@contextmanager
def checkpoints() -> Iterator[BaseCheckpointSaver]:
    url = os.getenv("DATABASE_URL")
    if url:
        with psycopg.Connection[DictRow].connect(
            url,
            autocommit=True,
            prepare_threshold=None if on_lambda() else 0,
            row_factory=dict_row,
            options="-c search_path=undercover",
        ) as conn:
            saver = PostgresSaver(conn)
            saver.setup()
            yield saver
    else:
        with SqliteSaver.from_conn_string(sqlite_path()) as saver:
            saver.setup()
            yield saver


class ConnectionPool:
    """A small blocking Postgres pool shared by claim checkpoint savers."""

    def __init__(self, url: str, max_size: int = 4):
        self.url = url
        self.max_size = max_size
        self._connections: queue.LifoQueue[psycopg.Connection[DictRow]] = (
            queue.LifoQueue()
        )
        self._slots = Semaphore(max_size)
        self._lock = Lock()
        self._opened = 0
        self._closed = False

    def _connect(self) -> psycopg.Connection[DictRow]:
        return psycopg.Connection[DictRow].connect(
            self.url,
            autocommit=True,
            prepare_threshold=None if on_lambda() else 0,
            row_factory=dict_row,
            options="-c search_path=undercover",
        )

    @contextmanager
    def connection(self) -> Iterator[psycopg.Connection[DictRow]]:
        if self._closed:
            raise RuntimeError("Checkpoint pool is closed")
        self._slots.acquire()
        connection = None
        failed = False
        try:
            try:
                connection = self._connections.get_nowait()
            except queue.Empty:
                with self._lock:
                    self._opened += 1
                connection = self._connect()
            yield connection
        except BaseException:
            failed = True
            raise
        finally:
            if (
                connection is not None
                and not connection.closed
                and not self._closed
                and not failed
            ):
                self._connections.put(connection)
            elif connection is not None and not connection.closed:
                connection.close()
            self._slots.release()

    def close(self) -> None:
        self._closed = True
        while True:
            try:
                self._connections.get_nowait().close()
            except queue.Empty:
                return


class PooledSaver(BaseCheckpointSaver[Any]):
    """A claim's saver over a connection borrowed only for each checkpoint operation."""

    def __init__(self, pool: ConnectionPool):
        super().__init__()
        self.pool = pool

    @contextmanager
    def _saver(self) -> Iterator[PostgresSaver]:
        with self.pool.connection() as conn:
            yield PostgresSaver(conn)

    def _run(self, action: Callable[[PostgresSaver], T]) -> T:
        for attempt in range(2):
            try:
                with self._saver() as saver:
                    return action(saver)
            except psycopg.OperationalError:
                if attempt == 1:
                    raise
        raise RuntimeError("Checkpoint operation did not run")

    def get_tuple(self, config):
        return self._run(lambda saver: saver.get_tuple(config))

    def list(self, config, *, filter=None, before=None, limit=None):
        yield from self._run(
            lambda saver: list(
                saver.list(config, filter=filter, before=before, limit=limit)
            )
        )

    def put(self, config, checkpoint, metadata, new_versions):
        return self._run(
            lambda saver: saver.put(config, checkpoint, metadata, new_versions)
        )

    def put_writes(self, config, writes, task_id, task_path=""):
        self._run(lambda saver: saver.put_writes(config, writes, task_id, task_path))

    def delete_thread(self, thread_id: str) -> None:
        self._run(lambda saver: saver.delete_thread(thread_id))


@contextmanager
def checkpoint_store(max_connections: int = 4) -> Iterator[Any]:
    """Yield a factory for per-claim savers over shared connections."""
    url = os.getenv("DATABASE_URL")
    if url:
        pool = ConnectionPool(url, max_connections)
        with pool.connection() as conn:
            PostgresSaver(conn).setup()
        try:
            yield lambda: PooledSaver(pool)
        finally:
            pool.close()
    else:
        with SqliteSaver.from_conn_string(sqlite_path()) as saver:
            saver.setup()
            yield lambda: saver
