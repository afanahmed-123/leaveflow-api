"""Health endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.db import database_is_reachable

router = APIRouter(tags=["health"])


@router.get("/health", response_model=None)
def health(request: Request) -> dict | JSONResponse:
    """Liveness plus database readiness.

    Returns 200 with ``status: "ok"`` when the API is up and the database is
    reachable, 503 with ``status: "degraded"`` when it is not.
    """
    if not database_is_reachable(request.app.state.engine):
        return JSONResponse(
            status_code=503,
            content={"status": "degraded", "database": "unreachable"},
        )
    return {"status": "ok", "database": "ok"}
