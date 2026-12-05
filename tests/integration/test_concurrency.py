"""Multi-threaded race tests for approvals.

Each worker owns its own session, exactly like a separate HTTP request. A
barrier releases all workers together to maximise the chance of a real
interleaving. SQLite runs with ``BEGIN IMMEDIATE``, so writers serialize at the
database; these tests prove the outcome is still correct under contention and
that the compare-and-set / conditional-deduction guards hold.

A worker reports ``("ok", ids...)`` or ``(code, None)`` where ``code`` is the
domain error's ``code`` attribute (or exception class name for integrity
surprises, which the assertions treat as failures).
"""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import pytest
from sqlalchemy import func, select

from app.domain.rules import Actor, LeaveStatus, Role
from app.errors import DomainError
from app.models import LeaveRequest
from app.services import balances as balance_service
from app.services import leave_requests as service


def submit_direct(session_factory, employee_id: int, leave_type_id: int,
                  start: date, end: date, working_days: int) -> int:
    """Insert a pending request without going through HTTP or overlap checks.

    The balance row is provisioned here, as submission would do, so approval
    exercises the deduction rather than failing on a missing row.
    """
    with session_factory() as session:
        balance_service.get_or_create_balance(
            session, employee_id, leave_type_id, start.year
        )
        request = LeaveRequest(
            employee_id=employee_id,
            leave_type_id=leave_type_id,
            start_date=start,
            end_date=end,
            leave_year=start.year,
            working_days=working_days,
            status=LeaveStatus.PENDING,
        )
        session.add(request)
        session.commit()
        return request.id


def approve_in_thread(session_factory, request_id: int, actor_id: int) -> tuple:
    with session_factory() as session:
        try:
            service.approve_leave_request(
                session, Actor(actor_id, Role.MANAGER), request_id
            )
            session.commit()
            return ("ok", request_id)
        except DomainError as exc:
            session.rollback()
            return (exc.code, None)


def run_race(session_factory, jobs):
    barrier = threading.Barrier(len(jobs))

    def worker(job):
        barrier.wait()
        return approve_in_thread(session_factory, *job)

    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        return list(pool.map(worker, jobs))


def balance_used(session_factory, employee_id: int, leave_type_id: int) -> int:
    from app.models import LeaveBalance

    with session_factory() as session:
        row = session.execute(
            select(LeaveBalance).where(
                LeaveBalance.employee_id == employee_id,
                LeaveBalance.leave_type_id == leave_type_id,
            )
        ).scalar_one_or_none()
        return row.used_days if row else 0


# --- 1. Double approval of one request -------------------------------------


@pytest.mark.parametrize("actors", [2, 4])
def test_concurrent_double_approval_succeeds_exactly_once(
    engine, session_factory, seed_data, actors
):
    request_id = submit_direct(
        session_factory, seed_data.employee.id, seed_data.annual,
        date(2026, 1, 5), date(2026, 1, 9), 5,
    )

    results = run_race(session_factory, [(request_id, seed_data.manager.id)] * actors)

    codes = [code for code, _ in results]
    assert codes.count("ok") == 1
    assert codes.count("INVALID_TRANSITION") == actors - 1
    # Balance deducted once, never once per winner.
    assert balance_used(session_factory, seed_data.employee.id, seed_data.annual) == 5

    with session_factory() as session:
        row = session.get(LeaveRequest, request_id)
        assert row.status is LeaveStatus.APPROVED
        assert row.decided_by == seed_data.manager.id


# --- 2. Competing approvals draining one balance ---------------------------


def test_competing_approvals_never_overdraw_and_never_interrupt(
    engine, session_factory, seed_data
):
    """Ten 3-day requests against a 10-day balance.

    At most three may be approved (9 days). No approval may fail with a
    database error: a legitimate shortage is a clean 409 INSUFFICIENT_BALANCE.
    """
    first_day = date(2026, 1, 5)
    request_ids = [
        submit_direct(
            session_factory, seed_data.employee.id, seed_data.sick,
            first_day + timedelta(days=7 * index),
            first_day + timedelta(days=7 * index + 2),
            3,
        )
        for index in range(10)
    ]

    results = run_race(session_factory, [(rid, seed_data.manager.id) for rid in request_ids])

    codes = [code for code, _ in results]
    assert codes.count("ok") == 3
    assert codes.count("INSUFFICIENT_BALANCE") == 7
    # Any other code means a race produced a database-level surprise.
    assert set(codes) == {"ok", "INSUFFICIENT_BALANCE"}

    with session_factory() as session:
        approved = session.execute(
            select(func.count()).select_from(LeaveRequest).where(
                LeaveRequest.status == LeaveStatus.APPROVED
            )
        ).scalar_one()

    used = balance_used(session_factory, seed_data.employee.id, seed_data.sick)
    assert approved == 3
    assert used == 9
    assert used <= 10


# --- 3. Competing overlapping approvals -----------------------------------


def test_competing_overlapping_approvals_approve_only_one(
    engine, session_factory, seed_data
):
    shared_start, shared_end = date(2026, 3, 2), date(2026, 3, 6)
    request_ids = [
        submit_direct(
            session_factory, seed_data.employee.id, seed_data.annual,
            shared_start, shared_end, 5,
        )
        for _ in range(4)
    ]

    results = run_race(session_factory, [(rid, seed_data.manager.id) for rid in request_ids])

    codes = [code for code, _ in results]
    assert codes.count("ok") == 1
    assert codes.count("OVERLAP") == 3
    assert balance_used(session_factory, seed_data.employee.id, seed_data.annual) == 5

    with session_factory() as session:
        approved = session.execute(
            select(func.count()).select_from(LeaveRequest).where(
                LeaveRequest.status == LeaveStatus.APPROVED
            )
        ).scalar_one()
    assert approved == 1


# --- 4. Failures leave no partial writes ----------------------------------


def test_failed_approval_rolls_back_status_and_balance(engine, session_factory, seed_data):
    """The loser of a race must leave the request pending with no deduction."""
    # Fill the balance so the next approval is guaranteed to fail.
    with session_factory() as session:
        balance_service.get_or_create_balance(
            session, seed_data.employee.id, seed_data.sick, 2026
        )
        session.commit()
        assert balance_service.try_deduct(
            session, seed_data.employee.id, seed_data.sick, 2026, 10
        )
        session.commit()

    request_id = submit_direct(
        session_factory, seed_data.employee.id, seed_data.sick,
        date(2026, 5, 4), date(2026, 5, 8), 5,
    )

    with session_factory() as session:
        with pytest.raises(DomainError) as exc:
            service.approve_leave_request(
                session, Actor(seed_data.manager.id, Role.MANAGER), request_id
            )
        session.rollback()
    assert exc.value.code == "INSUFFICIENT_BALANCE"

    with session_factory() as session:
        row = session.get(LeaveRequest, request_id)
        assert row.status is LeaveStatus.PENDING
        assert row.decided_by is None
        assert row.decided_at is None
    assert balance_used(session_factory, seed_data.employee.id, seed_data.sick) == 10


def test_race_outcomes_are_a_success_or_a_known_domain_error(
    engine, session_factory, seed_data
):
    """Guard against a race surfacing as an unhandled database exception."""
    request_id = submit_direct(
        session_factory, seed_data.employee.id, seed_data.annual,
        date(2026, 6, 1), date(2026, 6, 5), 5,
    )
    results = run_race(session_factory, [(request_id, seed_data.manager.id)] * 3)
    for outcome, _ in results:
        assert outcome in {"ok", "INVALID_TRANSITION", "OVERLAP", "INSUFFICIENT_BALANCE"}
