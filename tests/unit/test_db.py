"""Unit tests for engine configuration that correctness depends on.

The approval concurrency plan assumes SQLite opens transactions with the write
lock already held (``BEGIN IMMEDIATE``) and enforces foreign keys. If either
silently regresses, the race tests in Step 4 would pass for the wrong reason.
"""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError


def test_sqlite_pragmas_are_applied(engine):
    with engine.connect() as connection:
        assert connection.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1
        assert connection.exec_driver_sql("PRAGMA journal_mode").scalar() == "wal"
        assert connection.exec_driver_sql("PRAGMA busy_timeout").scalar() == 5000


def test_every_transaction_starts_with_begin_immediate(engine):
    statements: list[str] = []

    with engine.connect() as connection:
        raw = connection.connection.dbapi_connection
        raw.set_trace_callback(statements.append)
        connection.exec_driver_sql("CREATE TABLE probe (id INTEGER)")
        connection.commit()
        connection.exec_driver_sql("SELECT 1")
        connection.rollback()
        raw.set_trace_callback(None)

    assert statements.count("BEGIN IMMEDIATE") == 2
    assert not any(statement.strip().upper() == "BEGIN" for statement in statements)


def test_implicit_pysqlite_transactions_are_disabled(engine):
    with engine.connect() as connection:
        raw = connection.connection.dbapi_connection
        assert raw.isolation_level is None


def test_foreign_keys_are_enforced(engine):
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE parent (id INTEGER PRIMARY KEY)")
        connection.exec_driver_sql(
            "CREATE TABLE child (id INTEGER PRIMARY KEY, "
            "parent_id INTEGER NOT NULL REFERENCES parent(id))"
        )

    with pytest.raises(IntegrityError):
        with engine.begin() as connection:
            connection.execute(text("INSERT INTO child (id, parent_id) VALUES (1, 99)"))


def test_session_factory_rolls_back_cleanly(engine, session_factory):
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE probe (id INTEGER PRIMARY KEY)")

    session = session_factory()
    try:
        session.execute(text("INSERT INTO probe (id) VALUES (1)"))
        session.rollback()
    finally:
        session.close()

    with engine.connect() as connection:
        assert connection.execute(text("SELECT COUNT(*) FROM probe")).scalar() == 0
