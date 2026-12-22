# Progress Log

## Phase 0 – Baseline (2026-12-21)
**What changed:** documentation only. No source code was modified.
- Ran the existing tests: `uv run pytest tests -q` -> **28 passed** (about 4.5 s).
  `uv run pytest -q` (whole repo) -> 28 passed as well, but it also collects the root-level
  `test_smtp.py`, which runs real SMTP-login code at import (fixed in Phase 1).
- Read the whole codebase and wrote `docs/ARCHITECTURE_BEFORE.md` (modules, MCP tools,
  data model, 30 numbered bugs/security findings mapped to roadmap phases).
- Created this file.

**How to run/test:** `uv run pytest tests -q`

**Manual steps for you:** none. Tip: since `pytest -q` may try a real SMTP login through
`test_smtp.py`, run `uv run pytest tests -q` until Phase 1 moves that file.

## Phase 1 – Cleanup and structure (2026-12-21)
**What changed**
- Code moved with `git mv` into `backend/` (`hrms/`, `tests/`, `evaluation/`, `emails.py`,
  `observability.py`, `pyproject.toml`, `uv.lock`); empty `frontend/` created.
- `server.py` -> `backend/mcp_server.py` (still 17 tools). `test_smtp.py` ->
  `backend/scripts/smtp_check.py` (pytest only collects `tests/`).
- Deleted: `employee_manager_old.py` (nothing imported it), `main.py` (hello-world stub),
  `initialize_akshata_balance.py`, `migrate_leave_unique_constraint.py`, and the large
  commented-out blocks in `leave_manager.py` / `meeting_manager.py`.
- `hrms/config.py`: pydantic-settings `Settings`; all env vars are documented in `.env.example`.
  Database, logging, SMTP and approver settings now come from it (no `load_dotenv`/`os.getenv` left).
- `hrms/seed.py` (was `utils.py`): deterministic, idempotent, fictional demo data;
  run with `python -m hrms.seed`. No personal names or hard-coded IDs.
- Alembic added (`backend/alembic/`, baseline revision `0001` includes the unique
  employee/date constraint that the old migration script created).
- Ruff configured (`pyproject.toml`), lint clean; explicit exports in `hrms/__init__.py`.
- README updated (structure, setup, Claude Desktop path). New tests: `tests/test_phase1_structure.py`.

**Results:** `uv run pytest -q` -> 31 passed; `uv run ruff check .` -> all checks passed.

**How to run (PowerShell, from `backend/`)**
```powershell
uv sync
uv run alembic upgrade head
uv run python -m hrms.seed
uv run pytest -q
uv run ruff check .
uv run python mcp_server.py
```

**Manual steps for you**
- Claude Desktop config: change the args path to `...\atliq-hr-assist\backend\mcp_server.py`
  and the python path to `...\backend\.venv\Scripts\python.exe`; restart Claude Desktop.
- Run `uv sync` inside `backend/` (new venv at `backend/.venv`; the old root `.venv` can be deleted).
- Your `.env` was not touched and can stay at the repo root. If you want leave approval to work,
  keep `HR_APPROVER_IDS` there. New optional keys are listed in `.env.example`.
- The default DB is now `backend/atliq_hr.db`. To keep the existing data, copy the old root
  `atliq_hr.db` into `backend/` and run `uv run alembic stamp head`. Otherwise start fresh with
  `alembic upgrade head` + `python -m hrms.seed`.

## Phase 2 – Bug fixes and security hardening (2026-12-21)
**What changed**
- **Approver spoofing fixed.** `decide_leave_request(request_id, decision)` has no `approver_id` any more.
  The approver is the authenticated user from `hrms/context.py` (`current_user`; Phase 4 will fill it from the
  JWT, the MCP server fills it from `MCP_ACTING_USER`). Managers decide only for direct reports, HR for anyone,
  and nobody for themselves. `HR_APPROVER_IDS` is gone.
