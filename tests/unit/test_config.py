"""Unit tests for environment-backed settings."""

from __future__ import annotations

import pytest

from app.config import Settings, get_settings


def test_database_url_comes_from_environment(monkeypatch):
    monkeypatch.setenv("LEAVEFLOW_DATABASE_URL", "sqlite:///tmp/custom.db")
    assert get_settings().database_url == "sqlite:///tmp/custom.db"
    assert get_settings().is_sqlite is True


def test_defaults_when_environment_is_clean(monkeypatch):
    monkeypatch.delenv("LEAVEFLOW_DATABASE_URL", raising=False)
    monkeypatch.delenv("LEAVEFLOW_PAGE_SIZE", raising=False)
    monkeypatch.delenv("LEAVEFLOW_MAX_PAGE_SIZE", raising=False)
    settings = get_settings()
    assert settings.database_url.startswith("sqlite:///")
    assert settings.database_url.endswith("leaveflow.db")
    assert (settings.default_page_size, settings.max_page_size) == (20, 100)


def test_page_sizes_read_from_environment(monkeypatch):
    monkeypatch.setenv("LEAVEFLOW_PAGE_SIZE", "5")
    monkeypatch.setenv("LEAVEFLOW_MAX_PAGE_SIZE", "50")
    settings = get_settings()
    assert (settings.default_page_size, settings.max_page_size) == (5, 50)


def test_non_integer_page_size_is_rejected(monkeypatch):
    monkeypatch.setenv("LEAVEFLOW_PAGE_SIZE", "many")
    with pytest.raises(ValueError, match="must be an integer"):
        get_settings()


def test_max_page_size_must_cover_default(monkeypatch):
    monkeypatch.setenv("LEAVEFLOW_PAGE_SIZE", "10")
    monkeypatch.setenv("LEAVEFLOW_MAX_PAGE_SIZE", "5")
    with pytest.raises(ValueError, match="max_page_size"):
        get_settings()


def test_page_size_must_be_positive():
    with pytest.raises(ValueError, match="default_page_size"):
        Settings(default_page_size=0)


def test_settings_are_immutable(settings: Settings):
    with pytest.raises(Exception):
        settings.database_url = "sqlite:///other.db"  # type: ignore[misc]


def test_blank_environment_value_falls_back_to_default(monkeypatch):
    monkeypatch.setenv("LEAVEFLOW_PAGE_SIZE", "   ")
    assert get_settings().default_page_size == 20
