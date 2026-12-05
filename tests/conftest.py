"""Shared test fixtures.

Database tests use a file-backed temporary SQLite database rather than
``:memory:`` so each connection sees the same data. WAL/busy-timeout behaviour
is the same as production, and the Step 4 thread tests will exercise real
locking rather than a single shared in-memory connection.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db import create_engine_from_settings, create_schema, create_session_factory
from app.domain.rules import Role
from app.main import create_app
from app.models import Employee, LeaveType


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


@dataclass(frozen=True)
class SeedUser:
    id: int
    email: str
    role: Role


@dataclass(frozen=True)
class SeedData:
    employee: SeedUser
    other_employee: SeedUser
    manager: SeedUser
    hr: SeedUser
    inactive: SeedUser
    annual: int
    sick: int


def seed_reference_data(session_factory) -> SeedData:
    """Insert a fixed cast used by reference-data tests."""
    with session_factory() as session:
        people = {}
        for key, email, role, is_active in [
            ("employee", "employee@test.local", Role.EMPLOYEE, True),
            ("other_employee", "other@test.local", Role.EMPLOYEE, True),
            ("manager", "manager@test.local", Role.MANAGER, True),
            ("hr", "hr@test.local", Role.HR, True),
            ("inactive", "inactive@test.local", Role.EMPLOYEE, False),
        ]:
            person = Employee(
                full_name=key.replace("_", " ").title(),
                email=email,
                role=role,
                is_active=is_active,
                manager_id=None,
            )
            session.add(person)
            people[key] = (person, email, role)
        session.flush()

        annual = LeaveType(name="Annual", yearly_allowance=20)
        sick = LeaveType(name="Sick", yearly_allowance=10)
        session.add_all([annual, sick])
        session.commit()

        return SeedData(
            employee=SeedUser(people["employee"][0].id, *people["employee"][1:]),
            other_employee=SeedUser(
                people["other_employee"][0].id, *people["other_employee"][1:]
            ),
            manager=SeedUser(people["manager"][0].id, *people["manager"][1:]),
            hr=SeedUser(people["hr"][0].id, *people["hr"][1:]),
            inactive=SeedUser(people["inactive"][0].id, *people["inactive"][1:]),
            annual=annual.id,
            sick=sick.id,
        )


@pytest.fixture
def seed_data(engine, session_factory) -> SeedData:
    create_schema(engine)
    return seed_reference_data(session_factory)


@pytest.fixture
def seeded_client(settings: Settings, seed_data: SeedData) -> Iterator[TestClient]:
    """A client whose database already contains the fixed test cast."""
    with TestClient(create_app(settings=settings)) as test_client:
        yield test_client


def auth(user: SeedUser) -> dict[str, str]:
    return {"X-User-Id": str(user.id)}
