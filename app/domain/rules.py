"""Leave-request business rules.

Everything here is pure: it takes plain values (dates, strings, small objects)
and either returns a decision or raises a domain error. Services call these to
guard state changes; the API layer never re-implements a rule.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from app.domain.working_days import count_working_days
from app.errors import (
    AuthorizationError,
    BadDateOrderError,
    CrossYearRequestError,
    InvalidTransitionError,
    NoWorkingDaysError,
    SelfApprovalError,
)


class Role(StrEnum):
    EMPLOYEE = "employee"
    MANAGER = "manager"
    HR = "hr"


class LeaveStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    CANCELLED = "cancelled"


# --- Status transitions ----------------------------------------------------

# Only these moves are legal. ``decide`` maps a manager decision to a target
# status; ``cancel`` is the employee path. Everything else is a 409.
_TRANSITIONS: dict[LeaveStatus, frozenset[LeaveStatus]] = {
    LeaveStatus.PENDING: frozenset(
        {LeaveStatus.APPROVED, LeaveStatus.REJECTED, LeaveStatus.CANCELLED}
    ),
    LeaveStatus.APPROVED: frozenset({LeaveStatus.CANCELLED}),
    LeaveStatus.REJECTED: frozenset(),
    LeaveStatus.CANCELLED: frozenset(),
}

# Requests that still occupy the employee's calendar. Used by the overlap rule
# and by duplicate/resubmission checks.
BLOCKING_STATUSES = frozenset({LeaveStatus.PENDING, LeaveStatus.APPROVED})


def can_transition(current: LeaveStatus, target: LeaveStatus) -> bool:
    return target in _TRANSITIONS[current]


def ensure_transition(current: LeaveStatus, target: LeaveStatus) -> None:
    if not can_transition(current, target):
        raise InvalidTransitionError(
            f"Cannot move a leave request from '{current}' to '{target}'."
        )


# --- Date validation -------------------------------------------------------


def validate_date_range(start_date: date, end_date: date) -> None:
    """Enforce ordering and single-calendar-year scope."""
    if end_date < start_date:
        raise BadDateOrderError()
    if start_date.year != end_date.year:
        raise CrossYearRequestError()


def ensure_has_working_days(
    start_date: date,
    end_date: date,
    holidays: frozenset[date] | set[date] | None = None,
) -> int:
    """Validate the range and return the working-day count, or raise."""
    validate_date_range(start_date, end_date)
    days = count_working_days(start_date, end_date, holidays or ())
    if days == 0:
        raise NoWorkingDaysError()
    return days


# --- Overlap ---------------------------------------------------------------


def ranges_overlap(
    start_a: date, end_a: date, start_b: date, end_b: date
) -> bool:
    """Inclusive-interval overlap: true when the ranges share any calendar day.

    Adjacent ranges such as Jan 5-9 and Jan 10-12 do not overlap; a shared
    boundary day (Jan 5-10 and Jan 10-12) does.
    """
    return start_a <= end_b and start_b <= end_a


@dataclass(frozen=True)
class ExistingLeave:
    """Minimal view of another request for overlap checks."""

    id: int | None
    start_date: date
    end_date: date
    status: LeaveStatus


def find_overlap(
    start_date: date,
    end_date: date,
    existing: list[ExistingLeave],
    *,
    exclude_request_id: int | None = None,
) -> ExistingLeave | None:
    """Return the first blocking request that overlaps the range, if any.

    Only ``pending`` and ``approved`` requests block; rejected and cancelled
    ones free the calendar and may be resubmitted over.
    """
    for other in existing:
        if exclude_request_id is not None and other.id == exclude_request_id:
            continue
        if other.status not in BLOCKING_STATUSES:
            continue
        if ranges_overlap(start_date, end_date, other.start_date, other.end_date):
            return other
    return None


# --- Authorization ---------------------------------------------------------


@dataclass(frozen=True)
class Actor:
    """Who is performing the action. Kept independent of the ORM model."""

    employee_id: int
    role: Role


def can_decide(actor: Actor, request_employee_id: int) -> bool:
    return actor.role is Role.MANAGER and actor.employee_id != request_employee_id


def ensure_can_decide(actor: Actor, request_employee_id: int) -> None:
    if not can_decide(actor, request_employee_id):
        if actor.role is Role.MANAGER and actor.employee_id == request_employee_id:
            raise SelfApprovalError()
        raise AuthorizationError("Only a manager may approve or reject leave.")


def can_cancel(actor: Actor, request_employee_id: int) -> bool:
    return actor.employee_id == request_employee_id


def ensure_can_cancel(actor: Actor, request_employee_id: int) -> None:
    if not can_cancel(actor, request_employee_id):
        raise AuthorizationError("Only the requesting employee may cancel this leave.")


def ensure_before_start(today: date, start_date: date) -> None:
    """Employees may cancel only before the leave starts."""
    if today >= start_date:
        raise InvalidTransitionError("Leave can only be cancelled before it starts.")
