"""Employee endpoints. HR creates; HR and managers read."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.deps import ensure_self_or_roles, get_current_user, require_roles
from app.db import get_db
from app.domain.rules import Role
from app.models import Employee
from app.schemas.common import Page
from app.schemas.employee import EmployeeCreate, EmployeeOut
from app.services import employees as service

router = APIRouter(prefix="/employees", tags=["employees"])

DbSession = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[Employee, Depends(get_current_user)]
PageNumber = Annotated[int, Query(ge=1)]
PageSize = Annotated[int, Query(ge=1, le=100)]


@router.post("", status_code=status.HTTP_201_CREATED, response_model=EmployeeOut)
def create_employee(
    payload: EmployeeCreate,
    db: DbSession,
    _hr: Annotated[Employee, Depends(require_roles(Role.HR))],
) -> Employee:
    return service.create_employee(db, payload)


@router.get("", response_model=Page[EmployeeOut])
def list_employees(
    db: DbSession,
    _staff: Annotated[Employee, Depends(require_roles(Role.HR, Role.MANAGER))],
    page: PageNumber = 1,
    page_size: PageSize = 20,
) -> Page[EmployeeOut]:
    rows, total = service.list_employees(db, page, page_size)
    return Page[EmployeeOut](
        items=[EmployeeOut.model_validate(row) for row in rows],
        page=page,
        page_size=page_size,
        total=total,
    )


@router.get("/{employee_id}", response_model=EmployeeOut)
def get_employee(
    employee_id: int,
    db: DbSession,
    current: CurrentUser,
) -> Employee:
    ensure_self_or_roles(current, employee_id, Role.HR, Role.MANAGER)
    return service.get_employee(db, employee_id)
