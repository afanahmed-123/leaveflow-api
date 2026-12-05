"""Employee request/response schemas."""

from __future__ import annotations

from pydantic import Field

from app.domain.rules import Role
from app.schemas.common import Email, Name, StrictModel, UTCDateTime


class EmployeeCreate(StrictModel):
    full_name: Name
    email: Email
    role: Role = Role.EMPLOYEE
    manager_id: int | None = Field(default=None, gt=0)


class EmployeeOut(StrictModel):
    id: int
    full_name: str
    email: str
    role: Role
    manager_id: int | None
    is_active: bool
    created_at: UTCDateTime

    model_config = {"extra": "forbid", "from_attributes": True}
