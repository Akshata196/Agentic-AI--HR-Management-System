"""Deterministic workflows (onboarding, offboarding) as persisted state machines.

Each run is a list of steps. A step moves ``pending -> running -> completed`` (or ``skipped``). A step that
raises an unexpected (technical) error is retried; a business error (``HRMSError``) fails at once. When a
step finally fails, the steps that already ran are *compensated* in reverse order and the run ends as
``failed`` - nothing is left half-done. Every attempt is stored (status, attempts, error, result), so the UI
can show the progress. There is no LLM in here: the AI only starts a run and reports its result.

Steps call the normal services (guard, validation and audit apply) with idempotency keys derived from the
run, so a retried step never creates a duplicate.
"""
import json
import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from hrms import database
from hrms.audit import add_audit, log_event
from hrms.context import get_current_user
from hrms.email_service import EmailService
from hrms.employee_manager import EmployeeManager
from hrms.errors import HRMSError, ValidationFailed, validate_model
from hrms.guard import Action, guarded, visible_employee_ids
from hrms.leave_manager import LeaveManager
from hrms.meeting_manager import MeetingManager
from hrms.models import LeaveRequest, WorkflowRun, WorkflowStep
from hrms.notification_manager import notify
from hrms.schemas import (
    MeetingBase,
    MeetingCancelRequest,
    OffboardingRequest,
    OnboardingRequest,
    TicketCreate,
    TicketStatusUpdate,
)
from hrms.ticket_manager import TicketManager

logger = logging.getLogger("atliq.workflow")

EXIT_CHECKLIST = [
    "Collect laptop, access card and other company assets",
    "Confirm all asset-return tickets are closed",
    "Hand over open work to the manager",
    "Settle final leave balance and payroll with HR",
    "Remove from mailing lists and shared drives",
    "Conduct the exit interview",
]


@dataclass
class StepDef:
    """One workflow step: ``run`` does it, ``compensate`` (optional) undoes it."""

    name: str
    run: Callable[[dict], dict | None]
    compensate: Callable[[dict], None] | None = None
    retries: int = 2
    description: str = ""


@dataclass
class Workflow:
    kind: str
    subject_emp_id: str
    input: dict[str, Any]
    build: Callable[[int, dict], list[StepDef]]
    ctx: dict[str, Any] = field(default_factory=dict)


def _step_to_dict(step: WorkflowStep) -> dict:
    return {
        "seq": step.seq, "name": step.name, "status": step.status, "attempts": step.attempts,
        "last_error": step.last_error, "result": json.loads(step.result_json or "{}"),
        "started_at": step.started_at.isoformat() if step.started_at else None,
        "finished_at": step.finished_at.isoformat() if step.finished_at else None,
    }


def _run_to_dict(run: WorkflowRun, with_steps: bool = True) -> dict:
    data = {
        "run_id": run.run_id, "kind": run.kind, "subject_emp_id": run.subject_emp_id, "status": run.status,
        "started_by": run.started_by, "error": run.error,
        "created_at": run.created_at.isoformat() if run.created_at else None,
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
    }
    if with_steps:
        data["steps"] = [_step_to_dict(s) for s in run.steps]
    return data


