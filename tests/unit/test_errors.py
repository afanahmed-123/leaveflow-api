"""Unit tests for the domain error hierarchy and its HTTP mapping."""

from __future__ import annotations

import pytest

from app.api.errors import error_body
from app.errors import (
    AuthenticationError,
    AuthorizationError,
    BadDateOrderError,
    ConflictError,
    CrossYearRequestError,
    DomainError,
    InsufficientBalanceError,
    InvalidTransitionError,
    NoWorkingDaysError,
    NotFoundError,
    OverlapError,
    SelfApprovalError,
    ValidationError,
)


@pytest.mark.parametrize(
    ("error_cls", "status", "code", "is_validation"),
    [
        (DomainError, 400, "DOMAIN_ERROR", False),
        (ValidationError, 400, "VALIDATION_ERROR", True),
        (BadDateOrderError, 400, "DATE_ORDER_INVALID", True),
        (CrossYearRequestError, 400, "CROSS_YEAR_NOT_ALLOWED", True),
        (NoWorkingDaysError, 400, "NO_WORKING_DAYS", True),
        (AuthenticationError, 401, "NOT_AUTHENTICATED", False),
        (AuthorizationError, 403, "FORBIDDEN", False),
        (SelfApprovalError, 403, "SELF_APPROVAL_FORBIDDEN", False),
        (NotFoundError, 404, "NOT_FOUND", False),
        (ConflictError, 409, "CONFLICT", False),
        (InvalidTransitionError, 409, "INVALID_TRANSITION", False),
        (OverlapError, 409, "OVERLAP", False),
        (InsufficientBalanceError, 409, "INSUFFICIENT_BALANCE", False),
    ],
)
def test_error_status_and_code(error_cls, status, code, is_validation):
    error = error_cls()
    assert error.status_code == status
    assert error.code == code
    assert isinstance(error, DomainError)
    assert bool(isinstance(error, ValidationError)) is is_validation
    assert error.message  # every error carries a human-readable message


def test_custom_message_overrides_default():
    error = NoWorkingDaysError("Jan 10-11 is a weekend.")
    assert error.message == "Jan 10-11 is a weekend."
    assert str(error) == "Jan 10-11 is a weekend."


def test_error_body_shape():
    error = OverlapError()
    assert error_body(error.code, error.message) == {
        "error": {"code": "OVERLAP", "message": error.message}
    }


def test_subclass_relationships_used_by_handlers():
    assert issubclass(BadDateOrderError, ValidationError)
    assert issubclass(SelfApprovalError, AuthorizationError)
    assert issubclass(InsufficientBalanceError, ConflictError)
