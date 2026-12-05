"""Cancellation: authorization, state guards, refunds, and dates.

"Today" is injected into the service in unit/concurrency tests. Over HTTP the
endpoint uses the real clock, so these tests pick leaves relative to
``date.today()`` to stay meaningful without freezing time.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from tests.conftest import auth

ANNUAL = "annual"
SICK = "sick"


def future_weekday(offset_days: int = 14) -> date:
    """A weekday at least ``offset_days`` ahead, so leave has not started."""
    day = date.today() + timedelta(days=offset_days)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return day


def submit(client, user, seed_data, start: date, end: date | None = None, leave_type=ANNUAL):
    body = {
        "leave_type_id": getattr(seed_data, leave_type),
        "start_date": start.isoformat(),
        "end_date": (end or start).isoformat(),
    }
    response = client.post("/leave-requests", json=body, headers=auth(user))
    assert response.status_code == 201, response.text
    return response.json()


def decide(client, user, request_id, action):
    return client.post(
        f"/leave-requests/{request_id}/{action}", json={}, headers=auth(user)
    )


def cancel(client, user, request_id):
    return client.post(f"/leave-requests/{request_id}/cancel", headers=auth(user))


def used_days(client, seed_data, year, leave_type):
    balances = client.get(
        f"/leave-balances?employee_id={seed_data.employee.id}&year={year}",
        headers=auth(seed_data.hr),
    ).json()
    return next(b["used_days"] for b in balances if b["leave_type_id"] == leave_type)


# --- Happy paths -----------------------------------------------------------


def test_employee_cancels_pending_request_without_balance_change(seeded_client, seed_data):
    day = future_weekday()
    created = submit(seeded_client, seed_data.employee, seed_data, day)

    response = cancel(seeded_client, seed_data.employee, created["id"])

    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"
    assert used_days(seeded_client, seed_data, day.year, seed_data.annual) == 0


def test_employee_cancels_approved_request_and_days_are_refunded(seeded_client, seed_data):
    day = future_weekday()
    created = submit(seeded_client, seed_data.employee, seed_data, day)
    assert decide(seeded_client, seed_data.manager, created["id"], "approve").status_code == 200
    assert used_days(seeded_client, seed_data, day.year, seed_data.annual) == 1

    response = cancel(seeded_client, seed_data.employee, created["id"])

    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"
    assert used_days(seeded_client, seed_data, day.year, seed_data.annual) == 0


def test_cancel_without_a_body(seeded_client, seed_data):
    created = submit(seeded_client, seed_data.employee, seed_data, future_weekday())
    response = seeded_client.post(
        f"/leave-requests/{created['id']}/cancel", headers=auth(seed_data.employee)
    )
    assert response.status_code == 200


def test_cancelling_approved_leave_preserves_the_approval_audit_trail(
    seeded_client, seed_data
):
    created = submit(seeded_client, seed_data.employee, seed_data, future_weekday())
    decide(seeded_client, seed_data.manager, created["id"], "approve")
    approved = seeded_client.get(
        f"/leave-requests/{created['id']}", headers=auth(seed_data.employee)
    ).json()
    assert approved["decided_by"] == seed_data.manager.id

    cancelled = cancel(seeded_client, seed_data.employee, created["id"]).json()

    assert cancelled["status"] == "cancelled"
    # decided_by/decided_at belong to the approval and must survive.
    assert cancelled["decided_by"] == seed_data.manager.id
    assert cancelled["decided_at"] is not None


def test_refunded_days_can_be_reused_by_a_new_request(seeded_client, seed_data):
    day = future_weekday()
    created = submit(seeded_client, seed_data.employee, seed_data, day, leave_type=SICK)
    decide(seeded_client, seed_data.manager, created["id"], "approve")
    cancel(seeded_client, seed_data.employee, created["id"])

    # The same dates are free again and the balance is whole.
    again = submit(seeded_client, seed_data.employee, seed_data, day, leave_type=SICK)
    assert again["status"] == "pending"


# --- Authorization ---------------------------------------------------------


def test_anonymous_cancel_is_401(seeded_client, seed_data):
    created = submit(seeded_client, seed_data.employee, seed_data, future_weekday())
    response = seeded_client.post(f"/leave-requests/{created['id']}/cancel", json={})
    assert response.status_code == 401


@pytest.mark.parametrize("actor_name", ["manager", "hr", "other_employee"])
def test_non_owner_cannot_cancel(seeded_client, seed_data, actor_name):
    created = submit(seeded_client, seed_data.employee, seed_data, future_weekday())
    actor = getattr(seed_data, actor_name)

    response = cancel(seeded_client, actor, created["id"])

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "FORBIDDEN"
    # Nothing changed.
    fetched = seeded_client.get(
        f"/leave-requests/{created['id']}", headers=auth(seed_data.hr)
    ).json()
    assert fetched["status"] == "pending"


def test_unknown_request_is_404(seeded_client, seed_data):
    response = cancel(seeded_client, seed_data.employee, 9999)
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


# --- Non-cancellable states -----------------------------------------------


def test_cancelling_a_rejected_request_is_409(seeded_client, seed_data):
    created = submit(seeded_client, seed_data.employee, seed_data, future_weekday())
    decide(seeded_client, seed_data.manager, created["id"], "reject")

    response = cancel(seeded_client, seed_data.employee, created["id"])

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "INVALID_TRANSITION"


def test_double_cancel_is_409(seeded_client, seed_data):
    created = submit(seeded_client, seed_data.employee, seed_data, future_weekday())
    assert cancel(seeded_client, seed_data.employee, created["id"]).status_code == 200
    assert cancel(seeded_client, seed_data.employee, created["id"]).status_code == 409


def test_cancel_does_not_double_refund_after_double_call(seeded_client, seed_data):
    day = future_weekday()
    created = submit(seeded_client, seed_data.employee, seed_data, day)
    decide(seeded_client, seed_data.manager, created["id"], "approve")
    cancel(seeded_client, seed_data.employee, created["id"])
    cancel(seeded_client, seed_data.employee, created["id"])
    # Second call was rejected; the refund happened exactly once.
    assert used_days(seeded_client, seed_data, day.year, seed_data.annual) == 0


def test_cancelling_leave_that_already_started_is_409(seeded_client, seed_data, session_factory):
    """A request whose start date is today or in the past cannot be cancelled."""
    from app.domain.rules import LeaveStatus
    from app.models import LeaveRequest

    today = date.today()
    with session_factory() as session:
        request = LeaveRequest(
            employee_id=seed_data.employee.id,
            leave_type_id=seed_data.annual,
            start_date=today,
            end_date=today,
            leave_year=today.year,
            working_days=1,
            status=LeaveStatus.PENDING,
        )
        session.add(request)
        session.commit()
        request_id = request.id

    response = cancel(seeded_client, seed_data.employee, request_id)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "INVALID_TRANSITION"


def test_cancelling_started_approved_leave_is_409_and_keeps_balance(
    seeded_client, seed_data, session_factory
):
    from app.domain.rules import LeaveStatus
    from app.models import LeaveRequest
    from app.services import balances as balance_service

    today = date.today()
    with session_factory() as session:
        balance = balance_service.get_or_create_balance(
            session, seed_data.employee.id, seed_data.annual, today.year
        )
        balance_service.try_deduct(
            session, seed_data.employee.id, seed_data.annual, today.year, 1
        )
        request = LeaveRequest(
            employee_id=seed_data.employee.id,
            leave_type_id=seed_data.annual,
            start_date=today,
            end_date=today,
            leave_year=today.year,
            working_days=1,
            status=LeaveStatus.APPROVED,
            decided_by=seed_data.manager.id,
        )
        session.add(request)
        session.commit()
        request_id = request.id

    response = cancel(seeded_client, seed_data.employee, request_id)

    assert response.status_code == 409
    assert used_days(seeded_client, seed_data, today.year, seed_data.annual) == 1


# --- Service-level date injection -----------------------------------------


def test_pending_cancel_is_allowed_up_to_the_day_before_start(
    engine, session_factory, seed_data
):
    from app.domain.rules import Actor, LeaveStatus, Role
    from app.models import LeaveRequest
    from app.services import leave_requests as service

    start = date(2030, 1, 7)
    with session_factory() as session:
        request = LeaveRequest(
            employee_id=seed_data.employee.id,
            leave_type_id=seed_data.annual,
            start_date=start,
            end_date=start,
            leave_year=2030,
            working_days=1,
            status=LeaveStatus.PENDING,
        )
        session.add(request)
        session.commit()
        request_id = request.id

    with session_factory() as session:
        result = service.cancel_leave_request(
            session,
            Actor(seed_data.employee.id, Role.EMPLOYEE),
            request_id,
            today=start - timedelta(days=1),
        )
        session.commit()
        assert result.status is LeaveStatus.CANCELLED


def test_pending_cancel_on_start_day_is_rejected(engine, session_factory, seed_data):
    from app.domain.rules import Actor, LeaveStatus, Role
    from app.errors import InvalidTransitionError
    from app.models import LeaveRequest
    from app.services import leave_requests as service

    start = date(2030, 1, 8)
    with session_factory() as session:
        request = LeaveRequest(
            employee_id=seed_data.employee.id,
            leave_type_id=seed_data.annual,
            start_date=start,
            end_date=start,
            leave_year=2030,
            working_days=1,
            status=LeaveStatus.PENDING,
        )
        session.add(request)
        session.commit()
        request_id = request.id

    with session_factory() as session:
        with pytest.raises(InvalidTransitionError):
            service.cancel_leave_request(
                session,
                Actor(seed_data.employee.id, Role.EMPLOYEE),
                request_id,
                today=start,
            )
