"""Leave: balances, requests, human decisions, cancellation and delegation."""
from fastapi import APIRouter

from api.deps import AUTHENTICATED, Caller, IdempotencyKey
from api.schemas import DecisionBody, LeaveSubmitBody
from hrms.leave_manager import LeaveManager
from hrms.schemas import DelegationCreate

router = APIRouter(prefix="/api/leave", tags=["leave"], dependencies=AUTHENTICATED)
leave = LeaveManager()


@router.get("/balance", summary="Your leave balances")
def my_balance(user: Caller) -> dict:
    return leave.get_leave_balance(user.emp_id)


@router.get("/balance/{emp_id}", summary="Leave balances of an employee (you / your reports / HR)")
def balance(emp_id: str) -> dict:
    return leave.get_leave_balance(emp_id)


@router.get("/history/{emp_id}", summary="Approved leave days of an employee")
def history(emp_id: str) -> dict:
    return leave.get_leave_history(emp_id)


@router.get("/requests", summary="Leave requests of an employee (default: yours)")
def list_requests(user: Caller, emp_id: str | None = None, status: str | None = None) -> list[dict]:
    return leave.list_leave_requests(emp_id or user.emp_id, status)


@router.post("/requests", status_code=201, summary="Apply for leave (for yourself)")
def submit_request(body: LeaveSubmitBody, user: Caller, idempotency_key: IdempotencyKey = None) -> dict:
    """The applicant is always the logged-in user. The result may contain team-coverage warnings."""
    return leave.submit_leave_request(
        user.emp_id, body.start_date, body.end_date, body.reason,
        idempotency_key=idempotency_key, leave_type=body.leave_type, half_day=body.half_day,
    )


@router.get("/requests/pending", summary="Requests waiting for your decision (managers / HR)")
def pending() -> list[dict]:
    return leave.list_pending_leave_requests()


@router.post("/requests/{request_id}/decision", summary="Approve or reject (manager / HR, human only)")
def decide(request_id: int, body: DecisionBody) -> dict:
    """The decision is recorded under the logged-in user. There is no approver field on purpose."""
    return leave.decide_leave_request(request_id, body.decision)


@router.post("/requests/{request_id}/cancel", summary="Withdraw or cancel a request")
def cancel(request_id: int) -> dict:
    return leave.cancel_leave_request(request_id)


@router.get("/delegations", summary="Approval delegations you gave or received")
def list_delegations() -> list[dict]:
    return leave.list_delegations()


@router.post("/delegations", status_code=201, summary="Delegate your approvals while you are away")
def delegate(body: DelegationCreate) -> dict:
    return leave.delegate_approvals(body.delegate_id, body.start_date, body.end_date)


@router.delete("/delegations/{delegation_id}", summary="End a delegation early")
def revoke(delegation_id: int) -> dict:
    return leave.revoke_delegation(delegation_id)
