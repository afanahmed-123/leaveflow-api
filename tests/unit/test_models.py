"""The database itself must reject invalid rows.

These tests bypass the API on purpose and write directly, proving the CHECK and
UNIQUE constraints are real safety nets rather than documentation.
"""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError


@pytest.fixture
def db(engine):
    from app.db import create_schema

    create_schema(engine)
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO employees (id, full_name, email, role, is_active) "
                "VALUES (1, 'A', 'a@test.local', 'employee', 1), "
                "(2, 'M', 'm@test.local', 'manager', 1)"
            )
        )
        connection.execute(
            text(
                "INSERT INTO leave_types (id, name, yearly_allowance, is_active) "
                "VALUES (1, 'Annual', 20, 1)"
            )
        )
    return engine


def insert_request(connection, **overrides) -> None:
    values = {
        "id": 1,
        "employee_id": 1,
        "leave_type_id": 1,
        "start_date": "2026-01-05",
        "end_date": "2026-01-09",
        "leave_year": 2026,
        "working_days": 5,
        "reason": "",
        "status": "pending",
        "created_at": "2026-01-01 00:00:00",
        "updated_at": "2026-01-01 00:00:00",
    }
    values.update(overrides)
    columns = ", ".join(values)
    placeholders = ", ".join(f":{name}" for name in values)
    connection.execute(
        text(f"INSERT INTO leave_requests ({columns}) VALUES ({placeholders})"), values
    )


def test_valid_request_inserts(db):
    with db.begin() as connection:
        insert_request(connection)


def test_reversed_dates_are_rejected_by_check(db):
    with pytest.raises(IntegrityError):
        with db.begin() as connection:
            insert_request(connection, start_date="2026-01-09", end_date="2026-01-05")


def test_zero_working_days_are_rejected(db):
    with pytest.raises(IntegrityError):
        with db.begin() as connection:
            insert_request(connection, working_days=0)


def test_unknown_status_is_rejected(db):
    with pytest.raises(IntegrityError):
        with db.begin() as connection:
            insert_request(connection, status="approved-ish")


def test_unknown_role_is_rejected(db):
    with pytest.raises(IntegrityError):
        with db.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO employees (id, full_name, email, role, is_active) "
                    "VALUES (3, 'X', 'x@test.local', 'admin', 1)"
                )
            )


def test_negative_balance_is_rejected(db):
    with pytest.raises(IntegrityError):
        with db.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO leave_balances "
                    "(employee_id, leave_type_id, year, entitled_days, used_days) "
                    "VALUES (1, 1, 2026, 20, -1)"
                )
            )


def test_used_days_cannot_exceed_entitlement(db):
    with pytest.raises(IntegrityError):
        with db.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO leave_balances "
                    "(employee_id, leave_type_id, year, entitled_days, used_days) "
                    "VALUES (1, 1, 2026, 20, 21)"
                )
            )


def test_one_balance_row_per_employee_type_year(db):
    with db.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO leave_balances "
                "(employee_id, leave_type_id, year, entitled_days, used_days) "
                "VALUES (1, 1, 2026, 20, 0)"
            )
        )
    with pytest.raises(IntegrityError):
        with db.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO leave_balances "
                    "(employee_id, leave_type_id, year, entitled_days, used_days) "
                    "VALUES (1, 1, 2026, 20, 0)"
                )
            )


def test_employee_cannot_manage_themselves(db):
    with pytest.raises(IntegrityError):
        with db.begin() as connection:
            connection.execute(text("UPDATE employees SET manager_id = id WHERE id = 1"))


def test_duplicate_holiday_date_is_rejected(db):
    with db.begin() as connection:
        connection.execute(
            text("INSERT INTO holidays (holiday_date, name) VALUES ('2026-01-01', 'NY')")
        )
    with pytest.raises(IntegrityError):
        with db.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO holidays (holiday_date, name) "
                    "VALUES ('2026-01-01', 'New Year')"
                )
            )


def test_foreign_keys_are_enforced_for_requests(db):
    with pytest.raises(IntegrityError):
        with db.begin() as connection:
            insert_request(connection, employee_id=999)


def test_model_defaults_and_relationship_names(db, session_factory):
    from app.models import LeaveBalance, LeaveRequest

    with session_factory() as session:
        balance = LeaveBalance(
            employee_id=1, leave_type_id=1, year=2026, entitled_days=20
        )
        request = LeaveRequest(
            employee_id=1,
            leave_type_id=1,
            start_date=date(2026, 1, 5),
            end_date=date(2026, 1, 9),
            leave_year=2026,
            working_days=5,
        )
        session.add_all([balance, request])
        session.commit()

        assert balance.used_days == 0
        assert balance.remaining_days == 20
        assert request.status.value == "pending"
        assert request.reason == ""
