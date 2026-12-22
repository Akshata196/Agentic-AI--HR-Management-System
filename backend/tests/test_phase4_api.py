"""Phase 4: REST API, JWT authentication, role permissions, CORS and rate limiting."""
import re
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from pydantic import SecretStr
from starlette.testclient import TestClient

from api.limiter import limiter
from api.main import create_app
from hrms import auth_service
from hrms.config import get_settings
from hrms.context import SYSTEM_USER, acting_as
from tests.workdays import workday

PASSWORD = "Demo-Pass-123"
SECRET = "unit-test-secret-" + "x" * 32
LOGINS = ["HR01", "M01", "M02", "E101", "E102", "E201"]


@pytest.fixture
def settings(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "jwt_secret", SecretStr(SECRET))
    return s


@pytest.fixture
def client(world, settings, tmp_path, monkeypatch):
    """A test client with accounts for everyone in ``world`` and rate limiting switched off."""
    monkeypatch.setattr(limiter, "enabled", False)
    monkeypatch.setattr(settings, "policies_dir", tmp_path / "policies")
    for emp_id in LOGINS:
        auth_service.set_password(emp_id, PASSWORD)
    return TestClient(create_app())


def token_for(client, login: str, password: str = PASSWORD) -> str:
    response = client.post("/api/auth/login", json={"login": login, "password": password})
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


def auth(client, login: str) -> dict:
    return {"Authorization": f"Bearer {token_for(client, login)}"}


def forged_token(emp_id: str, **extra) -> str:
    now = datetime.now(UTC)
    claims = {"sub": emp_id, "iat": now, "exp": now + timedelta(minutes=5), **extra}
    return jwt.encode(claims, SECRET, algorithm="HS256")


