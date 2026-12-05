"""Leave type request/response schemas."""

from __future__ import annotations

from pydantic import Field

from app.schemas.common import ShortName, StrictModel, UTCDateTime


class LeaveTypeCreate(StrictModel):
    name: ShortName
    yearly_allowance: int = Field(ge=0, le=366)


class LeaveTypeOut(StrictModel):
    id: int
    name: str
    yearly_allowance: int
    is_active: bool
    created_at: UTCDateTime

    model_config = {"extra": "forbid", "from_attributes": True}
