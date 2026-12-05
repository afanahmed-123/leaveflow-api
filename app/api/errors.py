"""Translate domain errors into the API error envelope."""

from __future__ import annotations

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError

from app.db import is_lock_contention_error
from app.errors import ConcurrentModificationError, DomainError


def error_body(code: str, message: str) -> dict:
    return {"error": {"code": code, "message": message}}


async def domain_error_handler(_request: Request, exc: DomainError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content=error_body(exc.code, exc.message),
    )


async def http_exception_handler(_request: Request, exc: HTTPException) -> JSONResponse:
    """Keep the error envelope for HTTPExceptions that carry one.

    ``AuthenticationError`` is raised as an ``HTTPException`` so FastAPI adds a
    ``WWW-Authenticate`` header. Its ``detail`` is already an error envelope;
    unwrap it rather than emitting ``{"detail": {"error": ...}}``.
    """
    content = exc.detail
    if not (isinstance(content, dict) and "error" in content):
        content = {"detail": content}
    return JSONResponse(
        status_code=exc.status_code,
        content=content,
        headers=getattr(exc, "headers", None),
    )


async def lock_contention_handler(_request: Request, exc: OperationalError) -> JSONResponse:
    """Database-lock exhaustion is a retryable conflict, not a server fault."""
    if not is_lock_contention_error(exc):
        raise exc
    error = ConcurrentModificationError()
    return JSONResponse(
        status_code=error.status_code,
        content=error_body(error.code, error.message),
    )


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(DomainError, domain_error_handler)
    app.add_exception_handler(HTTPException, http_exception_handler)
    app.add_exception_handler(OperationalError, lock_contention_handler)
