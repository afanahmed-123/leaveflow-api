"""Unit tests for the atomic refund primitive."""

from __future__ import annotations

from sqlalchemy import select

from app.services import balances as service


def _used(session, employee_id, leave_type_id, year):
    from app.models import LeaveBalance

    return session.execute(
        select(LeaveBalance.used_days).where(
            LeaveBalance.employee_id == employee_id,
            LeaveBalance.leave_type_id == leave_type_id,
            LeaveBalance.year == year,
        )
    ).scalar_one()


def test_refund_returns_days(engine, session_factory, seed_data):
    with session_factory() as session:
        service.get_or_create_balance(session, seed_data.employee.id, seed_data.annual, 2026)
        service.try_deduct(session, seed_data.employee.id, seed_data.annual, 2026, 5)
        session.commit()

        assert service.try_refund(
            session, seed_data.employee.id, seed_data.annual, 2026, 5
        )
        session.commit()
        session.expire_all()
        assert _used(session, seed_data.employee.id, seed_data.annual, 2026) == 0


def test_partial_refund(engine, session_factory, seed_data):
    with session_factory() as session:
        service.get_or_create_balance(session, seed_data.employee.id, seed_data.annual, 2026)
        service.try_deduct(session, seed_data.employee.id, seed_data.annual, 2026, 5)
        assert service.try_refund(session, seed_data.employee.id, seed_data.annual, 2026, 2)
        session.commit()
        session.expire_all()
        assert _used(session, seed_data.employee.id, seed_data.annual, 2026) == 3


def test_refund_more_than_used_is_refused_and_changes_nothing(
    engine, session_factory, seed_data
):
    """The guard `used_days >= days` prevents a below-zero balance."""
    with session_factory() as session:
        service.get_or_create_balance(session, seed_data.employee.id, seed_data.annual, 2026)
        service.try_deduct(session, seed_data.employee.id, seed_data.annual, 2026, 3)
        session.commit()

        assert not service.try_refund(
            session, seed_data.employee.id, seed_data.annual, 2026, 4
        )
        session.commit()
        session.expire_all()
        assert _used(session, seed_data.employee.id, seed_data.annual, 2026) == 3


def test_refund_on_empty_balance_is_refused(engine, session_factory, seed_data):
    with session_factory() as session:
        service.get_or_create_balance(session, seed_data.employee.id, seed_data.annual, 2026)
        session.commit()
        assert not service.try_refund(session, seed_data.employee.id, seed_data.annual, 2026, 1)


def test_refund_on_missing_row_is_refused(engine, session_factory, seed_data):
    with session_factory() as session:
        assert not service.try_refund(session, seed_data.employee.id, seed_data.sick, 2099, 1)


def test_refund_cannot_repeat_beyond_what_was_used(engine, session_factory, seed_data):
    """Two refunds of 3 against a single 3-day deduction: only one succeeds.

    This is the primitive-level proof that a double cancel cannot double-refund.
    """
    with session_factory() as session:
        service.get_or_create_balance(session, seed_data.employee.id, seed_data.annual, 2026)
        service.try_deduct(session, seed_data.employee.id, seed_data.annual, 2026, 3)
        session.commit()

        assert service.try_refund(session, seed_data.employee.id, seed_data.annual, 2026, 3)
        assert not service.try_refund(
            session, seed_data.employee.id, seed_data.annual, 2026, 3
        )
        session.commit()
        session.expire_all()
        assert _used(session, seed_data.employee.id, seed_data.annual, 2026) == 0


def test_zero_day_refund_is_a_no_op(engine, session_factory, seed_data):
    with session_factory() as session:
        service.get_or_create_balance(session, seed_data.employee.id, seed_data.annual, 2026)
        session.commit()
        assert service.try_refund(session, seed_data.employee.id, seed_data.annual, 2026, 0)


def test_db_check_rejects_negative_used_days_if_forced(engine, session_factory, seed_data):
    """Belt and braces: even a raw UPDATE cannot push used_days below zero."""
    import pytest
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError

    with session_factory() as session:
        service.get_or_create_balance(session, seed_data.employee.id, seed_data.annual, 2026)
        session.commit()
        with pytest.raises(IntegrityError):
            session.execute(
                text(
                    "UPDATE leave_balances SET used_days = -1 "
                    "WHERE employee_id = :e AND leave_type_id = :t"
                ),
                {"e": seed_data.employee.id, "t": seed_data.annual},
            )
            session.flush()
