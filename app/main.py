"""FastAPI application factory."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.errors import install_error_handlers
from app.api.routers import health
from app.config import Settings, get_settings
from app.db import create_engine_from_settings, create_session_factory


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    engine = create_engine_from_settings(settings)
    session_factory = create_session_factory(engine)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        # Step 2 will create tables here with Base.metadata.create_all(engine).
        # Keeping the hook in place now means startup behaviour has one home.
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

    return app


app = create_app()
