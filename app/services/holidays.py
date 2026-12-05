"""Holiday calendar operations."""

from __future__ import annotations

from datetime import date

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.errors import ConflictError, NotFoundError
from app.models import Holiday
from app.schemas.holiday import HolidayCreate


def _duplicate(holiday_date: date) -> ConflictError:
    return ConflictError(f"{holiday_date.isoformat()} is already a holiday.")


def create_holiday(db: Session, data: HolidayCreate) -> Holiday:
    if db.execute(
        select(Holiday.id).where(Holiday.holiday_date == data.holiday_date)
    ).first():
        raise _duplicate(data.holiday_date)

    holiday = Holiday(holiday_date=data.holiday_date, name=data.name)
    db.add(holiday)
    try:
        db.flush()
    except IntegrityError as exc:
        raise _duplicate(data.holiday_date) from exc
    db.refresh(holiday)
    return holiday


def get_holiday(db: Session, holiday_id: int) -> Holiday:
    holiday = db.get(Holiday, holiday_id)
    if holiday is None:
        raise NotFoundError(f"Holiday {holiday_id} does not exist.")
    return holiday


def delete_holiday(db: Session, holiday_id: int) -> None:
    db.delete(get_holiday(db, holiday_id))


def list_holidays(
    db: Session,
    page: int,
    page_size: int,
    *,
    year: int | None = None,
    start: date | None = None,
    end: date | None = None,
) -> tuple[list[Holiday], int]:
    conditions = []
    if year is not None:
        conditions.append(
            Holiday.holiday_date.between(date(year, 1, 1), date(year, 12, 31))
        )
    if start is not None:
        conditions.append(Holiday.holiday_date >= start)
    if end is not None:
        conditions.append(Holiday.holiday_date <= end)

    total = db.execute(
        select(func.count()).select_from(Holiday).where(*conditions)
    ).scalar_one()
    rows = (
        db.execute(
            select(Holiday)
            .where(*conditions)
            .order_by(Holiday.holiday_date, Holiday.id)
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        .scalars()
        .all()
    )
    return list(rows), total


def holiday_dates_between(db: Session, start: date, end: date) -> set[date]:
    """The holiday lookup used by working-day calculation in Step 3."""
    return set(
        db.execute(
            select(Holiday.holiday_date).where(
                Holiday.holiday_date >= start, Holiday.holiday_date <= end
            )
        ).scalars()
    )
