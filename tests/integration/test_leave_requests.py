"""HTTP tests for submitting and listing leave requests.

Date anchors (2026): Jan 5 Mon, Jan 9 Fri, Jan 10-11 weekend, Jan 12 Mon.
A leave type "Annual" (20 days) and "Sick" (10 days) are seeded by ``seed_data``.
"""

from __future__ import annotations

from datetime import date

import pytest

from tests.conftest import auth

ANNUAL = "annual"
SICK = "sick"


def payload(seed_data, leave_type_id: int, start: str, end: str, reason: str = "") -> dict:
    return {
        "leave_type_id": leave_type_id,
        "start_date": start,
        "end_date": end,
        "reason": reason,
    }


def submit(client, user, seed_data, start, end, leave_type=ANNUAL, reason=""):
    return client.post(
        "/leave-requests",
        json=payload(seed_data, getattr(seed_data, leave_type), start, end, reason),
        headers=auth(user),
    )


# --- Happy paths -----------------------------------------------------------


def test_employee_submits_leave(seeded_client, seed_data):
    response = submit(
        seeded_client, seed_data.employee, seed_data, "2026-01-05", "2026-01-09"
    )
    assert response.status_code == 201
    body = response.json()
    assert body["employee_id"] == seed_data.employee.id
    assert body["leave_type_id"] == seed_data.annual
    assert body["status"] == "pending"
    assert body["working_days"] == 5
    assert body["leave_year"] == 2026
    assert body["decided_by"] is None
    assert body["reason"] == ""


def test_reason_is_trimmed(seeded_client, seed_data):
    response = submit(
        seeded_client,
        seed_data.employee,
        seed_data,
        "2026-01-05",
        "2026-01-05",
        reason="  family event  ",
    )
    assert response.status_code == 201
    assert response.json()["reason"] == "family event"


def test_single_day_request(seeded_client, seed_data):
    response = submit(
        seeded_client, seed_data.employee, seed_data, "2026-01-05", "2026-01-05"
    )
    assert response.status_code == 201
    assert response.json()["working_days"] == 1


def test_weekend_endpoints_are_excluded_from_the_snapshot(seeded_client, seed_data):
    # Fri Jan 9 .. Mon Jan 12 = Fri, Mon = 2 working days.
    response = submit(
        seeded_client, seed_data.employee, seed_data, "2026-01-09", "2026-01-12"
    )
    assert response.status_code == 201
    assert response.json()["working_days"] == 2


def test_holidays_are_excluded_from_the_snapshot(seeded_client, seed_data):
    seeded_client.post(
        "/holidays",
        json={"holiday_date": "2026-01-07", "name": "Midweek Holiday"},
        headers=auth(seed_data.hr),
    )
    response = submit(
        seeded_client, seed_data.employee, seed_data, "2026-01-05", "2026-01-09"
    )
    assert response.status_code == 201
    assert response.json()["working_days"] == 4


def test_working_days_are_snapshotted_at_submission(seeded_client, seed_data):
    created = submit(
        seeded_client, seed_data.employee, seed_data, "2026-01-05", "2026-01-09"
    )
    assert created.json()["working_days"] == 5

    # A holiday added afterwards must not rewrite an already-submitted request.
    seeded_client.post(
        "/holidays",
        json={"holiday_date": "2026-01-06", "name": "Late Holiday"},
        headers=auth(seed_data.hr),
    )
    fetched = seeded_client.get(
        f"/leave-requests/{created.json()['id']}", headers=auth(seed_data.employee)
    )
    assert fetched.json()["working_days"] == 5


def test_balance_is_checked_but_not_deducted_on_submission(seeded_client, seed_data):
    created = submit(
        seeded_client, seed_data.employee, seed_data, "2026-01-05", "2026-01-09"
    )
    assert created.status_code == 201

    balances = seeded_client.get(
        f"/leave-balances?employee_id={seed_data.employee.id}&year=2026",
        headers=auth(seed_data.employee),
    ).json()
    annual = next(b for b in balances if b["leave_type_id"] == seed_data.annual)
    assert annual["used_days"] == 0
    assert annual["remaining_days"] == 20


# --- Validation: 422 (schema shape) ---------------------------------------


