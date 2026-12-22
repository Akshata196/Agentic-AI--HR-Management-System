"""Turn service-layer exceptions into clean JSON error responses: ``{"detail": "...", "request_id": "..."}``."""
import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from api.logging_setup import get_request_id
from hrms.errors import (
    AuthenticationError,
    AuthorizationError,
    IdempotencyConflictError,
    format_validation_error,
)

logger = logging.getLogger("atliq.api")


def _json(status: int, detail: str, headers: dict | None = None) -> JSONResponse:
    content: dict = {"detail": detail}
    request_id = get_request_id()
    if request_id:
        content["request_id"] = request_id  # lets a user quote it when reporting a problem
    return JSONResponse(status_code=status, content=content, headers=headers)


def register_error_handlers(app: FastAPI) -> None:
    """Attach the handlers to ``app``."""

    @app.exception_handler(AuthenticationError)
    async def _unauthenticated(_: Request, exc: AuthenticationError):
        return _json(401, str(exc), {"WWW-Authenticate": "Bearer"})

    @app.exception_handler(AuthorizationError)
    async def _forbidden(_: Request, exc: AuthorizationError):
        return _json(403, str(exc))

    @app.exception_handler(IdempotencyConflictError)
    async def _conflict(_: Request, exc: IdempotencyConflictError):
        return _json(409, str(exc))

    @app.exception_handler(ValidationError)
    async def _pydantic(_: Request, exc: ValidationError):
        return _json(422, format_validation_error(exc))

    @app.exception_handler(RequestValidationError)
    async def _bad_request(_: Request, exc: RequestValidationError):
        parts = []
        for err in exc.errors():
            field = ".".join(str(p) for p in err["loc"] if p not in ("body", "query", "path")) or "request"
            parts.append(f"{field}: {err['msg'].removeprefix('Value error, ')}")
        return _json(422, "Invalid input - " + "; ".join(parts))

    @app.exception_handler(ValueError)
    async def _business_rule(_: Request, exc: ValueError):
        # Domain errors (HRMSError and plain ValueError from services) carry user-safe messages.
        text = str(exc)
        missing = "not found" in text.lower() or "does not exist" in text.lower() or "no employee found" in text.lower()
        return _json(404 if missing else 400, text)

    @app.exception_handler(Exception)
    async def _unexpected(request: Request, exc: Exception):
        logger.exception("unhandled error on %s %s", request.method, request.url.path)
        return _json(500, "Something went wrong on the server. Please try again.")
