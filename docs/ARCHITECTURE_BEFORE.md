# Architecture – Before the Upgrade (baseline, Phase 0)

Snapshot of the code on branch `pro-ui` before any restructuring. Written from a full
read of the source files. Nothing here was changed in Phase 0.

## 1. Overview
A Python MCP server (`server.py`, FastMCP, stdio) exposes HR tools to an MCP client
(Claude Desktop). Business logic lives in `hrms/` manager classes on top of SQLAlchemy
(SQLite by default, `DATABASE_URL` overridable). There is no API, no UI, no login.

```
MCP client (Claude Desktop)
        |  stdio
   server.py  (tools wrap managers; @observed logging)
        |
   hrms/*_manager.py  --> hrms/models.py (SQLAlchemy) --> atliq_hr.db (SQLite)
   emails.py (SMTP)       utils.py (seed data)       observability.py (logs/metrics)
```

## 2. Modules
| Path | Role |
|---|---|
| `server.py` | FastMCP server: init DB, seed, build managers, define tools + one prompt |
| `hrms/database.py` | Engine, `SessionLocal`, `Base`, `init_db()` (`create_all`) |
| `hrms/models.py` | ORM: Employee, LeaveBalance, LeaveHistory, LeaveRequest, Meeting, MeetingAttendee, Ticket, AuditLog |
| `hrms/schemas.py` | Pydantic models (no real validation constraints) |
| `hrms/employee_manager.py` | add/search/details, manager, direct reports, next ID |
| `hrms/leave_manager.py` | balance, history, legacy `apply_leave`, submit/list/decide requests (top ~50 lines are a commented-out old prototype) |
| `hrms/meeting_manager.py` | schedule/get/cancel (top is a commented-out prototype) |
| `hrms/ticket_manager.py` | create/update/list tickets |
| `hrms/audit_manager.py` | read-only listing of audit logs |
| `hrms/employee_manager_old.py` | dead code, not imported anywhere |
| `emails.py` | `EmailSender` (SMTP via smtplib) |
| `observability.py` | `@observed` decorator, workflow IDs, in-process counters, rotating log file |
| `utils.py` | `seed_services()` – fictional-ish demo data (random) |
| `initialize_akshata_balance.py` | one-off script with a real first name, hard-coded `E009` |
| `migrate_leave_unique_constraint.py` | one-off SQLite migration script (to become Alembic) |
| `test_smtp.py` | manual SMTP login script at repo root (named like a test) |
| `main.py` | placeholder "Hello" |
| `evaluation/` | `dataset.json` (tiny), `metrics.py` (20 lines), empty results |
| `policies/` | empty |
| `tests/` | `conftest.py`, `test_hrms_managers.py`, `test_emails.py` |

## 3. MCP tools (server.py)
Write: `add_employee`, `send_email`, `create_ticket`, `update_ticket_status`,
`schedule_meeting`, `cancel_meeting`, `submit_leave_request`, `decide_leave_request`.
Read: `get_employee_details`, `list_tickets`, `get_meetings`, `get_employee_leave_balance`,
`list_pending_leave_requests`, `get_leave_history`, `get_manager`, `get_direct_reports`,
`list_audit_logs`. Prompt: `onboard_new_employee` (LLM-driven, not deterministic).
`apply_leave` is defined but not registered as a tool (disabled legacy).

## 4. Data model
- `employees(emp_id PK, name, manager_id FK self, email unique, hired_date)`
- `leave_balances(emp_id PK/FK, balance int)` – single flat balance, no leave types
- `leave_history(history_id PK, emp_id, leave_date, request_id)` unique(emp_id, leave_date)
- `leave_requests(request_id PK, emp_id, start/end_date, days_requested, reason, status, approver_id, created_at, decided_at)`
- `meetings(meeting_id, meeting_dt naive, topic)` + `meeting_attendees(meeting_id, emp_id)` unique pair
- `tickets(ticket_id "T0001", emp_id, item, reason, status, created_at, updated_at)`
- `audit_logs(audit_id, action, actor_id, entity_type, entity_id, timestamp, details JSON text)`
No users/roles, departments, outbox, notifications, idempotency keys or workflow tables.
Schema is created by `create_all`; there is no migration tool.

## 5. Tests
28 tests, all pass (see PROGRESS.md). `conftest.py` gives each test a temp SQLite DB by
monkeypatching `SessionLocal` in the four managers.

## 6. Bugs and security issues found
Severity: **H** high, **M** medium, **L** low. "Phase" = where the roadmap fixes it.

### Security
1. **H – Approver spoofing (Phase 2/4).** `decide_leave_request(request_id, approver_id, decision)`
   takes `approver_id` from the caller (the LLM). The env allowlist `HR_APPROVER_IDS` only
   checks the string; anyone who knows an ID can approve. `LeaveManager.decide_leave_request`
   itself does no role check and accepts any existing employee, including the requester
   approving their own leave.
2. **H – No identity or role checks on any tool (Phase 2/4).** Every tool takes `emp_id`
   from the caller: anyone can read any balance/history, create tickets, change ticket
   status, schedule/cancel anyone's meetings, add employees or read the audit log.
