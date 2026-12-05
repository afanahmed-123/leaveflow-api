"""Employee reference-data operations."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.errors import ConflictError, NotFoundError, ValidationError
from app.models import Employee
from app.schemas.employee import EmployeeCreate


def _duplicate_email(email: str) -> ConflictError:
    return ConflictError(f"An employee with email '{email}' already exists.")


def email_exists(db: Session, email: str) -> bool:
    # The database enforces case-insensitive uniqueness on lower(email); the
    # application check uses the same expression so users get a clean 409.
    return (
        db.execute(
            select(Employee.id).where(func.lower(Employee.email) == email.lower())
        ).first()
        is not None
    )


def create_employee(db: Session, data: EmployeeCreate) -> Employee:
    if data.manager_id is not None and db.get(Employee, data.manager_id) is None:
        raise ValidationError(f"Manager {data.manager_id} does not exist.")
    if email_exists(db, data.email):
        raise _duplicate_email(data.email)

    employee = Employee(
        full_name=data.full_name,
        email=data.email,
        role=data.role,
        manager_id=data.manager_id,
    )
    db.add(employee)
    try:
        db.flush()
    except IntegrityError as exc:
        # Covers the race where another request inserts the same email first.
        raise _duplicate_email(data.email) from exc
    db.refresh(employee)
    return employee


def get_employee(db: Session, employee_id: int) -> Employee:
    employee = db.get(Employee, employee_id)
    if employee is None:
        raise NotFoundError(f"Employee {employee_id} does not exist.")
    return employee


def list_employees(db: Session, page: int, page_size: int) -> tuple[list[Employee], int]:
    total = db.execute(select(func.count()).select_from(Employee)).scalar_one()
    rows = (
        db.execute(
            select(Employee)
            .order_by(Employee.id)
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        .scalars()
        .all()
    )
    return list(rows), total
