"""Departments and the holiday calendar."""
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from hrms import database
from hrms.errors import ValidationFailed, validate_model
from hrms.guard import Action, guarded
from hrms.models import Department, Employee, Holiday
from hrms.schemas import DepartmentCreate, HolidayCreate


class DepartmentManager:
    """Create and list departments."""

    def create_department(self, name: str, head_id: str | None = None) -> dict:
        """Create a department (HR only)."""
        with guarded(Action.DEPARTMENT_MANAGE, "department", name) as g:
            g.check()
            data = validate_model(DepartmentCreate, name=name, head_id=head_id)
            with database.SessionLocal() as db:
                try:
                    if db.scalar(select(Department.dept_id).where(func.lower(Department.name) == data.name.lower())):
                        raise ValidationFailed(f"Department '{data.name}' already exists.")
                    if data.head_id and db.get(Employee, data.head_id) is None:
                        raise ValidationFailed(f"Employee {data.head_id} does not exist.")
                    dept = Department(name=data.name, head_id=data.head_id)
                    db.add(dept)
                    db.flush()
                    g.entity_id = str(dept.dept_id)
                    g.audit_success(db, "department.created", {"name": data.name, "head_id": data.head_id})
                    db.commit()
                except IntegrityError as exc:
                    db.rollback()
                    raise ValidationFailed("Department could not be saved.") from exc
                except Exception:
                    db.rollback()
                    raise
                return {"dept_id": dept.dept_id, "name": dept.name, "head_id": dept.head_id}

    def list_departments(self) -> list[dict]:
        """All departments with their active headcount (any logged-in user)."""
        with guarded(Action.DEPARTMENT_READ, "department", "*"):
            with database.SessionLocal() as db:
                counts = dict(db.execute(
                    select(Employee.department_id, func.count()).where(Employee.status != "inactive")
                    .group_by(Employee.department_id)
                ).all())
                return [
                    {"dept_id": d.dept_id, "name": d.name, "head_id": d.head_id,
                     "headcount": counts.get(d.dept_id, 0)}
                    for d in db.scalars(select(Department).order_by(Department.name)).all()
                ]


class HolidayManager:
    """Company holiday calendar (HR edits, everyone reads)."""

    def add_holiday(self, holiday_date: date, name: str) -> dict:
        """Add a holiday (HR only). Holidays are not counted as leave days."""
        with guarded(Action.HOLIDAY_MANAGE, "holiday", str(holiday_date)) as g:
            g.check()
            data = validate_model(HolidayCreate, holiday_date=holiday_date, name=name)
            with database.SessionLocal() as db:
                try:
                    if db.get(Holiday, data.holiday_date) is not None:
                        raise ValidationFailed(f"{data.holiday_date.isoformat()} is already a holiday.")
                    db.add(Holiday(holiday_date=data.holiday_date, name=data.name))
                    g.audit_success(db, "holiday.added", {"name": data.name})
                    db.commit()
                except Exception:
                    db.rollback()
                    raise
            return {"holiday_date": data.holiday_date.isoformat(), "name": data.name}

    def remove_holiday(self, holiday_date: date) -> dict:
        """Remove a holiday (HR only)."""
        with guarded(Action.HOLIDAY_MANAGE, "holiday", str(holiday_date)) as g:
            g.check()
            with database.SessionLocal() as db:
                try:
                    holiday = db.get(Holiday, holiday_date)
                    if holiday is None:
                        raise ValidationFailed(f"{holiday_date.isoformat()} is not a holiday.")
                    g.audit_success(db, "holiday.removed", {"name": holiday.name})
                    db.delete(holiday)
                    db.commit()
                except Exception:
                    db.rollback()
                    raise
            return {"removed": holiday_date.isoformat()}

    def list_holidays(self, year: int | None = None) -> list[dict]:
        """Holidays of ``year`` (default: all), ordered by date."""
        with guarded(Action.HOLIDAY_READ, "holiday", "*"):
            with database.SessionLocal() as db:
                statement = select(Holiday).order_by(Holiday.holiday_date)
                if year is not None:
                    statement = statement.where(
                        Holiday.holiday_date.between(date(year, 1, 1), date(year, 12, 31))
                    )
                return [
                    {"holiday_date": h.holiday_date.isoformat(), "name": h.name}
                    for h in db.scalars(statement).all()
                ]
