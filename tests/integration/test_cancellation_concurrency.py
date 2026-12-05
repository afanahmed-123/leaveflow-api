"""Multi-threaded cancellation races.

The key property: an approved request cancelled by many threads at once must
refund exactly once, and a cancel racing a decision must end in exactly one
consistent outcome.
"""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import pytest
from sqlalchemy import select

from app.domain.rules import Actor, LeaveStatus, Role
from app.errors import DomainError
from app.models import LeaveRequest
from app.services import balances as balance_service
from app.services import leave_requests as service

FUTURE = date(2030, 1, 7)


def make_approved(session_factory, seed_data, working_days: int = 5) -> int:
    with session_factory() as session:
        balance_service.get_or_create_balance(
            session, seed_data.employee.id, seed_data.annual, FUTURE.year
        )
        request = LeaveRequest(
            employee_id=seed_data.employee.id,
            leave_type_id=seed_data.annual,
            start_date=FUTURE,
            end_date=date(2030, 1, 11),
            leave_year=FUTURE.year,
            working_days=working_days,
            status=LeaveStatus.APPROVED,
            decided_by=seed_data.manager.id,
        )
        session.add(request)
        session.flush()
        assert balance_service.try_deduct(
            session, seed_data.employee.id, seed_data.annual, FUTURE.year, working_days
        )
        session.commit()
        return request.id


def make_pending(session_factory, seed_data) -> int:
    with session_factory() as session:
        balance_service.get_or_create_balance(
            session, seed_data.employee.id, seed_data.annual, FUTURE.year
        )
        request = LeaveRequest(
            employee_id=seed_data.employee.id,
            leave_type_id=seed_data.annual,
            start_date=FUTURE,
            end_date=date(2030, 1, 11),
            leave_year=FUTURE.year,
            working_days=5,
            status=LeaveStatus.PENDING,
        )
        session.add(request)
        session.commit()
        return request.id


def used(session_factory, seed_data) -> int:
    with session_factory() as session:
        from app.models import LeaveBalance

        row = session.execute(
            select(LeaveBalance).where(
                LeaveBalance.employee_id == seed_data.employee.id,
                LeaveBalance.leave_type_id == seed_data.annual,
                LeaveBalance.year == FUTURE.year,
            )
        ).scalar_one_or_none()
        return row.used_days if row else 0


def run_race(session_factory, jobs):
    barrier = threading.Barrier(len(jobs))

    def worker(job):
        action, request_id, actor_id = job
        barrier.wait()
        with session_factory() as session:
            try:
                if action == "cancel":
                    service.cancel_leave_request(
                        session,
                        Actor(actor_id, Role.EMPLOYEE),
                        request_id,
                        today=date(2030, 1, 1),
                    )
                elif action == "approve":
                    service.approve_leave_request(
                        session, Actor(actor_id, Role.MANAGER), request_id
                    )
                session.commit()
                return "ok"
            except DomainError as exc:
                session.rollback()
                return exc.code

    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        return list(pool.map(worker, jobs))


# --- 1. Concurrent cancels of one approved request -------------------------


@pytest.mark.parametrize("threads", [2, 4])
def test_concurrent_cancels_refund_exactly_once(
    engine, session_factory, seed_data, threads
):
    request_id = make_approved(session_factory, seed_data)
    assert used(session_factory, seed_data) == 5

    outcomes = run_race(
        session_factory,
        [("cancel", request_id, seed_data.employee.id)] * threads,
    )

    assert outcomes.count("ok") == 1
    assert outcomes.count("INVALID_TRANSITION") == threads - 1
    # Refunded once, not once per winner.
    assert used(session_factory, seed_data) == 0

    with session_factory() as session:
        row = session.get(LeaveRequest, request_id)
        assert row.status is LeaveStatus.CANCELLED


def test_concurrent_cancels_of_pending_request_never_touch_balance(
    engine, session_factory, seed_data
):
    request_id = make_pending(session_factory, seed_data)

    outcomes = run_race(
        session_factory,
        [("cancel", request_id, seed_data.employee.id)] * 4,
    )

    assert outcomes.count("ok") == 1
    assert outcomes.count("INVALID_TRANSITION") == 3
    assert used(session_factory, seed_data) == 0


# --- 2. Cancel racing approve ---------------------------------------------


def test_cancel_racing_approve_has_one_consistent_outcome(
    engine, session_factory, seed_data
):
    """The status and balance must always agree after racing decisions.

    Two success orders are legal, and both matter:

    * **cancel first** — the request is cancelled while pending (no refund),
      so the later approval sees a non-pending row and fails. One ``ok``.
    * **approve first, then cancel** — approval deducts 5 days, and a later
      cancel is *also* allowed because the request is approved; it refunds the
      5 days. Two ``ok`` results, and that is correct behaviour, not a
      double-spend.

    What must never happen: ``approved`` with 0 days used, or ``cancelled``
    with 5 days still used.
    """
    request_id = make_pending(session_factory, seed_data)

    outcomes = run_race(
        session_factory,
        [
            ("cancel", request_id, seed_data.employee.id),
            ("approve", request_id, seed_data.manager.id),
            ("cancel", request_id, seed_data.employee.id),
            ("approve", request_id, seed_data.manager.id),
        ],
    )

    with session_factory() as session:
        status = session.get(LeaveRequest, request_id).status

    if status is LeaveStatus.APPROVED:
        # Approval won and every cancel lost; the days stay deducted.
        assert outcomes.count("ok") == 1
        assert used(session_factory, seed_data) == 5
    else:
        assert status is LeaveStatus.CANCELLED
        # One or two successes depending on whether an approval preceded the
        # winning cancel; either way the refund must have happened.
        assert outcomes.count("ok") in (1, 2)
        assert used(session_factory, seed_data) == 0


def test_refund_cannot_go_below_zero_under_cancellation_race(
    engine, session_factory, seed_data
):
    """After any race, used_days is always a valid value in [0, entitled]."""
    request_id = make_approved(session_factory, seed_data)
    run_race(
        session_factory,
        [("cancel", request_id, seed_data.employee.id)] * 6,
    )
    remaining = used(session_factory, seed_data)
    assert remaining == 0
