"""Reports: headcount by department, leave utilisation, ticket SLA.

HR sees the whole company; a manager sees only their own team (themselves + direct reports).
"""
from datetime import UTC, date, datetime

from sqlalchemy import select

from hrms import database
from hrms.errors import ValidationFailed
from hrms.guard import Action, guarded, visible_employee_ids
from hrms.leave_policy import LeaveType, yearly_quota
from hrms.models import Department, Employee, LeaveRequest, Ticket
from hrms.ticket_manager import CLOSED_STATUSES, SLA_HOURS, _aware, sla_state


def _pct(part: float, whole: float) -> float:
    return round(100 * part / whole, 1) if whole else 0.0


class ReportManager:
    """Read-only aggregate reports."""

    def headcount_by_department(self) -> dict:
        """Active employees per department (plus an ``Unassigned`` group)."""
        with guarded(Action.REPORT_READ, "report", "headcount") as g:
            g.check()
            with database.SessionLocal() as db:
                visible = visible_employee_ids(db, g.actor)
                statement = select(Employee).where(Employee.status != "inactive")
                if visible is not None:
                    statement = statement.where(Employee.emp_id.in_(visible))
                counts: dict[str, int] = {}
                for employee in db.scalars(statement).unique().all():
                    name = employee.department.name if employee.department else "Unassigned"
                    counts[name] = counts.get(name, 0) + 1
                empty = {} if visible is not None else {
                    d.name: 0 for d in db.scalars(select(Department)).all() if d.name not in counts}
                rows = [{"department": k, "headcount": v} for k, v in sorted({**counts, **empty}.items())]
                return {"total": sum(counts.values()), "departments": rows}

    def leave_utilisation(self, year: int | None = None) -> dict:
        """Approved leave days used vs. yearly entitlement, per leave type and per department."""
        with guarded(Action.REPORT_READ, "report", "leave_utilisation") as g:
            g.check()
            year = year or date.today().year
            if not 2000 <= year <= 2100:
                raise ValidationFailed("Year must be between 2000 and 2100.")
            with database.SessionLocal() as db:
                visible = visible_employee_ids(db, g.actor)
                statement = select(Employee).where(Employee.status != "inactive")
                if visible is not None:
                    statement = statement.where(Employee.emp_id.in_(visible))
                people = {e.emp_id: e for e in db.scalars(statement).unique().all()}
                requests = db.scalars(select(LeaveRequest).where(
                    LeaveRequest.status == "approved", LeaveRequest.emp_id.in_(people),
                    LeaveRequest.start_date.between(date(year, 1, 1), date(year, 12, 31)))).all()

                used = {t.value: 0.0 for t in LeaveType}
                by_dept: dict[str, float] = {}
                for r in requests:
                    used[r.leave_type] = used.get(r.leave_type, 0.0) + r.days_requested
                    dept = people[r.emp_id].department.name if people[r.emp_id].department else "Unassigned"
                    by_dept[dept] = by_dept.get(dept, 0.0) + r.days_requested
                by_type = [{
                    "leave_type": t.value, "used_days": used[t.value],
                    "entitled_days": yearly_quota(t) * len(people),
                    "utilisation_pct": _pct(used[t.value], yearly_quota(t) * len(people)),
                } for t in LeaveType]
                return {"year": year, "employees": len(people), "by_type": by_type,
                        "by_department": [{"department": k, "used_days": v} for k, v in sorted(by_dept.items())]}

    def ticket_sla(self) -> dict:
        """Ticket counts and SLA compliance (met / missed / currently breached), by priority."""
        with guarded(Action.REPORT_READ, "report", "ticket_sla") as g:
            g.check()
            now = datetime.now(UTC)
            with database.SessionLocal() as db:
                visible = visible_employee_ids(db, g.actor)
                statement = select(Ticket)
                if visible is not None:
                    statement = statement.where(Ticket.emp_id.in_(visible))
                tickets = db.scalars(statement).all()

            summary = {"total": len(tickets), "open": 0, "closed": 0, "breached_open": 0, "met": 0, "missed": 0}
            by_priority = {p: {"total": 0, "met": 0, "missed": 0, "breached_open": 0} for p in SLA_HOURS}
            hours = []
            for t in tickets:
                state = sla_state(t, now)
                bucket = by_priority.setdefault(t.priority, {"total": 0, "met": 0, "missed": 0, "breached_open": 0})
                bucket["total"] += 1
                if t.status in CLOSED_STATUSES:
                    summary["closed"] += 1
                    if t.resolved_at:
                        hours.append((_aware(t.resolved_at) - _aware(t.created_at)).total_seconds() / 3600)
                else:
                    summary["open"] += 1
                if state == "met":
                    summary["met"] += 1
                    bucket["met"] += 1
                elif state == "missed":
                    summary["missed"] += 1
                    bucket["missed"] += 1
                elif state == "breached":
                    summary["breached_open"] += 1
                    bucket["breached_open"] += 1
            judged = summary["met"] + summary["missed"] + summary["breached_open"]
            summary["sla_compliance_pct"] = _pct(summary["met"], judged)
            summary["avg_resolution_hours"] = round(sum(hours) / len(hours), 1) if hours else None
            return {"summary": summary, "by_priority": [{"priority": p, **v} for p, v in by_priority.items()]}
