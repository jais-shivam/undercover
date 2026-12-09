"""Product storage and synchronous LangGraph checkpoint connections."""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

import psycopg
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.checkpoint.sqlite import SqliteSaver
from psycopg.rows import DictRow, dict_row
from sqlalchemy import (
    JSON,
    URL,
    Column,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    create_engine,
)
from sqlalchemy.engine import Connection, Engine, make_url

metadata = MetaData()
claims = Table(
    "claims",
    metadata,
    Column("claim_id", String, primary_key=True),
    Column("position", Integer, nullable=False, unique=True),
    Column("record", JSON, nullable=False),
    Column("status", String, nullable=False),
    Column("attempts", Integer, nullable=False),
    Column("thread_id", String, unique=True),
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
queue = Table(
    "queue_run",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("run_id", String, nullable=False),
    Column("work", JSON, nullable=False),
    Column("cursor", Integer, nullable=False),
)


def sqlite_path() -> str:
    return os.getenv("UNDERCOVER_SQLITE") or str(
        Path(__file__).resolve().parents[1] / "undercover.sqlite3"
    )


@lru_cache(maxsize=1)
def make_engine(url: str, path: str) -> Engine:
    if url:
        return create_engine(
            make_url(url).set(drivername="postgresql+psycopg"),
            connect_args={"options": "-c search_path=undercover"},
            pool_size=3,
            max_overflow=0,
            pool_pre_ping=True,
        )
    return create_engine(
        URL.create("sqlite", database=path),
        connect_args={"check_same_thread": False, "timeout": 20},
    )


def engine() -> Engine:
    return make_engine(os.getenv("DATABASE_URL", ""), sqlite_path())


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
            prepare_threshold=0,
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
