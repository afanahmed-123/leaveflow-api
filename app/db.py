"""Database engine, session factory, and request transaction management.

Design notes
------------
* ``get_db`` opens one transaction per HTTP request and commits only if the
  handler returns normally. A domain error propagates, the transaction rolls
  back, and the API layer turns it into a JSON error response.
* On SQLite we issue ``BEGIN IMMEDIATE`` so concurrent writers take the write
  lock at transaction start. That serializes the "check overlap then insert" and
  "claim balance then approve" sequences without an application lock. On
  PostgreSQL the equivalent is ``SELECT ... FOR UPDATE``; see the README.
"""

from __future__ import annotations

from collections.abc import Iterator

from fastapi import Request
from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings, get_settings


def _configure_sqlite(dbapi_connection, _connection_record) -> None:
    # Turn off pysqlite's implicit BEGIN. Otherwise it opens a *deferred*
    # transaction on the first write, which takes no lock until then and lets
    # two "check, then insert" transactions interleave. With it off, the
    # ``begin`` listener below is the only thing that starts transactions.
    dbapi_connection.isolation_level = None

    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.execute("PRAGMA synchronous=NORMAL")
    finally:
        cursor.close()


def _begin_immediate(connection) -> None:
    """Start every SQLite transaction with the write lock already held.

    ``BEGIN IMMEDIATE`` serializes writers from the start, so a read used for a
    business decision (overlap check, balance read) cannot go stale before the
    matching write. This is SQLite's answer to ``SELECT ... FOR UPDATE``.

    Waiters rely on the connection's 5s ``busy_timeout``. If a burst exceeds
    even that, the resulting ``OperationalError`` is translated by the API layer
    into a retryable 409 rather than escaping as a 500; see
    ``app.api.errors.lock_contention_handler``.
    """
    connection.exec_driver_sql("BEGIN IMMEDIATE")


def create_engine_from_settings(settings: Settings | None = None) -> Engine:
    settings = settings or get_settings()
    kwargs: dict = {"pool_pre_ping": True, "future": True}
    if settings.is_sqlite:
        # wait_on_timeout makes a second writer wait for the lock instead of
        # failing immediately with "database is locked".
        kwargs["connect_args"] = {"timeout": 5, "check_same_thread": False}

    engine = create_engine(settings.database_url, **kwargs)

    if settings.is_sqlite:
        event.listen(engine, "connect", _configure_sqlite)
        event.listen(engine, "begin", _begin_immediate)

    return engine


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)


def create_schema(engine: Engine) -> None:
    """Create all tables and indexes if they do not exist.

    Imported here rather than at module import time so ``app.db`` can be used
    by the domain-only tests without pulling in the ORM mapping.
    """
    from app.models import Base

    Base.metadata.create_all(engine)


def get_db(request: Request) -> Iterator[Session]:
    """FastAPI dependency: one session and one transaction per request.

    The session commits when the endpoint returns normally and rolls back when
    anything propagates, including domain errors that an exception handler later
    turns into 4xx responses. FastAPI resumes a yield dependency with the
    exception, so a failed request can never leave a partial write committed.
    """
    session_factory: sessionmaker[Session] = request.app.state.session_factory
    session = session_factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def is_lock_contention_error(exc: BaseException) -> bool:
    """True when an exception is SQLite reporting it could not get the lock.

    Translating this to a retryable 409 (rather than a 500) is a deliberate
    availability-over-precision trade: the client retrying a short moment later
    will see the committed result of the transaction that held the lock.
    """
    if not isinstance(exc, OperationalError):
        return False
    message = str(getattr(exc, "orig", exc)).lower()
    return "database is locked" in message or "database table is locked" in message


def database_is_reachable(engine: Engine) -> bool:
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return True
    except Exception:  # pragma: no cover - depends on live driver failures
        return False
