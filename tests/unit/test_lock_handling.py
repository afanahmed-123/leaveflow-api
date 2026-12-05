"""Lock-contention handling: classification, envelope, and timeout restore."""

from __future__ import annotations

import sqlite3

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.api.errors import lock_contention_handler
from app.db import is_lock_contention_error


def _operational_error(message: str) -> OperationalError:
    return OperationalError("BEGIN IMMEDIATE", {}, sqlite3.OperationalError(message))


@pytest.mark.parametrize(
    "message",
    ["database is locked", "database table is locked: leave_requests"],
)
def test_lock_messages_are_classified(message):
    assert is_lock_contention_error(_operational_error(message)) is True


@pytest.mark.parametrize(
    "message",
    ["no such table: leave_requests", "UNIQUE constraint failed: employees.email"],
)
def test_other_operational_errors_are_not_lock_contention(message):
    assert is_lock_contention_error(_operational_error(message)) is False


def test_non_sqlalchemy_errors_are_not_lock_contention():
    assert is_lock_contention_error(RuntimeError("database is locked")) is False


def test_lock_exhaustion_maps_to_retryable_409(app):
    """Exercised through the real handler wiring.

    The handler is registered on the app; a route that raises the same
    OperationalError the DBAPI produces for a busy database must render as a
    409 envelope rather than a 500.
    """

    @app.get("/busy")
    def busy():
        raise _operational_error("database is locked")

    @app.get("/broken")
    def broken():
        raise _operational_error("no such table: nope")

    with TestClient(app, raise_server_exceptions=False) as client:
        busy_response = client.get("/busy")
        broken_response = client.get("/broken")

    assert busy_response.status_code == 409
    assert busy_response.json()["error"]["code"] == "CONCURRENT_MODIFICATION"
    # A genuine programming/schema error must not be disguised as a conflict.
    assert broken_response.status_code == 500


def test_writers_wait_for_the_lock_rather_than_failing_immediately(engine):
    """A second writer must queue on the busy handler, not error at once.

    This is what keeps short bursts (a handful of concurrent approvals) from
    surfacing as conflicts at all. The handler's 409 path is the backstop for
    waits longer than the busy timeout.

    The contender sets a short ``busy_timeout`` for itself so the test proves
    the waiting behaviour without burning the production 5s budget.
    """
    import time

    blocker = engine.connect()
    try:
        # Take and hold the write lock.
        blocker.exec_driver_sql("CREATE TABLE probe (id INTEGER PRIMARY KEY)")
        assert blocker.connection.dbapi_connection.in_transaction

        contender = engine.connect()
        try:
            # Set the deadline on the raw DBAPI handle *before* SQLAlchemy's
            # begin listener issues BEGIN IMMEDIATE. This mirrors how the
            # connect-time PRAGMA configures the pool.
            contender.connection.dbapi_connection.execute("PRAGMA busy_timeout=300")
            started = time.monotonic()
            with pytest.raises(OperationalError) as exc:
                contender.exec_driver_sql("INSERT INTO probe (id) VALUES (1)")
            waited = time.monotonic() - started
            # Queued for roughly the busy timeout instead of failing instantly.
            assert waited >= 0.25
            assert is_lock_contention_error(exc.value)
        finally:
            contender.close()
    finally:
        blocker.rollback()
        blocker.close()


def test_real_lock_exhaustion_is_a_retryable_409(settings, monkeypatch):
    """End to end: a held write lock outlasting the busy timeout becomes 409.

    The contender's busy timeout is shortened so the test finishes quickly; the
    production value is 5s.
    """
    from sqlalchemy import event

    from app.db import (
        create_engine_from_settings as build_engine,
        create_schema,
        create_session_factory,
    )
    from app.domain.rules import Role
    from app.main import create_app
    from app.models import Employee

    def short_timeout_engine(settings_arg=None):
        engine = build_engine(settings_arg)

        @event.listens_for(engine, "connect")
        def _short_timeout(dbapi_connection, _record):
            dbapi_connection.execute("PRAGMA busy_timeout=150")

        return engine

    monkeypatch.setattr("app.main.create_engine_from_settings", short_timeout_engine)

    app = create_app(settings=settings)
    engine = app.state.engine
    create_schema(engine)
    with create_session_factory(engine)() as session:
        hr = Employee(full_name="HR", email="hr-lock@test.local", role=Role.HR)
        session.add(hr)
        session.commit()
        hr_id = hr.id

    with TestClient(app, raise_server_exceptions=False) as client:
        holder = engine.connect()
        try:
            holder.exec_driver_sql(
                "INSERT INTO holidays (holiday_date, name) VALUES ('2031-01-01', 'x')"
            )
            response = client.post(
                "/leave-types",
                json={"name": "Annual", "yearly_allowance": 20},
                headers={"X-User-Id": str(hr_id)},
            )
        finally:
            holder.rollback()
            holder.close()

        assert response.status_code == 409
        assert response.json()["error"]["code"] == "CONCURRENT_MODIFICATION"

        # Once the lock is gone the same request succeeds.
        retried = client.post(
            "/leave-types",
            json={"name": "Annual", "yearly_allowance": 20},
            headers={"X-User-Id": str(hr_id)},
        )
        assert retried.status_code == 201
