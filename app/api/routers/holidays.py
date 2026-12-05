"""Holiday calendar endpoints. HR writes; any active employee reads."""

from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_roles
from app.db import get_db
from app.domain.rules import Role
from app.models import Employee, Holiday
from app.schemas.common import Page
from app.schemas.holiday import HolidayCreate, HolidayOut
from app.services import holidays as service

router = APIRouter(prefix="/holidays", tags=["holidays"])

DbSession = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[Employee, Depends(get_current_user)]


@router.post("", status_code=status.HTTP_201_CREATED, response_model=HolidayOut)
def create_holiday(
    payload: HolidayCreate,
    db: DbSession,
    _hr: Annotated[Employee, Depends(require_roles(Role.HR))],
) -> Holiday:
    return service.create_holiday(db, payload)


@router.get("", response_model=Page[HolidayOut])
def list_holidays(
    db: DbSession,
    _user: CurrentUser,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    year: Annotated[int | None, Query(ge=1970, le=9999)] = None,
    start: date | None = None,
    end: date | None = None,
) -> Page[HolidayOut]:
    rows, total = service.list_holidays(
        db, page, page_size, year=year, start=start, end=end
    )
    return Page[HolidayOut](
        items=[HolidayOut.model_validate(row) for row in rows],
        page=page,
        page_size=page_size,
        total=total,
    )


@router.delete("/{holiday_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_holiday(
    holiday_id: int,
    db: DbSession,
    _hr: Annotated[Employee, Depends(require_roles(Role.HR))],
) -> Response:
    service.delete_holiday(db, holiday_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
