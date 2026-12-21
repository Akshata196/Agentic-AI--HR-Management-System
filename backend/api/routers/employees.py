"""Employee directory, departments and holidays."""
from datetime import date

from fastapi import APIRouter, Query

from api.deps import AUTHENTICATED, IdempotencyKey
from api.schemas import EmployeeCreateBody
from hrms.directory_manager import DepartmentManager, HolidayManager
from hrms.employee_manager import EmployeeManager
from hrms.schemas import DepartmentCreate, EmployeeCreate, EmployeeProfileUpdate, HolidayCreate

router = APIRouter(prefix="/api", tags=["employees"], dependencies=AUTHENTICATED)
employees = EmployeeManager()
departments = DepartmentManager()
holidays = HolidayManager()


@router.get("/employees", summary="Employee directory")
def list_employees(department: str | None = None, status: str | None = None) -> list[dict]:
    """Everyone in the directory, optionally filtered by department name or status."""
    return employees.list_employees(department=department, status=status)


@router.post("/employees", status_code=201, summary="Add an employee (HR only)")
def add_employee(body: EmployeeCreateBody, idempotency_key: IdempotencyKey = None) -> dict:
    """Creates the employee and their leave balances. Prefer the onboarding workflow for new hires."""
    data = body.model_dump()
    data["emp_id"] = data["emp_id"] or employees.get_next_emp_id()
    return employees.add_employee(EmployeeCreate(**data), idempotency_key=idempotency_key)


@router.get("/employees/{emp_id}", summary="One employee")
def get_employee(emp_id: str) -> dict:
    return employees.get_employee_details(emp_id)


@router.patch("/employees/{emp_id}", summary="Update a profile (HR only)")
def update_employee(emp_id: str, body: EmployeeProfileUpdate) -> dict:
    """Only the fields you send are changed. ``status: inactive`` revokes the person's access."""
    return employees.update_employee_profile(emp_id, **body.model_dump(exclude_unset=True))


@router.get("/employees/{emp_id}/direct-reports", summary="IDs of a manager's direct reports")
def direct_reports(emp_id: str) -> dict:
    return {"manager_id": emp_id, "direct_reports": employees.get_direct_reports(emp_id)}


@router.get("/departments", summary="Departments with headcount")
def list_departments() -> list[dict]:
    return departments.list_departments()


@router.post("/departments", status_code=201, summary="Create a department (HR only)")
def create_department(body: DepartmentCreate) -> dict:
    return departments.create_department(body.name, body.head_id)


@router.get("/holidays", summary="Company holidays")
def list_holidays(year: int | None = Query(None, ge=2000, le=2100)) -> list[dict]:
    return holidays.list_holidays(year)


@router.post("/holidays", status_code=201, summary="Add a holiday (HR only)")
def add_holiday(body: HolidayCreate) -> dict:
    return holidays.add_holiday(body.holiday_date, body.name)


@router.delete("/holidays/{holiday_date}", summary="Remove a holiday (HR only)")
def remove_holiday(holiday_date: date) -> dict:
    return holidays.remove_holiday(holiday_date)
