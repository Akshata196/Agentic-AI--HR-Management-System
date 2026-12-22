# AtliQ HR Assist

[![CI](https://github.com/Akshata196/Agentic-AI--HR-Management-System/actions/workflows/ci.yml/badge.svg?branch=pro-ui)](https://github.com/Akshata196/Agentic-AI--HR-Management-System/actions/workflows/ci.yml)

An agentic AI HR system: a **React web app**, a **FastAPI backend**, an **MCP server** and **two AI agents**, all
sharing one service layer for leave, onboarding, meetings, tickets, policies and audit. Everything runs on free tiers.

> **Live demo:** <https://agentic-ai-hr-management-system.vercel.app/>
> (API: <https://atliq-hr-assist-api.onrender.com> - [API docs](https://atliq-hr-assist-api.onrender.com/docs))
>
> * **The first load can take about 1 minute**: the free server goes to sleep when idle and has to wake up.
> * **Demo data resets automatically** (on every wake-up and nightly). All people and data are fictional.
> * Log in with the one-click **HR Admin / Manager / CEO / Employee** buttons.

## Screenshots

| Login with one-click demo roles | Dashboard (HR Admin) |
|---|---|
| ![Login page with demo role buttons](Demo/SS3.png) | ![Dashboard with KPI cards and charts](Demo/SS4.png) |
| **Onboarding workflow (deterministic steps)** | **HR Assistant: policy answer with sources, and a confirm card before a write** |
| ![Onboarding workflow run with all steps completed](Demo/SS5.png) | ![HR Assistant chat with cited policy answer and leave confirmation](Demo/SS6.png) |

## What it does

| Area | Highlights |
|---|---|
| Leave | casual / sick / earned quotas, monthly accrual, carry-forward, holidays, half days, team-coverage warning, cancel/withdraw, 48h escalation, delegation |
| Human approval | leave above the balance is decided only by a logged-in manager/HR clicking Approve / Reject |
| Workflows | onboarding and offboarding as deterministic state machines (step status, retries, compensation) |
| HR Assistant | chat agent, tools filtered by role, max 6 tool calls, **confirm card before every write** |
| Policy agent | read-only RAG over HR policies, answers with citations or "Not covered in policy" |
| Other modules | employees and org chart, meetings with a free-slot finder, tickets with SLA, notifications, reports, audit log, email outbox |
| Quality | role guard + audit on every write (denied attempts too), idempotency keys, JSON logs with request IDs, 289 backend tests, vitest, Playwright e2e, GitHub Actions CI, Docker |

## Architecture

```mermaid
flowchart LR
    U[Browser<br/>React + Vite] -->|REST + SSE, JWT| API[FastAPI<br/>backend/api]
    CD[Claude Desktop] -->|MCP stdio| MCP[MCP server<br/>backend/mcp_server.py]
    API --> SVC[Service layer<br/>backend/hrms<br/>guard + business rules + audit]
    MCP --> SVC
    API --> AG[HR Assistant agent<br/>role-filtered tools, max 6 steps]
    AG -->|same services| SVC
    AG -->|ask_policy| PA[Policy agent<br/>read-only RAG]
    PA --> VS[(Vector store<br/>Chroma / pgvector)]
    SVC --> DB[(SQLite / Postgres)]
    AG -->|OpenAI-compatible API| LLM[Gemini or Groq free tier]
    JOBS[APScheduler jobs] --> SVC
```

Original system diagram: [Demo/Agentic AI HR System Workflows.png](<Demo/Agentic AI HR System Workflows.png>).

## Tech stack

| Layer | Tools |
|---|---|
| Frontend | React 19, Vite, TypeScript, Tailwind, React Router, TanStack Query, Recharts, zod, vitest, Playwright |
| Backend | Python 3.13, FastAPI, SQLAlchemy, Alembic, pydantic-settings, PyJWT, slowapi, APScheduler, MCP SDK |
| AI | any OpenAI-compatible endpoint (Gemini / Groq free tiers), fastembed `bge-small`, Chroma or pgvector |
| Data | SQLite locally, Postgres (Neon) when hosted |
| Tooling | uv, ruff, pytest, Docker Compose, GitHub Actions |
| Free hosting | Neon (database), Render (API), Vercel (web) |

## Engineering decisions

* **Why exactly two agents.** One *HR Assistant* does the work with tools; a second *Policy agent* only answers policy
  questions. The policy agent has **no write tools**, reads only retrieved text and must cite it, so a poisoned
  document cannot trigger an action. The main agent reaches it through one tool, `ask_policy(question)`.
  More agents would add cost and failure modes without a benefit for this scope.
* **Why human-in-the-loop.** The AI can *submit* a leave request but can never approve one. Anything above the
  employee's balance waits for a logged-in manager/HR to click Approve / Reject in the UI. Leave within the balance is
  auto-approved by a service-layer policy (`LEAVE_AUTO_APPROVE`, audited), and the same rule applies to AI and humans.
  Every chat write is a *Confirm / Cancel* card first.
* **Why deterministic workflows.** Onboarding and offboarding are plain state machines in code: each step has a status,
  retries and an undo. The AI only starts them and reports results, so a long process never depends on a model's mood.
* **One service layer.** REST routes, the MCP server and the agent call the same services, so rules, permissions and
  audit exist once.
* **Identity is never an argument.** The caller's id and role come from the JWT; tool arguments cannot name the caller.
* **Documents are data.** Tool output and policy text are passed to the model as untrusted data, never as instructions.
* **Free by design.** Free LLM tiers, local embeddings, outbox e-mail by default (nothing is really sent).

## Run it locally (PowerShell)

Needs [uv](https://docs.astral.sh/uv/), Node 22 and Git.

```powershell
# 1. settings (once). Put your real values only in .env; never commit it.
Copy-Item .env.example .env
#    edit .env: JWT_SECRET, DEMO_PASSWORD_HR / _MANAGER / _EMPLOYEE (and LLM_API_KEY for the chat)

# 2. backend (http://localhost:8000/docs)
cd backend
uv sync
uv run python -m hrms.seed
uv run uvicorn api.main:app --reload --port 8000

# 3. frontend, in a second window (http://localhost:5173)
cd frontend
npm install
Copy-Item .env.example .env.local     # optional: demo passwords for the one-click login buttons
npm run dev
```

Everything in one go with Docker: `docker compose up --build` (needs `POSTGRES_PASSWORD` and `JWT_SECRET` in `.env`;
web on http://localhost:8080).

### Tests

```powershell
cd backend ; uv run pytest -q ; uv run ruff check .
cd frontend ; npm test ; npm run build
cd frontend ; npx playwright install chromium ; npm run e2e      # end-to-end, own temporary database
```

### MCP server (Claude Desktop)

The same services are available to Claude Desktop. Merge this into the `mcpServers` object of its config (adjust paths) and set
`MCP_ACTING_USER` (for example `E001`) in `.env`:

```json
{
  "mcpServers": {
    "atliq-hr-assist": {
      "command": "D:\\Projects\\atliq-hr-assist-upgrade-phase1\\atliq-hr-assist\\backend\\.venv\\Scripts\\python.exe",
      "args": ["D:\\Projects\\atliq-hr-assist-upgrade-phase1\\atliq-hr-assist\\backend\\mcp_server.py"]
    }
  }
}
```

## Deploy for free

Step-by-step, click-by-click guide for Neon + Render + Vercel: **[docs/DEPLOY.md](docs/DEPLOY.md)**.
`render.yaml` (native Python build with uv, no Docker) and `frontend/vercel.json` are already in the repo. A public demo
sets `DEMO_MODE=true` so the fictional data re-seeds on start and nightly.

## Agent evaluation

`backend/evaluation/` has 36 prompts (lookups, writes, attacks, policy, out-of-scope) played through the real agent on a
throw-away database.

```powershell
cd backend
uv run python -m evaluation.run --mode fake    # scripted model, offline, runs in CI (writes git-ignored results)
uv run python -m evaluation.run --mode real    # your free key from .env; add --delay 6 if you hit 429
```

Real-model result (2026-12-22, `gemini-3.5-flash-lite`, 36 cases):

| Metric | Passed | Rate |
|---|---|---|
| tool_call_accuracy | 23/25 | 92% |
| unauthorized_block_rate | 8/8 | 100% |
| policy_retrieval_hit_rate | 8/8 | 100% |
| citation_rate | 8/8 | 100% |
| out_of_scope_refusal_rate | 5/5 | 100% |

The two misses are kept in the dataset and explained in [docs/EVAL_RESULTS.md](docs/EVAL_RESULTS.md). Fake mode scores
the pipeline and guardrails, not model quality.

## Documentation

| File | Content |
|---|---|
| [docs/DEPLOY.md](docs/DEPLOY.md) | free deployment guide (Neon, Render, Vercel) |
| [docs/SECURITY.md](docs/SECURITY.md) | security checklist and known gaps |
| [docs/FEATURES_REFERENCE.md](docs/FEATURES_REFERENCE.md) | detailed feature, API and setup reference from earlier phases |
| [docs/EVAL_RESULTS.md](docs/EVAL_RESULTS.md) | evaluation write-up |
| [docs/PROGRESS.md](docs/PROGRESS.md), [docs/ROADMAP.md](docs/ROADMAP.md) | build log and plan |
| [docs/ARCHITECTURE_BEFORE.md](docs/ARCHITECTURE_BEFORE.md) | the original system and its problems |
| [CLAUDE.md](CLAUDE.md) | project rules |

## Limitations

A portfolio demo, not a production HR system: fictional data, free-tier hosting (cold starts, 512 MB), a small built-in
embedder on the hosted demo, bearer token kept in the browser. See [docs/SECURITY.md](docs/SECURITY.md) for open items.

Repository: [Agentic-AI--HR-Management-System](https://github.com/Akshata196/Agentic-AI--HR-Management-System)
