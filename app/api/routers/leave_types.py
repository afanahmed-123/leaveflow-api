"""Leave type endpoints. HR creates; any active employee reads."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_roles
from app.db import get_db
from app.domain.rules import Role
from app.models import Employee, LeaveType
from app.schemas.common import Page
from app.schemas.leave_type import LeaveTypeCreate, LeaveTypeOut
from app.services import leave_types as service

router = APIRouter(prefix="/leave-types", tags=["leave-types"])

DbSession = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[Employee, Depends(get_current_user)]


@router.post("", status_code=status.HTTP_201_CREATED, response_model=LeaveTypeOut)
def create_leave_type(
    payload: LeaveTypeCreate,
    db: DbSession,
    _hr: Annotated[Employee, Depends(require_roles(Role.HR))],
) -> LeaveType:
    return service.create_leave_type(db, payload)


@router.get("", response_model=Page[LeaveTypeOut])
def list_leave_types(
    db: DbSession,
    _user: CurrentUser,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    active_only: bool = False,
) -> Page[LeaveTypeOut]:
    rows, total = service.list_leave_types(db, page, page_size, active_only=active_only)
    return Page[LeaveTypeOut](
        items=[LeaveTypeOut.model_validate(row) for row in rows],
        page=page,
        page_size=page_size,
        total=total,
    )
