"""Shared test fixtures.

Database tests use a file-backed temporary SQLite database rather than
``:memory:`` so each connection sees the same data. WAL/busy-timeout behaviour
is the same as production, and the Step 4 thread tests will exercise real
locking rather than a single shared in-memory connection.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db import create_engine_from_settings, create_session_factory
from app.main import create_app


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    db_path = tmp_path / "test.db"
    return Settings(database_url=f"sqlite:///{db_path.as_posix()}")


@pytest.fixture
def engine(settings: Settings):
    engine = create_engine_from_settings(settings)
    yield engine
    engine.dispose()


@pytest.fixture
def session_factory(engine):
    return create_session_factory(engine)


@pytest.fixture
def app(settings: Settings):
    return create_app(settings=settings)


@pytest.fixture
def client(app) -> Iterator[TestClient]:
    # The context manager runs the lifespan (startup/shutdown) handlers.
    with TestClient(app) as test_client:
        yield test_client
