"""The demo seed must be safe to run repeatedly."""

from __future__ import annotations

from sqlalchemy import func, select

from app.domain.rules import Role
from app.models import Employee, Holiday, LeaveType
from seed import seed


def _counts(session) -> tuple[int, int, int]:
    return (
        session.execute(select(func.count()).select_from(Employee)).scalar_one(),
        session.execute(select(func.count()).select_from(LeaveType)).scalar_one(),
        session.execute(select(func.count()).select_from(Holiday)).scalar_one(),
    )


def test_seed_populates_expected_rows(engine, session_factory):
    from app.db import create_schema

    create_schema(engine)
    with session_factory() as session:
        created = seed(session)
        session.commit()

    assert created["employees"] == 5
    assert created["leave_types"] == 3
    assert created["holidays"] == 5

    with session_factory() as session:
        assert _counts(session) == (5, 3, 5)


def test_seed_is_idempotent(engine, session_factory):
    from app.db import create_schema

    create_schema(engine)
    with session_factory() as session:
        seed(session)
        session.commit()
    with session_factory() as session:
        created = seed(session)
        session.commit()

    assert created == {
        "employees": 0,
        "managers_linked": 0,
        "leave_types": 0,
        "holidays": 0,
    }
    with session_factory() as session:
        assert _counts(session) == (5, 3, 5)


def test_seed_creates_expected_roles_and_links(engine, session_factory):
    from app.db import create_schema

    create_schema(engine)
    with session_factory() as session:
        seed(session)
        session.commit()

    with session_factory() as session:
        employees = list(session.execute(select(Employee)).scalars())
        roles = {employee.email: employee.role for employee in employees}
        assert roles["priya@leaveflow.test"] is Role.MANAGER
        assert roles["omar@leaveflow.test"] is Role.HR
        assert roles["amina@leaveflow.test"] is Role.EMPLOYEE

        inactive = next(e for e in employees if not e.is_active)
        assert inactive.manager_id is None
