"""Onboarding / offboarding workflows (deterministic state machines in the service layer)."""
from fastapi import APIRouter, Query

from api.deps import AUTHENTICATED
from api.schemas import OffboardingBody, OnboardingBody
from hrms.employee_manager import EmployeeManager
from hrms.schemas import EmployeeCreate, OffboardingRequest, OnboardingRequest
from hrms.workflow_manager import WorkflowManager

router = APIRouter(prefix="/api/workflows", tags=["workflows"], dependencies=AUTHENTICATED)
workflows = WorkflowManager()
employees = EmployeeManager()


@router.post("/onboarding", status_code=201, summary="Start onboarding (HR only)")
def start_onboarding(body: OnboardingBody) -> dict:
    """Add employee, send e-mails, raise tickets, schedule the intro meeting. Failed runs are rolled back."""
    data = body.model_dump()
    employee = EmployeeCreate(
        emp_id=employees.get_next_emp_id(),
        **{k: data[k] for k in ("name", "manager_id", "email", "title", "department", "location", "timezone")},
    )
    return workflows.start_onboarding(OnboardingRequest(
        employee=employee, intro_meeting_at=body.intro_meeting_at, equipment=body.equipment,
    ))


@router.post("/offboarding", status_code=201, summary="Start offboarding (HR only)")
def start_offboarding(body: OffboardingBody) -> dict:
    return workflows.start_offboarding(OffboardingRequest(**body.model_dump()))


@router.get("", summary="Recent runs (HR: all; managers: their team)")
def list_runs(kind: str | None = None, emp_id: str | None = None, limit: int = Query(50, ge=1, le=200)) -> list[dict]:
    return workflows.list_workflows(kind=kind, emp_id=emp_id, limit=limit)


@router.get("/{run_id}", summary="One run with all its steps")
def get_run(run_id: int) -> dict:
    return workflows.get_workflow(run_id)
