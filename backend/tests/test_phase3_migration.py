"""Migration 0003 keeps existing data and back-fills the new columns."""
import sqlite3

from alembic.config import Config

from alembic import command
from hrms import config
from hrms.config import BACKEND_DIR


def test_0003_upgrades_a_phase2_database_without_losing_data(tmp_path, monkeypatch):
    db_file = tmp_path / "legacy.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    config.get_settings.cache_clear()
    try:
        cfg = Config(str(BACKEND_DIR / "alembic.ini"))
        cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
        command.upgrade(cfg, "0002")
        with sqlite3.connect(db_file) as con:
            con.execute("insert into employees(emp_id,name,hired_date,role) values('E1','Old Timer','2020-01-01','employee')")
            con.execute("insert into leave_balances(emp_id,balance) values('E1',7)")
            con.execute("insert into tickets(ticket_id,emp_id,item,reason,status,created_at,updated_at) "
                        "values('T0001','E1','Laptop','x','Open','2026-01-01 00:00:00','2026-01-01 00:00:00')")
            con.execute("insert into leave_requests(emp_id,start_date,end_date,days_requested,reason,status,created_at) "
                        "values('E1','2026-02-02','2026-02-03',2,'','approved','2026-01-01 00:00:00')")
        command.upgrade(cfg, "head")
        with sqlite3.connect(db_file) as con:
            assert con.execute("select balance, sick_balance, earned_balance from leave_balances").fetchone() == (7, 10, 0)
            assert con.execute("select status, timezone from employees").fetchone() == ("active", "UTC")
            assert con.execute("select priority, due_at from tickets").fetchone() == ("medium", None)
            assert con.execute("select leave_type, days_requested from leave_requests").fetchone() == ("casual", 2)
            assert con.execute("select ticket_id, from_status, to_status from ticket_status_history").fetchall() == [
                ("T0001", None, "Open")]
        command.downgrade(cfg, "0002")
    finally:
        config.get_settings.cache_clear()
