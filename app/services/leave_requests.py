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

from datetime import date, datetime, timezone

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.domain.rules import (
    BLOCKING_STATUSES,
    Actor,
    ExistingLeave,
    LeaveStatus,
    Role,
    ensure_before_start,
    ensure_can_cancel,
    ensure_can_decide,
    ensure_has_working_days,
    ensure_transition,
    find_overlap,
)
from app.errors import (
    AuthorizationError,
    InactiveLeaveTypeError,
    InsufficientBalanceError,
    InvalidTransitionError,
    NotFoundError,
    OverlapError,
)
from app.models import Employee, Holiday, LeaveRequest, LeaveType, utcnow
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
    db: Session,
    employee_id: int,
    start: date,
    end: date,
    *,
    exclude_request_id: int | None = None,
    statuses: frozenset[LeaveStatus] | None = None,
) -> list[ExistingLeave]:
    statement = select(
        LeaveRequest.id,
        LeaveRequest.start_date,
        LeaveRequest.end_date,
        LeaveRequest.status,
    ).where(
        LeaveRequest.employee_id == employee_id,
        LeaveRequest.status.in_(statuses or BLOCKING_STATUSES),
        LeaveRequest.start_date <= end,
        LeaveRequest.end_date >= start,
    )
    if exclude_request_id is not None:
        statement = statement.where(LeaveRequest.id != exclude_request_id)
    rows = db.execute(statement).all()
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


# --- Decisions -------------------------------------------------------------


def _decide(
    db: Session,
    actor: Actor,
    request_id: int,
    target: LeaveStatus,
    note: str | None,
) -> LeaveRequest:
    """Move a request ``pending -> target`` with all the guards applied.

    Runs inside the request transaction (``BEGIN IMMEDIATE`` on SQLite), so the
    overlap/balance reads below cannot interleave with another writer. Every
    failure raises before any write to this request is committed.
    """
    request = db.get(LeaveRequest, request_id)
    if request is None:
        raise NotFoundError(f"Leave request {request_id} does not exist.")

    # 403s first: a non-manager should not learn a request's current status.
    ensure_can_decide(actor, request.employee_id)
    ensure_transition(request.status, target)

    if target is LeaveStatus.APPROVED:
        # A request approved after this one was submitted may now conflict.
        #
        # Only *approved* rows are checked here. Pending rows are already
        # excluded at submission, and blocking on them would deadlock two
        # overlapping pending requests: each approval would refuse because of
        # the other, so neither could ever be approved. Against approved rows
        # exactly one of a set of competing overlapping approvals wins, and
        # the rest see the winner and get 409 OVERLAP.
        overlap = find_overlap(
            request.start_date,
            request.end_date,
            _existing_leave(
                db,
                request.employee_id,
                request.start_date,
                request.end_date,
                exclude_request_id=request.id,
                statuses=frozenset({LeaveStatus.APPROVED}),
            ),
            exclude_request_id=request.id,
        )
        if overlap is not None:
            raise OverlapError(
                "This request now overlaps another approved leave "
                f"(#{overlap.id})."
            )

    # Compare-and-set: only one worker can move a row out of ``pending``.
    # This is what makes concurrent double-approval safe even if two
    # transactions somehow reach this point.
    moved = db.execute(
        update(LeaveRequest)
        .where(
            LeaveRequest.id == request.id,
            LeaveRequest.status == LeaveStatus.PENDING,
        )
        .values(
            status=target,
            decided_by=actor.employee_id,
            decided_at=utcnow(),
            decision_note=note,
            updated_at=utcnow(),
        )
        .execution_options(synchronize_session=False)
    )
    if moved.rowcount != 1:
        raise InvalidTransitionError(
            "This leave request was already decided. Refresh and try again."
        )

    if target is LeaveStatus.APPROVED:
        # Atomic conditional deduction; exceeding the balance rolls the whole
        # transaction (including the status change) back.
        deducted = balance_service.try_deduct(
            db,
            request.employee_id,
            request.leave_type_id,
            request.leave_year,
            request.working_days,
        )
        if not deducted:
            raise InsufficientBalanceError(
                "The employee no longer has enough leave balance for this request."
            )

    db.expire(request)
    db.refresh(request)
    return request


def approve_leave_request(
    db: Session, actor: Actor, request_id: int, note: str | None = None
) -> LeaveRequest:
    return _decide(db, actor, request_id, LeaveStatus.APPROVED, note)


def reject_leave_request(
    db: Session, actor: Actor, request_id: int, note: str | None = None
) -> LeaveRequest:
    return _decide(db, actor, request_id, LeaveStatus.REJECTED, note)


def cancel_leave_request(
    db: Session,
    actor: Actor,
    request_id: int,
    *,
    today: date | None = None,
) -> LeaveRequest:
    """Cancel the caller's own pending or approved leave.

    Rules:
    * only the requesting employee may cancel (403 otherwise, including
      managers and HR);
    * only ``pending`` and ``approved`` are cancellable (409 otherwise);
    * the leave must not have started yet (409 on or after ``start_date``);
    * cancelling ``approved`` leave refunds its days atomically.

    Concurrency: the status compare-and-set happens before the refund, so of
    several concurrent cancellations exactly one changes the row and refunds.
    The others match zero rows and get 409, never a second refund.
    """
    # UTC to match stored timestamps; a local date could disagree near midnight.
    today = today or datetime.now(timezone.utc).date()

    request = db.get(LeaveRequest, request_id)
    if request is None:
        raise NotFoundError(f"Leave request {request_id} does not exist.")

    ensure_can_cancel(actor, request.employee_id)
    ensure_transition(request.status, LeaveStatus.CANCELLED)

    # Applies to both pending and approved leave: an approved leave that has
    # begun cannot be revoked, and cancelling a pending one after its start
    # date is equally meaningless.
    ensure_before_start(today, request.start_date)

    was_approved = request.status is LeaveStatus.APPROVED

    moved = db.execute(
        update(LeaveRequest)
        .where(
            LeaveRequest.id == request.id,
            # True compare-and-set against the status we read. Matching any
            # cancellable status would let a concurrent approval (on a database
            # without SQLite's upfront write lock) flip the row, and we would
            # then mark it cancelled without refunding the days just deducted.
            LeaveRequest.status == request.status,
        )
        .values(
            status=LeaveStatus.CANCELLED,
            # ``decision_note``/``decided_by``/``decided_at`` are deliberately
            # left alone: they record the manager's decision, which stays part
            # of the audit trail after a cancellation.
            updated_at=utcnow(),
        )
        .execution_options(synchronize_session=False)
    )
    if moved.rowcount != 1:
        # Lost a race with another cancel/decision.
        raise InvalidTransitionError(
            "This leave request can no longer be cancelled. Refresh and try again."
        )

    if was_approved:
        refunded = balance_service.try_refund(
            db,
            request.employee_id,
            request.leave_type_id,
            request.leave_year,
            request.working_days,
        )
        if not refunded:
            # Rolls the cancellation back too; never leave a cancelled-but-not-
            # refunded approved request behind.
            raise InvalidTransitionError(
                "The leave balance could not be refunded cleanly. Contact an administrator."
            )

    db.expire(request)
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
