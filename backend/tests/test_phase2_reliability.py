"""Phase 2 tests: consistent IDs, idempotency, transactions/concurrency, e-mail modes, validation, migration."""
import json
import sqlite3
import threading
from datetime import date, timedelta

import pytest
from alembic.config import Config
from pydantic import ValidationError
from sqlalchemy import create_engine, func, select

from alembic import command
from emails import EmailAuthError, EmailNotConfiguredError, EmailSender, EmailTransientError
from hrms import database
from hrms.config import BACKEND_DIR, Settings
from hrms.context import CurrentUser, Role, set_current_user
from hrms.email_service import EmailService
from hrms.employee_manager import EmployeeManager
from hrms.errors import AuthorizationError, IdempotencyConflictError, ValidationFailed
from hrms.leave_manager import LeaveManager
from hrms.meeting_manager import MeetingManager
from hrms.models import AuditLog, Employee, LeaveBalance, LeaveHistory, LeaveRequest, Ticket
from hrms.schemas import EmployeeCreate, LeaveApplyRequest, MeetingCreate, TicketCreate
from hrms.ticket_manager import TicketManager


def count(model) -> int:
    with database.SessionLocal() as db:
        return db.scalar(select(func.count()).select_from(model))


def set_balance(emp_id, value):
    with database.SessionLocal() as db:
        db.get(LeaveBalance, emp_id).balance = value
        db.commit()


# ------------------------------------------------------------ consistent IDs
def test_history_request_ids_match_the_request(world, login):
    login("E101")
    start = date.today() + timedelta(days=10)
    first = LeaveManager().submit_leave_request("E101", start, start + timedelta(days=1))
    second = LeaveManager().submit_leave_request("E101", start + timedelta(days=5), start + timedelta(days=5))
    login("M01", "manager")
    LeaveManager().decide_leave_request(second["request_id"], "approved")
    LeaveManager().decide_leave_request(first["request_id"], "approved")
    login("E101")
    history = LeaveManager().get_leave_history("E101")["history"]
    assert {h["request_id"] for h in history} == {first["request_id"], second["request_id"]}
    with database.SessionLocal() as db:
        for row in history:
            request = db.get(LeaveRequest, row["request_id"])
            assert request.status == "approved"
            assert request.start_date <= date.fromisoformat(row["leave_date"]) <= request.end_date


def test_direct_leave_entry_creates_a_matching_request(world, login):
    login("HR01", "hr_admin")
    result = LeaveManager().apply_leave(LeaveApplyRequest(emp_id="E101", leave_dates=[date.today() + timedelta(days=3)]))
    with database.SessionLocal() as db:
        assert db.get(LeaveRequest, result["request_id"]).status == "approved"
        history = db.scalars(select(LeaveHistory)).all()
    assert [h.request_id for h in history] == [result["request_id"]]


def test_seed_history_points_at_real_requests():
    import hrms.seed as seed
    from hrms import EmployeeManager as EM
    from hrms import LeaveManager as LM
    from hrms import MeetingManager as MM
    from hrms import TicketManager as TM

    seed.seed_services(EM(), LM(), MM(), TM())
    with database.SessionLocal() as db:
        request_ids = set(db.scalars(select(LeaveRequest.request_id)).all())
        history_ids = set(db.scalars(select(LeaveHistory.request_id)).all())
    assert history_ids and history_ids <= request_ids


def test_seed_assigns_demo_roles():
    import hrms.seed as seed

    seed.seed_services(EmployeeManager(), LeaveManager(), MeetingManager(), TicketManager())
    with database.SessionLocal() as db:
        roles = dict(db.execute(select(Employee.emp_id, Employee.role)).all())
    assert roles["E001"] == "hr_admin" and roles["E003"] == "manager" and roles["E004"] == "employee"


# ------------------------------------------------------------ idempotency
def test_add_employee_is_idempotent(world, login):
    login("HR01", "hr_admin")
    emp = EmployeeCreate(emp_id="E300", name="Retry Person", email="retry@atliq.com")
    first = EmployeeManager().add_employee(emp, idempotency_key="k-1")
    again = EmployeeManager().add_employee(emp, idempotency_key="k-1")
    assert again["emp_id"] == first["emp_id"] and again["idempotent_replay"] is True
    assert count(Employee) == 7  # 6 from the fixture + 1