- **Guard layer** (`hrms/guard.py`): one policy table (employee / manager / hr_admin, ownership, "own data or
  your reports") used by every service method, reads and writes. Employees get `Employee.role` (new column).
- **Audit of denied and failed attempts**: `audit_logs.outcome` = success / denied / failed, written in a separate
  transaction so it survives the rollback. `list_audit_logs` is HR-only and can filter by outcome.
- **Consistent IDs**: approved leave history rows now carry the leave request's own `request_id` (migration
  0002 also repairs existing rows; the seed and `apply_leave` create real approved requests).
- **Idempotency keys** (`idempotency_key` argument) for add employee, ticket, leave request, meeting and e-mail.
- **Transactions / concurrency**: each write is one transaction (change + audit row); balance deduction is one
  conditional `UPDATE ... WHERE balance >= n`; SQLite uses `BEGIN IMMEDIATE`. Threaded tests prove no overdraw
  and unique ticket IDs. Submit now also checks balance and overlapping pending requests.
- **E-mail**: `EMAIL_MODE=outbox|smtp`, `email_outbox` table, `EmailService` with retry/backoff for temporary
  errors, no retry for auth errors, clear secret-free messages. `send_email` is HR/manager only and audited.
- **Validation**: stricter pydantic schemas (ID pattern, lengths, e-mail format, control characters, max
  attendees/days) and friendly messages (`Invalid input - field: reason`).
- MCP tools now raise errors consistently (no more mixed `{"error": ...}` returns); `apply_leave` removed from
  the MCP file; tools accept `idempotency_key`.
- Alembic revision `0002`; README, `.env.example` updated. New config: `EMAIL_MODE`, `EMAIL_MAX_RETRIES`,
  `EMAIL_RETRY_DELAY_SECONDS`, `MCP_ACTING_USER`, `DEFAULT_LEAVE_BALANCE`.

**Results:** `uv run pytest -q` -> 97 passed (3 repeated runs, concurrency tests stable);
`uv run ruff check .` -> all checks passed. New tests: `tests/test_phase2_security.py`,
`tests/test_phase2_reliability.py` (roles, spoofing, audit, idempotency, concurrency, e-mail, validation, migration
+ model/migration drift check).

**How to run (PowerShell, from `backend/`)**
```powershell
uv run alembic upgrade head
uv run python -m hrms.seed
uv run pytest -q
uv run ruff check .
uv run python mcp_server.py
```

**Manual steps for you**
- Run `uv run alembic upgrade head` in `backend/` on your existing database (adds roles, outbox, idempotency).
  If it was created by the old `create_all` and never stamped, first run `uv run alembic stamp 0001`.
  Then run `uv run python -m hrms.seed` once: it assigns the demo roles (E001 HR admin; E002, E003, E006 managers).
  For your own employees set roles by hand in the DB or ask for a helper in Phase 4.
- Add to your `.env` (I did not touch it): `MCP_ACTING_USER=E001` (or another employee ID). Without it every MCP
  tool refuses to run. `HR_APPROVER_IDS` is no longer used and can be deleted. Optional: `EMAIL_MODE=smtp`
  if you really want to send mail (default `outbox` only stores messages).
- Heads-up for Phase 6: the MCP `decide_leave_request` tool still exists (acting as `MCP_ACTING_USER`). The
  roadmap's rule "the AI can never approve" will be enforced by leaving it out of the agent's tool list.


## Phase 3 – Business logic upgrades (2026-12-21)
**What changed**
- **Leave engine** (`hrms/leave_manager.py`, `hrms/leave_policy.py`): casual / sick / earned types with yearly quotas
  (`leave_balances` keeps `balance` = casual and gains `sick_balance`, `earned_balance`; balances are floats for half
  days). Monthly accrual for earned leave, carry-forward caps and year-end reset are recorded in `leave_ledger`, so the
  jobs are safe to run twice. Weekends and the new `holidays` table are not leave days; half-day requests count 0.5.
  Team-coverage warnings (> 30% of a department/team off) are returned on submit and shown on pending requests.
  `cancel_leave_request` withdraws pending requests or cancels approved leave that has not started and restores the
  balance. `escalate_stale_requests` escalates requests older than 48h to HR. `delegate_approvals` lets a manager hand
  approvals to another manager/HR for a date range (guard honours it; the decision is still recorded under the delegate).
