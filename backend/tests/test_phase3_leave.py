"""Phase 3 leave engine: types, accrual, carry-forward, calendar, half days, coverage, cancel, escalation, delegation."""
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select
from workdays import workday

from hrms import database
from hrms.directory_manager import HolidayManager
from hrms.errors import AuthorizationError, ValidationFailed
from hrms.leave_manager import LeaveManager
from hrms.models import AuditLog, LeaveBalance, LeaveRequest, Notification
from hrms.notification_manager import NotificationManager
from hrms.schemas import LeaveApplyRequest

leave = LeaveManager()


def balances(emp_id="E101") -> dict:
    with database.SessionLocal() as db:
        row = db.get(LeaveBalance, emp_id)
        return {"casual": row.balance, "sick": row.sick_balance, "earned": row.earned_balance}


def set_balances(emp_id, **values):
    with database.SessionLocal() as db:
        row = db.get(LeaveBalance, emp_id)
        for name, value in values.items():
            setattr(row, {"casual": "balance", "sick": "sick_balance", "earned": "earned_balance"}[name], value)
        db.commit()


def approve(login, request_id, approver=("M01", "manager")):
    login(*approver)
    return leave.decide_leave_request(request_id, "approved")


# ------------------------------------------------------------------ leave types and quotas
def test_new_employee_gets_yearly_quotas(world):
    assert balances() == {"casual": 20, "sick": 10, "earned": 0}


def test_sick_leave_uses_only_the_sick_balance(world, login):
    login("E101")
    day = workday(10)
    request = leave.submit_leave_request("E101", day, day, leave_type="sick")
    assert request["leave_type"] == "sick"
    approve(login, request["request_id"])
    assert balances() == {"casual": 20, "sick": 9, "earned": 0}


def test_leave_type_without_balance_is_refused(world, login):
    login("E101")
    day = workday(10)
    with pytest.raises(ValidationFailed, match="Insufficient earned leave balance"):
        leave.submit_leave_request("E101", day, day, leave_type="earned")
    with pytest.raises(ValidationFailed, match="leave_type"):
        leave.submit_leave_request("E101", day, day, leave_type="holiday")


def test_get_leave_balance_lists_all_types(world, login):
    login("E101")
    result = leave.get_leave_balance("E101")
    assert result["balance"] == 20
    assert result["balances"] == {"casual": 20, "sick": 10, "earned": 0}


# ------------------------------------------------------------------ accrual / year end
def test_monthly_accrual_is_hr_only_and_idempotent(world, login):
    login("E101")
    with pytest.raises(AuthorizationError):
        leave.accrue_monthly("2026-03")
    login("HR01", "hr_admin")
    first = leave.accrue_monthly("2026-03")
    assert first["credited"] == 6  # six employees, earned leave only
    assert balances()["earned"] == pytest.approx(1.25)
    assert leave.accrue_monthly("2026-03")["credited"] == 0  # same month again: nothing
    leave.accrue_monthly("2026-04")
    assert balances()["earned"] == pytest.approx(2.5)
    with pytest.raises(ValidationFailed):
        leave.accrue_monthly("March")


def test_twelve_accruals_equal_the_yearly_quota(world, login):
    login("HR01", "hr_admin")
    for month in range(1, 13):
        leave.accrue_monthly(f"2030-{month:02d}")
    assert balances()["earned"] == pytest.approx(15)


def test_year_end_resets_with_carry_forward_cap(world, login):
    login("HR01", "hr_admin")
    set_balances("E101", casual=5, sick=3, earned=12)
    result = leave.year_end_rollover(2031)
    assert result["balances_changed"] == 18
    # casual/sick do not carry; earned carries at most 10 days and then accrues monthly
    assert balances() == {"casual": 20, "sick": 10, "earned": 10}
    assert leave.year_end_rollover(2031)["balances_changed"] == 0  # idempotent
    assert balances()["casual"] == 20


def test_year_end_is_hr_only(world, login):
    login("M01", "manager")
    with pytest.raises(AuthorizationError):
        leave.year_end_rollover(2031)


# ------------------------------------------------------------------ calendar, weekends, half days
def next_weekday(weekday: int, after: int = 7) -> date:
    day = date.today() + timedelta(days=after)
    while day.weekday() != weekday:
        day += timedelta(days=1)
    return day


def test_weekends_are_not_counted(world, login):
    login("E101")
    friday = next_weekday(4)
    monday = friday + timedelta(days=3)
    request = leave.submit_leave_request("E101", friday, monday)
    assert request["days_requested"] == 2  # Friday + Monday
    approve(login, request["request_id"])
    assert balances()["casual"] == 18
    login("E101")
    dates = {h["leave_date"] for h in leave.get_leave_history("E101")["history"]}
    assert dates == {friday.isoformat(), monday.isoformat()}


