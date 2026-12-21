"""Employee service: creation (HR only) and lookups (any logged-in user)."""
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from hrms import database
from hrms.config import get_settings
from hrms.context import get_current_user
from hrms.errors import ValidationFailed
from hrms.guard import Action, guarded
from hrms.idempotency import run_idempotent
from hrms.models import Employee, LeaveBalance
from hrms.schemas import EmployeeCreate


class EmployeeManager:
    """Manage employee records and leave balance initialization."""

    def get_next_emp_id(self) -> str:
        """Generate the next employee ID, such as E009."""
        get_current_user()  # must be logged in
        with database.SessionLocal() as db:
            return self._next_emp_id(db)

    @staticmethod
    def _next_emp_id(db: Session) -> str:
        employees = db.scalars(select(Employee.emp_id)).all()
        numbers = [
            int(emp_id[1:]) for emp_id in employees if emp_id.startswith("E") and emp_id[1:].isdigit()
        ]
        return f"E{max(numbers, default=0) + 1:03d}"

    def add_employee(self, emp: EmployeeCreate, idempotency_key: str | None = None) -> dict:
        """Create an employee and their leave balance in one transaction (HR only).

        With ``idempotency_key`` a retry returns the first result instead of failing/duplicating.
        """
        with guarded(Action.EMPLOYEE_CREATE, "employee", emp.emp_id) as g:
            g.check()
            return run_idempotent(
                actor_id=g.actor.emp_id,
                action=Action.EMPLOYEE_CREATE.value,
                key=idempotency_key,
                payload=emp.model_dump(mode="json"),
                work=lambda db: self._create(db, g, emp),
            )

    def _create(self, db: Session, g, emp: EmployeeCreate) -> dict:
        if db.get(Employee, emp.emp_id):
            raise ValidationFailed(f"Employee ID {emp.emp_id} already exists.")
        if emp.manager_id and db.get(Employee, emp.manager_id) is None:
            raise ValidationFailed(f"Manager ID {emp.manager_id} does not exist.")
        if emp.email and db.scalar(select(Employee.emp_id).where(Employee.email == emp.email)):
            raise ValidationFailed(f"Email {emp.email} is already used by another employee.")

        employee = Employee(
            emp_id=emp.emp_id,
            name=emp.name,
            manager_id=emp.manager_id,
            email=emp.email,
            role=emp.role.value,
        )
        try:
            db.add(employee)
            db.flush()
            db.add(LeaveBalance(emp_id=employee.emp_id, balance=get_settings().default_leave_balance))
            g.audit_success(db, "employee.created", {"name": emp.name, "role": emp.role.value,
                                                     "manager_id": emp.manager_id})
            db.flush()
        except IntegrityError as exc:
            raise ValidationFailed(
                "Employee could not be saved. Check the employee ID, email and manager."
            ) from exc
        return self._employee_to_dict(employee)

    def get_manager(self, emp_id: str) -> str:
        """Return an employee's manager."""
        get_current_user()
        with database.SessionLocal() as db:
            employee = db.get(Employee, emp_id)
            if employee is None:
                raise ValueError(f"Employee {emp_id} does not exist.")
            if not employee.manager_id:
                return "No manager assigned."
            manager = db.get(Employee, employee.manager_id)
            if manager is None:
                return "No manager assigned."
            return f"{manager.emp_id}: {manager.name}"

    def search_employee_by_name(self, name_query: str) -> list[str]:
        """Find employee IDs by exact, case-insensitive name."""
        get_current_user()
        normalized_name = name_query.strip()
        with database.SessionLocal() as db:
            statement = (
                select(Employee.emp_id)
                .where(Employee.name.ilike(normalized_name))
                .order_by(Employee.emp_id)
            )
            return list(db.scalars(statement).all())

    def get_employee_details(self, emp_id: str) -> dict:
        """Return details for one employee."""
        get_current_user()
        with database.SessionLocal() as db:
            employee = db.get(Employee, emp_id)
            if employee is None:
                raise ValueError(f"Employee {emp_id} does not exist.")
            return self._employee_to_dict(employee)

    def get_direct_reports(self, manager_id: str) -> list[str]:
        """Return IDs of employees reporting directly to a manager."""
        get_current_user()
        with database.SessionLocal() as db:
            if db.get(Employee, manager_id) is None:
                raise ValueError(f"Manager {manager_id} does not exist.")
            statement = (
                select(Employee.emp_id)
                .where(Employee.manager_id == manager_id)
                .order_by(Employee.emp_id)
            )
            return list(db.scalars(statement).all())

    @staticmethod
    def _employee_to_dict(employee: Employee) -> dict:
        """Convert a database employee into a JSON-friendly dictionary."""
        return {
            "emp_id": employee.emp_id,
            "name": employee.name,
            "manager_id": employee.manager_id,
            "email": employee.email,
            "role": employee.role,
            "hired_date": employee.hired_date.isoformat() if employee.hired_date else None,
        }