class WorkflowManager:
    """Start and inspect onboarding / offboarding runs."""

    def __init__(self, sleep: Callable[[float], None] = time.sleep, retry_delay: float = 0.5):
        self._sleep = sleep
        self._retry_delay = retry_delay
        self.employees = EmployeeManager()
        self.tickets = TicketManager()
        self.meetings = MeetingManager()
        self.leave = LeaveManager()
        self.email = EmailService()

    # ------------------------------------------------------------------ public API
    def start_onboarding(self, request: OnboardingRequest | dict) -> dict:
        """Onboard a new hire: add employee -> welcome e-mail -> manager e-mail -> tickets -> intro meeting."""
        with guarded(Action.WORKFLOW_START, "workflow", "onboarding") as g:
            g.check()
            data = request if isinstance(request, OnboardingRequest) else validate_model(OnboardingRequest, **request)
            workflow = Workflow("onboarding", data.employee.emp_id, data.model_dump(mode="json"),
                                lambda run_id, ctx: self._onboarding_steps(run_id, ctx, data))
            return self._execute(g, workflow)

    def start_offboarding(self, request: OffboardingRequest | dict) -> dict:
        """Offboard an employee: asset-return tickets, leave clean-up, hand over reports, revoke access, checklist."""
        with guarded(Action.WORKFLOW_START, "workflow", "offboarding") as g:
            g.check()
            data = request if isinstance(request, OffboardingRequest) else validate_model(OffboardingRequest, **request)
            workflow = Workflow("offboarding", data.emp_id, data.model_dump(mode="json"),
                                lambda run_id, ctx: self._offboarding_steps(run_id, ctx, data))
            return self._execute(g, workflow)

    def get_workflow(self, run_id: int) -> dict:
        """One run with all steps (HR; managers for their own team)."""
        with guarded(Action.WORKFLOW_READ, "workflow", str(run_id)) as g:
            g.check()
            with database.SessionLocal() as db:
                run = db.get(WorkflowRun, run_id)
                visible = visible_employee_ids(db, g.actor)
                if run is None or (visible is not None and run.subject_emp_id not in visible):
                    raise ValidationFailed(f"Workflow run {run_id} not found.")
                return _run_to_dict(run)

    def list_workflows(self, kind: str | None = None, emp_id: str | None = None, limit: int = 50) -> list[dict]:
        """Recent runs, newest first (HR: all; managers: their team)."""
        with guarded(Action.WORKFLOW_READ, "workflow", "*") as g:
            g.check()
            if not 1 <= limit <= 200:
                raise ValidationFailed("Limit must be between 1 and 200.")
            with database.SessionLocal() as db:
                statement = select(WorkflowRun).order_by(WorkflowRun.run_id.desc()).limit(limit)
                if kind:
                    statement = statement.where(WorkflowRun.kind == kind)
                if emp_id:
                    statement = statement.where(WorkflowRun.subject_emp_id == emp_id)
                visible = visible_employee_ids(db, g.actor)
                if visible is not None:
                    statement = statement.where(WorkflowRun.subject_emp_id.in_(visible))
                return [_run_to_dict(r) for r in db.scalars(statement).all()]

    # ------------------------------------------------------------------ engine
    def _execute(self, g, workflow: Workflow) -> dict:
        with database.SessionLocal() as db:
            run = WorkflowRun(kind=workflow.kind, subject_emp_id=workflow.subject_emp_id, status="running",
                              started_by=g.actor.emp_id, input_json=json.dumps(workflow.input, default=str))
            db.add(run)
            db.flush()
            run_id = run.run_id
            steps = workflow.build(run_id, workflow.ctx)
            db.add_all(WorkflowStep(run_id=run_id, seq=i, name=s.name, status="pending")
                       for i, s in enumerate(steps, 1))
            db.commit()
        g.entity_id = str(run_id)

        failure: tuple[int, StepDef, Exception] | None = None
        for seq, step in enumerate(steps, 1):
            error = self._run_step(run_id, seq, step, workflow.ctx)
            if error is not None:
                failure = (seq, step, error)
                break

        if failure is None:
            self._finish(run_id, "completed", None, g, workflow)
        else:
            seq, step, error = failure
            self._compensate(run_id, steps, seq, workflow.ctx)
            self._finish(run_id, "failed", f"Step '{step.name}' failed: {error}", g, workflow)
        with database.SessionLocal() as db:
            return _run_to_dict(db.get(WorkflowRun, run_id))

    def _update_step(self, run_id: int, seq: int, **values) -> None:
        with database.SessionLocal() as db:
            step = db.scalar(select(WorkflowStep).where(WorkflowStep.run_id == run_id, WorkflowStep.seq == seq))
            for key, value in values.items():
                setattr(step, key, value)
            db.commit()

    def _run_step(self, run_id: int, seq: int, step: StepDef, ctx: dict) -> Exception | None:
        """Run one step with retries. Returns the final error, or ``None`` on success/skip."""
        attempts = 0
        while True:
            attempts += 1
            self._update_step(run_id, seq, status="running", attempts=attempts, started_at=datetime.now(UTC))
            try:
                result = step.run(ctx) or {}
            except HRMSError as exc:  # business rule: retrying cannot help
                self._update_step(run_id, seq, status="failed", last_error=str(exc), finished_at=datetime.now(UTC))
                return exc
            except Exception as exc:  # technical, maybe temporary
                logger.warning("workflow %s step %s attempt %s failed: %s", run_id, step.name, attempts, exc)
                if attempts > step.retries:
                    self._update_step(run_id, seq, status="failed", last_error=str(exc)[:500],
                                      finished_at=datetime.now(UTC))
                    return exc
                self._update_step(run_id, seq, last_error=str(exc)[:500])
                self._sleep(self._retry_delay * attempts)
                continue
            status = "skipped" if "skipped" in result else "completed"
            self._update_step(run_id, seq, status=status, result_json=json.dumps(result, default=str),
                              last_error=None, finished_at=datetime.now(UTC))
            return None

    def _compensate(self, run_id: int, steps: list[StepDef], failed_seq: int, ctx: dict) -> None:
        """Undo finished steps (and the partly done failed step), newest first; the rest is skipped."""
        for seq in range(len(steps), 0, -1):
            step = steps[seq - 1]
            if seq > failed_seq:
                self._update_step(run_id, seq, status="skipped", result_json='{"skipped": "an earlier step failed"}')
                continue
            with database.SessionLocal() as db:
                status = db.scalar(select(WorkflowStep.status).where(
                    WorkflowStep.run_id == run_id, WorkflowStep.seq == seq))
            if status not in ("completed", "failed") or step.compensate is None:
                continue
            try:
                step.compensate(ctx)
                if status == "completed":  # the failed step keeps "failed" (and its error) after clean-up
                    self._update_step(run_id, seq, status="compensated", finished_at=datetime.now(UTC))
            except Exception as exc:
                logger.exception("compensation of step %s failed", step.name)
                self._update_step(run_id, seq, status="compensation_failed", last_error=str(exc)[:500])

    def _finish(self, run_id: int, status: str, error: str | None, g, workflow: Workflow) -> None:
        with database.SessionLocal() as db:
            run = db.get(WorkflowRun, run_id)
            if status == "failed" and any(s.status == "compensation_failed" for s in run.steps):
                error = (error or "") + " (some undo steps failed: manual clean-up needed)"
            run.status, run.error, run.finished_at = status, error, datetime.now(UTC)
            add_audit(db, action=f"workflow.{workflow.kind}.{status}", actor_id=g.actor.emp_id,
                      entity_type="workflow", entity_id=str(run_id),
                      details={"subject": workflow.subject_emp_id, "error": error},
                      outcome="success" if status == "completed" else "failed")
            title = f"{workflow.kind.title()} of {workflow.subject_emp_id} {status}"
            notify(db, [g.actor.emp_id], "workflow", title, error or "All steps finished.", f"/workflows/{run_id}")
            db.commit()
        if status == "failed":
            log_event(action=f"workflow.{workflow.kind}", actor_id=g.actor.emp_id, entity_type="workflow",
                      entity_id=str(run_id), outcome="failed", details={"error": error})

    # ------------------------------------------------------------------ onboarding steps
    def _onboarding_steps(self, run_id: int, ctx: dict, data: OnboardingRequest) -> list[StepDef]:
        emp = data.employee
        key = f"wf{run_id}"

        def add_employee(_ctx):
            result = self.employees.add_employee(emp, idempotency_key=f"{key}-employee")
            _ctx["employee_created"] = True  # only now is there something of ours to undo
            return {"emp_id": result["emp_id"]}

        def undo_employee(_ctx):  # keep the record for the audit trail, but lock it
            if _ctx.get("employee_created"):
                self.employees.update_employee_profile(emp.emp_id, status="inactive")

        def welcome_email(_ctx):
            if not emp.email:
                return {"skipped": "employee has no e-mail address"}
            sent = self.email.send_email(
                [emp.email], "Welcome to AtliQ",
                f"Hi {emp.name},\n\nWelcome to the team! Your onboarding is being prepared: equipment "
                f"tickets are being raised and your manager will introduce you to the team.\n\nHR Team",
                idempotency_key=f"{key}-welcome")
            return {"outbox_id": sent["outbox_id"]}

        def manager_email(_ctx):
            if not emp.manager_id:
                return {"skipped": "no manager"}
            manager = self.employees.get_employee_details(emp.manager_id)
            with database.SessionLocal() as db:
                notify(db, [emp.manager_id], "onboarding", f"{emp.name} joins your team",
                       "Please plan their first week.", f"/employees/{emp.emp_id}")
                db.commit()
            if not manager.get("email"):
                return {"notified": emp.manager_id, "email": "manager has no e-mail address"}
            sent = self.email.send_email(
                [manager["email"]], f"New team member: {emp.name}",
                f"Hi {manager['name']},\n\n{emp.name} ({emp.emp_id}) joins your team. Please prepare their "
                f"first week.\n\nHR Team", idempotency_key=f"{key}-manager")
            return {"outbox_id": sent["outbox_id"]}

        def create_tickets(_ctx):
            ids = []
            for n, item in enumerate(data.equipment, 1):
                text = self.tickets.create_ticket(
                    TicketCreate(emp_id=emp.emp_id, item=item, reason="New hire setup", priority="high"),
                    idempotency_key=f"{key}-ticket-{n}")
                ticket_id = re.search(r"T\d+", text).group(0)
                ids.append(ticket_id)
                _ctx["tickets"] = list(ids)
            return {"tickets": ids}

        def close_tickets(_ctx):
            for ticket_id in _ctx.get("tickets", []):
                self.tickets.update_ticket_status(
                    TicketStatusUpdate(status="Rejected", note="Onboarding rolled back"), ticket_id)

        def intro_meeting(_ctx):
            if data.intro_meeting_at is None or not emp.manager_id:
                return {"skipped": "no intro meeting requested or no manager"}
            text = self.meetings.schedule_meeting(
                MeetingBase(emp_id=emp.manager_id, attendee_ids=[emp.emp_id], meeting_dt=data.intro_meeting_at,
                            topic=f"Intro: {emp.name}"),
                idempotency_key=f"{key}-meeting")
            _ctx["meeting"] = {"organiser": emp.manager_id, "at": data.intro_meeting_at}
            return {"meeting": text}

        def cancel_meeting(_ctx):
            if "meeting" in _ctx:
                self.meetings.cancel_meeting(MeetingCancelRequest(
                    emp_id=_ctx["meeting"]["organiser"], meeting_dt=_ctx["meeting"]["at"],
                    topic=f"Intro: {emp.name}"))

        def welcome_notification(_ctx):
            with database.SessionLocal() as db:
                notify(db, [emp.emp_id], "onboarding", "Welcome to AtliQ", "Your onboarding is complete.")
                db.commit()
            return {"notified": emp.emp_id}

        return [
            StepDef("add_employee", add_employee, undo_employee, description="Create the employee record"),
            StepDef("welcome_email", welcome_email, description="E-mail the new hire"),
            StepDef("manager_email", manager_email, description="Tell the manager"),
            StepDef("equipment_tickets", create_tickets, close_tickets, description="Raise equipment tickets"),
            StepDef("intro_meeting", intro_meeting, cancel_meeting, description="Schedule the intro meeting"),
            StepDef("welcome_notification", welcome_notification, description="In-app welcome"),
        ]

    # ------------------------------------------------------------------ offboarding steps
    def _offboarding_steps(self, run_id: int, ctx: dict, data: OffboardingRequest) -> list[StepDef]:
        emp_id = data.emp_id
        key = f"wf{run_id}"

        def validate(_ctx):
            employee = self.employees.get_employee_details(emp_id)
            if employee["status"] == "inactive":
                raise ValidationFailed(f"Employee {emp_id} is already inactive.")
            if get_current_user().emp_id == emp_id:
                raise ValidationFailed("You cannot offboard yourself.")
            _ctx["employee"] = employee
            return {"name": employee["name"]}

        def asset_tickets(_ctx):
            ids = []
            for n, asset in enumerate(data.assets, 1):
                text = self.tickets.create_ticket(
                    TicketCreate(emp_id=emp_id, item=f"Return: {asset}", reason="Offboarding asset return",
                                 priority="medium"), idempotency_key=f"{key}-asset-{n}")
                ids.append(re.search(r"T\d+", text).group(0))
                _ctx["tickets"] = list(ids)
            return {"tickets": ids}

        def close_tickets(_ctx):
            for ticket_id in _ctx.get("tickets", []):
                self.tickets.update_ticket_status(
                    TicketStatusUpdate(status="Rejected", note="Offboarding rolled back"), ticket_id)

        def clean_leave(_ctx):
            with database.SessionLocal() as db:
                ids = list(db.scalars(select(LeaveRequest.request_id).where(
                    LeaveRequest.emp_id == emp_id, LeaveRequest.status.in_(("pending", "approved")),
                    LeaveRequest.end_date >= datetime.now(UTC).date())).all())
            cancelled = []
            for request_id in ids:
                try:
                    self.leave.cancel_leave_request(request_id)
                    cancelled.append(request_id)
                except ValidationFailed:  # already started: leave it
                    continue
            return {"cancelled_requests": cancelled}

        def reassign_reports(_ctx):
            reports = self.employees.get_direct_reports(emp_id)
            new_manager = _ctx["employee"]["manager_id"]
            _ctx["moved_reports"] = []
            for report in reports:
                self.employees.update_employee_profile(report, manager_id=new_manager)
                _ctx["moved_reports"].append(report)
            return {"reports": reports, "new_manager": new_manager}

        def restore_reports(_ctx):
            for report in _ctx.get("moved_reports", []):
                self.employees.update_employee_profile(report, manager_id=emp_id)

        def revoke_access(_ctx):
            self.employees.update_employee_profile(emp_id, status="inactive")
            _ctx["revoked"] = True
            return {"status": "inactive"}

        def restore_access(_ctx):
            if _ctx.get("revoked"):
                self.employees.update_employee_profile(emp_id, status=_ctx["employee"]["status"])

        def exit_checklist(_ctx):
            employee, result = _ctx["employee"], {"checklist": EXIT_CHECKLIST}
            with database.SessionLocal() as db:
                recipients = [employee["manager_id"]] if employee["manager_id"] else []
                notify(db, recipients, "offboarding", f"Exit checklist for {employee['name']}",
                       "; ".join(EXIT_CHECKLIST)[:480], f"/workflows/{run_id}")
                db.commit()
            if employee["manager_id"]:
                manager = self.employees.get_employee_details(employee["manager_id"])
                if manager.get("email"):
                    body = "\n".join(f"- {item}" for item in EXIT_CHECKLIST)
                    sent = self.email.send_email(
                        [manager["email"]], f"Exit checklist: {employee['name']}",
                        f"Hi {manager['name']},\n\n{employee['name']} is leaving"
                        f"{' on ' + data.last_day.isoformat() if data.last_day else ''}. Checklist:\n{body}\n\nHR Team",
                        idempotency_key=f"{key}-checklist")
                    result["outbox_id"] = sent["outbox_id"]
            return result

        return [
            StepDef("validate", validate, description="Check the employee can be offboarded"),
            StepDef("asset_return_tickets", asset_tickets, close_tickets, description="Raise asset-return tickets"),
            StepDef("clean_up_leave", clean_leave, description="Cancel upcoming leave"),
            StepDef("reassign_reports", reassign_reports, restore_reports, description="Hand reports to the manager"),
            StepDef("revoke_access", revoke_access, restore_access, description="Deactivate the employee"),
            StepDef("exit_checklist", exit_checklist, description="Send the exit checklist"),
        ]


__all__ = ["WorkflowManager"]
