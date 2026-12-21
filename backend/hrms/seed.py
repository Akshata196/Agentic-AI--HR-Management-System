
"""Generic demo-data seeding with fictional people (``python -m hrms.seed``).

The data is deterministic (fixed random seed) and idempotent: re-running never
duplicates rows. All names and e-mail addresses are fictional.
"""
import random
from datetime import date, datetime, timedelta

from sqlalchemy import func, select

from hrms import (
    EmployeeCreate,
    EmployeeManager,
    LeaveManager,
    MeetingManager,
    TicketManager,
    database,
)
from hrms.context import SYSTEM_USER, Role, acting_as
from hrms.models import Employee, LeaveBalance, LeaveHistory, LeaveRequest, Meeting, Ticket
from hrms.schemas import MeetingBase, TicketCreate

SEED = 42

#: Demo roles (fictional people). Everyone else is a plain employee.
SEED_ROLES = {"E001": Role.HR_ADMIN, "E002": Role.MANAGER, "E003": Role.MANAGER, "E006": Role.MANAGER}


def seed_services(
    employee_manager,
    leave_manager,
    meeting_manager,
    ticket_manager,
):
    """Seed fictional HR data without duplicating existing records (runs as the SYSTEM user)."""
    with acting_as(SYSTEM_USER):
        return _seed(employee_manager, leave_manager, meeting_manager, ticket_manager)


