"""Unit tests for the atomic conditional deduction."""

from __future__ import annotations

from sqlalchemy import select

from app.services import balances as service


def _balance(session, employee_id, leave_type_id, year):
    from app.models import LeaveBalance

    return session.execute(
        select(LeaveBalance).where(
            LeaveBalance.employee_id == employee_id,
            LeaveBalance.leave_type_id == leave_type_id,
            LeaveBalance.year == year,
        )
    ).scalar_one()


def test_deduct_reduces_used_days(engine, session_factory, seed_data):
    with session_factory() as session:
        balance = service.get_or_create_balance(
            session, seed_data.employee.id, seed_data.annual, 2026
        )
        session.commit()

        assert service.try_deduct(
            session, seed_data.employee.id, seed_data.annual, 2026, 3
        )
        session.commit()

        session.expire_all()
        assert _balance(session, seed_data.employee.id, seed_data.annual, 2026).used_days == 3


def test_deduct_up_to_the_entitlement_succeeds(engine, session_factory, seed_data):
    with session_factory() as session:
        service.get_or_create_balance(session, seed_data.employee.id, seed_data.sick, 2026)
        session.commit()
        assert service.try_deduct(session, seed_data.employee.id, seed_data.sick, 2026, 10)
        session.commit()
        session.expire_all()
        assert _balance(session, seed_data.employee.id, seed_data.sick, 2026).used_days == 10


def test_deduct_over_entitlement_fails_and_changes_nothing(engine, session_factory, seed_data):
    with session_factory() as session:
        service.get_or_create_balance(session, seed_data.employee.id, seed_data.sick, 2026)
        session.commit()

        assert not service.try_deduct(session, seed_data.employee.id, seed_data.sick, 2026, 11)
        session.commit()

        session.expire_all()
        assert _balance(session, seed_data.employee.id, seed_data.sick, 2026).used_days == 0


def test_deduct_accumulates_up_to_the_limit(engine, session_factory, seed_data):
    with session_factory() as session:
        service.get_or_create_balance(session, seed_data.employee.id, seed_data.sick, 2026)
        session.commit()

        assert service.try_deduct(session, seed_data.employee.id, seed_data.sick, 2026, 4)
        assert service.try_deduct(session, seed_data.employee.id, seed_data.sick, 2026, 4)
        assert service.try_deduct(session, seed_data.employee.id, seed_data.sick, 2026, 2)
        # The sum now equals the entitlement; one more day must fail.
        assert not service.try_deduct(session, seed_data.employee.id, seed_data.sick, 2026, 1)
        session.commit()

        session.expire_all()
        assert _balance(session, seed_data.employee.id, seed_data.sick, 2026).used_days == 10


def test_deduct_on_missing_balance_returns_false(engine, session_factory, seed_data):
    with session_factory() as session:
        assert not service.try_deduct(session, seed_data.employee.id, seed_data.sick, 2099, 1)


def test_zero_day_deduction_is_a_no_op(engine, session_factory, seed_data):
    with session_factory() as session:
        service.get_or_create_balance(session, seed_data.employee.id, seed_data.annual, 2026)
        session.commit()
        assert service.try_deduct(session, seed_data.employee.id, seed_data.annual, 2026, 0)
