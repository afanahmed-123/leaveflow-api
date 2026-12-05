"""Domain errors.

Services and the domain layer raise these; the API layer maps them to HTTP
status codes and a stable ``{"error": {"code", "message"}}`` envelope. Keeping
the HTTP concern out of the domain is what lets the rules be unit tested without
a client or a database.
"""

from __future__ import annotations


class DomainError(Exception):
    """Base class for every expected business-rule failure."""

    status_code: int = 400
    code: str = "DOMAIN_ERROR"

    def __init__(self, message: str | None = None) -> None:
        self.message = message or self.default_message()
        super().__init__(self.message)

    def default_message(self) -> str:
        return "The request could not be processed."


class ValidationError(DomainError):
    status_code = 400
    code = "VALIDATION_ERROR"

    def default_message(self) -> str:
        return "The request is invalid."


class BadDateOrderError(ValidationError):
    code = "DATE_ORDER_INVALID"

    def default_message(self) -> str:
        return "end_date must be on or after start_date."


class CrossYearRequestError(ValidationError):
    code = "CROSS_YEAR_NOT_ALLOWED"

    def default_message(self) -> str:
        return "A leave request must start and end in the same calendar year."


class NoWorkingDaysError(ValidationError):
    code = "NO_WORKING_DAYS"

    def default_message(self) -> str:
        return "The requested range contains no working days."


class InactiveLeaveTypeError(ValidationError):
    code = "LEAVE_TYPE_INACTIVE"

    def default_message(self) -> str:
        return "This leave type is not available for new requests."


class AuthenticationError(DomainError):
    status_code = 401
    code = "NOT_AUTHENTICATED"

    def default_message(self) -> str:
        return "A valid user identity is required."


class AuthorizationError(DomainError):
    status_code = 403
    code = "FORBIDDEN"

    def default_message(self) -> str:
        return "You are not allowed to perform this action."


class SelfApprovalError(AuthorizationError):
    code = "SELF_APPROVAL_FORBIDDEN"

    def default_message(self) -> str:
        return "Managers cannot decide their own leave requests."


class NotFoundError(DomainError):
    status_code = 404
    code = "NOT_FOUND"

    def default_message(self) -> str:
        return "The requested resource does not exist."


class ConflictError(DomainError):
    status_code = 409
    code = "CONFLICT"

    def default_message(self) -> str:
        return "The request conflicts with the current state."


class InvalidTransitionError(ConflictError):
    code = "INVALID_TRANSITION"

    def default_message(self) -> str:
        return "The leave request cannot move to that status."


class OverlapError(ConflictError):
    code = "OVERLAP"

    def default_message(self) -> str:
        return "The employee already has leave covering part of that range."


class InsufficientBalanceError(ConflictError):
    code = "INSUFFICIENT_BALANCE"

    def default_message(self) -> str:
        return "The employee does not have enough leave balance."


class ConcurrentModificationError(ConflictError):
    code = "CONCURRENT_MODIFICATION"

    def default_message(self) -> str:
        return "Another change is in progress for this request. Retry shortly."
