"""Unit tests for the pure leave rules: transitions, dates, overlap, authz."""

from __future__ import annotations

from datetime import date

import pytest

from app.domain.rules import (
    BLOCKING_STATUSES,
    Actor,
    ExistingLeave,
    LeaveStatus,
    Role,
    can_cancel,
    can_decide,
    can_transition,
    ensure_before_start,
    ensure_can_cancel,
    ensure_can_decide,
    ensure_has_working_days,
    ensure_transition,
    find_overlap,
    ranges_overlap,
    validate_date_range,
)
from app.errors import (
    AuthorizationError,
    BadDateOrderError,
    CrossYearRequestError,
    InvalidTransitionError,
    NoWorkingDaysError,
    SelfApprovalError,
)


def d(iso: str) -> date:
    return date.fromisoformat(iso)


def leave(
    id_: int | None,
    start: str,
    end: str,
    status: LeaveStatus = LeaveStatus.PENDING,
) -> ExistingLeave:
    return ExistingLeave(id=id_, start_date=d(start), end_date=d(end), status=status)


# --- Status transitions ----------------------------------------------------


ALLOWED = {
    (LeaveStatus.PENDING, LeaveStatus.APPROVED),
    (LeaveStatus.PENDING, LeaveStatus.REJECTED),
    (LeaveStatus.PENDING, LeaveStatus.CANCELLED),
    (LeaveStatus.APPROVED, LeaveStatus.CANCELLED),
}


@pytest.mark.parametrize(("current", "target"), sorted(ALLOWED))
def test_allowed_transitions(current, target):
    assert can_transition(current, target) is True
    ensure_transition(current, target)  # does not raise


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (LeaveStatus.PENDING, LeaveStatus.PENDING),
        (LeaveStatus.APPROVED, LeaveStatus.PENDING),
        (LeaveStatus.APPROVED, LeaveStatus.APPROVED),
        (LeaveStatus.APPROVED, LeaveStatus.REJECTED),
        (LeaveStatus.REJECTED, LeaveStatus.APPROVED),
        (LeaveStatus.REJECTED, LeaveStatus.CANCELLED),
        (LeaveStatus.CANCELLED, LeaveStatus.APPROVED),
        (LeaveStatus.CANCELLED, LeaveStatus.PENDING),
    ],
)
def test_disallowed_transitions_raise_conflict(current, target):
    assert can_transition(current, target) is False
    with pytest.raises(InvalidTransitionError):
        ensure_transition(current, target)


def test_rejected_and_cancelled_are_terminal():
    for terminal in (LeaveStatus.REJECTED, LeaveStatus.CANCELLED):
        for target in LeaveStatus:
            assert can_transition(terminal, target) is False


def test_blocking_statuses_are_pending_and_approved():
    assert BLOCKING_STATUSES == {LeaveStatus.PENDING, LeaveStatus.APPROVED}


# --- Date validation -------------------------------------------------------


def test_valid_single_day_range():
    validate_date_range(d("2026-01-05"), d("2026-01-05"))


def test_valid_range_within_one_year():
    validate_date_range(d("2026-01-05"), d("2026-12-31"))


def test_reversed_range_rejected():
    with pytest.raises(BadDateOrderError) as exc:
        validate_date_range(d("2026-01-09"), d("2026-01-05"))
    assert exc.value.status_code == 400


def test_cross_year_range_rejected():
    with pytest.raises(CrossYearRequestError) as exc:
        validate_date_range(d("2026-12-29"), d("2027-01-05"))
    assert exc.value.status_code == 400


def test_range_ending_on_new_year_eve_is_fine():
    validate_date_range(d("2026-12-30"), d("2026-12-31"))


# --- Working-day validation ------------------------------------------------


def test_ensure_has_working_days_returns_count():
    assert ensure_has_working_days(d("2026-01-05"), d("2026-01-09")) == 5


def test_ensure_has_working_days_subtracts_holidays():
    assert (
        ensure_has_working_days(d("2026-01-05"), d("2026-01-09"), {d("2026-01-07")})
        == 4
    )


def test_weekend_only_range_rejected():
    with pytest.raises(NoWorkingDaysError) as exc:
        ensure_has_working_days(d("2026-01-10"), d("2026-01-11"))
    assert exc.value.status_code == 400


def test_range_emptied_by_holidays_rejected():
    holidays = {d(day) for day in ("2026-01-05", "2026-01-06")}
    with pytest.raises(NoWorkingDaysError):
        ensure_has_working_days(d("2026-01-05"), d("2026-01-06"), holidays)


def test_reversed_range_raises_date_order_not_value_error():
    with pytest.raises(BadDateOrderError):
        ensure_has_working_days(d("2026-01-09"), d("2026-01-05"))


# --- Overlap ---------------------------------------------------------------