3. **H – `send_email` is an open relay within the domain (Phase 2).** Arbitrary subject/body
   to any `@atliq.com` address, no audit entry, no rate limit; also uses real SMTP only
   (no outbox mode). Credentials names `CB_EMAIL`/`CB_EMAIL_PWD`.
4. **M – Writes are not audited consistently (Phase 2).** Only `submit_leave_request` and
   `decide_leave_request` write audit rows. Employee, ticket, meeting and email writes
   do not; denied/failed attempts are never logged.
5. **M – `test_smtp.py` at repo root is collected by `pytest -q`** and runs module-level
   code: with credentials present it performs a real SMTP login during test runs
   (28 tests still pass, which suggests this happens). Moves to `backend/scripts/` in Phase 1.
6. **L – Logging may include exception text** via `logger.exception`; args are not logged
   (good), but `emails.py` includes only the exception class name (good).
7. **L – `.env` is git-ignored (good)**; `logs/` and `*.db` also ignored. Two `.db` files
   exist locally (`atliq_hr.db`, `atliq_hr_before_leave_cleanup.db`) – not tracked.

### Correctness / data integrity
8. **H – Race conditions on balances (Phase 2).** `apply_leave` and `decide_leave_request`
   read balance then write without a lock or atomic UPDATE; two concurrent approvals can
   overdraw. IDs (`get_next_emp_id`, ticket IDs, leave `request_id`) are computed as
   `max+1` in Python, so concurrent creates collide.
9. **H – Leave request IDs are inconsistent (Phase 2).** `leave_requests.request_id` and
   `leave_history.request_id` are different sequences: on approval a new history
   `request_id = max(history.request_id)+1` is used instead of the request's own ID, so
   history cannot be joined to the request. The seed code also numbers history per leave.
10. **M – Leave days count weekends** (`end - start + 1`); no holidays, half-days,
    leave types, quotas or accrual (Phase 3).
11. **M – `decide_leave_request` mutates the request before validating** balance and
    overlaps; it relies on the final rollback. Works, but fragile. Pending-request
    overlap is not checked: the same dates can be requested many times.
12. **M – `submit_leave_request` does not check the balance** at submission time.
13. **M – No idempotency (Phase 2).** Retried `add_employee`, `create_ticket`,
    `submit_leave_request` create duplicates (employee at least fails on unique email).
14. **M – `schedule_meeting` conflict check is exact-datetime equality only** (no duration,
    overlapping meetings allowed); naive datetimes: `tzinfo` is stripped silently, so the
    timezone is lost. `cancel_meeting` deletes the whole meeting for every attendee
    when any attendee asks.
15. **M – Ticket status transitions unrestricted** (Closed -> Open etc.); no history.
16. **M – No input validation** (Phase 2): schemas have no length/format limits;
    `EmployeeCreate.email` is a plain string, `name` can be empty, `list_audit_logs` limit
    only validated in the manager, `item`/`reason`/`topic` unbounded (DB column limits
    are not enforced by SQLite).
17. **M – Hired date uses `date.today` (server local), timestamps use UTC** – mixed
    conventions; `DateTime` columns without timezone for meetings.
18. **L – Employee delete cascades** to leave, meetings and tickets (`cascade="all, delete-orphan"`)
    – a hard-delete path exists in the ORM though no tool uses it.
19. **L – `get_employee_details` returns `hired_date` as a `date` object**, not a string.
20. **L – `observed` treats a returned `{"error": ...}` dict as failure but most tools
    raise instead; behaviour is mixed** (`submit_leave_request` and `decide_leave_request`
    return error dicts, others raise).
21. **L – Seed data is random** (`random` without seed) so tests/demos are not
    reproducible, and it runs automatically on every server start (`server.py`).

### Structure / hygiene
22. Business-logic duplication risk: validation (email domain, approver allowlist) lives in
    `server.py`, not in the service layer, so a future API would bypass it (Phase 2/4).
23. Config is scattered `os.getenv` calls in `server.py`, `database.py`, `emails.py`,
    `observability.py` (Phase 1: pydantic-settings).
24. `observability.py` configures logging and creates `logs/` at import time with a
    relative path (depends on cwd); `StreamHandler()` writes to stderr (OK for stdio MCP).
25. Dead/old code: `employee_manager_old.py`, large commented-out blocks at the top of
    `leave_manager.py` and `meeting_manager.py`, `main.py` placeholder, personal-name
    script `initialize_akshata_balance.py` (Phase 1).
26. `hrms/__init__.py` uses `from hrms.schemas import *`.
27. `pyproject.toml` has `pytest` as a runtime dependency; no ruff, no dev group, no
    pydantic-settings/alembic.
28. `conftest.py` patches `SessionLocal` only in four managers, **not** in
    `audit_manager`, so any test of `AuditManager` would hit the real `atliq_hr.db`.
29. README hard-codes a local absolute path in the Claude Desktop config example.
30. No linter configured; style is inconsistent (mixed indentation in `leave_manager.py`).
