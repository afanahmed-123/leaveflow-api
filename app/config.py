"""Application settings, read from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATABASE_PATH = PROJECT_ROOT / "leaveflow.db"


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError as exc:  # pragma: no cover - misconfiguration guard
        raise ValueError(f"{name} must be an integer, got {raw!r}") from exc


@dataclass(frozen=True)
class Settings:
    """Runtime configuration. Fields are immutable once created."""

    database_url: str = field(
        default_factory=lambda: os.environ.get(
            "LEAVEFLOW_DATABASE_URL",
            f"sqlite:///{DEFAULT_DATABASE_PATH.as_posix()}",
        )
    )
    default_page_size: int = field(
        default_factory=lambda: _env_int("LEAVEFLOW_PAGE_SIZE", 20)
    )
    max_page_size: int = field(
        default_factory=lambda: _env_int("LEAVEFLOW_MAX_PAGE_SIZE", 100)
    )

    def __post_init__(self) -> None:
        if self.default_page_size < 1:
            raise ValueError("default_page_size must be at least 1")
        if self.max_page_size < self.default_page_size:
            raise ValueError("max_page_size must be >= default_page_size")

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


def get_settings() -> Settings:
    """Build settings from the current environment.

    Not cached on purpose: tests can set environment variables and get a fresh
    ``Settings`` without the module import-order trap that ``lru_cache`` causes.
    """
    return Settings()