def test_ranges_overlap_true_for_shared_day():
    assert ranges_overlap(d("2026-01-05"), d("2026-01-09"), d("2026-01-09"), d("2026-01-12"))


def test_adjacent_ranges_do_not_overlap():
    assert not ranges_overlap(
        d("2026-01-05"), d("2026-01-09"), d("2026-01-10"), d("2026-01-12")
    )


def test_contained_range_overlaps():
    assert ranges_overlap(
        d("2026-01-01"), d("2026-01-31"), d("2026-01-10"), d("2026-01-12")
    )


def test_same_range_overlaps():
    assert ranges_overlap(d("2026-01-05"), d("2026-01-09"), d("2026-01-05"), d("2026-01-09"))


@pytest.mark.parametrize("status", [LeaveStatus.PENDING, LeaveStatus.APPROVED])
def test_pending_and_approved_requests_block(status):
    existing = [leave(1, "2026-01-07", "2026-01-09", status)]
    assert find_overlap(d("2026-01-05"), d("2026-01-08"), existing) is existing[0]


@pytest.mark.parametrize("status", [LeaveStatus.REJECTED, LeaveStatus.CANCELLED])
def test_rejected_and_cancelled_requests_do_not_block(status):
    existing = [leave(1, "2026-01-07", "2026-01-09", status)]
    assert find_overlap(d("2026-01-05"), d("2026-01-08"), existing) is None


def test_no_overlap_when_calendars_are_disjoint():
    existing = [leave(1, "2026-02-01", "2026-02-05")]
    assert find_overlap(d("2026-01-01"), d("2026-01-31"), existing) is None


def test_excluded_request_is_ignored():
    existing = [leave(42, "2026-01-05", "2026-01-09")]
    result = find_overlap(
        d("2026-01-05"), d("2026-01-09"), existing, exclude_request_id=42
    )
    assert result is None


def test_exclusion_only_skips_the_matching_id():
    existing = [
        leave(1, "2026-01-05", "2026-01-09"),
        leave(2, "2026-01-08", "2026-01-12"),
    ]
    result = find_overlap(
        d("2026-01-05"), d("2026-01-09"), existing, exclude_request_id=1
    )
    assert result is existing[1]


def test_empty_existing_list_never_overlaps():
    assert find_overlap(d("2026-01-05"), d("2026-01-09"), []) is None


# --- Authorization ---------------------------------------------------------

EMPLOYEE = Actor(employee_id=1, role=Role.EMPLOYEE)
OTHER_EMPLOYEE = Actor(employee_id=2, role=Role.EMPLOYEE)
MANAGER = Actor(employee_id=10, role=Role.MANAGER)
HR = Actor(employee_id=20, role=Role.HR)
REQUEST_EMPLOYEE_ID = 1


def test_manager_may_decide_another_employees_request():
    assert can_decide(MANAGER, REQUEST_EMPLOYEE_ID) is True
    ensure_can_decide(MANAGER, REQUEST_EMPLOYEE_ID)


def test_employee_may_not_decide():
    assert can_decide(EMPLOYEE, REQUEST_EMPLOYEE_ID) is False
    with pytest.raises(AuthorizationError):
        ensure_can_decide(EMPLOYEE, REQUEST_EMPLOYEE_ID)


def test_hr_may_not_decide():
    with pytest.raises(AuthorizationError):
        ensure_can_decide(HR, REQUEST_EMPLOYEE_ID)


def test_manager_may_not_decide_own_request():
    own = Actor(employee_id=REQUEST_EMPLOYEE_ID, role=Role.MANAGER)
    with pytest.raises(SelfApprovalError) as exc:
        ensure_can_decide(own, REQUEST_EMPLOYEE_ID)
    assert exc.value.status_code == 403
    assert exc.value.code == "SELF_APPROVAL_FORBIDDEN"


def test_owner_may_cancel_regardless_of_role():
    assert can_cancel(EMPLOYEE, REQUEST_EMPLOYEE_ID) is True
    assert can_cancel(OTHER_EMPLOYEE, REQUEST_EMPLOYEE_ID) is False
    ensure_can_cancel(EMPLOYEE, REQUEST_EMPLOYEE_ID)


def test_non_owner_cannot_cancel_even_if_manager_or_hr():
    for actor in (MANAGER, HR, OTHER_EMPLOYEE):
        with pytest.raises(AuthorizationError):
            ensure_can_cancel(actor, REQUEST_EMPLOYEE_ID)


def test_cancel_before_start_allowed():
    ensure_before_start(today=d("2026-01-04"), start_date=d("2026-01-05"))


def test_cancel_on_start_day_rejected():
    with pytest.raises(InvalidTransitionError):
        ensure_before_start(today=d("2026-01-05"), start_date=d("2026-01-05"))


def test_cancel_after_start_rejected():
    with pytest.raises(InvalidTransitionError):
        ensure_before_start(today=d("2026-01-06"), start_date=d("2026-01-05"))
