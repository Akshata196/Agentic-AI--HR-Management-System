"""Reports for HR and managers."""
from fastapi import APIRouter, Query

from api.deps import AUTHENTICATED
from hrms.report_manager import ReportManager

router = APIRouter(prefix="/api/reports", tags=["reports"], dependencies=AUTHENTICATED)
reports = ReportManager()


@router.get("/headcount", summary="Headcount by department")
def headcount() -> dict:
    return reports.headcount_by_department()


@router.get("/leave-utilisation", summary="Leave taken versus quota")
def leave_utilisation(year: int | None = Query(None, ge=2000, le=2100)) -> dict:
    return reports.leave_utilisation(year)


@router.get("/ticket-sla", summary="Ticket SLA compliance")
def ticket_sla() -> dict:
    return reports.ticket_sla()