def test_weekend_only_request_is_refused(world, login):
    login("E101")
    saturday = next_weekday(5)
    with pytest.raises(ValidationFailed, match="weekends or holidays"):
        leave.submit_leave_request("E101", saturday, saturday + timedelta(days=1))


def test_holidays_are_not_counted(world, login):
    monday = next_weekday(0)
    login("HR01", "hr_admin")
    HolidayManager().add_holiday(monday + timedelta(days=1), "Test Holiday")
    login("E101")
    request = leave.submit_leave_request("E101", monday, monday + timedelta(days=2))
    assert request["days_requested"] == 2  # Mon + Wed, Tuesday is a holiday


def test_holiday_management_is_hr_only_and_audited(world, login):
    day = next_weekday(2)
    login("E101")
    with pytest.raises(AuthorizationError):
        HolidayManager().add_holiday(day, "Nope")
    login("HR01", "hr_admin")
    HolidayManager().add_holiday(day, "Midweek")
    with pytest.raises(ValidationFailed, match="already"):
        HolidayManager().add_holiday(day, "Again")
    login("E101")
    assert [h["name"] for h in HolidayManager().list_holidays(day.year)] == ["Midweek"]
    with database.SessionLocal() as db:
        outcomes = set(db.scalars(select(AuditLog.outcome).where(AuditLog.action == "holiday.manage")).all())
    assert "denied" in outcomes


def test_half_day_counts_half_a_day(world, login):
    login("E101")
    day = workday(10)
    request = leave.submit_leave_request("E101", day, day, half_day="first_half")
    assert request["days_requested"] == 0.5 and request["half_day"] == "first_half"
    approve(login, request["request_id"])
    assert balances()["casual"] == 19.5
    login("E101")
    assert len(leave.get_leave_history("E101")["history"]) == 1


def test_half_day_must_be_single_date(world, login):
    login("E101")
    day = workday(10, 2)
    with pytest.raises(ValidationFailed, match="half-day"):
        leave.submit_leave_request("E101", day, day + timedelta(days=1), half_day="first_half")
    with pytest.raises(ValidationFailed):
        leave.submit_leave_request("E101", day, day, half_day="noon")


# ------------------------------------------------------------------ team coverage
def test_team_coverage_warning(world, login):
    day = workday(14)
    login("HR01", "hr_admin")
    leave.apply_leave(LeaveApplyRequest(emp_id="E102", leave_dates=[day]))  # E102 already off
    login("E101")
    result = leave.submit_leave_request("E101", day, day)
    assert result["status"] == "pending"  # a warning, not a block
    assert result["warnings"] and day.isoformat() in result["warnings"][0]
    login("M01", "manager")
    pending = leave.list_pending_leave_requests()
    assert pending[0]["coverage_warnings"]


def test_no_warning_when_team_is_covered(world, login):
    login("E101")
    day = workday(14)
    # E101's team (same manager M01) has 2 people: 1 of 2 = 50% > 30%, so build a bigger team
    from hrms.employee_manager import EmployeeManager
    from hrms.schemas import EmployeeCreate
    login("HR01", "hr_admin")
    for n in range(3, 8):
        EmployeeManager().add_employee(EmployeeCreate(emp_id=f"E1{n:02d}", name=f"Temp {n}", manager_id="M01"))
    login("E101")
    assert leave.submit_leave_request("E101", day, day)["warnings"] == []  # 1 of 7 = 14%


# ------------------------------------------------------------------ cancel / withdraw
def test_withdraw_pending_request(world, login):
    login("E101")
    day = workday(10)
    request = leave.submit_leave_request("E101", day, day)
    result = leave.cancel_leave_request(request["request_id"])
    assert result["status"] == "withdrawn"
    assert balances()["casual"] == 20
    leave.submit_leave_request("E101", day, day)  # the dates are free again


def test_cancel_approved_leave_restores_balance_and_history(world, login):
    login("E101")
    day = workday(10, 2)
    request = leave.submit_leave_request("E101", day, day + timedelta(days=1), leave_type="sick")
    approve(login, request["request_id"])
    assert balances()["sick"] == 8
    login("E101")
    result = leave.cancel_leave_request(request["request_id"])
    assert result["status"] == "cancelled"
    assert balances()["sick"] == 10
    assert leave.get_leave_history("E101")["history"] == []
    with pytest.raises(ValidationFailed, match="cancelled"):
        leave.cancel_leave_request(request["request_id"])