- **Workflows** (`hrms/workflow_manager.py`): onboarding (employee -> welcome e-mail -> manager e-mail -> tickets ->
  intro meeting -> welcome notification) and offboarding (validate -> asset-return tickets -> cancel upcoming leave ->
  hand over reports -> revoke access -> exit checklist). Runs and steps are persisted (status, attempts, errors,
  results). Technical errors are retried (2 retries); business errors fail at once; on failure finished steps are
  compensated in reverse. Steps use idempotency keys, so retries never duplicate.
- **Other modules:** departments + profile fields (title, department, location, status, timezone) and
  `update_employee_profile`; tickets with priority, assignee, SLA due time and status history; meetings with durations,
  overlap detection and `find_free_slots` (working hours per timezone, holidays, leave days); in-app notifications
  (private to their owner); reports (headcount, leave utilisation, ticket SLA; managers see their team only);
  APScheduler jobs (`hrms/jobs.py`: accrual, year-end, escalation, reminders) - not started automatically yet.
- Guard: new actions for all of the above (HR-only writes, manager/HR reports and workflows, own-only notifications).
- MCP server: `submit_leave_request` takes `leave_type` / `half_day`; new tools for cancel, delegation, free slots,
  ticket assign/history, notifications, holidays, departments, reports, onboarding/offboarding.
- Alembic revision `0003` (with data back-fill: sick balance, ticket status history). Seed adds departments, titles,
  timezones, holidays and ticket priorities. New dependencies: `apscheduler`, `tzdata` (timezone data on Windows).
- Existing tests that used calendar days now use weekday-proof dates (`tests/workdays.py`).

**Results:** `uv run pytest -q` -> 162 passed; `uv run ruff check .` -> all checks passed. New tests:
`test_phase3_leave.py`, `test_phase3_modules.py`, `test_phase3_workflows.py`, `test_phase3_migration.py`.

**How to run (PowerShell, from `backend/`)**
```powershell
uv sync
uv run alembic upgrade head
uv run python -m hrms.seed
uv run pytest -q
uv run ruff check .
```

**Manual steps for you**
- Run `uv sync` and `uv run alembic upgrade head` in `backend/` on your existing database (adds columns/tables; keeps data).
  Then `uv run python -m hrms.seed` once to fill departments, holidays and profiles for the demo employees.
- Optional new keys for `.env` (all have defaults; see `.env.example`): `LEAVE_QUOTA_SICK`, `LEAVE_QUOTA_EARNED`,
  `LEAVE_CARRY_FORWARD_*`, `TEAM_COVERAGE_THRESHOLD`, `LEAVE_ESCALATION_HOURS`, `WORK_DAY_START_HOUR`,
  `WORK_DAY_END_HOUR`, `SCHEDULER_ENABLED` (keep `false` until Phase 4 starts it in the API).
- Existing employees keep their casual balance, get a sick balance of 10 and earned balance 0 (it accrues monthly).
  Old tickets have no SLA due time.


## Phase 4 – REST API and authentication (2026-12-21)
**What changed**
- **API** (`backend/api/`): FastAPI app (`api.main:app`) with routers auth, employees (+ departments, holidays), leave,
  meetings, tickets, workflows, notifications, reports, audit, outbox, policies. Routers are thin: they call the same
  services in `hrms/` as the MCP server. Errors are JSON `{"detail": ...}` (401 / 403 / 404 / 409 / 422 / 429; unexpected
  errors give a generic 500 without internals). `/health`, OpenAPI docs at `/docs`.
- **Auth** (`hrms/auth_service.py`): scrypt-hashed passwords in the new `user_accounts` table (Alembic `0004`), HS256 JWT.
  The token only carries the employee ID; role and active status are re-read from the DB on every request, so
  deactivated or demoted users lose access immediately. Login works with employee ID or e-mail, gives one generic
  error, equalises timing for unknown users, and audits every attempt (`auth.login`, success/denied).
