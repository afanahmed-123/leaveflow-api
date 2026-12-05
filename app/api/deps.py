"""Authentication and authorization dependencies.

Identity is a development stub: the caller identifies themselves with an
``X-User-Id`` header naming an existing, active employee. This is the single
seam for real authentication; replacing it with JWT or sessions means changing
``get_current_user`` only.
"""

from __future__ import annotations

from collections.abc import Callable

from fastapi import Depends, Header, HTTPException
from sqlalchemy.orm import Session

from app.db import get_db
from app.domain.rules import Actor, Role
from app.errors import AuthenticationError, AuthorizationError
from app.models import Employee


def _invalid_identity(message: str) -> HTTPException:
    # 401s are raised as HTTPException so FastAPI adds the standard
    # WWW-Authenticate header; the body still uses the project error envelope.
    return HTTPException(
        status_code=401,
        detail={"error": {"code": AuthenticationError.code, "message": message}},
        headers={"WWW-Authenticate": "X-User-Id"},
    )


def get_current_user(
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
    db: Session = Depends(get_db),
) -> Employee:
    """Resolve the caller from ``X-User-Id``.

    Missing or malformed header -> 401, unknown employee -> 401, inactive
    employee -> 401. The message never reveals which employee ids exist.
    """
    if x_user_id is None or x_user_id.strip() == "":
        raise _invalid_identity("The X-User-Id header is required.")
    try:
        employee_id = int(x_user_id)
    except ValueError:
        raise _invalid_identity("X-User-Id must be an integer employee id.") from None

    employee = db.get(Employee, employee_id)
    if employee is None or not employee.is_active:
        raise _invalid_identity("The supplied identity is not an active employee.")
    return employee


def get_actor(
    employee: Employee = Depends(get_current_user),
) -> Actor:
    """The domain-layer view of the caller."""
    return Actor(employee_id=employee.id, role=employee.role)


def require_roles(*roles: Role) -> Callable[..., Employee]:
    """Dependency factory: allow only the listed roles (403 otherwise)."""
    allowed = frozenset(roles)

    def _require(
        employee: Employee = Depends(get_current_user),
    ) -> Employee:
        if employee.role not in allowed:
            raise AuthorizationError(
                "This action requires one of these roles: "
                + ", ".join(sorted(role.value for role in allowed))
                + "."
            )
        return employee

    return _require


def ensure_self_or_roles(
    employee: Employee, target_employee_id: int, *roles: Role
) -> None:
    """Allow the caller through when they are the target or hold a listed role."""
    if employee.id == target_employee_id:
        return
    if employee.role in roles:
        return
    raise AuthorizationError("You may only access your own records.")


__all__ = [
    "ensure_self_or_roles",
    "get_actor",
    "get_current_user",
    "require_roles",
]
