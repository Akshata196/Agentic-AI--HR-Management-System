"""Structured (JSON) logging, request IDs and the catch-all error middleware of the REST API.

* Every request gets an ID (the caller's ``X-Request-ID`` if it looks safe, otherwise a new one). It is
  returned in the ``X-Request-ID`` response header, put in every log line written while handling the
  request, and included in error bodies so a user can quote it when reporting a problem.
* One access-log line is written per request: method, path, status and duration. Query strings, headers
  and bodies are never logged (they can hold tokens or personal data).
* Anything that escapes the route handlers is logged with its traceback and answered with a clean 500.

The middleware is plain ASGI (not ``BaseHTTPMiddleware``) so streaming chat responses keep working.
"""
import contextvars
import json
import logging
import re
import sys
import time
import uuid
from logging.handlers import RotatingFileHandler

from starlette.types import ASGIApp, Message, Receive, Scope, Send

request_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("request_id", default=None)

REQUEST_ID_HEADER = "X-Request-ID"
_SAFE_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")
# Attributes a caller may attach with ``logger.info(..., extra={...})``; they become JSON fields.
_EXTRA_FIELDS = ("method", "path", "status", "duration_ms", "client")
_FILE_HANDLER_NAME = "atliq-json-file"
_STREAM_HANDLER_NAME = "atliq-json-stream"

access_logger = logging.getLogger("atliq.access")
error_logger = logging.getLogger("atliq.api")


def get_request_id() -> str | None:
    """The ID of the request being handled in this context, if any."""
    return request_id_var.get()


class JsonFormatter(logging.Formatter):
    """One JSON object per line: time, level, logger, message, request_id, extras and exception."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S") + f".{int(record.msecs):03d}Z",
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        request_id = request_id_var.get()
        if request_id:
            payload["request_id"] = request_id
        for name in _EXTRA_FIELDS:
            if hasattr(record, name):
                payload[name] = getattr(record, name)
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str, ensure_ascii=False)


class _TextFormatter(logging.Formatter):
    """Human-friendly format for local development (``LOG_FORMAT=text``)."""

    def format(self, record: logging.LogRecord) -> str:
        text = super().format(record)
        request_id = request_id_var.get()
        return f"{text} [request_id={request_id}]" if request_id else text


def configure_logging(level: str = "INFO", fmt: str = "json", log_file=None) -> None:
    """Send logs to stdout (and optionally a rotating file) in JSON or text format. Safe to call twice."""
    root = logging.getLogger()
    root.setLevel(level.upper())
    formatter: logging.Formatter = (
        JsonFormatter() if fmt == "json" else _TextFormatter("%(asctime)s %(levelname)s %(name)s %(message)s")
    )
    for handler in list(root.handlers):
        if handler.get_name() in (_STREAM_HANDLER_NAME, _FILE_HANDLER_NAME):
            root.removeHandler(handler)
            handler.close()
    stream = logging.StreamHandler(sys.stdout)
    stream.set_name(_STREAM_HANDLER_NAME)
    stream.setFormatter(formatter)
    root.addHandler(stream)
    if log_file is not None:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(log_file, maxBytes=5_000_000, backupCount=3, encoding="utf-8")
        file_handler.set_name(_FILE_HANDLER_NAME)
        file_handler.setFormatter(formatter)
        root.addHandler(file_handler)
    # uvicorn's own access log would duplicate ours (and includes query strings).
    logging.getLogger("uvicorn.access").disabled = True
    # httpx logs every outgoing URL at INFO (LLM / embedding downloads); keep that out of production logs.
    logging.getLogger("httpx").setLevel(logging.WARNING)


def _clean_request_id(raw: str | None) -> str:
    """Accept a caller-supplied ID only if it is short and made of safe characters (no log injection)."""
    if raw and _SAFE_REQUEST_ID.match(raw):
        return raw
    return uuid.uuid4().hex


class RequestContextMiddleware:
    """Assign a request ID, write the access log and turn unexpected exceptions into a clean 500."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        request_id = _clean_request_id(headers.get(REQUEST_ID_HEADER.lower()))
        token = request_id_var.set(request_id)
        started = time.perf_counter()
        status = {"code": 500}
        response_started = {"value": False}

        async def send_with_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                response_started["value"] = True
                status["code"] = message["status"]
                raw = [(k, v) for k, v in message.get("headers", []) if k.lower() != b"x-request-id"]
                raw.append((REQUEST_ID_HEADER.lower().encode(), request_id.encode()))
                message = {**message, "headers": raw}
            await send(message)

        try:
            try:
                await self.app(scope, receive, send_with_id)
            except Exception:
                error_logger.exception("unhandled error on %s %s", scope["method"], scope["path"])
                if response_started["value"]:
                    raise  # the response is already on its way; nothing sensible can be sent now
                body = json.dumps(
                    {"detail": "Something went wrong on the server. Please try again.", "request_id": request_id}
                ).encode()
                await send_with_id({
                    "type": "http.response.start",
                    "status": 500,
                    "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())],
                })
                await send_with_id({"type": "http.response.body", "body": body})
        finally:
            client = scope.get("client")
            access_logger.info(
                "%s %s -> %s",
                scope["method"],
                scope["path"],
                status["code"],
                extra={
                    "method": scope["method"],
                    "path": scope["path"],
                    "status": status["code"],
                    "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                    "client": client[0] if client else None,
                },
            )
            request_id_var.reset(token)