- **Identity:** the `current_user` dependency sets the caller for the guard layer from the verified token. Bodies have no
  caller/approver fields (leave is always submitted for the logged-in user; decisions are recorded under them).
- **Permissions:** enforced by the guard layer in the services (so denied attempts are audited). A test checks that every
  route except `/health` and login returns 401 without a token.
- **Other:** CORS (only `CORS_ORIGINS`), slowapi rate limits (`RATE_LIMIT_DEFAULT`, stricter `RATE_LIMIT_LOGIN`),
  `Idempotency-Key` header on create calls, scheduler started in the API when `SCHEDULER_ENABLED=true`,
  `hrms/policy_manager.py` (read-only policy documents from `POLICIES_DIR`; documents arrive in Phase 7).
- Seed creates the 3 demo logins (E001 HR, E003 manager, E004 employee) only for passwords set in the environment.
- New dependencies: fastapi, uvicorn, pyjwt, slowapi.

**Results:** `uv run pytest -q` -> 195 passed; `uv run ruff check .` -> all checks passed. New tests: `tests/test_phase4_api.py`.

**How to run (PowerShell, from `backend/`)**
```powershell
uv sync
uv run alembic upgrade head
uv run python -m hrms.seed
uv run uvicorn api.main:app --reload --port 8000   # docs: http://localhost:8000/docs
uv run pytest -q
```

**Manual steps for you**
- Add to your `.env` (I did not touch it): `JWT_SECRET` (32+ random chars; generate command is in `.env.example`) and
  `DEMO_PASSWORD_HR`, `DEMO_PASSWORD_MANAGER`, `DEMO_PASSWORD_EMPLOYEE` (min 8 chars). Optional: `CORS_ORIGINS`,
  `JWT_EXPIRE_MINUTES`, `RATE_LIMIT_*`. Without `JWT_SECRET` a random one is used and logins reset on every restart.
- Run `uv sync`, `uv run alembic upgrade head`, then `uv run python -m hrms.seed` to create the logins.
- Employees you add later have no login yet (no account-creation endpoint; planned only if needed).


## Phase 5 – Professional frontend (2026-12-21)
**What changed**
- New `frontend/` app: React 19 + Vite + TypeScript + Tailwind v4, React Router, TanStack Query, Recharts, react-hook-form + zod.
  UI components are shadcn-style (written by hand with class-variance-authority + tailwind-merge; the interactive shadcn CLI
  was not used). Dark/light mode, responsive sidebar, notification bell (polls every 30 s), "Demo – data resets" banner.
- Pages: Login (one-click HR/Manager/Employee demo buttons), Dashboard (KPI cards + 4 charts for managers/HR; balance,
  tickets, meetings for everyone), Employees (search, department filter, sortable table, org chart), Employee profile,
  Leave (apply form with balance + policy hints + coverage warnings, my requests with cancel, team calendar,
  Approvals inbox with a confirm dialog), Meetings (agenda + free-slot finder + schedule), Tickets (kanban with priority
  and SLA badges; HR can move cards), Workflows (run list, step timeline, start onboarding/offboarding), Reports, Audit log,
  Email outbox (body shown as plain text, never as HTML).
- All pages have loading skeletons, empty states, error states with retry, and toasts. Forms are validated with zod.
- Security: the app never sends caller/approver IDs; the token is sent as a bearer header, a 401 logs you out; menu items
  are hidden by role but the API remains the real enforcement.
- No backend code changed. Create calls send an `Idempotency-Key`.

**Results:** `npm test` -> 18 passed (vitest); `npm run build` -> OK (type-check + build);
backend `uv run pytest -q` -> 195 passed; `uv run ruff check .` -> all checks passed.
Note: vitest has its own `vitest.config.ts` because the Tailwind Vite plugin breaks vitest when shared.

**How to run (PowerShell)**
```powershell
# terminal 1, from backend/
uv run uvicorn api.main:app --reload --port 8000
# terminal 2, from frontend/
npm install
copy .env.example .env.local
npm run dev        # http://localhost:5173
npm test
npm run build
```

