"""Leave request schemas.

The requester is always the authenticated caller, so there is deliberately no
``employee_id`` on the create payload: accepting one would invite spoofing.
"""

from __future__ import annotations

from datetime import date

from pydantic import Field, model_validator

from app.domain.rules import LeaveStatus
from app.schemas.common import StrictModel, UTCDateTime


class LeaveRequestCreate(StrictModel):
    leave_type_id: int = Field(gt=0)
    start_date: date
    end_date: date
    reason: str = Field(default="", max_length=1000)

    @model_validator(mode="after")
    def reason_not_whitespace_only(self) -> LeaveRequestCreate:
        self.reason = self.reason.strip()
        return self


class LeaveDecision(StrictModel):
    """Optional note attached to an approval or rejection."""

    note: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def trim_note(self) -> LeaveDecision:
        if self.note is not None:
            self.note = self.note.strip() or None
        return self


class LeaveRequestOut(StrictModel):
    id: int
    employee_id: int
    leave_type_id: int
    start_date: date
    end_date: date
    leave_year: int
    working_days: int
    reason: str
    status: LeaveStatus
    decided_by: int | None
    decided_at: UTCDateTime | None
    decision_note: str | None
    created_at: UTCDateTime
    updated_at: UTCDateTime

    model_config = {"extra": "forbid", "from_attributes": True}
