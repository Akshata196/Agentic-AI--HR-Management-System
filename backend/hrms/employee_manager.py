"""Employee service: creation (HR only) and lookups (any logged-in user)."""
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from hrms import database
from hrms.context import get_current_user
from hrms.errors import ValidationFailed, validate_model
from hrms.guard import Action, guarded
from hrms.idempotency import run_idempotent
from hrms.leave_policy import opening_balances
from hrms.models import Department, Employee, LeaveBalance
from hrms.schemas import EmployeeCreate, EmployeeProfileUpdate


def _department_id(db: Session, name: str | None) -> int | None:
    """Look a department up by (case-insensitive) name; unknown names are a validation error."""
    if name is None:
        return None
    dept_id = db.scalar(select(Department.dept_id).where(func.lower(Department.name) == name.lower()))
    if dept_id is None:
        raise ValidationFailed(f"Department '{name}' does not exist. Create it first.")
    return dept_id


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
        department_id = _department_id(db, emp.department)

        employee = Employee(
            emp_id=emp.emp_id,
            name=emp.name,
            manager_id=emp.manager_id,
            email=emp.email,
            role=emp.role.value,
            title=emp.title,
            department_id=department_id,
            location=emp.location,
            timezone=emp.timezone,
        )
        try:
            db.add(employee)
            db.flush()
            db.add(LeaveBalance(emp_id=employee.emp_id, **opening_balances()))
            g.audit_success(db, "employee.created", {"name": emp.name, "role": emp.role.value,
                                                     "manager_id": emp.manager_id})
            db.flush()
        except IntegrityError as exc:
            raise ValidationFailed(
                "Employee could not be saved. Check the employee ID, email and manager."
            ) from exc
        db.refresh(employee)
        return self._employee_to_dict(employee)

    def update_employee_profile(self, emp_id: str, **changes) -> dict:
        """Change title, department, location, timezone, manager or status (HR only; audited).

        Only the fields passed are changed. Setting ``status="inactive"`` revokes access.
        """
        with guarded(Action.EMPLOYEE_UPDATE, "employee", emp_id) as g:
            g.check()
            data = validate_model(EmployeeProfileUpdate, **changes)
            fields = data.model_dump(exclude_unset=True)
            if not fields:
                raise ValidationFailed("Nothing to update.")
            with database.SessionLocal() as db:
                try:
                    employee = db.get(Employee, emp_id)
                    if employee is None:
                        raise ValidationFailed(f"Employee {emp_id} does not exist.")
                    self._apply_profile(db, employee, fields)
                    g.audit_success(db, "employee.updated", fields)
                    db.commit()
                    db.refresh(employee)
                    return self._employee_to_dict(employee)
                except Exception:
                    db.rollback()
                    raise

    @staticmethod
    def _apply_profile(db: Session, employee: Employee, fields: dict) -> None:
        if "department" in fields:
            employee.department_id = _department_id(db, fields["department"])
        if "manager_id" in fields:
            new_manager = fields["manager_id"]
            if new_manager is not None:
                if db.get(Employee, new_manager) is None:
                    raise ValidationFailed(f"Manager ID {new_manager} does not exist.")
                cursor, hops = new_manager, 0
                while cursor is not None and hops < 100:  # no reporting loops (A -> B -> A)
                    if cursor == employee.emp_id:
                        raise ValidationFailed("An employee cannot report to themselves or to their own report.")
                    cursor = db.scalar(select(Employee.manager_id).where(Employee.emp_id == cursor))
                    hops += 1
            employee.manager_id = new_manager
        for name in ("title", "location", "timezone", "status"):
            if name in fields and fields[name] is not None:
                setattr(employee, name, fields[name])

    def list_employees(self, department: str | None = None, status: str | None = None) -> list[dict]:
        """Directory of employees (any logged-in user), optionally filtered."""
        get_current_user()
        with database.SessionLocal() as db:
            statement = select(Employee).order_by(Employee.emp_id)
            if department:
                statement = statement.join(Department, Employee.department_id == Department.dept_id).where(
                    func.lower(Department.name) == department.lower()
                )
            if status:
                statement = statement.where(Employee.status == status)
            return [self._employee_to_dict(e) for e in db.scalars(statement).unique().all()]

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
            "title": employee.title,
            "department": employee.department.name if employee.department else None,
            "location": employee.location,
            "status": employee.status,
            "timezone": employee.timezone,
            "hired_date": employee.hired_date.isoformat() if employee.hired_date else None,
        }