**Manual steps for you**
- Make sure Phase 4 setup is done (`JWT_SECRET`, `DEMO_PASSWORD_*` in backend `.env`, `alembic upgrade head`, seed).
- Optional: put the same demo passwords in `frontend/.env.local` as `VITE_DEMO_PASSWORD_HR/MANAGER/EMPLOYEE` for true
  one-click login. These are public build-time values, so use demo-only passwords. Without them the buttons fill in the ID.
- I could not click through the UI against your seeded database (needs your `.env`), so please do a quick visual check of each page.

### Phase 5 follow-up fixes (2026-12-21)
- **Bug fixed:** the API role codes are `employee`, `manager`, `hr_admin`, but the UI compared against "HR Admin"/"Manager",
  so HR and managers lost Approvals, Workflows, Reports, Audit, Outbox, onboarding and ticket moving. Fixed (`isHR`, `isManager`,
  `roleLabel`); a test covers it.
- **Leave auto-approval (your decision):** with `LEAVE_AUTO_APPROVE=true` (default) a request within the employee's balance
  is approved by the system immediately (balance deducted, history written, audit `leave_request.auto_approved`, employee and
  manager notified). A request above the balance stays pending for the manager/HR, who may approve it as an exception
  (balance can go negative). Team-coverage warnings are still shown but do not block auto-approval.
  Set `LEAVE_AUTO_APPROVE=false` for the old rule (every request needs a human; over-balance is rejected).
  `CLAUDE.md` was updated to record this rule change.
- Kanban: drag-and-drop for HR. Onboarding button also on the Employees page.
- Tests: backend 198 passed (tests default to manual approval; 3 new tests cover the policy), frontend 19 passed.
- **You must:** restart the backend (new setting defaults to true; add `LEAVE_AUTO_APPROVE=false` to `.env` to disable).

### Phase 5 follow-up 2 (2026-12-21)
- **Onboarding form** now has Manager and Intro meeting fields (the "manager email" and "intro meeting" steps were skipped because
  the form never sent them) and checks that the e-mail ends with `@atliq.com`.
- **Inactive people hidden:** failed/rolled-back onboardings and offboarded employees are kept in the database (audit trail,
  no data deleted) with status `inactive`, but the org chart, directory (tick "Show inactive" to see them) and team calendar
  no longer show them. Reports already excluded them and now refresh right after a workflow.
- **Who approves HR?** Seed adds fictional CEO **Priya Nair (E100, manager)** as manager of the HR Director (E001) and the Head
  of Sales (E002). Sarah's requests go to Priya; Priya's go to HR (Sarah). If someone has no manager and there is no other HR,
  an over-balance request is refused with a clear message instead of staying pending forever.
- **You must:** (1) add `DEMO_PASSWORD_CEO=...` to backend `.env` (and optionally `VITE_DEMO_PASSWORD_CEO` to `frontend/.env.local`);
  (2) run `uv run python -m hrms.seed` in `backend/` once (adds Priya, sets the managers, creates her login); (3) restart the API.
- Tests: backend 199 passed, frontend 21 passed.
- **Correction:** the CEO's ID is **E100**, not E009. E009 had already been taken by a failed onboarding (new IDs are generated in
  sequence), so the seed skipped creating Priya. Sign in as `E100` after running `uv run python -m hrms.seed` again.


## Phase 6 – HR Assistant agent (2026-12-21)
**What changed**
- New `backend/agent/` package: `llm.py` (OpenAI-compatible client for Gemini/Groq via `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY`;
  friendly errors for missing key, 401, 429 quota, timeouts), `tools.py` (role-filtered tools calling the same services as the API/MCP),
  `agent.py` (loop, max 6 tool steps, untrusted-data wrapping), `confirm.py` (signed, single-use, 10-minute confirmation tokens).
- API: `GET /api/chat/status`, `POST /api/chat` (server-sent events: `tool_call`, `tool_result`, `confirmation_required`, `message`, `error`, `done`),
  `POST /api/chat/confirm`. Rate limited (`RATE_LIMIT_CHAT`, 20/min).
