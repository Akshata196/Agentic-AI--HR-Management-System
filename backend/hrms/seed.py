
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
from hrms.models import Department, Employee, Holiday, LeaveBalance, LeaveHistory, LeaveRequest, Meeting, Ticket
from hrms.schemas import MeetingBase, TicketCreate

SEED = 42

#: Demo roles (fictional people). Everyone else is a plain employee.
SEED_ROLES = {
    "E001": Role.HR_ADMIN, "E100": Role.MANAGER, "E002": Role.MANAGER, "E003": Role.MANAGER, "E006": Role.MANAGER,
}

#: Fictional org structure: (department, title, location, timezone) per employee.
SEED_PROFILES = {
    "E001": ("Human Resources", "HR Director", "Mumbai", "Asia/Kolkata"),
    "E002": ("Sales", "Head of Sales", "New York", "America/New_York"),
    "E003": ("Engineering", "Engineering Manager", "Bengaluru", "Asia/Kolkata"),
    "E004": ("Engineering", "Software Engineer", "Bengaluru", "Asia/Kolkata"),
    "E005": ("Engineering", "Software Engineer", "Remote", "UTC"),
    "E006": ("Sales", "Sales Manager", "New York", "America/New_York"),
    "E007": ("Sales", "Account Executive", "New York", "America/New_York"),
    "E008": ("Sales", "Sales Associate", "Remote", "UTC"),
    "E100": ("Executive", "CEO", "Mumbai", "Asia/Kolkata"),
}
#: Fictional company holidays (month, day, name), created for this and next year.
SEED_HOLIDAYS = [(1, 1, "New Year's Day"), (5, 1, "Labour Day"), (9, 9, "Founders' Day"), (12, 25, "Year-End Holiday")]


def _seed_profiles_and_holidays() -> None:
    """Departments, job titles, locations, timezones and holidays (only fills what is missing)."""
    with database.SessionLocal() as db:
        for name in dict.fromkeys(p[0] for p in SEED_PROFILES.values()):
            if db.scalar(select(Department.dept_id).where(Department.name == name)) is None:
                db.add(Department(name=name))
        db.flush()
        by_name = {d.name: d for d in db.scalars(select(Department)).all()}
        for emp_id, (dept, title, location, tz) in SEED_PROFILES.items():
            employee = db.get(Employee, emp_id)
            if employee is not None and employee.department_id is None:
                employee.department_id = by_name[dept].dept_id
                employee.title, employee.location, employee.timezone = title, location, tz
        heads = (("Human Resources", "E001"), ("Engineering", "E003"), ("Sales", "E002"), ("Executive", "E100"))
        for name, head in heads:
            if by_name[name].head_id is None and db.get(Employee, head) is not None:
                by_name[name].head_id = head
        year = date.today().year
        for y in (year, year + 1):
            for month, day, name in SEED_HOLIDAYS:
                if db.get(Holiday, date(y, month, day)) is None:
                    db.add(Holiday(holiday_date=date(y, month, day), name=name))
        db.commit()


#: The three demo logins: (employee, settings field that holds the password). Passwords come from
#: the environment (see ``.env.example``); without one the account is simply not created.
DEMO_ACCOUNTS = (
    ("E001", "demo_password_hr"),        # HR Admin
    ("E003", "demo_password_manager"),   # Manager (David Wilson, has reports)
    ("E004", "demo_password_employee"),  # Employee (Tony Sharma)
    ("E100", "demo_password_ceo"),       # CEO (Priya Nair): approves the HR Director's leave
)


def seed_demo_accounts() -> list[str]:
    """Create the demo logins whose password is configured; returns the employee IDs created/updated."""
    from hrms.auth_service import set_password
    from hrms.config import get_settings

    settings = get_settings()
    done = []
    for emp_id, field in DEMO_ACCOUNTS:
        secret = getattr(settings, field)
        if secret is None or not secret.get_secret_value():
            continue
        set_password(emp_id, secret.get_secret_value())
        done.append(emp_id)
    return done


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
        {"emp_id": "E100", "name": "Priya Nair", "manager_id": None,
         "email": "priya.nair@atliq.com"},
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
        # The CEO is the approver of the HR Director's and the Head of Sales' leave (only fills a missing manager).
        for emp_id in ("E001", "E002"):
            employee = db.get(Employee, emp_id)
            if employee is not None and employee.manager_id is None and db.get(Employee, "E100") is not None:
                employee.manager_id = "E100"
        db.commit()

    _seed_profiles_and_holidays()
    seed_demo_accounts()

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

    priorities = random.Random(SEED + 1)  # separate stream: ticket data above stays unchanged
    if ticket_count == 0:
        for _ in range(rng.randint(8, 15)):
            employee_data = rng.choice(employees_data)
            ticket_manager.create_ticket(
                TicketCreate(
                    emp_id=employee_data["emp_id"],
                    item=rng.choice(ticket_items),
                    reason=rng.choice(ticket_reasons),
                    priority=priorities.choice(["low", "medium", "medium", "high", "urgent"]),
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
    from hrms.config import get_settings

    missing = [f.upper() for _, f in DEMO_ACCOUNTS if getattr(get_settings(), f) is None]
    if missing:
        print(f"No login created for: set {', '.join(missing)} in .env and run the seed again.")


if __name__ == "__main__":
    main()
