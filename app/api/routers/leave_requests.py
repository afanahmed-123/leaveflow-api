"""Leave request endpoints.

Submission is self-service: the requester is always the authenticated caller.
Listing is scoped by role (employees: own only; HR/managers: everyone).
"""

from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_actor, get_current_user
from app.db import get_db
from app.domain.rules import Actor, LeaveStatus
from app.models import Employee, LeaveRequest
from app.schemas.common import Page
from app.schemas.leave_request import (
    LeaveDecision,
    LeaveRequestCreate,
    LeaveRequestOut,
)
from app.services import leave_requests as service

router = APIRouter(prefix="/leave-requests", tags=["leave-requests"])

DbSession = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[Employee, Depends(get_current_user)]
PageNumber = Annotated[int, Query(ge=1)]
PageSize = Annotated[int, Query(ge=1, le=100)]


@router.post("", status_code=status.HTTP_201_CREATED, response_model=LeaveRequestOut)
def create_leave_request(
    payload: LeaveRequestCreate,
    db: DbSession,
    current: CurrentUser,
) -> LeaveRequest:
    return service.create_leave_request(db, current, payload)


@router.get("", response_model=Page[LeaveRequestOut])
def list_leave_requests(
    db: DbSession,
    current: CurrentUser,
    page: PageNumber = 1,
    page_size: PageSize = 20,
    status_filter: Annotated[LeaveStatus | None, Query(alias="status")] = None,
    leave_type_id: Annotated[int | None, Query(gt=0)] = None,
    employee_id: Annotated[int | None, Query(gt=0)] = None,
    start_date: date | None = None,
    end_date: date | None = None,
) -> Page[LeaveRequestOut]:
    """Paginated, filtered leave requests, newest first.

    ``start_date``/``end_date`` select requests whose leave period intersects
    the window. Employees are scoped to their own rows even if they pass
    ``employee_id``.
    """
    rows, total = service.list_leave_requests(
        db,
        current,
        page=page,
        page_size=page_size,
        status=status_filter,
        leave_type_id=leave_type_id,
        employee_id=employee_id,
        start_date=start_date,
        end_date=end_date,
    )
    return Page[LeaveRequestOut](
        items=[LeaveRequestOut.model_validate(row) for row in rows],
        page=page,
        page_size=page_size,
        total=total,
    )


@router.post("/{request_id}/approve", response_model=LeaveRequestOut)
def approve_leave_request(
    request_id: int,
    db: DbSession,
    actor: Annotated[Actor, Depends(get_actor)],
    payload: LeaveDecision | None = None,
) -> LeaveRequest:
    """Manager-only. Deducts the working days atomically and can fail with 409
    for a non-pending request, a newly appeared overlap, or insufficient
    balance."""
    return service.approve_leave_request(
        db, actor, request_id, note=payload.note if payload else None
    )


@router.post("/{request_id}/reject", response_model=LeaveRequestOut)
def reject_leave_request(
    request_id: int,
    db: DbSession,
    actor: Annotated[Actor, Depends(get_actor)],
    payload: LeaveDecision | None = None,
) -> LeaveRequest:
    """Manager-only. Moves a pending request to rejected without touching balance."""
    return service.reject_leave_request(
        db, actor, request_id, note=payload.note if payload else None
    )


@router.post("/{request_id}/cancel", response_model=LeaveRequestOut)
def cancel_leave_request(
    request_id: int,
    db: DbSession,
    actor: Annotated[Actor, Depends(get_actor)],
) -> LeaveRequest:
    """The requesting employee cancels their own pending or approved leave.

    Approved leave is allowed only before it starts and refunds its days
    atomically. 403 for anyone but the requester, 409 once rejected/cancelled
    or on/after the start date.
    """
    return service.cancel_leave_request(db, actor, request_id)


@router.get("/{request_id}", response_model=LeaveRequestOut)
def get_leave_request(
    request_id: int,
    db: DbSession,
    current: CurrentUser,
) -> LeaveRequest:
    request = service.get_leave_request(db, request_id)
    service.ensure_can_view(current, request)
    return request