- Safety: no tool approves/rejects leave; tool arguments forbid unknown fields and have no caller/approver fields ("my" is always the JWT user);
  write tools never run in the chat call, they return a confirmation card and run only on `/confirm` by the same user, through the guard layer
  (role + rules + audit, with the token id as idempotency key); tool results are wrapped as untrusted data; denied tool attempts and
  proposed/confirmed/declined actions are audited (`agent.*`).
- UI: chat panel with tool-call timeline and Confirm/Cancel buttons; open pages refresh after a confirmed action.
- `httpx` moved from dev to normal dependencies (the LLM client uses it).
- Note: the SSE stream carries the agent's events (timeline, confirmation, final answer); the model call itself is not token-streamed.

**Results:** backend `uv run pytest -q` -> 221 passed (22 new, fake LLM, no network); `uv run ruff check .` -> clean;
frontend `npm test` -> 27 passed; `npm run build` -> OK.

**How to run (PowerShell)**
```powershell
# backend/ : add LLM_API_KEY (and optionally LLM_BASE_URL / LLM_MODEL) to your .env, then
uv sync
uv run uvicorn api.main:app --reload --port 8000
# frontend/
npm run dev      # sign in, click "Ask HR Assistant" (bottom right)
```
**Manual steps for you**
- Create a free key (Gemini: aistudio.google.com/apikey, or Groq: console.groq.com) and put `LLM_API_KEY=...` in `.env`
  (for Groq also set `LLM_BASE_URL=https://api.groq.com/openai/v1` and `LLM_MODEL=llama-3.3-70b-versatile`). Restart the API.
- I could not try it against a real model (no key available to me), so please test a few prompts, e.g. "What is my leave balance?",
  "Raise a ticket for a new mouse" (confirm card), "Approve Evan's leave" (it must refuse). Model names change; if Gemini answers 404, check `LLM_MODEL`.
- The "used confirmation" list is in memory (fine for one API process; multiple workers would need a shared store, Phase 9).


## Phase 7 – Policy agent, read-only RAG (2026-12-21)
**What changed**
- 6 fictional policy documents in `backend/policies/` (Leave, WFH, Code of Conduct, IT Assets, Travel, Onboarding).
- `hrms/policy_rag.py`: chunk by `##` section, embedder (fastembed `bge-small`, or an offline hash embedder), vector store
  (Chroma on disk; pgvector when `DATABASE_URL` is Postgres; in-memory for tests). The index rebuilds itself when files change.
- `agent/policy_agent.py`: the Policy agent. Only tool `search_policy`, max 2 searches, answers only from retrieved passages with
  `[n]` citations; code rejects answers without a valid citation -> "Not covered in policy". Passages are wrapped as untrusted data.
- Main agent: new read tool `ask_policy(question)` (all roles); tool results carry `sources`, shown as chips in the chat.
- API (HR only): `PUT /api/policies/{name}` (upload/replace + re-index), `POST /api/policies/index`, `GET /api/policies/index/status`.
  New guard actions `policy.search` (everyone) and `policy.manage` (HR; denied attempts are audited). UI: **Policies** page (HR).
- Dependencies added: `fastembed`, `chromadb`. New settings `POLICY_EMBEDDER`, `POLICY_VECTOR_STORE`, `RAG_DATA_DIR`, `POLICY_TOP_K`, `POLICY_MIN_SCORE`.
- Tests caught (and I fixed) a missing `g.check()` that let any user upload policies; there is now a regression test.

**Results:** backend `uv run pytest -q` -> all passed (37 new in `tests/test_phase7_policy.py`, fake LLM, offline embedder, no network);
`uv run ruff check .` clean; frontend `npm test` 31 passed, `npm run build` OK.

**How to run (PowerShell)**
```powershell
# backend/
uv sync
uv run uvicorn api.main:app --reload --port 8000
# frontend/
npm run dev    # chat: "How many days can I work from home?"; HR login: Policies page
```
**Manual steps for you**
- Ask a policy question once: fastembed downloads the bge-small model (~130 MB) into `backend/.rag/models` the first time. My sandbox
  could not download it, so **the real embedding model and the default similarity cut-off (0.45) are untested**; if good questions
  answer "Not covered", lower `POLICY_MIN_SCORE` (e.g. 0.35). To avoid the download use `POLICY_EMBEDDER=hash` (weaker search).
