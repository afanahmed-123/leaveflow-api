"""FastAPI application factory."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.errors import install_error_handlers
from app.api.routers import (
    balances,
    employees,
    health,
    holidays,
    leave_requests,
    leave_types,
)
from app.config import Settings, get_settings
from app.db import create_engine_from_settings, create_schema, create_session_factory


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    engine = create_engine_from_settings(settings)
    session_factory = create_session_factory(engine)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        # Idempotent: create_all only issues DDL for tables that are missing.
        # Alembic replaces this once the schema starts evolving (post-MVP).
        create_schema(engine)
        yield
        engine.dispose()

    app = FastAPI(
        title="LeaveFlow",
        version="0.1.0",
        description="Leave management API",
        lifespan=lifespan,
    )

    # Stashed on app.state so dependencies and tests share one engine/session
    # configuration without importing global state.
    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = session_factory

    install_error_handlers(app)
    app.include_router(health.router)
    app.include_router(employees.router)
    app.include_router(leave_types.router)
    app.include_router(holidays.router)
    app.include_router(balances.router)
    app.include_router(leave_requests.router)

    return app


app = create_app()
