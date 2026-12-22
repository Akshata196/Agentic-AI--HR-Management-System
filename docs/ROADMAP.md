# Upgrade Roadmap – AtliQ HR Assist (pro-ui branch)

Work through phases in order. Tick `[x]` when an item is done and tested.
Each phase ends with: tests passing, ROADMAP ticked, PROGRESS.md updated, one git commit.

---

## Phase 0 – Baseline
- [x] Run existing tests (`uv run pytest tests -q`) and record the result in PROGRESS.md
- [x] Read the whole codebase and write `docs/ARCHITECTURE_BEFORE.md`: modules, tools,
      data model, and a list of bugs / security issues found
- [x] Create `docs/PROGRESS.md`

## Phase 1 – Cleanup and structure
- [x] Restructure into `backend/` (Python) and `frontend/` (empty for now).
      Keep `hrms/` as the service layer package inside backend
- [x] Keep the MCP server working (`backend/mcp_server.py`); update README with the new
      Claude Desktop config path
- [x] Move `test_smtp.py` to `backend/scripts/` so pytest never collects it
- [x] Remove `employee_manager_old.py` (after confirming nothing imports it)
- [x] Replace `initialize_akshata_balance.py` and seed logic with a generic
      `seed` command creating fictional demo data (no real names/emails)
- [x] Replace `migrate_leave_unique_constraint.py` with Alembic migrations
- [x] Central config with pydantic-settings (all env vars documented in `.env.example`)
- [x] Add ruff config; fix lint issues
- [x] All tests pass from `backend/`

## Phase 2 – Bug fixes and security hardening
- [x] Fix approver spoofing: decisions use the authenticated user, not a passed-in id
      (temporary: a `current_user` dependency/context that Phase 4 fills from JWT)
- [x] Role-based guard layer for every write action (Employee / Manager / HR Admin)
- [x] Audit log records denied and failed attempts, not only successes
- [x] Consistent IDs between leave requests and leave history
- [x] Idempotency keys for create actions (no duplicate employees/tickets/leaves on retry)
- [x] Database transactions for multi-step writes; concurrency test for leave balance
- [x] Email: `EMAIL_MODE=outbox|smtp`; outbox table; retry + clear errors for SMTP
- [x] Input validation everywhere (pydantic), friendly error messages
- [x] Tests for every fix (especially security regression tests)

## Phase 3 – Business logic upgrades
Leave engine:
- [x] Leave types: casual, sick, earned, each with yearly quota
- [x] Monthly accrual, carry-forward cap, year-end reset
- [x] Holiday calendar; weekends excluded; half-day leave
- [x] Team coverage warning (e.g. > 30% of a team off the same day)
- [x] Cancel / withdraw request with balance restore
- [x] Escalation to HR if a manager does not act within 48h
- [x] Approval delegation when the manager is on leave
Workflows:
- [x] Onboarding as a state machine (add employee → welcome email → manager email →
      tickets → intro meeting) with step status, retries and compensation on failure
- [x] Offboarding workflow (asset return tickets, access revocation, exit checklist)
Other modules:
- [x] Departments; employee profile fields (title, department, location, status)
- [x] Tickets: priority, assignee, SLA due time, status history
- [x] Meetings: free-slot finder across attendees, working hours, timezone
- [x] Notifications table (in-app notifications)
- [x] Scheduled jobs with APScheduler: accrual, escalations, reminders
- [x] Reports service: headcount by department, leave utilisation, ticket SLA
- [x] Tests for all rules

## Phase 4 – REST API and authentication
- [x] FastAPI app with routers: auth, employees, leave, meetings, tickets, workflows,
      notifications, reports, audit, outbox, policies
- [x] JWT login; 3 demo users (HR Admin, Manager, Employee), passwords only from seed
      config / `.env.example` placeholders
- [x] Role-based permissions on every route; wire `current_user` into the guard layer
- [x] CORS, rate limiting (slowapi), `/health` endpoint, OpenAPI docs
- [x] MCP server keeps working using the same services
- [x] API tests (pytest + httpx TestClient)

## Phase 5 – Professional frontend
- [x] `frontend/`: React + Vite + TypeScript + Tailwind + shadcn/ui + React Router +
      TanStack Query + Recharts
- [x] Login page with one-click demo role buttons
- [x] App shell: sidebar, top bar, notifications bell, dark/light mode, responsive
- [x] Dashboard: KPI cards + charts (headcount, leave trend, open tickets, SLA)
- [x] Employees: searchable/sortable table, profile page, org chart
- [x] Leave: apply form (with balance + policy hints), my requests, team calendar,
      Approvals inbox for managers (Approve / Reject = human-in-the-loop)
- [x] Meetings: calendar view + free-slot finder
- [x] Tickets: kanban board with priority and SLA badges
- [x] Workflows: onboarding/offboarding progress view
- [x] Audit log and Email outbox pages; Reports page
- [x] Loading, empty and error states; toasts; form validation (zod)
- [x] "Demo – data resets" banner
- [x] Frontend builds without errors; basic component tests (vitest)

## Phase 6 – HR Assistant agent (main agent)
- [x] LLM client using OpenAI-compatible API (works with Gemini and Groq) configured by
      `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY`
- [x] `/api/chat` with streaming; tools = existing services, filtered by user role
- [x] Guard layer before every write; confirmation step for write actions
- [x] Max 6 tool steps per request; graceful message on 429 / free quota exhausted
- [x] Chat panel in UI with tool-call timeline and confirm buttons
- [x] Prompt-injection safety: tool results and documents treated as data
- [x] Tests with a fake LLM (no network in tests)

## Phase 7 – Policy agent (read-only RAG)
- [x] 6 fictional AtliQ policy docs in `backend/policies/` (Leave, WFH, Code of Conduct,
      IT Assets, Travel, Onboarding)
- [x] Ingestion: chunk by section, embed with fastembed (bge-small); Chroma locally,
      pgvector when DATABASE_URL is Postgres
- [x] Policy agent with only `search_policy`; answers with citations or
      "Not covered in policy"
- [x] Exposed to the main agent as tool `ask_policy(question)`
- [x] Source chips in chat UI; admin page to upload and re-index policies
- [x] Tests: policy agent has no write tools

## Phase 8 – Evaluation
- [x] Extend `evaluation/`: dataset of prompts with expected tools/outcomes
- [x] Metrics: tool-call accuracy, unauthorized-action block rate, policy retrieval hit
      rate, citation rate, out-of-scope refusal rate
- [x] Script to run evals with a real free-tier key (manual) and with a fake LLM (CI)
- [x] Results written to `evaluation/results/` and summarised in README

## Phase 9 – Production-style quality
- [x] Dockerfiles (backend, frontend) and `docker-compose.yml` (with Postgres)
- [x] GitHub Actions: lint + backend tests + frontend build/test on every push
- [x] Structured JSON logging with request IDs; error handling middleware
- [x] Playwright end-to-end tests: login, onboarding, leave apply → approve
- [x] Security review checklist in `docs/SECURITY.md`

## Phase 10 – Free deployment prep and showcase
- [x] `render.yaml` for backend (Render free), `vercel.json` for frontend (Vercel free),
      Neon free Postgres instructions
- [x] Auto re-seed demo data on startup / nightly
- [x] `docs/DEPLOY.md` step-by-step for the user (Windows friendly)
- [x] README rewrite: live demo link placeholder, screenshots/GIF, architecture diagram
      (Mermaid), tech stack, engineering decisions (why 2 agents, why HITL, why
      deterministic workflows), how to run locally
      (screenshots/GIF: placeholder left in README; the user adds them after the first deploy)
