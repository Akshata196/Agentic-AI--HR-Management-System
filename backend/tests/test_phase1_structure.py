"""Phase 1 tests: settings, seed command and Alembic baseline migration."""
import sqlite3

from alembic.config import Config
from sqlalchemy import select

from alembic import command
from hrms import EmployeeManager, LeaveManager, MeetingManager, TicketManager
from hrms.config import BACKEND_DIR, Settings
from hrms.models import Employee
from hrms.seed import seed_services


def test_settings_defaults_and_domain_parsing():
    s = Settings(_env_file=None, hr_allowed_email_domain="@ACME.com")
    assert not hasattr(s, "approver_ids")  # approvers come from the logged-in user since Phase 2
    assert s.email_mode == "outbox"
    assert s.allowed_email_domain == "acme.com"
    assert s.database_url.startswith("sqlite:///")
    assert "cb_email_pwd" not in repr(s)


def test_seed_is_idempotent_and_fictional():
    # conftest patches SessionLocal in the managers; seed uses hrms.seed.SessionLocal too.
    import hrms.database as database_module
    import hrms.seed as seed_module

    seed_module.SessionLocal = database_module.SessionLocal
    args = (EmployeeManager(), LeaveManager(), MeetingManager(), TicketManager())
    first = seed_services(*args)
    second = seed_services(*args)
    assert first == second
    assert first["employees"] == 8
    with database_module.SessionLocal() as db:
        names = db.scalars(select(Employee.name)).all()
    assert not any("akshata" in n.lower() for n in names)


def test_alembic_baseline_creates_schema(tmp_path, monkeypatch):
    db_file = tmp_path / "alembic.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    from hrms import config

    config.get_settings.cache_clear()
    try:
        cfg = Config(str(BACKEND_DIR / "alembic.ini"))
        cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
        command.upgrade(cfg, "head")
    finally:
        config.get_settings.cache_clear()
    with sqlite3.connect(db_file) as conn:
        tables = {r[0] for r in conn.execute("select name from sqlite_master where type='table'")}
    assert {"employees", "leave_history", "leave_requests", "audit_logs", "alembic_version"} <= tables
