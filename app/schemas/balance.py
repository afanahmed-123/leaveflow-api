"""Leave balance response schemas."""

from __future__ import annotations

from app.schemas.common import StrictModel


class BalanceOut(StrictModel):
    id: int
    employee_id: int
    leave_type_id: int
    year: int
    entitled_days: int
    used_days: int
    remaining_days: int

    model_config = {"extra": "forbid", "from_attributes": True}