def test_add_employee_without_key_still_rejects_duplicates(world, login):
    login("HR01", "hr_admin")
    emp = EmployeeCreate(emp_id="E300", name="Retry Person")
    EmployeeManager().add_employee(emp)
    with pytest.raises(ValueError, match="already exists"):
        EmployeeManager().add_employee(emp)


def test_ticket_create_is_idempotent(world, login):
    login("E101")
    req = TicketCreate(emp_id="E101", item="Laptop", reason="New hire")
    one = TicketManager().create_ticket(req, idempotency_key="t-1")
    two = TicketManager().create_ticket(req, idempotency_key="t-1")
    assert one == two
    assert count(Ticket) == 1
    TicketManager().create_ticket(req, idempotency_key="t-2")  # a new key is a new ticket
    assert count(Ticket) == 2


def test_leave_submit_is_idempotent(world, login):
    login("E101")
    start = date.today() + timedelta(days=9)
    one = LeaveManager().submit_leave_request("E101", start, start, "x", idempotency_key="l-1")
    two = LeaveManager().submit_leave_request("E101", start, start, "x", idempotency_key="l-1")
    assert one["request_id"] == two["request_id"]
    assert count(LeaveRequest) == 1


def test_meeting_schedule_is_idempotent(world, login):
    from datetime import datetime

    login("E101")
    when = datetime.now().replace(microsecond=0) + timedelta(days=3)
    req = MeetingCreate(emp_id="E101", meeting_dt=when, topic="Sync")
    assert MeetingManager().schedule_meeting(req, idempotency_key="m-1") == \
        MeetingManager().schedule_meeting(req, idempotency_key="m-1")
    assert len(MeetingManager().get_meetings("E101")) == 1


def test_idempotency_key_reuse_with_different_request_is_rejected(world, login):
    login("E101")
    TicketManager().create_ticket(TicketCreate(emp_id="E101", item="Laptop", reason="a"), idempotency_key="same")
    with pytest.raises(IdempotencyConflictError):
        TicketManager().create_ticket(TicketCreate(emp_id="E101", item="Mouse", reason="b"), idempotency_key="same")
    assert count(Ticket) == 1


def test_idempotency_keys_are_per_user(world, login):
    req = TicketCreate(emp_id="E101", item="Laptop", reason="a")
    login("E101")
    TicketManager().create_ticket(req, idempotency_key="shared")
    login("M01", "manager")
    TicketManager().create_ticket(req, idempotency_key="shared")  # different actor -> new ticket
    assert count(Ticket) == 2


def test_failed_attempt_does_not_burn_the_key(world, login):
    login("E101")
    with pytest.raises(ValueError):
        TicketManager().create_ticket(TicketCreate(emp_id="E101", item="Laptop", reason="a"), idempotency_key=" " * 3)
    TicketManager().create_ticket(TicketCreate(emp_id="E101", item="Laptop", reason="a"), idempotency_key="ok")
    assert count(Ticket) == 1


# ------------------------------------------------------------ transactions / concurrency
def test_failed_multi_step_write_rolls_back_everything(world, login, monkeypatch):
    """If the audit step blows up after the balance/history changes, nothing is kept."""
    login("E101")
    start = date.today() + timedelta(days=10)
    request = LeaveManager().submit_leave_request("E101", start, start + timedelta(days=1))
    login("M01", "manager")

    import hrms.guard as guard_module

    def boom(*args, **kwargs):
        raise RuntimeError("disk full")

    with monkeypatch.context() as patch, pytest.raises(RuntimeError):
        patch.setattr(guard_module.Guard, "audit_success", boom)
        LeaveManager().decide_leave_request(request["request_id"], "approved")

    with database.SessionLocal() as db:
        assert db.get(LeaveBalance, "E101").balance == 20
        assert db.get(LeaveRequest, request["request_id"]).status == "pending"
        assert db.scalar(select(func.count()).select_from(LeaveHistory)) == 0


