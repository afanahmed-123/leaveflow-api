"""Leave balance endpoints.

Balances are read-only over HTTP; they change as requests are decided in
Step 4. Reading your own balance provisions it on first access.
"""

from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import ensure_self_or_roles, get_current_user
from app.db import get_db
from app.domain.rules import Role
from app.models import Employee, LeaveBalance
from app.schemas.balance import BalanceOut
from app.services import balances as service

router = APIRouter(prefix="/leave-balances", tags=["leave-balances"])

DbSession = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[Employee, Depends(get_current_user)]


@router.get("", response_model=list[BalanceOut])
def list_balances(
    db: DbSession,
    current: CurrentUser,
    employee_id: Annotated[int, Query(gt=0)],
    year: Annotated[int | None, Query(ge=1970, le=9999)] = None,
    leave_type_id: Annotated[list[int] | None, Query()] = None,
) -> list[LeaveBalance]:
    """Balances for one employee and year.

    Employees may read only their own; HR and managers may read anyone's.
    """
    ensure_self_or_roles(current, employee_id, Role.HR, Role.MANAGER)
    target_year = year if year is not None else date.today().year
    return service.list_balances_for_employee(
        db, employee_id, target_year, leave_type_ids=leave_type_id
    )