def _seed(employee_manager, leave_manager, meeting_manager, ticket_manager):
    rng = random.Random(SEED)

    employees_data = [
        {"emp_id": "E001", "name": "Sarah Johnson", "manager_id": None,
         "email": "sarah.johnson@atliq.com"},
        {"emp_id": "E002", "name": "Michael Chen", "manager_id": None,
         "email": "michael.chen@atliq.com"},
        {"emp_id": "E003", "name": "David Wilson", "manager_id": "E001",
         "email": "david.wilson@atliq.com"},
        {"emp_id": "E004", "name": "Tony Sharma", "manager_id": "E003",
         "email": "tony.sharma@atliq.com"},
        {"emp_id": "E005", "name": "James Rodriguez", "manager_id": "E003",
         "email": "james.rodriguez@atliq.com"},
        {"emp_id": "E006", "name": "Emily Kim", "manager_id": "E002",
         "email": "emily.kim@atliq.com"},
        {"emp_id": "E007", "name": "Carlos Mendez", "manager_id": "E006",
         "email": "carlos.mendez@atliq.com"},
        {"emp_id": "E008", "name": "Lisa Wong", "manager_id": "E006",
         "email": "lisa.wong@atliq.com"},
    ]

    # 1. Employees: create only missing employees.
    for employee_data in employees_data:
        try:
            employee_manager.get_employee_details(employee_data["emp_id"])
        except ValueError:
            employee_manager.add_employee(EmployeeCreate(**employee_data))

    # Roles for the demo users (also fixes databases created before roles existed).
    with database.SessionLocal() as db:
        for emp_id, role in SEED_ROLES.items():
            employee = db.get(Employee, emp_id)
            if employee is not None and employee.role != role.value:
                employee.role = role.value
        db.commit()

    # 2. Leave balances and history: seed history only when none exists.
    current_date = date.today()

    for employee_data in employees_data:
        emp_id = employee_data["emp_id"]

        with database.SessionLocal() as db:
            employee_exists = db.get(Employee, emp_id) is not None
            balance_exists = db.get(LeaveBalance, emp_id) is not None
            history_exists = db.scalar(
                select(func.count())
                .select_from(LeaveHistory)
                .where(LeaveHistory.emp_id == emp_id)
            ) > 0

        if not employee_exists:
            continue

        if not balance_exists:
            leave_manager.register_employee(emp_id, balance=rng.randint(5, 20))

        if not history_exists:
            # Historical approved leave: one approved LeaveRequest per block, and history
            # rows that carry that request's id (so history always joins to its request).
            with database.SessionLocal() as db:
                used: set[date] = set()
                for _ in range(rng.randint(1, 5)):
                    start = current_date - timedelta(days=rng.randint(1, 90))
                    days = [start]
                    if rng.random() > 0.7:
                        days += [start + timedelta(days=o) for o in range(1, rng.randint(2, 5))]
                    days = [d for d in days if d not in used]
                    if not days:
                        continue
                    used.update(days)
                    request = LeaveRequest(
                        emp_id=emp_id, start_date=min(days), end_date=max(days),
                        days_requested=len(days), reason="Historical leave (demo data)",
                        status="approved", decided_at=datetime.now().astimezone(),
                    )
                    db.add(request)
                    db.flush()
                    db.add_all(
                        LeaveHistory(emp_id=emp_id, leave_date=d, request_id=request.request_id)
                        for d in days
                    )
                db.commit()

    # 3. Meetings: create sample meetings only if the database has none.
    with database.SessionLocal() as db:
        meeting_count = db.scalar(select(func.count()).select_from(Meeting)) or 0

    meeting_types = [
        "Team Sync",
        "Project Review",
        "Client Meeting",
        "1:1",
        "Planning",
    ]

    if meeting_count == 0:
        for employee_data in employees_data:
            emp_id = employee_data["emp_id"]

            # Use distinct dates/times for each employee to avoid the
            # manager's duplicate employee/time validation.
            for day_offset in (1, 4):
                meeting_dt = datetime.combine(
                    current_date + timedelta(days=day_offset),
                    datetime.min.time(),
                ).replace(hour=9 + (int(emp_id[1:]) % 7))

                try:
                    meeting_manager.schedule_meeting(
                        MeetingBase(
                            emp_id=emp_id,
                            meeting_dt=meeting_dt,
                            topic=rng.choice(meeting_types),
                        )
                    )
                except ValueError:
                    # A conflicting existing meeting should not stop seeding.
                    continue

    # 4. Tickets: create sample tickets only if none exist.
    with database.SessionLocal() as db:
        ticket_count = db.scalar(select(func.count()).select_from(Ticket)) or 0

    ticket_items = [
        "Laptop",
        "Monitor",
        "Keyboard",
        "Mouse",
        "Headset",
        "Office Chair",
        "Software License",
    ]
    ticket_reasons = [
        "New hire setup",
        "Replacement for broken item",
        "Upgrade request",
        "Project requirement",
        "Ergonomic needs",
    ]

    if ticket_count == 0:
        for _ in range(rng.randint(8, 15)):
            employee_data = rng.choice(employees_data)
            ticket_manager.create_ticket(
                TicketCreate(
                    emp_id=employee_data["emp_id"],
                    item=rng.choice(ticket_items),
                    reason=rng.choice(ticket_reasons),
                )
            )

    # Return current database counts, not counts of attempted inserts.
    with database.SessionLocal() as db:
        return {
            "employees": db.scalar(
                select(func.count()).select_from(Employee)
            ) or 0,
            "leave_records": db.scalar(
                select(func.count()).select_from(LeaveHistory)
            ) or 0,
            "meetings": db.scalar(
                select(func.count()).select_from(Meeting)
            ) or 0,
            "tickets": db.scalar(
                select(func.count()).select_from(Ticket)
            ) or 0,
        }


def main() -> None:
    """CLI entry point: create tables if needed, then seed demo data."""
    from hrms.database import init_db

    init_db()
    result = seed_services(
        EmployeeManager(),
        LeaveManager(),
        MeetingManager(),
        TicketManager(),
    )
    print(f"Employees in database: {result['employees']}")
    print(f"Leave records in database: {result['leave_records']}")
    print(f"Meetings in database: {result['meetings']}")
    print(f"Tickets in database: {result['tickets']}")


if __name__ == "__main__":
    main()
