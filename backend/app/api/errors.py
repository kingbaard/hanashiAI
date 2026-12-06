"""Uniform error envelope for domain errors: {"error": {"code", "message"}}."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.schemas.common import ErrorResponse
from app.services.errors import DomainError


def error_responses(*codes: int) -> dict[int | str, dict[str, Any]]:
    """OpenAPI ``responses`` entries for the given status codes."""
    descriptions = {
        403: "Origin not allowed",
        404: "Not found",
        409: "Conflict",
        411: "Content-Length required",
        413: "Upload too large",
        415: "Unsupported audio type",
        503: "Not ready",
    }
    return {c: {"model": ErrorResponse, "description": descriptions[c]} for c in codes}


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(DomainError)
    async def _domain_error(_: Request, exc: DomainError) -> JSONResponse:
        body = {"error": {"code": exc.code, "message": exc.message}}
        return JSONResponse(status_code=exc.status_code, content=body)
