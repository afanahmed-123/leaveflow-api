"""Holiday request/response schemas."""

from __future__ import annotations

from datetime import date

from app.schemas.common import ShortName, StrictModel, UTCDateTime


class HolidayCreate(StrictModel):
    holiday_date: date
    name: ShortName


class HolidayOut(StrictModel):
    id: int
    holiday_date: date
    name: str
    created_at: UTCDateTime

    model_config = {"extra": "forbid", "from_attributes": True}
