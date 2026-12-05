"""Leave balance provisioning and lookups.

A balance row is created lazily the first time someone asks for it, with
``entitled_days`` snapshotted from the leave type's current yearly allowance.
Snapshotting means a later edit to the leave type cannot retroactively change
an employee's entitlement or make an existing balance invalid.

Concurrency: two requests can ask for the same balance row at once. The unique
constraint on (employee, type, year) is the arbiter; the loser's insert raises
``IntegrityError`` and is retried as a read. On SQLite the surrounding
``BEGIN IMMEDIATE`` already serializes these writes, so the retry path mostly
matters on other databases.
"""

from __future__ import annotations

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.errors import NotFoundError
from app.models import Employee, LeaveBalance, LeaveType, utcnow


def get_balance(
    db: Session, employee_id: int, leave_type_id: int, year: int
) -> LeaveBalance | None:
    return db.execute(
        select(LeaveBalance).where(
            LeaveBalance.employee_id == employee_id,
            LeaveBalance.leave_type_id == leave_type_id,
            LeaveBalance.year == year,
        )
    ).scalar_one_or_none()


def _load_reference(db: Session, employee_id: int, leave_type_id: int) -> tuple[Employee, LeaveType]:
    employee = db.get(Employee, employee_id)
    if employee is None:
        raise NotFoundError(f"Employee {employee_id} does not exist.")
    leave_type = db.get(LeaveType, leave_type_id)
    if leave_type is None:
        raise NotFoundError(f"Leave type {leave_type_id} does not exist.")
    return employee, leave_type


def get_or_create_balance(
    db: Session, employee_id: int, leave_type_id: int, year: int
) -> LeaveBalance:
    """Return the balance row for the triple, creating it on first use.

    The session is left clean on success so the caller's transaction can commit
    once. On a concurrent duplicate insert the method rolls back its own
    savepoint and re-reads the winner's row.
    """
    existing = get_balance(db, employee_id, leave_type_id, year)
    if existing is not None:
        return existing

    _employee, leave_type = _load_reference(db, employee_id, leave_type_id)

    balance = LeaveBalance(
        employee_id=employee_id,
        leave_type_id=leave_type_id,
        year=year,
        entitled_days=leave_type.yearly_allowance,
        used_days=0,
    )
    try:
        with db.begin_nested():
            db.add(balance)
            db.flush()
    except IntegrityError:
        # Another request created the row first; read theirs.
        winner = get_balance(db, employee_id, leave_type_id, year)
        if winner is None:  # pragma: no cover - would indicate FK failure
            raise
        return winner

    db.refresh(balance)
    return balance


def try_deduct(
    db: Session,
    employee_id: int,
    leave_type_id: int,
    year: int,
    days: int,
) -> bool:
    """Atomically reserve ``days`` on a balance row.

    Expressed as a single conditional UPDATE (``used_days + :days <=
    entitled_days``) rather than read-then-write, so two concurrent approvals
    cannot both observe the same remaining balance and over-draw it. Returns
    ``False`` when the row is missing or the entitlement would be exceeded; the
    caller treats that as ``409 INSUFFICIENT_BALANCE``.

    The in-session object is deliberately not synchronised; callers that need
    a fresh view should ``expire`` or re-query it.
    """
    if days <= 0:
        return True

    statement = (
        update(LeaveBalance)
        .where(
            LeaveBalance.employee_id == employee_id,
            LeaveBalance.leave_type_id == leave_type_id,
            LeaveBalance.year == year,
            LeaveBalance.used_days + days <= LeaveBalance.entitled_days,
        )
        .values(used_days=LeaveBalance.used_days + days, updated_at=utcnow())
        .execution_options(synchronize_session=False)
    )
    return db.execute(statement).rowcount == 1


def try_refund(
    db: Session,
    employee_id: int,
    leave_type_id: int,
    year: int,
    days: int,
) -> bool:
    """Atomically return ``days`` to a balance after a cancellation.

    Mirrors :func:`try_deduct`: one conditional UPDATE (``used_days >= :days``)
    so a concurrent cancel cannot push ``used_days`` below zero, and a request
    refunded twice cannot hand back days that were never taken. Returns
    ``False`` only when no row matched, which for an approved request would
    mean the balance row is missing; the caller treats that as a conflict.
    """
    if days <= 0:
        return True

    statement = (
        update(LeaveBalance)
        .where(
            LeaveBalance.employee_id == employee_id,
            LeaveBalance.leave_type_id == leave_type_id,
            LeaveBalance.year == year,
            LeaveBalance.used_days >= days,
        )
        .values(used_days=LeaveBalance.used_days - days, updated_at=utcnow())
        .execution_options(synchronize_session=False)
    )
    return db.execute(statement).rowcount == 1


def list_balances_for_employee(
    db: Session,
    employee_id: int,
    year: int,
    leave_type_ids: list[int] | None = None,
) -> list[LeaveBalance]:
    """Return every balance row for the employee and year, provisioning per type.

    ``leave_type_ids`` narrows provisioning to specific types (used by tests and
    future filtering); by default every active leave type is ensured.
    """
    employee = db.get(Employee, employee_id)
    if employee is None:
        raise NotFoundError(f"Employee {employee_id} does not exist.")

    types_stmt = select(LeaveType).order_by(LeaveType.id)
    if leave_type_ids:
        types_stmt = types_stmt.where(LeaveType.id.in_(leave_type_ids))
    else:
        types_stmt = types_stmt.where(LeaveType.is_active.is_(True))
    leave_types = list(db.execute(types_stmt).scalars())

    for leave_type in leave_types:
        get_or_create_balance(db, employee_id, leave_type.id, year)

    rows = db.execute(
        select(LeaveBalance)
        .options(selectinload(LeaveBalance.leave_type), selectinload(LeaveBalance.employee))
        .where(
            LeaveBalance.employee_id == employee_id,
            LeaveBalance.year == year,
        )
        .order_by(LeaveBalance.leave_type_id)
    ).scalars()
    return list(rows)
