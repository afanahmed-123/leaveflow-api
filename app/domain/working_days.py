"""Working-day counting.

A working day is any calendar date in the inclusive range that is neither a
Saturday/Sunday nor a configured holiday. Holidays that fall on a weekend are
not double counted: membership in a set is skipped once.

The rules here are pure so they can be tested without a database.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, timedelta

SATURDAY = 5
SUNDAY = 6
WEEKEND = frozenset({SATURDAY, SUNDAY})


def is_weekend(day: date) -> bool:
    return day.weekday() in WEEKEND


def is_working_day(day: date, holidays: Iterable[date] = ()) -> bool:
    if is_weekend(day):
        return False
    return day not in _as_date_set(holidays)


def count_working_days(
    start_date: date,
    end_date: date,
    holidays: Iterable[date] = (),
) -> int:
    """Count working days in ``[start_date, end_date]`` inclusive.

    Raises:
        ValueError: if ``end_date`` is before ``start_date``. Callers that need a
            domain error should validate order first (see ``domain.rules``).
    """
    if end_date < start_date:
        raise ValueError("end_date must be on or after start_date")

    holiday_set = _as_date_set(holidays)
    total = 0
    current = start_date
    while current <= end_date:
        if current.weekday() not in WEEKEND and current not in holiday_set:
            total += 1
        current += timedelta(days=1)
    return total


def iter_working_days(
    start_date: date,
    end_date: date,
    holidays: Iterable[date] = (),
):
    """Yield each working day in the inclusive range, in order."""
    if end_date < start_date:
        raise ValueError("end_date must be on or after start_date")

    holiday_set = _as_date_set(holidays)
    current = start_date
    while current <= end_date:
        if current.weekday() not in WEEKEND and current not in holiday_set:
            yield current
        current += timedelta(days=1)


def _as_date_set(days: Iterable[date]) -> set[date]:
    # Accept any iterable, but materialize once so membership checks are O(1)
    # and generators can be reused across the loop.
    return set(days) if not isinstance(days, (set, frozenset)) else days