@pytest.mark.parametrize(
    "body",
    [
        {"start_date": "2026-01-05", "end_date": "2026-01-09"},  # no leave type
        {
            "leave_type_id": 1,
            "start_date": "not-a-date",
            "end_date": "2026-01-09",
        },
        {"leave_type_id": 1, "start_date": "2026-01-05"},  # missing end
        {
            "leave_type_id": 0,
            "start_date": "2026-01-05",
            "end_date": "2026-01-09",
        },
        {
            "leave_type_id": 1,
            "start_date": "2026-01-05",
            "end_date": "2026-01-09",
            "reason": "x" * 1001,
        },
        {
            "leave_type_id": 1,
            "start_date": "2026-01-05",
            "end_date": "2026-01-09",
            "employee_id": 2,  # requester comes from the identity, not the body
        },
    ],
)
def test_schema_validation_is_422(seeded_client, seed_data, body):
    response = seeded_client.post(
        "/leave-requests", json=body, headers=auth(seed_data.employee)
    )
    assert response.status_code == 422


# --- Validation: 400 (business date rules) --------------------------------


def test_reversed_dates_are_400(seeded_client, seed_data):
    response = submit(
        seeded_client, seed_data.employee, seed_data, "2026-01-09", "2026-01-05"
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "DATE_ORDER_INVALID"


def test_cross_year_request_is_400(seeded_client, seed_data):
    response = submit(
        seeded_client, seed_data.employee, seed_data, "2026-12-30", "2027-01-05"
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "CROSS_YEAR_NOT_ALLOWED"


def test_weekend_only_request_is_400(seeded_client, seed_data):
    response = submit(
        seeded_client, seed_data.employee, seed_data, "2026-01-10", "2026-01-11"
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "NO_WORKING_DAYS"


# --- Validation: 404 / 401 / 403 ------------------------------------------


def test_unknown_leave_type_is_404(seeded_client, seed_data):
    response = seeded_client.post(
        "/leave-requests",
        json={"leave_type_id": 9999, "start_date": "2026-01-05", "end_date": "2026-01-09"},
        headers=auth(seed_data.employee),
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_inactive_leave_type_is_400(seeded_client, seed_data, session_factory):
    from app.models import LeaveType

    with session_factory() as session:
        retired = LeaveType(name="Retired", yearly_allowance=5, is_active=False)
        session.add(retired)
        session.commit()
        retired_id = retired.id

    response = seeded_client.post(
        "/leave-requests",
        json={
            "leave_type_id": retired_id,
            "start_date": "2026-01-05",
            "end_date": "2026-01-09",
        },
        headers=auth(seed_data.employee),
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "LEAVE_TYPE_INACTIVE"


def test_submission_requires_identity(seeded_client, seed_data):
    response = seeded_client.post(
        "/leave-requests",
        json={"leave_type_id": seed_data.annual, "start_date": "2026-01-05", "end_date": "2026-01-09"},
    )
    assert response.status_code == 401


# --- Conflicts: 409 --------------------------------------------------------


def test_insufficient_balance_is_409(seeded_client, seed_data):
    # Sick allows 10 days; ask for 15 working days.
    response = submit(
        seeded_client, seed_data.employee, seed_data, "2026-01-05", "2026-01-23", leave_type=SICK
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "INSUFFICIENT_BALANCE"


def test_exactly_the_remaining_balance_is_allowed(seeded_client, seed_data):
    # Sick allows exactly 10 working days: Mon Jan 5 .. Fri Jan 16.
    response = submit(
        seeded_client, seed_data.employee, seed_data, "2026-01-05", "2026-01-16", leave_type=SICK
    )
    assert response.status_code == 201
    assert response.json()["working_days"] == 10


def test_overlap_with_pending_request_is_409(seeded_client, seed_data):
    assert submit(
        seeded_client, seed_data.employee, seed_data, "2026-01-05", "2026-01-09"
    ).status_code == 201

    response = submit(
        seeded_client, seed_data.employee, seed_data, "2026-01-08", "2026-01-12"
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "OVERLAP"


def test_overlap_across_leave_types_is_409(seeded_client, seed_data):
    assert submit(
        seeded_client, seed_data.employee, seed_data, "2026-01-05", "2026-01-09"
    ).status_code == 201

    # Same days but Sick leave: still blocked because a person cannot be on two
    # leave types at once.
    response = submit(
        seeded_client, seed_data.employee, seed_data, "2026-01-05", "2026-01-09", leave_type=SICK
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "OVERLAP"


def test_adjacent_request_is_allowed(seeded_client, seed_data):
    assert submit(
        seeded_client, seed_data.employee, seed_data, "2026-01-05", "2026-01-09"
    ).status_code == 201
    response = submit(
        seeded_client, seed_data.employee, seed_data, "2026-01-12", "2026-01-16"
    )
    assert response.status_code == 201


def test_overlap_is_per_employee(seeded_client, seed_data):
    assert submit(
        seeded_client, seed_data.employee, seed_data, "2026-01-05", "2026-01-09"
    ).status_code == 201
    # A different employee may book the same days.
    response = submit(
        seeded_client, seed_data.other_employee, seed_data, "2026-01-05", "2026-01-09"
    )
    assert response.status_code == 201


@pytest.mark.parametrize("status", ["rejected", "cancelled"])
def test_no_overlap_conflict_with_rejected_or_cancelled(
    seeded_client, seed_data, session_factory, status
):
    from app.models import LeaveRequest
    from app.domain.rules import LeaveStatus

    with session_factory() as session:
        session.add(
            LeaveRequest(
                employee_id=seed_data.employee.id,
                leave_type_id=seed_data.annual,
                start_date=date(2026, 1, 5),
                end_date=date(2026, 1, 9),
                leave_year=2026,
                working_days=5,
                status=LeaveStatus(status),
            )
        )
        session.commit()

    response = submit(
        seeded_client, seed_data.employee, seed_data, "2026-01-05", "2026-01-09"
    )
    assert response.status_code == 201


def test_overlap_with_approved_request_is_409(seeded_client, seed_data, session_factory):
    from app.domain.rules import LeaveStatus
    from app.models import LeaveRequest

    with session_factory() as session:
        session.add(
            LeaveRequest(
                employee_id=seed_data.employee.id,
                leave_type_id=seed_data.annual,
                start_date=date(2026, 1, 5),
                end_date=date(2026, 1, 9),
                leave_year=2026,
                working_days=5,
                status=LeaveStatus.APPROVED,
            )
        )
        session.commit()

    response = submit(
        seeded_client, seed_data.employee, seed_data, "2026-01-07", "2026-01-07"
    )
    assert response.status_code == 409


# --- Listing: scoping ------------------------------------------------------


def test_employee_sees_only_their_own_requests(seeded_client, seed_data):
    submit(seeded_client, seed_data.employee, seed_data, "2026-01-05", "2026-01-06")
    submit(seeded_client, seed_data.other_employee, seed_data, "2026-01-05", "2026-01-06")

    response = seeded_client.get("/leave-requests", headers=auth(seed_data.employee))
    assert response.status_code == 200
    items = response.json()["items"]
    assert len(items) == 1
    assert items[0]["employee_id"] == seed_data.employee.id


def test_employee_cannot_widen_scope_with_employee_id(seeded_client, seed_data):
    submit(seeded_client, seed_data.other_employee, seed_data, "2026-01-05", "2026-01-06")

    response = seeded_client.get(
        f"/leave-requests?employee_id={seed_data.other_employee.id}",
        headers=auth(seed_data.employee),
    )
    assert response.status_code == 200
    assert response.json()["total"] == 0


@pytest.mark.parametrize("actor_name", ["manager", "hr"])
def test_manager_and_hr_see_all_requests(seeded_client, seed_data, actor_name):
    submit(seeded_client, seed_data.employee, seed_data, "2026-01-05", "2026-01-06")
    submit(seeded_client, seed_data.other_employee, seed_data, "2026-01-05", "2026-01-06")

    actor = getattr(seed_data, actor_name)
    response = seeded_client.get("/leave-requests", headers=auth(actor))
    assert response.status_code == 200
    assert response.json()["total"] == 2


def test_manager_can_filter_by_employee(seeded_client, seed_data):
    submit(seeded_client, seed_data.employee, seed_data, "2026-01-05", "2026-01-06")
    submit(seeded_client, seed_data.other_employee, seed_data, "2026-01-05", "2026-01-06")

    response = seeded_client.get(
        f"/leave-requests?employee_id={seed_data.employee.id}",
        headers=auth(seed_data.manager),
    )
    assert response.json()["total"] == 1


# --- Listing: filters and pagination --------------------------------------


def test_filter_by_status(seeded_client, seed_data):
    submit(seeded_client, seed_data.employee, seed_data, "2026-01-05", "2026-01-06")
    response = seeded_client.get(
        "/leave-requests?status=pending", headers=auth(seed_data.employee)
    )
    assert response.json()["total"] == 1
    approved = seeded_client.get(
        "/leave-requests?status=approved", headers=auth(seed_data.employee)
    )
    assert approved.json()["total"] == 0


def test_invalid_status_filter_is_422(seeded_client, seed_data):
    response = seeded_client.get(
        "/leave-requests?status=maybe", headers=auth(seed_data.employee)
    )
    assert response.status_code == 422


def test_filter_by_leave_type(seeded_client, seed_data):
    submit(seeded_client, seed_data.employee, seed_data, "2026-01-05", "2026-01-06")
    submit(
        seeded_client, seed_data.employee, seed_data, "2026-02-02", "2026-02-03", leave_type=SICK
    )
    response = seeded_client.get(
        f"/leave-requests?leave_type_id={seed_data.sick}",
        headers=auth(seed_data.employee),
    )
    assert response.json()["total"] == 1
    assert response.json()["items"][0]["leave_type_id"] == seed_data.sick


def test_date_range_filter_uses_intersection(seeded_client, seed_data):
    # Jan request and a March request.
    submit(seeded_client, seed_data.employee, seed_data, "2026-01-05", "2026-01-09")
    submit(seeded_client, seed_data.employee, seed_data, "2026-03-02", "2026-03-06")

    response = seeded_client.get(
        "/leave-requests?start_date=2026-02-01&end_date=2026-02-28",
        headers=auth(seed_data.employee),
    )
    assert response.json()["total"] == 0

    january = seeded_client.get(
        "/leave-requests?start_date=2026-01-01&end_date=2026-01-31",
        headers=auth(seed_data.employee),
    )
    assert january.json()["total"] == 1


def test_pagination_is_newest_first_and_stable(seeded_client, seed_data):
    for day in range(5, 10):  # 5 one-day requests in Jan 2026
        response = submit(
            seeded_client,
            seed_data.employee,
            seed_data,
            f"2026-01-{day:02d}",
            f"2026-01-{day:02d}",
        )
        assert response.status_code == 201

    first_page = seeded_client.get(
        "/leave-requests?page=1&page_size=2", headers=auth(seed_data.employee)
    ).json()
    second_page = seeded_client.get(
        "/leave-requests?page=2&page_size=2", headers=auth(seed_data.employee)
    ).json()

    assert first_page["total"] == 5
    assert len(first_page["items"]) == 2
    assert len(second_page["items"]) == 2

    ids = [item["id"] for item in first_page["items"] + second_page["items"]]
    assert len(ids) == len(set(ids))  # no row appears on two pages
    created = [item["created_at"] for item in first_page["items"]]
    assert created == sorted(created, reverse=True)


def test_pagination_beyond_the_end_is_empty(seeded_client, seed_data):
    submit(seeded_client, seed_data.employee, seed_data, "2026-01-05", "2026-01-06")
    response = seeded_client.get(
        "/leave-requests?page=9&page_size=20", headers=auth(seed_data.employee)
    )
    assert response.status_code == 200
    assert response.json()["items"] == []
    assert response.json()["total"] == 1


@pytest.mark.parametrize("query", ["page=0", "page_size=0", "page_size=101", "page=abc"])
def test_pagination_validation_is_422(seeded_client, seed_data, query):
    response = seeded_client.get(
        f"/leave-requests?{query}", headers=auth(seed_data.employee)
    )
    assert response.status_code == 422


# --- Single request retrieval ---------------------------------------------


def test_employee_reads_own_request(seeded_client, seed_data):
    created = submit(
        seeded_client, seed_data.employee, seed_data, "2026-01-05", "2026-01-06"
    ).json()
    response = seeded_client.get(
        f"/leave-requests/{created['id']}", headers=auth(seed_data.employee)
    )
    assert response.status_code == 200
    assert response.json()["id"] == created["id"]


def test_employee_cannot_read_someone_elses_request(seeded_client, seed_data):
    created = submit(
        seeded_client, seed_data.other_employee, seed_data, "2026-01-05", "2026-01-06"
    ).json()
    response = seeded_client.get(
        f"/leave-requests/{created['id']}", headers=auth(seed_data.employee)
    )
    assert response.status_code == 403


@pytest.mark.parametrize("actor_name", ["manager", "hr"])
def test_manager_and_hr_read_any_request(seeded_client, seed_data, actor_name):
    created = submit(
        seeded_client, seed_data.employee, seed_data, "2026-01-05", "2026-01-06"
    ).json()
    actor = getattr(seed_data, actor_name)
    response = seeded_client.get(f"/leave-requests/{created['id']}", headers=auth(actor))
    assert response.status_code == 200


def test_unknown_request_is_404(seeded_client, seed_data):
    response = seeded_client.get("/leave-requests/9999", headers=auth(seed_data.employee))
    assert response.status_code == 404


def test_listing_requires_identity(seeded_client):
    assert seeded_client.get("/leave-requests").status_code == 401
