"""Phase 9: structured JSON logging, request IDs and the error-handling middleware."""
import json
import logging

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

from api.limiter import limiter
from api.logging_setup import (
    JsonFormatter,
    RequestContextMiddleware,
    configure_logging,
    get_request_id,
    request_id_var,
)
from api.main import create_app


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(limiter, "enabled", False)
    return TestClient(create_app())


def _json_lines(caplog_text: str) -> list[dict]:
    return [json.loads(line) for line in caplog_text.splitlines() if line.startswith("{")]


def test_every_response_has_a_request_id(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert len(response.headers["x-request-id"]) >= 8


def test_safe_caller_request_id_is_kept_and_unsafe_one_replaced(client):
    assert client.get("/health", headers={"X-Request-ID": "trace-abc-12345"}).headers["x-request-id"] == "trace-abc-12345"
    replaced = client.get("/health", headers={"X-Request-ID": "bad id\twith spaces"}).headers["x-request-id"]
    assert replaced != "bad id\twith spaces" and " " not in replaced


def test_error_bodies_carry_the_request_id(client):
    response = client.get("/api/employees")  # no token
    assert response.status_code == 401
    assert response.json()["request_id"] == response.headers["x-request-id"]


def test_json_formatter_writes_one_object_with_request_id():
    record = logging.LogRecord("atliq.test", logging.INFO, __file__, 1, "hello %s", ("world",), None)
    token = request_id_var.set("req-1234567")
    try:
        data = json.loads(JsonFormatter().format(record))
    finally:
        request_id_var.reset(token)
    assert data["message"] == "hello world" and data["level"] == "INFO" and data["request_id"] == "req-1234567"
    assert data["ts"].endswith("Z")


def test_json_formatter_includes_exception_traceback():
    try:
        raise RuntimeError("boom")
    except RuntimeError:
        import sys

        record = logging.LogRecord("atliq.test", logging.ERROR, __file__, 1, "failed", (), sys.exc_info())
    assert "RuntimeError: boom" in json.loads(JsonFormatter().format(record))["exception"]


def test_access_log_line_has_request_id_but_no_query_string(client, caplog):
    configure_logging("INFO", "json")
    with caplog.at_level(logging.INFO, logger="atliq.access"):
        response = client.get("/health?token=SECRET-VALUE", headers={"X-Request-ID": "trace-abc-12345"})
    assert response.status_code == 200
    record = next(r for r in caplog.records if r.name == "atliq.access")
    assert record.path == "/health" and record.status == 200 and record.method == "GET"
    assert "SECRET-VALUE" not in "".join(r.getMessage() for r in caplog.records if r.name == "atliq.access")
    line = json.loads(JsonFormatter().format(record))
    assert line["path"] == "/health" and "duration_ms" in line


def test_unexpected_exception_becomes_clean_500_with_request_id(caplog):
    app = FastAPI()
    app.add_middleware(RequestContextMiddleware)

    @app.get("/boom")
    def boom():
        raise RuntimeError("secret internal detail")

    with caplog.at_level(logging.ERROR, logger="atliq.api"):
        response = TestClient(app, raise_server_exceptions=False).get("/boom")
    assert response.status_code == 500
    body = response.json()
    assert "secret internal detail" not in response.text
    assert body["request_id"] == response.headers["x-request-id"]
    assert "secret internal detail" in caplog.text  # the traceback is in the server log, not the response


def test_request_id_is_cleared_after_the_request(client):
    client.get("/health")
    assert get_request_id() is None


def test_configure_logging_is_idempotent():
    root = logging.getLogger()
    configure_logging("INFO", "json")
    first = len(root.handlers)
    configure_logging("INFO", "text")
    assert len(root.handlers) == first
