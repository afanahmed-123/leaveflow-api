"""Leave request submission and querying.

Submission validates in this order, so each failure has one precise code:

1. Date range is ordered and inside one calendar year  -> 400
2. The leave type exists and is active                 -> 404 / 400
3. The range contains working days                     -> 400
4. No pending/approved request overlaps it             -> 409 OVERLAP
5. The employee has enough remaining balance           -> 409 INSUFFICIENT_BALANCE

Balance is *checked* here but never deducted; deduction happens atomically at
approval in Step 4.

The whole method runs inside the request transaction. On SQLite that
transaction began with ``BEGIN IMMEDIATE``, so the overlap read and the insert
cannot interleave with another writer; see ``app/db.py``.
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.domain.rules import (
    BLOCKING_STATUSES,
    ExistingLeave,
    LeaveStatus,
    Role,
    ensure_has_working_days,
    find_overlap,
)
from app.errors import (
    AuthorizationError,
    InactiveLeaveTypeError,
    InsufficientBalanceError,
    NotFoundError,
    OverlapError,
)
from app.models import Employee, Holiday, LeaveBalance, LeaveRequest, LeaveType
from app.schemas.leave_request import LeaveRequestCreate
from app.services import balances as balance_service


def _holiday_dates(db: Session, start: date, end: date) -> set[date]:
    return set(
        db.execute(
            select(Holiday.holiday_date).where(
                Holiday.holiday_date >= start, Holiday.holiday_date <= end
            )
        ).scalars()
    )


def _existing_leave(
    db: Session, employee_id: int, start: date, end: date
) -> list[ExistingLeave]:
    rows = db.execute(
        select(
            LeaveRequest.id,
            LeaveRequest.start_date,
            LeaveRequest.end_date,
            LeaveRequest.status,
        ).where(
            LeaveRequest.employee_id == employee_id,
            LeaveRequest.status.in_(BLOCKING_STATUSES),
            LeaveRequest.start_date <= end,
            LeaveRequest.end_date >= start,
        )
    ).all()
    return [
        ExistingLeave(
            id=row.id,
            start_date=row.start_date,
            end_date=row.end_date,
            status=row.status,
        )
        for row in rows
    ]


def create_leave_request(
    db: Session, employee: Employee, data: LeaveRequestCreate
) -> LeaveRequest:
    # 1-3. Dates and working days (raises 400 with a specific code).
    leave_type = db.get(LeaveType, data.leave_type_id)
    if leave_type is None:
        raise NotFoundError(f"Leave type {data.leave_type_id} does not exist.")
    if not leave_type.is_active:
        raise InactiveLeaveTypeError()

    holidays = _holiday_dates(db, data.start_date, data.end_date)
    working_days = ensure_has_working_days(data.start_date, data.end_date, holidays)

    # 4. Overlap with any pending/approved leave, across all leave types.
    #    Checked before provisioning a balance so a rejected calendar clash has
    #    no database side effects at all.
    overlap = find_overlap(
        data.start_date,
        data.end_date,
        _existing_leave(db, employee.id, data.start_date, data.end_date),
    )
    if overlap is not None:
        raise OverlapError(
            "This range overlaps an existing leave request "
            f"(#{overlap.id}, {overlap.status.value})."
        )

    # 5. Balance availability (checked here, deducted only on approval).
    leave_year = data.start_date.year
    balance = balance_service.get_or_create_balance(
        db, employee.id, leave_type.id, leave_year
    )
    if balance.entitled_days - balance.used_days < working_days:
        raise InsufficientBalanceError(
            f"This request needs {working_days} working day(s) but only "
            f"{balance.remaining_days} remain for {leave_year}."
        )

    request = LeaveRequest(
        employee_id=employee.id,
        leave_type_id=leave_type.id,
        start_date=data.start_date,
        end_date=data.end_date,
        leave_year=leave_year,
        working_days=working_days,
        reason=data.reason,
        status=LeaveStatus.PENDING,
    )
    db.add(request)
    db.flush()
    db.refresh(request)
    return request


# --- Querying --------------------------------------------------------------


def get_leave_request(db: Session, request_id: int) -> LeaveRequest:
    request = db.get(LeaveRequest, request_id)
    if request is None:
        raise NotFoundError(f"Leave request {request_id} does not exist.")
    return request


def ensure_can_view(actor: Employee, request: LeaveRequest) -> None:
    """Employees see only their own requests; HR and managers see everyone's."""
    if actor.id == request.employee_id:
        return
    if actor.role in (Role.HR, Role.MANAGER):
        return
    raise AuthorizationError("You may only view your own leave requests.")


def can_view_all(actor: Employee) -> bool:
    return actor.role in (Role.HR, Role.MANAGER)


def list_leave_requests(
    db: Session,
    actor: Employee,
    *,
    page: int,
    page_size: int,
    status: LeaveStatus | None = None,
    leave_type_id: int | None = None,
    employee_id: int | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
) -> tuple[list[LeaveRequest], int]:
    """Paginated, filtered listing with role scoping.

    Employees are forced to their own rows regardless of ``employee_id``.
    Managers and HR may filter by any employee or see all.
    """
    conditions = []
    if not can_view_all(actor):
        conditions.append(LeaveRequest.employee_id == actor.id)
    elif employee_id is not None:
        conditions.append(LeaveRequest.employee_id == employee_id)

    if status is not None:
        conditions.append(LeaveRequest.status == status)
    if leave_type_id is not None:
        conditions.append(LeaveRequest.leave_type_id == leave_type_id)

    # Date-range filter means "requested leave that intersects this window".
    if start_date is not None:
        conditions.append(LeaveRequest.end_date >= start_date)
    if end_date is not None:
        conditions.append(LeaveRequest.start_date <= end_date)

    total = db.execute(
        select(func.count()).select_from(LeaveRequest).where(*conditions)
    ).scalar_one()

    rows = (
        db.execute(
            select(LeaveRequest)
            .where(*conditions)
            # created_at can tie under fast inserts; id breaks the tie so pages
            # are stable and never duplicate or skip a row.
            .order_by(LeaveRequest.created_at.desc(), LeaveRequest.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        .scalars()
        .all()
    )
    return list(rows), total
