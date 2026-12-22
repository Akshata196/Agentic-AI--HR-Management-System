"""FastAPI application factory.

Run from ``backend/``::

    uv run uvicorn api.main:app --reload --port 8000

Interactive docs: http://localhost:8000/docs
"""
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from sqlalchemy import text

from api.errors import register_error_handlers
from api.limiter import limiter
from api.logging_setup import REQUEST_ID_HEADER, RequestContextMiddleware, configure_logging
from api.routers import (
    audit,
    auth,
    chat,
    employees,
    leave,
    meetings,
    notifications,
    outbox,
    policies,
    reports,
    tickets,
    workflows,
)
from hrms import database
from hrms.config import get_settings

logger = logging.getLogger("atliq.api")
VERSION = "0.6.0"

DESCRIPTION = """
REST API of the AtliQ HR Assist demo. **Log in** with `POST /api/auth/login`, then click *Authorize*
and paste the token. Your identity and role always come from the token - never from request bodies.
Business rules, permissions and the audit log live in the service layer (`hrms/`), shared with the MCP server.
"""


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Create missing tables and start the background jobs (if enabled)."""
    database.init_db()
    from hrms.demo import run_startup_tasks

    run_startup_tasks()  # optional demo seed / reset (AUTO_SEED, DEMO_RESET_ON_START)
    from hrms.jobs import start_scheduler

    scheduler = start_scheduler()
    try:
        yield
    finally:
        if scheduler is not None:
            scheduler.shutdown(wait=False)


def create_app() -> FastAPI:
    """Build the application (a function so tests can make fresh instances)."""
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_format, settings.log_dir / "api.log")
    app = FastAPI(title="AtliQ HR Assist API", version=VERSION, description=DESCRIPTION, lifespan=lifespan)

    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
    register_error_handlers(app)
    app.add_middleware(SlowAPIMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
        allow_credentials=False,
        expose_headers=[REQUEST_ID_HEADER],
    )
    # Added last = outermost: every response (even CORS pre-flights and 500s) gets a request ID.
    app.add_middleware(RequestContextMiddleware)

    @app.get("/health", tags=["health"], summary="Liveness and database check")
    @limiter.exempt
    def health() -> dict:
        try:
            with database.SessionLocal() as db:
                db.execute(text("SELECT 1"))
            db_status = "ok"
        except Exception:
            logger.exception("health check: database unreachable")
            db_status = "unavailable"
        return {"status": "ok" if db_status == "ok" else "degraded", "database": db_status, "version": VERSION}

    for module in (auth, employees, leave, meetings, tickets, workflows, notifications, reports, audit, outbox,
                   policies, chat):
        app.include_router(module.router)
    return app


app = create_app()
