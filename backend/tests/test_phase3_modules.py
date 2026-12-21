"""Phase 3: departments/profiles, tickets (priority, SLA, history), meetings (slots), reports, jobs."""
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select
from workdays import workday

from hrms import database
from hrms.directory_manager import DepartmentManager, HolidayManager
from hrms.employee_manager import EmployeeManager
from hrms.errors import AuthorizationError, ValidationFailed
from hrms.jobs import ReminderManager, build_scheduler, job_accrual, job_escalation
from hrms.leave_manager import LeaveManager
from hrms.meeting_manager import MeetingManager
from hrms.models import AuditLog, Employee, LeaveRequest, Notification, Ticket
from hrms.notification_manager import NotificationManager
from hrms.report_manager import ReportManager
from hrms.schemas import EmployeeCreate, LeaveApplyRequest, MeetingBase, TicketCreate, TicketStatusUpdate
from hrms.ticket_manager import SLA_HOURS, TicketManager

employees = EmployeeManager()
tickets = TicketManager()
meetings = MeetingManager()


# ------------------------------------------------------------------ departments and profiles
def test_department_and_profile_fields(world, login):
    login("HR01", "hr_admin")
    DepartmentManager().create_department("Engineering", head_id="M01")
    with pytest.raises(ValidationFailed, match="already exists"):
        DepartmentManager().create_department("engineering")
    created = employees.add_employee(EmployeeCreate(
        emp_id="E300", name="Nia Park", manager_id="M01", title="Engineer", department="Engineering",
        location="Pune", timezone="Asia/Kolkata"))
    assert (created["title"], created["department"], created["location"]) == ("Engineer", "Engineering", "Pune")
    assert created["status"] == "active" and created["timezone"] == "Asia/Kolkata"
    assert DepartmentManager().list_departments() == [
        {"dept_id": 1, "name": "Engineering", "head_id": "M01", "headcount": 1}]


def test_unknown_department_and_timezone_are_rejected(world, login):
    login("HR01", "hr_admin")
    with pytest.raises(ValidationFailed, match="does not exist"):
        employees.add_employee(EmployeeCreate(emp_id="E301", name="X Y", department="Nowhere"))
    with pytest.raises(ValueError, match="timezone"):
        EmployeeCreate(emp_id="E302", name="X Y", timezone="Mars/Base")


def test_profile_update_is_hr_only_and_audited(world, login):
    login("HR01", "hr_admin")
    DepartmentManager().create_department("Sales")
    updated = employees.update_employee_profile("E101", title="Lead", department="Sales", location="Remote")
    assert updated["department"] == "Sales" and updated["title"] == "Lead"
    login("M01", "manager")
    with pytest.raises(AuthorizationError):
        employees.update_employee_profile("E101", title="Boss")
    login("E101")
    with pytest.raises(AuthorizationError):
        employees.update_employee_profile("E101", title="CEO")
    with database.SessionLocal() as db:
        actions = set(db.scalars(select(AuditLog.action).where(AuditLog.outcome == "denied")).all())
    assert "employee.update" in actions


def test_profile_update_prevents_reporting_loops_and_empty_updates(world, login):
    login("HR01", "hr_admin")
    with pytest.raises(ValidationFailed, match="report to themselves"):
        employees.update_employee_profile("M01", manager_id="E101")  # E101 reports to M01
    with pytest.raises(ValidationFailed, match="Nothing to update"):
        employees.update_employee_profile("E101")
    with pytest.raises(ValidationFailed):
        employees.update_employee_profile("E101", status="fired")


def test_list_employees_filters_by_department_and_status(world, login):
    login("HR01", "hr_admin")
    DepartmentManager().create_department("Ops")
    employees.update_employee_profile("E101", department="Ops")
    employees.update_employee_profile("E102", status="inactive")
    login("E101")
    assert [e["emp_id"] for e in employees.list_employees(department="ops")] == ["E101"]
    assert [e["emp_id"] for e in employees.list_employees(status="inactive")] == ["E102"]


# ------------------------------------------------------------------ tickets
def ticket_id(text: str) -> str:
    return text.split()[1]


def test_ticket_priority_sets_sla_due_time(world, login):
    login("E101")
    for priority, hours in SLA_HOURS.items():
        tid = ticket_id(tickets.create_ticket(TicketCreate(emp_id="E101", item="Laptop", reason="x", priority=priority)))
        row = next(t for t in tickets.list_tickets() if t["ticket_id"] == tid)
        due = datetime.fromisoformat(row["due_at"])
        created = datetime.fromisoformat(row["created_at"])
        assert due - created == timedelta(hours=hours)
        assert row["priority"] == priority and row["sla_state"] == "on_track"
    with pytest.raises(ValueError):
        TicketCreate(emp_id="E101", item="Laptop", reason="x", priority="asap")