def test_concurrent_approvals_cannot_overdraw_balance(world, login):
    """Two managers approve two 2-day requests at once; the balance only covers one of them."""
    manager = LeaveManager()
    # E101 and E102 both report to M01. Give each a pending 2-day request on different dates, then
    # shrink the balance of E101 to cover one approval and have the SAME request decided twice at once.
    login("E101")
    start = date.today() + timedelta(days=20)
    request = manager.submit_leave_request("E101", start, start + timedelta(days=1))
    set_balance("E101", 2)

    outcomes: list[str] = []
    barrier = threading.Barrier(2)

    def decide(approver_id, role):
        set_current_user(CurrentUser(approver_id, Role(role)))
        barrier.wait()
        try:
            manager.decide_leave_request(request["request_id"], "approved")
            outcomes.append("approved")
        except ValueError as exc:
            outcomes.append(f"refused: {exc}")

    threads = [
        threading.Thread(target=decide, args=("M01", "manager")),
        threading.Thread(target=decide, args=("HR01", "hr_admin")),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert sorted(o.split(":")[0] for o in outcomes) == ["approved", "refused"]
    with database.SessionLocal() as db:
        assert db.get(LeaveBalance, "E101").balance == 0  # deducted exactly once
        assert db.scalar(select(func.count()).select_from(LeaveHistory)) == 2


def test_concurrent_approvals_of_two_requests_never_go_negative(world, login):
    manager = LeaveManager()
    login("E101")
    a = manager.submit_leave_request("E101", date.today() + timedelta(days=20), date.today() + timedelta(days=21))
    b = manager.submit_leave_request("E101", date.today() + timedelta(days=30), date.today() + timedelta(days=31))
    set_balance("E101", 2)
    results = []
    barrier = threading.Barrier(2)

    def decide(request_id):
        set_current_user(CurrentUser("M01", Role.MANAGER))
        barrier.wait()
        try:
            manager.decide_leave_request(request_id, "approved")
            results.append("ok")
        except ValueError:
            results.append("refused")

    threads = [threading.Thread(target=decide, args=(r["request_id"],)) for r in (a, b)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == ["ok", "refused"]
    with database.SessionLocal() as db:
        assert db.get(LeaveBalance, "E101").balance == 0


def test_concurrent_ticket_creates_get_unique_ids(world, login):
    login("HR01", "hr_admin")
    errors = []
    barrier = threading.Barrier(4)

    def create(i):
        set_current_user(CurrentUser("HR01", Role.HR_ADMIN))
        barrier.wait()
        try:
            TicketManager().create_ticket(TicketCreate(emp_id="E101", item=f"Item {i}", reason="load"))
        except Exception as exc:  # pragma: no cover - failure path
            errors.append(exc)

    threads = [threading.Thread(target=create, args=(i,)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    with database.SessionLocal() as db:
        assert len(set(db.scalars(select(Ticket.ticket_id)).all())) == 4


def test_submit_checks_balance_and_overlap(world, login):
    login("E101")
    manager = LeaveManager()
    start = date.today() + timedelta(days=10)
    with pytest.raises(ValueError, match="Insufficient"):
        manager.submit_leave_request("E101", start, start + timedelta(days=25))
    manager.submit_leave_request("E101", start, start + timedelta(days=1))
    with pytest.raises(ValueError, match="overlaps"):
        manager.submit_leave_request("E101", start + timedelta(days=1), start + timedelta(days=2))


# ------------------------------------------------------------ e-mail
class FakeSender:
    """Stands in for EmailSender; raises the queued errors, then succeeds."""

    username = "bot@atliq.com"

    def __init__(self, errors=()):
        self.errors = list(errors)
        self.calls = 0

    def send_email(self, subject, body, to_emails, from_email=None, html=False, attachments=None):
        self.calls += 1
        if self.errors:
            raise self.errors.pop(0)
        return {"status": "sent"}


def settings(**kw):
    return Settings(_env_file=None, **kw)


def outbox_rows():
    with database.SessionLocal() as db:
        from hrms.models import EmailOutbox

        return list(db.scalars(select(EmailOutbox).order_by(EmailOutbox.id)).all())


def test_outbox_mode_stores_and_never_sends(world, login):
    login("HR01", "hr_admin")
    sender = FakeSender()
    service = EmailService(settings(email_mode="outbox"), sender)
    result = service.send_email(["e101@atliq.com"], "Welcome", "Hello!")
    assert result["status"] == "stored" and result["mode"] == "outbox"
    assert sender.calls == 0
    rows = outbox_rows()
    assert len(rows) == 1 and json.loads(rows[0].to_emails) == ["e101@atliq.com"]
    assert service.list_outbox()[0]["subject"] == "Welcome"


def test_default_mode_is_outbox():
    assert Settings(_env_file=None).email_mode == "outbox"


def test_email_domain_and_role_are_enforced(world, login):
    service = EmailService(settings(), FakeSender())
    login("HR01", "hr_admin")
    with pytest.raises(ValidationFailed, match="domain"):
        service.send_email(["outsider@example.com"], "Hi", "x")
    with pytest.raises(ValidationFailed, match="valid email"):
        service.send_email(["not-an-email"], "Hi", "x")
    login("E101")
    with pytest.raises(AuthorizationError):
        service.send_email(["e102@atliq.com"], "Hi", "x")
    with pytest.raises(AuthorizationError):
        service.list_outbox()
    assert outbox_rows() == []


def test_email_send_is_audited_and_idempotent(world, login):
    login("M01", "manager")
    service = EmailService(settings(), FakeSender())
    one = service.send_email(["e101@atliq.com"], "Hi", "x", idempotency_key="e-1")
    two = service.send_email(["e101@atliq.com"], "Hi", "x", idempotency_key="e-1")
    assert one["outbox_id"] == two["outbox_id"] and len(outbox_rows()) == 1
    with database.SessionLocal() as db:
        assert db.scalar(select(AuditLog).where(AuditLog.action == "email.queued")) is not None


def test_smtp_mode_retries_transient_errors_then_succeeds(world, login):
    login("HR01", "hr_admin")
    sleeps = []
    sender = FakeSender([EmailTransientError("network down"), EmailTransientError("network down")])
    service = EmailService(settings(email_mode="smtp", email_max_retries=2), sender, sleep=sleeps.append)
    result = service.send_email(["e101@atliq.com"], "Hi", "x")
    assert result["status"] == "sent" and result["attempts"] == 3
    assert sleeps == [2.0, 4.0]  # exponential backoff
    row = outbox_rows()[0]
    assert row.status == "sent" and row.attempts == 3 and row.last_error is None


def test_smtp_mode_gives_up_with_a_clear_error(world, login):
    login("HR01", "hr_admin")
    sender = FakeSender([EmailTransientError("could not reach the SMTP server")] * 5)
    service = EmailService(settings(email_mode="smtp", email_max_retries=1), sender, sleep=lambda s: None)
    with pytest.raises(EmailTransientError, match="could not reach"):
        service.send_email(["e101@atliq.com"], "Hi", "x")
    row = outbox_rows()[0]
    assert row.status == "failed" and row.attempts == 2 and "could not reach" in row.last_error


def test_smtp_auth_errors_are_not_retried(world, login):
    login("HR01", "hr_admin")
    sender = FakeSender([EmailAuthError("SMTP login was rejected")])
    service = EmailService(settings(email_mode="smtp", email_max_retries=3), sender, sleep=lambda s: None)
    with pytest.raises(EmailAuthError):
        service.send_email(["e101@atliq.com"], "Hi", "x")
    assert sender.calls == 1 and outbox_rows()[0].status == "failed"


def test_smtp_not_configured_is_a_clear_error(world, login):
    login("HR01", "hr_admin")
    service = EmailService(settings(email_mode="smtp", cb_email=None, cb_email_pwd=None))
    with pytest.raises(EmailNotConfiguredError, match="CB_EMAIL"):
        service.send_email(["e101@atliq.com"], "Hi", "x")
    assert outbox_rows()[0].last_error and "CB_EMAIL" in outbox_rows()[0].last_error


def test_sender_maps_smtp_errors_to_clear_messages():
    import smtplib
    from unittest.mock import MagicMock, patch

    sender = EmailSender("smtp.example.com", 587, "bot@atliq.com", "secret-pw")
    with patch("emails.smtplib.SMTP") as smtp_class:
        smtp = MagicMock()
        smtp_class.return_value.__enter__.return_value = smtp
        smtp.login.side_effect = smtplib.SMTPAuthenticationError(535, b"secret-pw bad")
        with pytest.raises(EmailAuthError, match="login was rejected") as exc:
            sender.send_email("s", "b", ["a@atliq.com"])
        assert "secret-pw" not in str(exc.value)
        smtp.login.side_effect = ConnectionRefusedError()
        with pytest.raises(EmailTransientError, match="SMTP_SERVER"):
            sender.send_email("s", "b", ["a@atliq.com"])


# ------------------------------------------------------------ validation
@pytest.mark.parametrize("kwargs", [
    {"emp_id": "bad id!", "name": "X"},
    {"emp_id": "E1", "name": "   "},
    {"emp_id": "E1", "name": "X" * 151},
    {"emp_id": "E1", "name": "X", "email": "nope"},
    {"emp_id": "E1", "name": "X", "role": "root"},
    {"emp_id": "E1", "name": "Bad\x00Name"},
])
def test_employee_input_is_validated(kwargs):
    with pytest.raises(ValidationError):
        EmployeeCreate(**kwargs)


def test_employee_input_is_normalised():
    emp = EmployeeCreate(emp_id=" E1 ", name="  Ann Lee ", email=" Ann@Atliq.COM ")
    assert (emp.emp_id, emp.name, emp.email) == ("E1", "Ann Lee", "ann@atliq.com")


def test_ticket_and_meeting_limits():
    with pytest.raises(ValidationError):
        TicketCreate(emp_id="E1", item="", reason="x")
    with pytest.raises(ValidationError):
        TicketCreate(emp_id="E1", item="x", reason="y" * 1001)
    from datetime import datetime

    with pytest.raises(ValidationError):
        MeetingCreate(emp_id="E1", meeting_dt=datetime.now(), topic="t" * 251)
    with pytest.raises(ValidationError):
        MeetingCreate(emp_id="E1", meeting_dt=datetime.now(), topic="t", attendee_ids=[f"E{i}" for i in range(51)])


def test_leave_submit_validation_messages_are_friendly(world, login):
    login("E101")
    manager = LeaveManager()
    today = date.today()
    with pytest.raises(ValidationFailed, match="End date cannot be before start date"):
        manager.submit_leave_request("E101", today + timedelta(days=5), today + timedelta(days=4))
    with pytest.raises(ValidationFailed, match="past"):
        manager.submit_leave_request("E101", today - timedelta(days=1), today)
    with pytest.raises(ValidationFailed, match="500"):
        manager.submit_leave_request("E101", today + timedelta(days=1), today + timedelta(days=1), "x" * 501)
    with pytest.raises(ValidationFailed, match="cannot exceed"):
        manager.submit_leave_request("E101", today + timedelta(days=1), today + timedelta(days=100))


def test_decision_validation_is_friendly(world, login):
    login("M01", "manager")
    with pytest.raises(ValidationFailed, match="Invalid input"):
        LeaveManager().decide_leave_request(0, "approved")


def test_duplicate_email_is_a_friendly_error(world, login):
    login("HR01", "hr_admin")
    with pytest.raises(ValidationFailed, match="already used"):
        EmployeeManager().add_employee(EmployeeCreate(emp_id="E400", name="Dup", email="e101@atliq.com"))


# ------------------------------------------------------------ migration
def test_migration_0002_upgrades_existing_data(tmp_path, monkeypatch):
    """A Phase 1 database (revision 0001) keeps its rows and gets roles + matching history IDs."""
    db_file = tmp_path / "old.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    from hrms import config

    config.get_settings.cache_clear()
    try:
        cfg = Config(str(BACKEND_DIR / "alembic.ini"))
        cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
        command.upgrade(cfg, "0001")
        with sqlite3.connect(db_file) as conn:
            conn.execute("insert into employees(emp_id,name,hired_date) values ('E1','Old Timer','2025-01-01')")
            conn.execute(
                "insert into leave_requests(request_id,emp_id,start_date,end_date,days_requested,reason,status,created_at)"
                " values (7,'E1','2026-01-05','2026-01-06',2,'','approved','2026-01-01')")
            conn.execute("insert into leave_history(emp_id,leave_date,request_id) values ('E1','2026-01-05',1)")
            conn.execute("insert into leave_history(emp_id,leave_date,request_id) values ('E1','2026-01-06',1)")
        command.upgrade(cfg, "head")
    finally:
        config.get_settings.cache_clear()
    with sqlite3.connect(db_file) as conn:
        assert conn.execute("select role from employees where emp_id='E1'").fetchone() == ("employee",)
        assert conn.execute("select distinct request_id from leave_history").fetchall() == [(7,)]
        tables = {r[0] for r in conn.execute("select name from sqlite_master where type='table'")}
        assert {"idempotency_keys", "email_outbox"} <= tables
        cols = {r[1] for r in conn.execute("pragma table_info(audit_logs)")}
        assert "outcome" in cols


def test_models_and_migrations_have_no_drift(tmp_path, monkeypatch):
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    db_file = tmp_path / "drift.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    from hrms import config

    config.get_settings.cache_clear()
    try:
        cfg = Config(str(BACKEND_DIR / "alembic.ini"))
        cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
        command.upgrade(cfg, "head")
    finally:
        config.get_settings.cache_clear()
    engine = create_engine(f"sqlite:///{db_file.as_posix()}")
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), database.Base.metadata)
    engine.dispose()
    assert diff == []
