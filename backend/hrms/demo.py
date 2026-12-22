"""Demo-hosting helpers: load the fictional data on start-up and reset it for a public demo.

* ``ensure_demo_data`` creates missing tables and seeds the fictional company (idempotent).
* ``reset_demo_data`` WIPES every table and seeds again. It refuses to run unless ``DEMO_MODE=true``,
  so a real database can never be emptied by a stray setting or a mistaken call.
"""
import logging

from hrms import database
from hrms.config import get_settings

logger = logging.getLogger("atliq.demo")


class DemoResetRefused(RuntimeError):
    """Raised when a reset is requested but ``DEMO_MODE`` is not enabled."""


def _seed() -> dict:
    from hrms import EmployeeManager, LeaveManager, MeetingManager, TicketManager
    from hrms.seed import seed_demo_accounts, seed_services

    result = seed_services(EmployeeManager(), LeaveManager(), MeetingManager(), TicketManager())
    result["logins"] = seed_demo_accounts()
    return result


def ensure_demo_data() -> dict:
    """Create missing tables and load the demo data (safe to run on every start)."""
    from hrms import models  # noqa: F401  (registers the tables)

    with database.SessionLocal() as db:
        database.Base.metadata.create_all(bind=db.get_bind())
    result = _seed()
    logger.info("demo data ready: %s", result)
    return result


def reset_demo_data() -> dict:
    """Drop every application table, recreate it and seed the demo data again. ``DEMO_MODE`` only."""
    if not get_settings().demo_mode:
        raise DemoResetRefused("Refusing to wipe the database: DEMO_MODE is not true.")
    from hrms import models  # noqa: F401

    with database.SessionLocal() as db:
        bind = db.get_bind()
    logger.warning("demo reset: wiping all tables and re-seeding")
    database.Base.metadata.drop_all(bind=bind)
    database.Base.metadata.create_all(bind=bind)
    result = _seed()
    logger.info("demo reset finished: %s", result)
    return result


def run_startup_tasks() -> None:
    """Called by the API on start-up, according to ``DEMO_RESET_ON_START`` / ``AUTO_SEED``."""
    settings = get_settings()
    if settings.demo_reset_on_start:
        if settings.demo_mode:
            reset_demo_data()
            return
        logger.error("DEMO_RESET_ON_START ignored: it needs DEMO_MODE=true")
    if settings.auto_seed:
        ensure_demo_data()


__all__ = ["DemoResetRefused", "ensure_demo_data", "reset_demo_data", "run_startup_tasks"]