# ------------------------------------------------------------------ health, docs, errors
def test_health_needs_no_login(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok" and response.json()["database"] == "ok"


def test_openapi_documents_the_routes(client):
    spec = client.get("/openapi.json").json()
    for path in ("/api/auth/login", "/api/leave/requests", "/api/employees", "/api/audit", "/api/outbox",
                 "/api/policies", "/api/workflows/onboarding", "/api/reports/headcount", "/api/notifications"):
        assert path in spec["paths"], path
    assert client.get("/docs").status_code == 200


def test_every_route_except_login_and_health_requires_a_token(client):
    public = {"/health", "/api/auth/login"}
    checked = 0
    for path, operations in client.get("/openapi.json").json()["paths"].items():
        if path in public:
            continue
        url = re.sub(r"\{holiday_date\}", "2030-01-01", path)
        url = re.sub(r"\{(request_id|delegation_id|run_id|notification_id)\}", "1", url)
        url = re.sub(r"\{\w+\}", "E101", url)
        for method in operations:
            response = client.request(method.upper(), url, json={})
            assert response.status_code == 401, f"{method.upper()} {path} -> {response.status_code}"
            checked += 1
    assert checked >= 40


def test_unexpected_errors_do_not_leak_details(client, monkeypatch):
    from api.routers import reports

    monkeypatch.setattr(reports.reports, "headcount_by_department", lambda: 1 / 0)
    safe = TestClient(client.app, raise_server_exceptions=False)
    response = safe.get("/api/reports/headcount", headers=auth(client, "HR01"))
    assert response.status_code == 500
    assert "division" not in response.text and "Traceback" not in response.text


# ------------------------------------------------------------------ authentication
def test_login_returns_token_and_profile(client):
    response = client.post("/api/auth/login", json={"login": "E101", "password": PASSWORD})
    body = response.json()
    assert response.status_code == 200
    assert body["token_type"] == "bearer" and body["expires_in"] == 3600
    assert body["user"]["emp_id"] == "E101" and body["user"]["role"] == "employee"
    assert "password_hash" not in response.text
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {body['access_token']}"})
    assert me.json()["emp_id"] == "E101" and me.json()["role"] == "employee"


def test_login_by_email_and_case_insensitive_id(client):
    assert client.post("/api/auth/login", json={"login": "e101@atliq.com", "password": PASSWORD}).status_code == 200
    assert client.post("/api/auth/login", json={"login": "e101", "password": PASSWORD}).status_code == 200


def test_bad_credentials_give_one_generic_message_and_are_audited(client):
    wrong = client.post("/api/auth/login", json={"login": "E101", "password": "nope-nope-nope"})
    unknown = client.post("/api/auth/login", json={"login": "NOBODY", "password": "nope-nope-nope"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json()["detail"] == unknown.json()["detail"]
    rows = client.get("/api/audit?action=auth.login&outcome=denied", headers=auth(client, "HR01")).json()
    assert len(rows) == 2


def test_account_without_password_cannot_log_in(client):
    with acting_as(SYSTEM_USER):
        from hrms.employee_manager import EmployeeManager
        from hrms.schemas import EmployeeCreate

        EmployeeManager().add_employee(EmployeeCreate(emp_id="E900", name="No Login", email="e900@atliq.com"))
    assert client.post("/api/auth/login", json={"login": "E900", "password": PASSWORD}).status_code == 401


def test_bad_tokens_are_rejected(client):
    cases = {
        "garbage": "not-a-jwt",
        "wrong secret": jwt.encode({"sub": "HR01", "exp": datetime.now(UTC) + timedelta(minutes=5)},
                                   "another-secret-" + "y" * 32, algorithm="HS256"),
        "expired": jwt.encode({"sub": "HR01", "exp": datetime.now(UTC) - timedelta(minutes=5)}, SECRET, algorithm="HS256"),
        "no subject": jwt.encode({"exp": datetime.now(UTC) + timedelta(minutes=5)}, SECRET, algorithm="HS256"),
        "alg none": jwt.encode({"sub": "HR01", "exp": datetime.now(UTC) + timedelta(minutes=5)}, "", algorithm="none"),
        "unknown user": forged_token("GHOST"),
    }
    for label, token in cases.items():
        response = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 401, label
    assert client.get("/api/auth/me", headers={"Authorization": "Basic abc"}).status_code == 401


def test_role_comes_from_the_database_not_from_the_token(client):
    token = forged_token("E101", role="hr_admin")  # a lying claim, signed with the right secret
    response = client.get("/api/audit", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 403


def test_deactivated_employee_loses_access_immediately(client):
    headers = auth(client, "E101")
    assert client.get("/api/auth/me", headers=headers).status_code == 200
    hr = auth(client, "HR01")
    assert client.patch("/api/employees/E101", json={"status": "inactive"}, headers=hr).status_code == 200
    assert client.get("/api/auth/me", headers=headers).status_code == 401
    assert client.post("/api/auth/login", json={"login": "E101", "password": PASSWORD}).status_code == 401


def test_password_hashes_are_salted_and_verified():
    first, second = auth_service.hash_password("a-long-password"), auth_service.hash_password("a-long-password")
    assert first != second and "a-long-password" not in first
    assert auth_service.verify_password("a-long-password", first)
    assert not auth_service.verify_password("another-password", first)
    assert not auth_service.verify_password("x", "garbage")


def test_short_secret_and_password_are_refused(settings, monkeypatch, world):
    monkeypatch.setattr(settings, "jwt_secret", SecretStr("short"))
    with pytest.raises(RuntimeError):
        auth_service.create_access_token("E101", "employee")
    with pytest.raises(ValueError):
        auth_service.set_password("E101", "short")


# ------------------------------------------------------------------ identity and roles
def test_leave_request_always_belongs_to_the_logged_in_user(client):
    day = workday(3).isoformat()
    body = {"start_date": day, "end_date": day, "reason": "Trip", "emp_id": "E201", "employee_id": "E201"}
    response = client.post("/api/leave/requests", json=body, headers=auth(client, "E101"))
    assert response.status_code == 201, response.text
    assert response.json()["emp_id"] == "E101"


def test_leave_decision_follows_the_org_chart(client):
    day = workday(4).isoformat()
    request_id = client.post("/api/leave/requests", json={"start_date": day, "end_date": day},
                             headers=auth(client, "E101")).json()["request_id"]
    url = f"/api/leave/requests/{request_id}/decision"
    approve = {"decision": "approved"}
    assert client.post(url, json=approve, headers=auth(client, "E102")).status_code == 403  # colleague
    assert client.post(url, json=approve, headers=auth(client, "E101")).status_code == 403  # self
    assert client.post(url, json=approve, headers=auth(client, "M02")).status_code == 403  # other team
    assert client.get("/api/leave/requests/pending", headers=auth(client, "M02")).json() == []
    pending = client.get("/api/leave/requests/pending", headers=auth(client, "M01")).json()
    assert [p["request_id"] for p in pending] == [request_id]
    # an approver_id in the body is not part of the contract and changes nothing
    done = client.post(url, json={"decision": "approved", "approver_id": "E101"}, headers=auth(client, "M01"))
    assert done.status_code == 200 and done.json()["approver_id"] == "M01"
    denied = client.get("/api/audit?action=leave.decide&outcome=denied", headers=auth(client, "HR01")).json()
    assert len(denied) == 3


def test_decision_must_be_approved_or_rejected(client):
    response = client.post("/api/leave/requests/1/decision", json={"decision": "maybe"}, headers=auth(client, "M01"))
    assert response.status_code == 422 and "decision" in response.json()["detail"]


def test_cancel_restores_balance(client):
    headers = auth(client, "E101")
    before = client.get("/api/leave/balance", headers=headers).json()["balance"]
    day = workday(5).isoformat()
    request_id = client.post("/api/leave/requests", json={"start_date": day, "end_date": day},
                             headers=headers).json()["request_id"]
    assert client.post(f"/api/leave/requests/{request_id}/cancel", headers=headers).status_code == 200
    assert client.get("/api/leave/balance", headers=headers).json()["balance"] == before


def test_only_hr_manages_employees_and_reads_audit_and_outbox(client):
    new = {"name": "Nina Park", "email": "nina.park@atliq.com", "manager_id": "M01"}
    for login in ("E101", "M01"):
        headers = auth(client, login)
        assert client.post("/api/employees", json=new, headers=headers).status_code == 403
        assert client.get("/api/audit", headers=headers).status_code == 403
        assert client.get("/api/outbox", headers=headers).status_code == 403
        assert client.patch("/api/employees/E102", json={"title": "Boss"}, headers=headers).status_code == 403
    hr = auth(client, "HR01")
    created = client.post("/api/employees", json=new, headers=hr)
    assert created.status_code == 201 and created.json()["emp_id"].startswith("E")
    assert client.get("/api/audit", headers=hr).status_code == 200
    assert client.get("/api/outbox", headers=hr).status_code == 200


def test_create_is_idempotent_with_the_header(client):
    hr = {**auth(client, "HR01"), "Idempotency-Key": "retry-1"}
    body = {"emp_id": "E500", "name": "Ravi Menon", "email": "ravi.menon@atliq.com"}
    first = client.post("/api/employees", json=body, headers=hr)
    second = client.post("/api/employees", json=body, headers=hr)
    assert first.status_code == second.status_code == 201
    assert second.json().pop("idempotent_replay") is True and second.json() | {"idempotent_replay": None} == first.json() | {"idempotent_replay": None}
    changed = client.post("/api/employees", json={**body, "name": "Someone Else"}, headers=hr)
    assert changed.status_code == 409
    assert len([e for e in client.get("/api/employees", headers=hr).json() if e["emp_id"] == "E500"]) == 1


def test_employee_directory_and_profile_update(client):
    hr = auth(client, "HR01")
    assert len(client.get("/api/employees", headers=auth(client, "E101")).json()) == 6
    assert client.get("/api/employees/E101", headers=hr).json()["name"] == "Evan Brooks"
    updated = client.patch("/api/employees/E101", json={"title": "Analyst", "location": "Pune"}, headers=hr)
    assert updated.json()["title"] == "Analyst"
    assert client.patch("/api/employees/E101", json={}, headers=hr).status_code == 400


def test_not_found_and_validation_errors_are_friendly(client):
    hr = auth(client, "HR01")
    assert client.get("/api/employees/E999", headers=hr).status_code == 404
    bad = client.post("/api/employees", json={"name": "", "email": "nope"}, headers=hr)
    assert bad.status_code == 422 and bad.json()["detail"].startswith("Invalid input")
    assert client.get("/api/audit?limit=0", headers=hr).status_code == 422


def test_departments_and_holidays(client):
    hr, emp = auth(client, "HR01"), auth(client, "E101")
    assert client.post("/api/departments", json={"name": "Finance"}, headers=emp).status_code == 403
    assert client.post("/api/departments", json={"name": "Finance"}, headers=hr).status_code == 201
    assert any(d["name"] == "Finance" for d in client.get("/api/departments", headers=emp).json())
    assert client.post("/api/holidays", json={"holiday_date": "2030-05-01", "name": "Labour Day"}, headers=hr).status_code == 201
    assert [h["name"] for h in client.get("/api/holidays?year=2030", headers=emp).json()] == ["Labour Day"]
    assert client.delete("/api/holidays/2030-05-01", headers=hr).status_code == 200


def test_tickets_flow_and_privacy(client):
    emp, other, hr = auth(client, "E101"), auth(client, "E201"), auth(client, "HR01")
    created = client.post("/api/tickets", json={"item": "Monitor", "reason": "Broken", "priority": "high"}, headers=emp)
    assert created.status_code == 201
    mine = client.get("/api/tickets", headers=emp).json()
    assert len(mine) == 1 and mine[0]["emp_id"] == "E101"
    assert client.get("/api/tickets", headers=other).json() == []
    assert client.get("/api/tickets?employee_id=E101", headers=other).status_code == 403
    ticket_id = mine[0]["ticket_id"]
    assert client.patch(f"/api/tickets/{ticket_id}/status", json={"status": "Closed"}, headers=emp).status_code == 403
    assert client.patch(f"/api/tickets/{ticket_id}/status", json={"status": "In Progress"}, headers=hr).status_code == 200
    assert client.post(f"/api/tickets/{ticket_id}/assign", json={"assignee_id": "HR01"}, headers=hr).status_code == 200
    history = client.get(f"/api/tickets/{ticket_id}/history", headers=emp).json()
    assert [h["to_status"] for h in history][-1] == "In Progress"


def test_meetings_and_free_slots(client):
    emp = auth(client, "E101")
    when = datetime.combine(workday(3), datetime.min.time()).replace(hour=10).isoformat()
    scheduled = client.post("/api/meetings", json={"meeting_dt": when, "topic": "1:1", "attendee_ids": ["M01"]}, headers=emp)
    assert scheduled.status_code == 201, scheduled.text
    assert [m["topic"] for m in client.get("/api/meetings", headers=emp).json()] == ["1:1"]
    assert client.get("/api/meetings?emp_id=E201", headers=emp).status_code == 403
    day = workday(3).isoformat()
    slots = client.post("/api/meetings/free-slots", json={"emp_ids": ["E101", "M01"], "from_date": day, "to_date": day},
                        headers=emp)
    assert slots.status_code == 200 and "slots" in slots.json()
    assert client.post("/api/meetings/cancel", json={"meeting_dt": when}, headers=emp).status_code == 200


def test_workflows_are_hr_only(client):
    body = {"name": "Priya Nair", "email": "priya.nair@atliq.com", "manager_id": "M01"}
    assert client.post("/api/workflows/onboarding", json=body, headers=auth(client, "M01")).status_code == 403
    response = client.post("/api/workflows/onboarding", json=body, headers=auth(client, "HR01"))
    assert response.status_code == 201, response.text
    run = response.json()
    assert run["status"] == "completed" and len(run["steps"]) >= 5
    fetched = client.get(f"/api/workflows/{run['run_id']}", headers=auth(client, "HR01"))
    assert fetched.json()["run_id"] == run["run_id"]
    assert client.get("/api/workflows", headers=auth(client, "E101")).status_code == 403
    off = client.post("/api/workflows/offboarding", json={"emp_id": "E102"}, headers=auth(client, "HR01"))
    assert off.status_code == 201 and off.json()["kind"] == "offboarding"


def test_notifications_are_private(client):
    day = workday(6).isoformat()
    client.post("/api/leave/requests", json={"start_date": day, "end_date": day}, headers=auth(client, "E101"))
    manager = client.get("/api/notifications", headers=auth(client, "M01")).json()
    assert manager["unread_count"] >= 1
    assert client.get("/api/notifications", headers=auth(client, "E201")).json()["unread_count"] == 0
    first = manager["items"][0]["notification_id"]
    assert client.post(f"/api/notifications/{first}/read", headers=auth(client, "E201")).status_code in (400, 403, 404)
    assert client.post(f"/api/notifications/{first}/read", headers=auth(client, "M01")).status_code == 200
    assert client.post("/api/notifications/read-all", headers=auth(client, "M01")).status_code == 200


def test_reports_roles(client):
    assert client.get("/api/reports/headcount", headers=auth(client, "E101")).status_code == 403
    for name in ("headcount", "leave-utilisation", "ticket-sla"):
        assert client.get(f"/api/reports/{name}", headers=auth(client, "M01")).status_code == 200
        assert client.get(f"/api/reports/{name}", headers=auth(client, "HR01")).status_code == 200


def test_outbox_send_is_restricted(client):
    body = {"to_emails": ["e101@atliq.com"], "subject": "Hello", "body": "Hi there"}
    assert client.post("/api/outbox", json=body, headers=auth(client, "E101")).status_code == 403
    assert client.post("/api/outbox", json=body, headers=auth(client, "M01")).status_code == 201
    assert client.get("/api/outbox", headers=auth(client, "HR01")).json()[0]["subject"] == "Hello"


def test_policies_are_read_only_and_safe(client, settings):
    folder = settings.policies_dir
    folder.mkdir()
    (folder / "leave-policy.md").write_text("# Leave Policy\nTwenty days.", encoding="utf-8")
    (folder / "Bad Name.md").write_text("# nope", encoding="utf-8")
    headers = auth(client, "E101")
    assert [p["name"] for p in client.get("/api/policies", headers=headers).json()] == ["leave-policy"]
    assert client.get("/api/policies/leave-policy", headers=headers).json()["title"] == "Leave Policy"
    assert client.get("/api/policies/missing", headers=headers).status_code == 404
    assert client.get("/api/policies/..%2F..%2Fsecret", headers=headers).status_code in (404, 400)
    assert client.post("/api/policies", headers=headers).status_code == 405


# ------------------------------------------------------------------ CORS and rate limiting
def test_cors_allows_only_configured_origins(client):
    allowed = client.options("/api/auth/login", headers={
        "Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "authorization,content-type"})
    assert allowed.headers.get("access-control-allow-origin") == "http://localhost:5173"
    blocked = client.options("/api/auth/login", headers={
        "Origin": "https://evil.example", "Access-Control-Request-Method": "POST"})
    assert "access-control-allow-origin" not in blocked.headers


def test_login_is_rate_limited(client, monkeypatch, settings):
    monkeypatch.setattr(settings, "rate_limit_login", "3/minute")
    monkeypatch.setattr(limiter, "enabled", True)
    limiter.reset()
    try:
        codes = [client.post("/api/auth/login", json={"login": "E101", "password": "wrong-password"}).status_code
                 for _ in range(5)]
    finally:
        limiter.reset()
    assert codes == [401, 401, 401, 429, 429]
    assert client.get("/health").status_code == 200  # health is exempt


# ------------------------------------------------------------------ seed accounts and migration
def test_seed_creates_demo_accounts_only_when_passwords_are_configured(client, settings, monkeypatch):
    from hrms.seed import DEMO_ACCOUNTS, seed_demo_accounts

    for _, field in DEMO_ACCOUNTS:
        monkeypatch.setattr(settings, field, None)
    assert seed_demo_accounts() == []
    with acting_as(SYSTEM_USER):
        from hrms.employee_manager import EmployeeManager
        from hrms.schemas import EmployeeCreate

        for emp_id in ("E001", "E003", "E004"):
            EmployeeManager().add_employee(EmployeeCreate(emp_id=emp_id, name=f"Demo {emp_id}", email=f"{emp_id}@atliq.com"))
    monkeypatch.setattr(settings, "demo_password_hr", SecretStr("hr-demo-password"))
    monkeypatch.setattr(settings, "demo_password_employee", SecretStr("emp-demo-password"))
    assert seed_demo_accounts() == ["E001", "E004"]
    assert client.post("/api/auth/login", json={"login": "E001", "password": "hr-demo-password"}).status_code == 200
    assert client.post("/api/auth/login", json={"login": "E003", "password": "x" * 10}).status_code == 401


def test_migration_0004_adds_user_accounts(tmp_path, monkeypatch):
    import sqlite3

    from alembic.config import Config

    from alembic import command
    from hrms import config
    from hrms.config import BACKEND_DIR

    db_file = tmp_path / "m4.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    config.get_settings.cache_clear()
    try:
        cfg = Config(str(BACKEND_DIR / "alembic.ini"))
        cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
        command.upgrade(cfg, "head")
        with sqlite3.connect(db_file) as con:
            columns = [row[1] for row in con.execute("pragma table_info(user_accounts)")]
        assert columns == ["emp_id", "password_hash", "created_at", "last_login_at"]
    finally:
        config.get_settings.cache_clear()
