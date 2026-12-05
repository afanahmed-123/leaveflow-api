"""Unit tests for submission's composed validation rules.

The endpoint tests in ``tests/integration/test_leave_requests.py`` cover the
same rules over HTTP; these pin the pure pieces and the error precedence that
the service relies on.
"""

from __future__ import annotations

from datetime import date

import pytest

from app.domain.rules import (
    ExistingLeave,
    LeaveStatus,
    ensure_before_start,
    ensure_has_working_days,
    find_overlap,
)
from app.errors import (
    BadDateOrderError,
    CrossYearRequestError,
    InactiveLeaveTypeError,
    NoWorkingDaysError,
)


def d(iso: str) -> date:
    return date.fromisoformat(iso)


# --- Error precedence ------------------------------------------------------


def test_reversed_dates_fail_before_cross_year_check():
    # 2027-01-05 -> 2026-01-05 is both reversed and cross-year; order wins.
    with pytest.raises(BadDateOrderError):
        ensure_has_working_days(d("2027-01-05"), d("2026-01-05"))


def test_reversed_dates_fail_before_working_day_count():
    with pytest.raises(BadDateOrderError):
        ensure_has_working_days(d("2026-01-12"), d("2026-01-05"))


def test_cross_year_fails_before_working_day_count():
    with pytest.raises(CrossYearRequestError):
        ensure_has_working_days(d("2026-12-31"), d("2027-01-01"))


def test_weekend_only_fails_with_no_working_days():
    with pytest.raises(NoWorkingDaysError):
        ensure_has_working_days(d("2026-01-10"), d("2026-01-11"))


def test_holidays_can_empty_a_range():
    holidays = {d("2026-01-05"), d("2026-01-06")}
    with pytest.raises(NoWorkingDaysError):
        ensure_has_working_days(d("2026-01-05"), d("2026-01-06"), holidays)


def test_inactive_leave_type_has_its_own_code():
    with pytest.raises(InactiveLeaveTypeError) as exc:
        raise InactiveLeaveTypeError()
    assert exc.value.status_code == 400
    assert exc.value.code == "LEAVE_TYPE_INACTIVE"


# --- Working-day snapshot semantics ---------------------------------------


def test_working_days_are_inclusive_of_both_endpoints():
    # Mon..Fri = 5, and a single Monday = 1.
    assert ensure_has_working_days(d("2026-01-05"), d("2026-01-09")) == 5
    assert ensure_has_working_days(d("2026-01-05"), d("2026-01-05")) == 1


def test_holiday_on_weekend_does_not_reduce_the_snapshot():
    assert ensure_has_working_days(
        d("2026-01-05"), d("2026-01-12"), {d("2026-01-10")}
    ) == 6


# --- Overlap against statuses ---------------------------------------------


def _leave(status: LeaveStatus, id_: int = 1) -> ExistingLeave:
    return ExistingLeave(
        id=id_, start_date=d("2026-01-05"), end_date=d("2026-01-09"), status=status
    )


@pytest.mark.parametrize("status", [LeaveStatus.PENDING, LeaveStatus.APPROVED])
def test_blocking_statuses_overlap(status):
    assert find_overlap(d("2026-01-09"), d("2026-01-12"), [_leave(status)]) is not None


@pytest.mark.parametrize("status", [LeaveStatus.REJECTED, LeaveStatus.CANCELLED])
def test_non_blocking_statuses_do_not_overlap(status):
    assert find_overlap(d("2026-01-09"), d("2026-01-12"), [_leave(status)]) is None


# --- Cancellation date guard ----------------------------------------------


def test_cancel_allowed_the_day_before_start():
    ensure_before_start(today=d("2026-01-04"), start_date=d("2026-01-05"))


@pytest.mark.parametrize("today", ["2026-01-05", "2026-01-06", "2026-02-01"])
def test_cancel_rejected_on_or_after_start(today):
    from app.errors import InvalidTransitionError

    with pytest.raises(InvalidTransitionError):
        ensure_before_start(today=d(today), start_date=d("2026-01-05"))
