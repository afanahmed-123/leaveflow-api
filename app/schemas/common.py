"""Schemas and validators shared by several resources."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated, Generic, TypeVar

from pydantic import AfterValidator, BaseModel, StringConstraints

T = TypeVar("T")


def _as_utc(value: datetime) -> datetime:
    # SQLite stores timestamps without an offset. Values are written as UTC, so
    # attach it rather than letting clients read a naive string as local time.
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


UTCDateTime = Annotated[datetime, AfterValidator(_as_utc)]


def _validate_email(value: str) -> str:
    """Minimal shape check: ``local@domain.tld`` with no stray whitespace.

    Full RFC 5322 validation needs an extra dependency (email-validator) and is
    intentionally out of scope; the database enforces non-blank values and the
    service normalises case before the uniqueness check.
    """
    local, separator, domain = value.partition("@")
    if (
        not separator
        or not local
        or not domain
        or "@" in domain
        or "." not in domain
        or domain.startswith(".")
        or domain.endswith(".")
        or any(char.isspace() for char in value)
    ):
        raise ValueError("value is not a valid email address")
    return value


# Whitespace-only names are rejected after trimming, not accepted as spaces.
# Length limits mirror the database columns.
Name = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=255),
]
ShortName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=120),
]
Email = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=3, max_length=255),
    AfterValidator(_validate_email),
]


class StrictModel(BaseModel):
    """Base for request bodies: reject unknown fields instead of ignoring them."""

    model_config = {"extra": "forbid"}


class Page(BaseModel, Generic[T]):
    items: list[T]
    page: int
    page_size: int
    total: int

    @property
    def has_next(self) -> bool:
        return self.page * self.page_size < self.total
