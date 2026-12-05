"""Leave type reference-data operations."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.errors import ConflictError, NotFoundError
from app.models import LeaveType
from app.schemas.leave_type import LeaveTypeCreate


def _duplicate_name(name: str) -> ConflictError:
    return ConflictError(f"A leave type named '{name}' already exists.")


def name_exists(db: Session, name: str) -> bool:
    return (
        db.execute(
            select(LeaveType.id).where(func.lower(LeaveType.name) == name.lower())
        ).first()
        is not None
    )


def create_leave_type(db: Session, data: LeaveTypeCreate) -> LeaveType:
    if name_exists(db, data.name):
        raise _duplicate_name(data.name)

    leave_type = LeaveType(name=data.name, yearly_allowance=data.yearly_allowance)
    db.add(leave_type)
    try:
        db.flush()
    except IntegrityError as exc:
        raise _duplicate_name(data.name) from exc
    db.refresh(leave_type)
    return leave_type


def get_leave_type(db: Session, leave_type_id: int) -> LeaveType:
    leave_type = db.get(LeaveType, leave_type_id)
    if leave_type is None:
        raise NotFoundError(f"Leave type {leave_type_id} does not exist.")
    return leave_type


def list_leave_types(
    db: Session, page: int, page_size: int, *, active_only: bool = False
) -> tuple[list[LeaveType], int]:
    conditions = [LeaveType.is_active.is_(True)] if active_only else []
    total = db.execute(
        select(func.count()).select_from(LeaveType).where(*conditions)
    ).scalar_one()
    rows = (
        db.execute(
            select(LeaveType)
            .where(*conditions)
            .order_by(LeaveType.id)
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        .scalars()
        .all()
    )
    return list(rows), total