def test_ticket_status_history_and_resolution(world, login):
    login("E101")
    tid = ticket_id(tickets.create_ticket(TicketCreate(emp_id="E101", item="Mouse", reason="broken")))
    login("HR01", "hr_admin")
    tickets.update_ticket_status(TicketStatusUpdate(status="In Progress", note="Looking"), tid)
    tickets.update_ticket_status(TicketStatusUpdate(status="Closed", note="Delivered"), tid)
    history = tickets.get_ticket_history(tid)
    assert [(h["from_status"], h["to_status"]) for h in history] == [
        (None, "Open"), ("Open", "In Progress"), ("In Progress", "Closed")]
    assert history[-1]["note"] == "Delivered" and history[-1]["changed_by"] == "HR01"
    assert tickets.list_tickets()[0]["sla_state"] == "met"
    login("E102")
    with pytest.raises(AuthorizationError):
        tickets.get_ticket_history(tid)  # not E102's ticket


def test_ticket_sla_breach_is_detected(world, login):
    login("E101")
    tid = ticket_id(tickets.create_ticket(TicketCreate(emp_id="E101", item="Chair", reason="x", priority="urgent")))
    with database.SessionLocal() as db:
        db.get(Ticket, tid).due_at = datetime.now(UTC) - timedelta(hours=1)
        db.commit()
    assert tickets.list_tickets()[0]["sla_state"] == "breached"


def test_assign_ticket_is_hr_only_and_notifies(world, login):
    login("E101")
    tid = ticket_id(tickets.create_ticket(TicketCreate(emp_id="E101", item="Laptop", reason="x")))
    with pytest.raises(AuthorizationError):
        tickets.assign_ticket(tid, "E102")
    login("HR01", "hr_admin")
    assert tickets.assign_ticket(tid, "M02")["assignee_id"] == "M02"
    with pytest.raises(ValidationFailed, match="not found"):
        tickets.assign_ticket(tid, "NOPE")
    login("M02", "manager")
    assert NotificationManager().list_notifications()["items"][0]["title"] == f"Ticket {tid} assigned to you"


# ------------------------------------------------------------------ meetings
def future_workday_at(hour: int, minute: int = 0, offset: int = 5) -> datetime:
    return datetime.combine(workday(offset), datetime.min.time()).replace(hour=hour, minute=minute)


def test_overlapping_meetings_are_refused(world, login):
    login("HR01", "hr_admin")
    start = future_workday_at(10)
    meetings.schedule_meeting(MeetingBase(emp_id="E101", meeting_dt=start, topic="A", duration_minutes=60))
    with pytest.raises(ValidationFailed, match="already have a meeting"):
        meetings.schedule_meeting(MeetingBase(
            emp_id="E101", attendee_ids=["E102"], meeting_dt=start + timedelta(minutes=30), topic="B"))
    meetings.schedule_meeting(MeetingBase(emp_id="E101", meeting_dt=start + timedelta(minutes=60), topic="C"))


def test_meeting_attendees_are_notified(world, login):
    login("M01", "manager")
    meetings.schedule_meeting(MeetingBase(
        emp_id="M01", attendee_ids=["E101"], meeting_dt=future_workday_at(11), topic="Sync"))
    login("E101")
    assert NotificationManager().list_notifications()["items"][0]["title"] == "Meeting: Sync"


def test_free_slots_respect_working_hours_busy_time_and_weekends(world, login):
    login("E101")
    day = workday(5)
    busy_at = datetime.combine(day, datetime.min.time()).replace(hour=9)
    login("HR01", "hr_admin")
    meetings.schedule_meeting(MeetingBase(emp_id="E102", meeting_dt=busy_at, topic="Busy", duration_minutes=60))
    result = meetings.find_free_slots(["E101", "E102"], day, day, duration_minutes=30, max_slots=100)
    starts = [datetime.fromisoformat(s["start_utc"]) for s in result["slots"]]
    assert starts[0].hour == 10 and starts[0].minute == 0  # 9:00-10:00 is taken
    assert all(10 <= s.hour < 18 for s in starts)
    assert starts[-1] + timedelta(minutes=30) <= starts[-1].replace(hour=18, minute=0)
    saturday = day + timedelta(days=(5 - day.weekday()) % 7 or 7)
    assert meetings.find_free_slots(["E101"], saturday, saturday)["slots"] == []


def test_free_slots_skip_leave_days_and_holidays(world, login):
    day = workday(5)
    login("HR01", "hr_admin")
    LeaveManager().apply_leave(LeaveApplyRequest(emp_id="E101", leave_dates=[day]))
    HolidayManager().add_holiday(day + timedelta(days=7), "Closed")
    result = meetings.find_free_slots(["E101"], day, day)
    assert result["slots"] == []
    assert meetings.find_free_slots(["E101"], day + timedelta(days=7), day + timedelta(days=7))["slots"] == []