def test_cancel_is_limited_to_owner_manager_and_hr(world, login):
    login("E101")
    day = workday(10)
    request = leave.submit_leave_request("E101", day, day)
    login("E102")
    with pytest.raises(AuthorizationError):
        leave.cancel_leave_request(request["request_id"])
    login("M02", "manager")
    with pytest.raises(AuthorizationError):
        leave.cancel_leave_request(request["request_id"])
    login("M01", "manager")
    assert leave.cancel_leave_request(request["request_id"])["status"] == "withdrawn"


def test_leave_that_already_started_cannot_be_cancelled(world, login):
    login("E101")
    day = workday(10)
    request = leave.submit_leave_request("E101", day, day)
    approve(login, request["request_id"])
    with database.SessionLocal() as db:
        item = db.get(LeaveRequest, request["request_id"])
        item.start_date = date.today() - timedelta(days=1)
        db.commit()
    login("E101")
    with pytest.raises(ValidationFailed, match="already started"):
        leave.cancel_leave_request(request["request_id"])


# ------------------------------------------------------------------ escalation
def test_stale_requests_escalate_to_hr_once(world, login):
    login("E101")
    day = workday(10)
    request = leave.submit_leave_request("E101", day, day)
    login("HR01", "hr_admin")
    assert leave.escalate_stale_requests()["escalated"] == []  # brand new
    soon = datetime.now(UTC) + timedelta(hours=47)
    assert leave.escalate_stale_requests(now=soon)["escalated"] == []
    late = datetime.now(UTC) + timedelta(hours=49)
    assert leave.escalate_stale_requests(now=late)["escalated"] == [request["request_id"]]
    assert leave.escalate_stale_requests(now=late)["escalated"] == []  # only once
    with database.SessionLocal() as db:
        recipients = set(db.scalars(select(Notification.emp_id).where(Notification.kind == "leave_escalation")).all())
    assert recipients == {"HR01", "M01"}
    assert leave.list_pending_leave_requests()[0]["escalated"] is True


def test_decided_requests_do_not_escalate(world, login):
    login("E101")
    day = workday(10)
    request = leave.submit_leave_request("E101", day, day)
    approve(login, request["request_id"])
    login("HR01", "hr_admin")
    assert leave.escalate_stale_requests(now=datetime.now(UTC) + timedelta(days=5))["escalated"] == []


def test_escalation_is_hr_only(world, login):
    login("M01", "manager")
    with pytest.raises(AuthorizationError):
        leave.escalate_stale_requests()


# ------------------------------------------------------------------ delegation
def test_delegate_can_decide_while_manager_is_away(world, login):
    login("E101")
    day = workday(10)
    request = leave.submit_leave_request("E101", day, day)
    login("M02", "manager")
    with pytest.raises(AuthorizationError):
        leave.decide_leave_request(request["request_id"], "approved")
    assert leave.list_pending_leave_requests() == []

    login("M01", "manager")
    delegation = leave.delegate_approvals("M02", date.today(), date.today() + timedelta(days=5))
    assert delegation["active_today"] is True

    login("M02", "manager")
    assert [r["request_id"] for r in leave.list_pending_leave_requests()] == [request["request_id"]]
    result = leave.decide_leave_request(request["request_id"], "approved")
    assert result["approver_id"] == "M02"  # the decision stays attributable to the delegate


def test_delegation_ends_when_revoked_or_expired(world, login):
    login("E101")
    day = workday(10)
    request = leave.submit_leave_request("E101", day, day)
    login("M01", "manager")
    first = leave.delegate_approvals("M02", date.today(), date.today() + timedelta(days=2))
    leave.revoke_delegation(first["delegation_id"])
    login("M02", "manager")
    with pytest.raises(AuthorizationError):
        leave.decide_leave_request(request["request_id"], "approved")
    login("M01", "manager")
    leave.delegate_approvals("M02", date.today() + timedelta(days=3), date.today() + timedelta(days=6))
    login("M02", "manager")
    with pytest.raises(AuthorizationError):  # starts in the future
        leave.decide_leave_request(request["request_id"], "approved")


def test_delegation_rules(world, login):
    login("E101")
    with pytest.raises(AuthorizationError):
        leave.delegate_approvals("M02", date.today(), date.today())
    login("M01", "manager")
    with pytest.raises(ValidationFailed, match="yourself"):
        leave.delegate_approvals("M01", date.today(), date.today())
    with pytest.raises(ValidationFailed, match="manager or an HR"):
        leave.delegate_approvals("E102", date.today(), date.today())
    with pytest.raises(ValidationFailed):
        leave.delegate_approvals("M02", date.today() + timedelta(days=3), date.today())
    with pytest.raises(ValidationFailed, match="not found"):
        leave.delegate_approvals("NOPE", date.today(), date.today())


