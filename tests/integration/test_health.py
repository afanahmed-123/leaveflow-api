"""Integration tests for the health endpoint and error envelope wiring."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routers import health as health_module
from app.db import database_is_reachable
from app.errors import NotFoundError, OverlapError


def test_health_reports_ok(client: TestClient):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


def test_health_reports_degraded_when_database_is_down(client, monkeypatch):
    monkeypatch.setattr(health_module, "database_is_reachable", lambda _engine: False)

    response = client.get("/health")

    assert response.status_code == 503
    assert response.json() == {"status": "degraded", "database": "unreachable"}


def test_database_is_reachable_on_a_live_engine(engine):
    assert database_is_reachable(engine) is True


def test_root_is_not_defined_yet(client: TestClient):
    assert client.get("/").status_code == 404


def test_domain_error_envelope_and_status(app: FastAPI):
    @app.get("/boom")
    def boom():
        raise OverlapError("Ranges intersect on 2026-01-07.")

    @app.get("/missing")
    def missing():
        raise NotFoundError()

    with TestClient(app) as client:
        conflict = client.get("/boom")
        not_found = client.get("/missing")

    assert conflict.status_code == 409
    assert conflict.json() == {
        "error": {"code": "OVERLAP", "message": "Ranges intersect on 2026-01-07."}
    }
    assert not_found.status_code == 404
    assert not_found.json()["error"]["code"] == "NOT_FOUND"


def test_openapi_schema_lists_health(client: TestClient):
    schema = client.get("/openapi.json").json()
    assert "/health" in schema["paths"]