def test_free_slots_across_timezones(world, login):
    login("HR01", "hr_admin")
    employees.update_employee_profile("E101", timezone="Asia/Kolkata")      # 03:30-12:30 UTC
    employees.update_employee_profile("E102", timezone="America/New_York")  # 13:00/14:00-22:00/23:00 UTC
    day = workday(20)
    assert meetings.find_free_slots(["E101", "E102"], day, day)["slots"] == []  # no common working time
    employees.update_employee_profile("E102", timezone="Europe/London")  # 08:00/09:00-17:00/18:00 UTC
    result = meetings.find_free_slots(["E101", "E102"], day, day, display_timezone="Asia/Kolkata", max_slots=50)
    assert result["slots"], "India and UK working hours overlap"
    first = datetime.fromisoformat(result["slots"][0]["start_local"])
    assert first.utcoffset() == timedelta(hours=5, minutes=30)
    assert first.hour >= 9  # displayed in the requested timezone, inside the Indian working day


def test_free_slots_validation(world, login):
    login("E101")
    day = workday(5)
    with pytest.raises(ValidationFailed, match="not found"):
        meetings.find_free_slots(["NOPE"], day, day)
    with pytest.raises(ValidationFailed, match="to_date"):
        meetings.find_free_slots(["E101"], day, day - timedelta(days=1))
    with pytest.raises(ValidationFailed, match="31 days"):
        meetings.find_free_slots(["E101"], day, day + timedelta(days=60))
    with pytest.raises(ValidationFailed, match="timezone"):
        meetings.find_free_slots(["E101"], day, day, display_timezone="Mars/Base")


# ------------------------------------------------------------------ reports
def test_reports(world, login):
    login("HR01", "hr_admin")
    DepartmentManager().create_department("Eng")
    employees.update_employee_profile("E101", department="Eng")
    employees.update_employee_profile("E102", department="Eng")
    day = workday(10)
    LeaveManager().apply_leave(LeaveApplyRequest(emp_id="E101", leave_dates=[day]))
    tid = ticket_id(tickets.create_ticket(TicketCreate(emp_id="E101", item="Laptop", reason="x", priority="high")))
    tickets.update_ticket_status(TicketStatusUpdate(status="Closed"), tid)
    tickets.create_ticket(TicketCreate(emp_id="E102", item="Mouse", reason="x"))

    reports = ReportManager()
    headcount = reports.headcount_by_department()
    assert headcount["total"] == 6
    assert {"department": "Eng", "headcount": 2} in headcount["departments"]
    assert {"department": "Unassigned", "headcount": 4} in headcount["departments"]

    util = reports.leave_utilisation(day.year)
    casual = next(r for r in util["by_type"] if r["leave_type"] == "casual")
    assert casual["used_days"] == 1 and casual["entitled_days"] == 120
    assert util["by_department"] == [{"department": "Eng", "used_days": 1.0}]

    sla = reports.ticket_sla()["summary"]
    assert (sla["total"], sla["open"], sla["closed"], sla["met"]) == (2, 1, 1, 1)
    assert sla["sla_compliance_pct"] == 100.0


def test_manager_report_is_limited_to_the_team_and_employees_are_denied(world, login):
    login("M01", "manager")
    assert ReportManager().headcount_by_department()["total"] == 3  # M01 + E101 + E102
    login("E101")
    with pytest.raises(AuthorizationError):
        ReportManager().ticket_sla()


# ------------------------------------------------------------------ jobs
def test_scheduler_registers_all_jobs_without_starting():
    scheduler = build_scheduler()
    assert {job.id for job in scheduler.get_jobs()} == {"year_end", "accrual", "escalation", "reminders"}
    assert not scheduler.running


def test_jobs_run_as_system_user(world):
    job_accrual()
    job_escalation()
    with database.SessionLocal() as db:
        actors = set(db.scalars(select(AuditLog.actor_id).where(AuditLog.action.like("leave%"))).all())
        assert db.get(Employee, "E101").leave_balance.earned_balance == pytest.approx(1.25)
    assert actors == {"SYSTEM"}


def test_reminders_are_created_once(world, login):
    tomorrow = date.today() + timedelta(days=1)
    login("HR01", "hr_admin")
    with database.SessionLocal() as db:
        from hrms.models import LeaveHistory
        db.add(LeaveRequest(emp_id="E101", start_date=tomorrow, end_date=tomorrow, days_requested=1,
                            status="approved"))
        db.flush()
        db.add(LeaveHistory(emp_id="E101", leave_date=tomorrow, request_id=1))
        db.commit()
    login("E102")
    tid = ticket_id(tickets.create_ticket(TicketCreate(emp_id="E102", item="Laptop", reason="x", priority="urgent")))
    with database.SessionLocal() as db:
        db.get(Ticket, tid).due_at = datetime.now(UTC) - timedelta(hours=1)
        db.commit()
    login("HR01", "hr_admin")
    first = ReminderManager().send_reminders()
    assert first["leave"] == 1 and first["tickets"] == 1
    assert ReminderManager().send_reminders() == {"leave": 0, "approvals": 0, "tickets": 0}
    with database.SessionLocal() as db:
        titles = db.scalars(select(Notification.title).where(Notification.kind == "reminder")).all()
    assert any("on leave tomorrow" in t for t in titles) and any("breached" in t for t in titles)
    login("E101")
    with pytest.raises(AuthorizationError):
        ReminderManager().send_reminders()