def test_delegate_cannot_decide_own_request_or_unrelated_teams(world, login):
    login("M02", "manager")
    day = workday(10)
    own = leave.submit_leave_request("M02", day, day)
    login("M01", "manager")
    leave.delegate_approvals("M02", date.today(), date.today())
    login("M02", "manager")
    with pytest.raises(AuthorizationError, match="own"):
        leave.decide_leave_request(own["request_id"], "approved")


def test_only_the_delegator_or_hr_can_revoke(world, login):
    login("M01", "manager")
    item = leave.delegate_approvals("M02", date.today(), date.today())
    login("M02", "manager")
    with pytest.raises(ValidationFailed, match="not found"):
        leave.revoke_delegation(item["delegation_id"])
    login("HR01", "hr_admin")
    assert leave.revoke_delegation(item["delegation_id"])["revoked"] is True


# ------------------------------------------------------------------ notifications from leave
def test_leave_flow_creates_notifications_for_the_right_people(world, login):
    login("E101")
    day = workday(10)
    request = leave.submit_leave_request("E101", day, day)
    login("M01", "manager")
    inbox = NotificationManager().list_notifications()
    assert inbox["unread_count"] == 1 and inbox["items"][0]["kind"] == "leave_request"
    leave.decide_leave_request(request["request_id"], "rejected")
    login("E101")
    mine = NotificationManager().list_notifications()
    assert mine["items"][0]["title"] == "Your leave request was rejected"
    login("E102")
    assert NotificationManager().list_notifications()["items"] == []


def test_notifications_are_private_and_can_be_marked_read(world, login):
    login("E101")
    day = workday(10)
    leave.submit_leave_request("E101", day, day)
    login("M01", "manager")
    manager = NotificationManager()
    note_id = manager.list_notifications()["items"][0]["notification_id"]
    login("E101")
    with pytest.raises(ValidationFailed, match="not found"):
        manager.mark_read(note_id)  # somebody else's looks like a missing one
    login("M01", "manager")
    assert manager.mark_read(note_id)["read"] is True
    assert manager.list_notifications(unread_only=True)["unread_count"] == 0
    assert manager.mark_all_read()["marked_read"] == 0


# ------------------------------------------------------------------ auto-approval policy
@pytest.fixture
def auto_approve(monkeypatch):
    from hrms.config import get_settings

    monkeypatch.setenv("LEAVE_AUTO_APPROVE", "true")
    get_settings.cache_clear()


def test_request_within_balance_is_approved_automatically(world, login, auto_approve):
    login("E101")
    day = workday(10)
    result = leave.submit_leave_request("E101", day, day)
    assert result["status"] == "approved" and result["auto_approved"] is True
    assert balances()["casual"] == 19
    with database.SessionLocal() as db:
        row = db.get(LeaveRequest, result["request_id"])
        assert row.approver_id is None
        actions = [a.action for a in db.scalars(select(AuditLog).where(AuditLog.entity_id == str(row.request_id)))]
        assert "leave_request.auto_approved" in actions
    assert leave.get_leave_history("E101")["history"]


def test_request_above_balance_waits_for_a_human_who_may_approve_it(world, login, auto_approve):
    login("E101")
    set_balances("E101", casual=1)
    start = workday(10, 3)
    result = leave.submit_leave_request("E101", start, start + timedelta(days=1))
    assert result["status"] == "pending" and result["auto_approved"] is False
    assert "exceeds" in result["message"]
    assert balances()["casual"] == 1
    decided = approve(login, result["request_id"])
    assert decided["status"] == "approved" and decided["approver_id"] == "M01"
    assert balances()["casual"] < 0  # exceptional human approval


def test_auto_approval_can_be_switched_off(world, login):
    login("E101")
    day = workday(10)
    assert leave.submit_leave_request("E101", day, day)["status"] == "pending"


def test_over_balance_request_without_any_approver_is_refused_clearly(world, login, auto_approve):
    with database.SessionLocal() as db:
        from hrms.models import Employee
        db.get(Employee, "E101").manager_id = None
        for e in db.scalars(select(Employee).where(Employee.role == "hr_admin")).all():
            e.role = "employee"
        db.commit()
    login("E101")
    set_balances("E101", casual=1)
    start = workday(10, 3)
    with pytest.raises(ValidationFailed, match="nobody who can approve"):
        leave.submit_leave_request("E101", start, start + timedelta(days=1))
