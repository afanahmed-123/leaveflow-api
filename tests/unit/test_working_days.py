"""Unit tests for pure working-day counting.

Weekday anchors used below (verified):
  2026-01-01 Thu  2026-01-05 Mon  2026-01-09 Fri  2026-01-10 Sat
  2026-01-12 Mon  2026-07-04 Sat  2026-12-25 Fri  2025-12-29 Mon
"""

from __future__ import annotations

from datetime import date

import pytest

from app.domain.working_days import (
    count_working_days,
    is_weekend,
    is_working_day,
    iter_working_days,
)


def d(iso: str) -> date:
    return date.fromisoformat(iso)


# --- Happy paths -----------------------------------------------------------


def test_single_weekday_is_one_working_day():
    assert count_working_days(d("2026-01-05"), d("2026-01-05")) == 1


def test_full_work_week_is_five_days():
    # Mon Jan 5 .. Fri Jan 9 inclusive
    assert count_working_days(d("2026-01-05"), d("2026-01-09")) == 5


def test_range_spanning_weekend_counts_only_weekdays():
    # Mon Jan 5 .. Mon Jan 12 = 5 weekdays + 1 Monday, Saturday/Sunday skipped
    assert count_working_days(d("2026-01-05"), d("2026-01-12")) == 6


def test_two_full_weeks():
    assert count_working_days(d("2026-01-05"), d("2026-01-18")) == 10


# --- Weekends --------------------------------------------------------------


def test_saturday_only_range_has_no_working_days():
    assert count_working_days(d("2026-01-10"), d("2026-01-10")) == 0


def test_weekend_only_range_has_no_working_days():
    assert count_working_days(d("2026-01-10"), d("2026-01-11")) == 0


def test_weekend_endpoints_are_not_counted():
    # Sat Jan 10 .. Mon Jan 12: only Monday counts.
    assert count_working_days(d("2026-01-10"), d("2026-01-12")) == 1


# --- Holidays --------------------------------------------------------------


def test_holiday_on_weekday_is_excluded():
    holidays = {d("2026-01-07")}  # Wednesday
    assert count_working_days(d("2026-01-05"), d("2026-01-09"), holidays) == 4


def test_holiday_on_weekend_is_not_double_counted():
    holidays = {d("2026-01-10")}  # Saturday
    assert count_working_days(d("2026-01-05"), d("2026-01-12"), holidays) == 6


def test_holidays_outside_range_have_no_effect():
    holidays = {d("2026-01-07"), d("2026-03-01")}
    assert count_working_days(d("2026-01-05"), d("2026-01-09"), holidays) == 4


def test_multiple_holidays_in_range():
    holidays = {d("2026-01-05"), d("2026-01-09")}  # Monday and Friday
    assert count_working_days(d("2026-01-05"), d("2026-01-09"), holidays) == 3


def test_holiday_generator_is_accepted_and_consumed_once():
    holidays = (day for day in [d("2026-01-06"), d("2026-01-07")])
    assert count_working_days(d("2026-01-05"), d("2026-01-09"), holidays) == 3


def test_holiday_set_is_not_mutated():
    holidays = {d("2026-01-07")}
    count_working_days(d("2026-01-05"), d("2026-01-09"), holidays)
    assert holidays == {d("2026-01-07")}


# --- Invalid input ---------------------------------------------------------


def test_reversed_range_raises_value_error():
    with pytest.raises(ValueError, match="end_date"):
        count_working_days(d("2026-01-09"), d("2026-01-05"))


# --- Predicates and iteration ---------------------------------------------


@pytest.mark.parametrize(
    ("iso", "expected"),
    [("2026-01-09", False), ("2026-01-10", True), ("2026-01-11", True), ("2026-01-12", False)],
)
def test_is_weekend(iso: str, expected: bool):
    assert is_weekend(d(iso)) is expected


def test_is_working_day_respects_holidays():
    assert is_working_day(d("2026-01-07"), {d("2026-01-07")}) is False
    assert is_working_day(d("2026-01-07")) is True
    assert is_working_day(d("2026-01-10")) is False


def test_iter_working_days_yields_in_order_without_weekends_or_holidays():
    days = list(iter_working_days(d("2026-01-05"), d("2026-01-12"), {d("2026-01-07")}))
    assert days == [
        d("2026-01-05"),
        d("2026-01-06"),
        d("2026-01-08"),
        d("2026-01-09"),
        d("2026-01-12"),
    ]


def test_iter_working_days_matches_count():
    start, end = d("2026-02-01"), d("2026-02-28")
    holidays = {d("2026-02-16")}
    assert len(list(iter_working_days(start, end, holidays))) == count_working_days(
        start, end, holidays
    )