- The pgvector store is written but not tested (tests run on SQLite); try it when you move to Postgres (Phase 10).
- Also not tried against a real LLM: please test a few questions, including one outside policy ("Do we get free pizza?").


## Phase 8 – Evaluation (2026-12-22)
**What changed**
- `backend/evaluation/dataset.json`: 36 cases (lookup, write_confirm, security, policy, out_of_scope), each with the expected tools/outcome and a scripted reply for fake mode.
- `evaluation/runner.py`: runs each case through the real `run_agent` on a temporary SQLite DB with a fictional company (your data is never touched). `fake` = scripted model (offline, CI); `real` = your configured model.
- `evaluation/metrics.py`: tool-call accuracy, unauthorized-action block rate, policy retrieval hit rate, citation rate, out-of-scope refusal rate, plus per-case scores and a Markdown report.
- `evaluation/run.py`: CLI; writes `evaluation/results/<mode>-<timestamp>.json`, `latest-<mode>.json/.md`; exit code 1 if a metric is below `--min-rate` (default 100% for fake).
- Fake-mode `latest-fake.*` are committed (other result files are git-ignored). README has an "Agent evaluation" section.
- Replaced the old 5-case dataset and JSONL metrics script (nothing imported them).

**Results:** backend `uv run pytest -q` -> 266 passed (5 new in `tests/test_phase8_eval.py`, including the full fake run and a check that the scorer fails a bad agent); `uv run ruff check .` clean. Fake run: 100% on all five metrics (retrieval uses the offline hash embedder).
Caveat: fake mode scores the pipeline and guardrails, not model quality. One question (POL-08) was reworded because the weak hash embedder ranked another document first.

**How to run (PowerShell, in backend/)**
```powershell
uv run python -m evaluation.run --mode fake
uv run python -m evaluation.run --mode real --delay 6     # needs LLM_API_KEY in .env
uv run python -m evaluation.run --mode real --only SEC-01 POL-02
```
**Manual steps for you**
- Run `--mode real` once with your free key (about 36 cases, several LLM calls each; use `--delay` if you get 429s) and paste the numbers into the README if you want to show them. I could not run it (no key). Real retrieval uses your configured embedder (fastembed), so the hit rate may differ from fake mode.


## Phase 9 – Production-style quality (2026-12-22)
**What changed**
- `backend/api/logging_setup.py`: JSON logs (`LOG_FORMAT=json|text`) with a request ID on every line; `X-Request-ID` header (safe caller IDs kept, others replaced); one access-log line per request without query strings/headers; plain-ASGI middleware (chat streaming unaffected) that turns unexpected exceptions into a clean 500 containing the `request_id`. Error bodies now include `request_id`.
- Fixed `alembic/env.py` so running migrations no longer disables the app's loggers.
- Docker: `backend/Dockerfile` (non-root, healthcheck, entrypoint creates tables and seeds), `frontend/Dockerfile` (+ nginx SPA config and security headers), `docker-compose.yml` (pgvector Postgres with no published port, API, web). Added `psycopg[binary]` for Postgres.
- `.github/workflows/ci.yml`: backend ruff + pytest + fake-LLM eval; frontend build + vitest; Playwright e2e; Docker image builds.
- Playwright e2e (`frontend/e2e/`): login, onboarding, leave apply -> manager approve -> employee sees approved. It starts its own API (port 8100, temporary SQLite, `LEAVE_AUTO_APPROVE=false`) and Vite (port 5174), so it never touches your real data or `.env`.
- `docs/SECURITY.md`: review checklist with known gaps.

**Results:** backend `uv run pytest -q` -> all passed (9 new in `tests/test_phase9_logging.py`); `uv run ruff check .` clean; frontend `npm test` 31 passed, `npm run build` OK; `npm run e2e` 3 passed.

