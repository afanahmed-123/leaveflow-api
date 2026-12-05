"""Translate domain errors into the API error envelope."""

from __future__ import annotations

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from app.errors import DomainError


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


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(DomainError, domain_error_handler)
    app.add_exception_handler(HTTPException, http_exception_handler)
