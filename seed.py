"""Idempotent demo data for local development.

Usage:
    .venv\\Scripts\\python.exe seed.py

Re-running is safe: rows are matched by their natural key (email, leave type
name, holiday date) and only missing rows are inserted. The script creates the
schema if needed, so it also works against a fresh database.

Demo identities (send as ``X-User-Id``):
    1  Amina Hassan     employee
    2  Ben Carter       employee
    3  Priya Raman      manager  (approves other people's leave)
    4  Omar Sheikh      hr       (manages reference data)
    5  Inactive Test    employee, inactive (to exercise 401s)
"""

from __future__ import annotations

import sys
from datetime import date

from sqlalchemy import func, select

from app.config import get_settings
from app.db import create_engine_from_settings, create_schema, create_session_factory
from app.domain.rules import Role
from app.models import Employee, Holiday, LeaveType

EMPLOYEES = [
    {"full_name": "Amina Hassan", "email": "amina@leaveflow.test", "role": Role.EMPLOYEE},
    {"full_name": "Ben Carter", "email": "ben@leaveflow.test", "role": Role.EMPLOYEE},
    {"full_name": "Priya Raman", "email": "priya@leaveflow.test", "role": Role.MANAGER},
    {"full_name": "Omar Sheikh", "email": "omar@leaveflow.test", "role": Role.HR},
    {
        "full_name": "Inactive Test",
        "email": "inactive@leaveflow.test",
        "role": Role.EMPLOYEE,
        "is_active": False,
    },
]

LEAVE_TYPES = [
    {"name": "Annual", "yearly_allowance": 20},
    {"name": "Sick", "yearly_allowance": 10},
    {"name": "Unpaid", "yearly_allowance": 0},
]

# Two years of fixed-date public holidays so demos work regardless of today.
HOLIDAYS = [
    (date(2026, 1, 1), "New Year's Day"),
    (date(2026, 4, 3), "Good Friday"),
    (date(2026, 12, 25), "Christmas Day"),
    (date(2026, 12, 26), "Boxing Day"),
    (date(2027, 1, 1), "New Year's Day"),
]


def seed(session) -> dict[str, int]:
    """Insert any missing demo rows. Returns counts of rows created."""
    created = {"employees": 0, "managers_linked": 0, "leave_types": 0, "holidays": 0}

    for spec in EMPLOYEES:
        exists = session.execute(
            select(Employee.id).where(
                func.lower(Employee.email) == spec["email"].lower()
            )
        ).first()
        if exists:
            continue
        session.add(Employee(**spec))
        created["employees"] += 1
    session.flush()

    # Round-robin demo reporting lines, but never for the inactive account.
    employees = list(
        session.execute(
            select(Employee).where(Employee.email.in_([e["email"] for e in EMPLOYEES]))
        ).scalars()
    )
    staff = [employee for employee in employees if employee.is_active]
    manager = next(
        (employee for employee in staff if employee.email == "priya@leaveflow.test"),
        None,
    )
    if manager is not None:
        for employee in staff:
            if employee.id != manager.id and employee.manager_id is None:
                employee.manager_id = manager.id
                created["managers_linked"] += 1

    for spec in LEAVE_TYPES:
        exists = session.execute(
            select(LeaveType.id).where(func.lower(LeaveType.name) == spec["name"].lower())
        ).first()
        if exists:
            continue
        session.add(LeaveType(**spec))
        created["leave_types"] += 1

    for holiday_date, name in HOLIDAYS:
        exists = session.execute(
            select(Holiday.id).where(Holiday.holiday_date == holiday_date)
        ).first()
        if exists:
            continue
        session.add(Holiday(holiday_date=holiday_date, name=name))
        created["holidays"] += 1

    session.flush()
    return created


def main() -> int:
    settings = get_settings()
    engine = create_engine_from_settings(settings)
    create_schema(engine)
    session_factory = create_session_factory(engine)
    try:
        with session_factory() as session:
            created = seed(session)
            session.commit()
        print(f"Seeded {settings.database_url}")
        print(
            "  created: "
            + ", ".join(f"{count} {name}" for name, count in created.items())
        )
        print(
            "  demo identities (X-User-Id): 1 employee, 2 employee, "
            "3 manager, 4 hr, 5 inactive"
        )
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    sys.exit(main())