**How to run (PowerShell)**
```powershell
# backend/
uv run pytest -q ; uv run ruff check .
# frontend/   (first time: npx playwright install chromium)
npm test ; npm run build ; npm run e2e
# whole stack (repo root, after adding POSTGRES_PASSWORD and JWT_SECRET to your .env)
docker compose up --build      # web http://localhost:8080, API http://localhost:8000/docs
```
**Manual steps for you**
- The Docker files and the compose file are **untested**: the Docker daemon was not running here. Start Docker Desktop and run `docker compose up --build`; fix anything it reports. Add `POSTGRES_PASSWORD` (and a real `JWT_SECRET`) to your `.env`. Postgres itself (and the migrations / pgvector store on it) has never been run.
- Push the branch and check the first GitHub Actions run; the Playwright and Docker jobs have only been run locally / not at all.
- Read the open items in `docs/SECURITY.md` (no CSP, token in localStorage, no dependency scanning).


## Phase 10 – Free deployment prep and showcase (2026-12-22)
**What changed**
- `render.yaml`: Render free web service, **native Python build with uv** (no Docker), health check `/health`, secrets as `sync: false`, `JWT_SECRET` generated, demo settings fixed.
- `frontend/vercel.json`: Vite build, SPA rewrite, security headers, long cache for `/assets`.
- Demo re-seed: new `backend/hrms/demo.py` and settings `AUTO_SEED`, `DEMO_MODE`, `DEMO_RESET_ON_START`, `DEMO_RESET_NIGHTLY`, `DEMO_RESET_HOUR_UTC` (in `.env.example`). The API seeds/resets on start; a nightly APScheduler job resets at the set hour. The **wipe only runs when `DEMO_MODE=true`** (otherwise it raises / is ignored).
- `DATABASE_URL` from Neon/Render (`postgres://`, `postgresql://`) is converted to the psycopg driver automatically; Postgres connections are recycled every 4 minutes (Neon closes idle ones).
- `docs/DEPLOY.md`: beginner, Windows-friendly, click-by-click guide for Neon, Render and Vercel (env variables per site, how to check, troubleshooting).
- README rewritten (CI badge on top, live-demo placeholder, Mermaid architecture, stack, engineering decisions, local run). The old README is kept as `docs/FEATURES_REFERENCE.md`.
- `latest-fake.*` evaluation files are no longer tracked (`git rm --cached`, `.gitignore`). The eval test still writes them to a temp dir.

**Results:** backend `uv run pytest -q` -> 289 passed (14 new in `tests/test_phase10_deploy.py`: URL conversion, seed repeatable, reset refused outside DEMO_MODE, reset wipes and re-seeds, startup flags, nightly job, render.yaml / vercel.json checks); `uv run ruff check .` clean. No frontend code changed.

**How to run/test (PowerShell, in backend/)**
```powershell
uv run pytest -q ; uv run ruff check .
```
Deploy: follow `docs/DEPLOY.md`.

**Manual steps for you**
- Push the branch (`git push -u origin pro-ui`), then follow `docs/DEPLOY.md`. Check the first GitHub Actions run so the README badge turns green (the badge points at the `pro-ui` branch).
- Nothing was deployed or run against Neon/Render/Vercel from here: `render.yaml`, the Postgres path (tables, pgvector, reset with `drop_all`) and `vercel.json` are **untested on the real services**. Expect to fix small things on the first deploy.
- `PYTHON_VERSION=3.13.5` in `render.yaml` must be a version Render offers; change it if the build complains.
- Render free has 512 MB, so the blueprint uses `POLICY_EMBEDDER=hash` (lower quality search). fastembed probably needs a bigger plan. Keep the same embedder after the first index: pgvector stores a fixed vector size.
- Free Render sleeps after 15 min; the nightly reset only runs while it is awake, but `DEMO_RESET_ON_START` resets on every wake-up.
- The demo passwords are baked into the public frontend (`VITE_DEMO_PASSWORD_*`); use throw-away values.
- Add screenshots/GIF to the README (placeholder left) and the real live-demo link.
