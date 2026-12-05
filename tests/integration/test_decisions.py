"""Approval and rejection: authorization, transitions, balance, overlap."""

from __future__ import annotations

from datetime import date

import pytest

from tests.conftest import auth

ANNUAL = "annual"
SICK = "sick"


def submit(client, user, seed_data, start, end, leave_type=ANNUAL):
    response = client.post(
        "/leave-requests",
        json={
            "leave_type_id": getattr(seed_data, leave_type),
            "start_date": start,
            "end_date": end,
        },
        headers=auth(user),
    )
    assert response.status_code == 201, response.text
    return response.json()


def decision(client, user, request_id, action, note=None):
    body = {} if note is None else {"note": note}
    return client.post(
        f"/leave-requests/{request_id}/{action}", json=body, headers=auth(user)
    )


def used_days(client, user, seed_data, year=2026):
    balances = client.get(
        f"/leave-balances?employee_id={seed_data.employee.id}&year={year}",
        headers=auth(user),
    ).json()
    return {b["leave_type_id"]: b["used_days"] for b in balances}


# --- Happy paths -----------------------------------------------------------


def test_manager_approves_and_balance_is_deducted(seeded_client, seed_data):
    created = submit(seeded_client, seed_data.employee, seed_data, "2026-01-05", "2026-01-09")

    response = decision(
        seeded_client, seed_data.manager, created["id"], "approve", note=" fine "
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "approved"
    assert body["decided_by"] == seed_data.manager.id
    assert body["decided_at"] is not None
    assert body["decision_note"] == "fine"
    assert used_days(seeded_client, seed_data.hr, seed_data)[seed_data.annual] == 5


def test_manager_rejects_without_deducting_balance(seeded_client, seed_data):
    created = submit(seeded_client, seed_data.employee, seed_data, "2026-01-05", "2026-01-09")

    response = decision(seeded_client, seed_data.manager, created["id"], "reject", note="busy")

    assert response.status_code == 200
    assert response.json()["status"] == "rejected"
    assert response.json()["decision_note"] == "busy"
    assert used_days(seeded_client, seed_data.hr, seed_data)[seed_data.annual] == 0


def test_decision_works_without_a_body(seeded_client, seed_data):
    created = submit(seeded_client, seed_data.employee, seed_data, "2026-01-05", "2026-01-05")
    response = seeded_client.post(
        f"/leave-requests/{created['id']}/approve", headers=auth(seed_data.manager)
    )
    assert response.status_code == 200
    assert response.json()["decision_note"] is None


def test_self_approving_manager_cannot_approve_own_request(seeded_client, seed_data):
    created = submit(seeded_client, seed_data.manager, seed_data, "2026-01-05", "2026-01-05")
    response = decision(seeded_client, seed_data.manager, created["id"], "approve")
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "SELF_APPROVAL_FORBIDDEN"


# --- Authorization ---------------------------------------------------------


@pytest.mark.parametrize("actor_name", ["employee", "hr"])
def test_non_managers_cannot_decide(seeded_client, seed_data, actor_name):
    created = submit(seeded_client, seed_data.employee, seed_data, "2026-01-05", "2026-01-05")
    actor = getattr(seed_data, actor_name)
    for action in ("approve", "reject"):
        response = decision(seeded_client, actor, created["id"], action)
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "FORBIDDEN"


def test_another_employee_cannot_decide(seeded_client, seed_data):
    created = submit(seeded_client, seed_data.employee, seed_data, "2026-01-05", "2026-01-05")
    response = decision(seeded_client, seed_data.other_employee, created["id"], "approve")
    assert response.status_code == 403


def test_decision_requires_identity(seeded_client, seed_data):
    created = submit(seeded_client, seed_data.employee, seed_data, "2026-01-05", "2026-01-05")
    response = seeded_client.post(f"/leave-requests/{created['id']}/approve", json={})
    assert response.status_code == 401


# --- Not found / invalid transitions --------------------------------------


@pytest.mark.parametrize("action", ["approve", "reject"])
def test_unknown_request_is_404(seeded_client, seed_data, action):
    response = decision(seeded_client, seed_data.manager, 9999, action)
    assert response.status_code == 404


@pytest.mark.parametrize("action", ["approve", "reject"])
def test_deciding_a_non_pending_request_is_409(seeded_client, seed_data, action):
    created = submit(seeded_client, seed_data.employee, seed_data, "2026-01-05", "2026-01-05")
    assert decision(seeded_client, seed_data.manager, created["id"], "approve").status_code == 200

    response = decision(seeded_client, seed_data.manager, created["id"], action)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "INVALID_TRANSITION"


def test_rejecting_an_approved_request_does_not_refund(seeded_client, seed_data):
    created = submit(seeded_client, seed_data.employee, seed_data, "2026-01-05", "2026-01-09")
    decision(seeded_client, seed_data.manager, created["id"], "approve")
    decision(seeded_client, seed_data.manager, created["id"], "reject")
    assert used_days(seeded_client, seed_data.hr, seed_data)[seed_data.annual] == 5


def test_double_rejection_is_409(seeded_client, seed_data):
    created = submit(seeded_client, seed_data.employee, seed_data, "2026-01-05", "2026-01-05")
    assert decision(seeded_client, seed_data.manager, created["id"], "reject").status_code == 200
    assert decision(seeded_client, seed_data.manager, created["id"], "reject").status_code == 409


# --- Post-submission conflicts --------------------------------------------


def test_overlap_with_an_approved_request_blocks_approval(
    seeded_client, seed_data, session_factory
):
    """The approval-time guard is defence in depth for rows that predate it.

    Submission blocks a same-employee overlap, so this state can only arise from
    data created another way (an import, a future edit, or direct SQL). Approval
    must still refuse it.
    """
    other_status = "approved"
    created = submit(seeded_client, seed_data.employee, seed_data, "2026-01-05", "2026-01-09")

    from app.domain.rules import LeaveStatus
    from app.models import LeaveRequest

    with session_factory() as session:
        session.add(
            LeaveRequest(
                employee_id=seed_data.employee.id,
                leave_type_id=seed_data.sick,
                start_date=date(2026, 1, 7),
                end_date=date(2026, 1, 8),
                leave_year=2026,
                working_days=2,
                status=LeaveStatus(other_status),
            )
        )
        session.commit()

    response = decision(seeded_client, seed_data.manager, created["id"], "approve")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "OVERLAP"

    # The failed approval must leave the request pending and untouched.
    assert seeded_client.get(
        f"/leave-requests/{created['id']}", headers=auth(seed_data.hr)
    ).json()["status"] == "pending"
    assert used_days(seeded_client, seed_data.hr, seed_data)[seed_data.annual] == 0


def test_overlap_with_another_pending_request_does_not_block_approval(
    seeded_client, seed_data, session_factory
):
    """Pending rows do not block approval.

    Submission already prevents a same-employee pending overlap, and blocking
    on pending rows at approval would deadlock two overlapping requests, each
    refusing because of the other. Only approved rows are authoritative.
    """
    created = submit(seeded_client, seed_data.employee, seed_data, "2026-01-05", "2026-01-09")

    from app.domain.rules import LeaveStatus
    from app.models import LeaveRequest

    with session_factory() as session:
        session.add(
            LeaveRequest(
                employee_id=seed_data.employee.id,
                leave_type_id=seed_data.sick,
                start_date=date(2026, 1, 7),
                end_date=date(2026, 1, 8),
                leave_year=2026,
                working_days=2,
                status=LeaveStatus.PENDING,
            )
        )
        session.commit()

    response = decision(seeded_client, seed_data.manager, created["id"], "approve")
    assert response.status_code == 200
    assert response.json()["status"] == "approved"


def test_overlap_with_another_employees_approved_leave_is_irrelevant(seeded_client, seed_data):
    theirs = submit(seeded_client, seed_data.other_employee, seed_data, "2026-01-05", "2026-01-09")
    assert decision(seeded_client, seed_data.manager, theirs["id"], "approve").status_code == 200

    mine = submit(seeded_client, seed_data.employee, seed_data, "2026-01-05", "2026-01-09")
    assert decision(seeded_client, seed_data.manager, mine["id"], "approve").status_code == 200


def test_approval_fails_when_balance_was_consumed_by_a_later_insert(
    seeded_client, seed_data, session_factory
):
    """Two individually-valid pending requests that together exceed entitlement."""
    from app.domain.rules import LeaveStatus
    from app.models import LeaveRequest

    # Sick allows 10 days. Two 8-day pending requests fit at submission time
    # only if the balance check ignores other pending requests (by design),
    # so insert the second directly to model that state.
    first = submit(seeded_client, seed_data.employee, seed_data, "2026-01-05", "2026-01-14", leave_type=SICK)
    assert first["working_days"] == 8

    with session_factory() as session:
        session.add(
            LeaveRequest(
                employee_id=seed_data.employee.id,
                leave_type_id=seed_data.sick,
                start_date=date(2026, 2, 2),
                end_date=date(2026, 2, 11),
                leave_year=2026,
                working_days=8,
                status=LeaveStatus.PENDING,
            )
        )
        session.commit()
        second_id = session.query(LeaveRequest).order_by(LeaveRequest.id.desc()).first().id

    assert decision(seeded_client, seed_data.manager, first["id"], "approve").status_code == 200

    response = decision(seeded_client, seed_data.manager, second_id, "approve")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "INSUFFICIENT_BALANCE"
    # The failed approval must not have left the request approved.
    still_pending = seeded_client.get(
        f"/leave-requests/{second_id}", headers=auth(seed_data.hr)
    ).json()
    assert still_pending["status"] == "pending"
    assert used_days(seeded_client, seed_data.hr, seed_data)[seed_data.sick] == 8


def test_approval_succeeds_when_balance_is_exactly_consumed(seeded_client, seed_data):
    created = submit(seeded_client, seed_data.employee, seed_data, "2026-01-05", "2026-01-16", leave_type=SICK)
    assert created["working_days"] == 10
    response = decision(seeded_client, seed_data.manager, created["id"], "approve")
    assert response.status_code == 200
    assert used_days(seeded_client, seed_data.hr, seed_data)[seed_data.sick] == 10
