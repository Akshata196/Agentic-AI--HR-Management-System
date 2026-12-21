"""Test fixtures: every test gets its own temporary SQLite database and no logged-in user."""
import sys

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from hrms.context import SYSTEM_USER, CurrentUser, Role, acting_as, set_current_user, set_process_default_user
from hrms.database import Base, configure_sqlite


@pytest.fixture(autouse=True)
def isolated_test_database(tmp_path, monkeypatch):
    """Give each test its own temporary SQLite database (same lock mode as production)."""
    test_db_path = tmp_path / "test_hrms.db"

    test_engine = create_engine(
        f"sqlite:///{test_db_path.as_posix()}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )
    configure_sqlite(test_engine)

    try:
        Base.metadata.create_all(test_engine)

        TestSessionLocal = sessionmaker(
            bind=test_engine,
            autoflush=False,
            expire_on_commit=False,
        )

        # Patch every hrms module that holds a session factory.
        import hrms  # noqa: F401
        import hrms.audit_manager  # noqa: F401
        import hrms.email_service  # noqa: F401
        import hrms.seed  # noqa: F401

        for name, module in list(sys.modules.items()):
            if name == "hrms" or name.startswith("hrms."):
                if hasattr(module, "SessionLocal"):
                    monkeypatch.setattr(module, "SessionLocal", TestSessionLocal)

        yield

    finally:
        test_engine.dispose()


@pytest.fixture(autouse=True)
def manual_leave_approval_by_default(monkeypatch):
    """Most tests exercise the human approval flow; auto-approval tests switch it on explicitly."""
    from hrms.config import get_settings

    monkeypatch.setenv("LEAVE_AUTO_APPROVE", "false")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture(autouse=True)
def offline_policy_search(monkeypatch, tmp_path):
    """Policy search in tests: offline hash embedder, in-memory vector store, policies in a temp folder."""
    from hrms import policy_rag
    from hrms.config import get_settings

    monkeypatch.setenv("POLICY_EMBEDDER", "hash")
    monkeypatch.setenv("POLICY_VECTOR_STORE", "memory")
    monkeypatch.setenv("RAG_DATA_DIR", str(tmp_path / "rag"))
    monkeypatch.setenv("POLICIES_DIR", str(tmp_path / "policies"))
    get_settings.cache_clear()
    policy_rag._MEMORY_STORES.clear()
    yield
    policy_rag._MEMORY_STORES.clear()


@pytest.fixture(autouse=True)
def no_user_by_default():
    """Tests start logged out; the user never leaks from one test to the next."""
    set_current_user(None)
    set_process_default_user(None)
    yield
    set_current_user(None)
    set_process_default_user(None)


@pytest.fixture
def login():
    """``login("E101", "employee")`` makes that user the caller for the rest of the test."""

    def _login(emp_id: str, role: str = "employee") -> CurrentUser:
        user = CurrentUser(emp_id, Role(role))
        set_current_user(user)
        return user

    return _login


@pytest.fixture
def world():
    """A small company: HR01 (HR), M01 (manager) with E101/E102, M02 (manager) with E201.

    Created as the SYSTEM user; the test starts logged out.
    """
    from hrms.employee_manager import EmployeeManager
    from hrms.schemas import EmployeeCreate

    people = [
        ("HR01", "Hana Rivera", None, "hr_admin"),
        ("M01", "Mia Okafor", "HR01", "manager"),
        ("M02", "Milo Tanaka", "HR01", "manager"),
        ("E101", "Evan Brooks", "M01", "employee"),
        ("E102", "Ella Novak", "M01", "employee"),
        ("E201", "Eli Moreau", "M02", "employee"),
    ]
    manager = EmployeeManager()
    with acting_as(SYSTEM_USER):
        for emp_id, name, boss, role in people:
            manager.add_employee(EmployeeCreate(
                emp_id=emp_id, name=name, manager_id=boss, role=role,
                email=f"{emp_id.lower()}@atliq.com",
            ))
    return {p[0]: p for p in people}
