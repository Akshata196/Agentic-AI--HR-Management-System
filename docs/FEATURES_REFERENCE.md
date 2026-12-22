> **Detailed reference (earlier phases).** This is the previous full README, kept for the feature, API and setup details.
> The current overview is in [README.md](../README.md); some details below (setup paths, test counts) are older.
> Note: `latest-fake.*` evaluation results are no longer committed; regenerate them with `uv run python -m evaluation.run --mode fake`.

# 🤖 Agentic AI HR Management System

An **Agentic AI-powered HR Management System** built using **Python, Model Context Protocol (MCP), and Claude Desktop**. The system enables natural-language interaction with HR operations by allowing an AI assistant to invoke structured tools for employee management, onboarding, email automation, meeting scheduling, leave management, and IT ticket handling.

The project demonstrates how an LLM-powered assistant can coordinate multiple business operations while relying on application-level validation, business logic, database operations, and authorization checks.

The system follows a layered architecture that separates the conversational AI client, MCP integration, business logic, and database operations.

![Agentic AI HR Management System Architecture and Workflows](<Demo/Agentic AI HR System Workflows.png>)

The architecture infographic summarizes the system components and the employee onboarding, human-in-the-loop leave approval, and multi-attendee meeting scheduling workflows.

## 📌 Table of Contents

- [Project Overview](#-project-overview)
  - [Project Objectives](#project-objectives)
- [Key Features](#-key-features)
  - [Employee Management](#-1-employee-management)
  - [Email Automation](#-2-email-automation)
  - [Meeting Management](#-3-meeting-management)
  - [Leave Management](#-4-leave-management)
  - [IT Ticket Management](#-5-it-ticket-management)
  - [Agentic AI Workflow Automation](#-6-agentic-ai-workflow-automation)
  - [Human-in-the-Loop Approval](#-7-human-in-the-loop-hitl-approval)
  - [Authorization and Security](#-8-authorization-and-security)
  - [Audit Logging and Observability](#-9-audit-logging-and-observability)
- [Agentic AI Workflows](#-agentic-ai-workflows)
  - [Employee Onboarding](#workflow-1-employee-onboarding)
  - [Leave Request Approval](#workflow-2-leave-request-approval)
  - [Shared Meeting Scheduling](#workflow-3-shared-meeting-scheduling)
- [System Architecture](#-system-architecture)
  - [Architecture Components](#architecture-components)
  - [Request Lifecycle](#request-lifecycle)
- [Technology Stack](#-technology-stack)
- [Project Structure](#-project-structure)
  - [Important Modules](#important-modules)
- [Database Design](#-database-design)
  - [Audit Log Fields](#audit-log-fields)
- [Human-in-the-Loop Leave Approval](#-human-in-the-loop-hitl-leave-approval)
  - [Leave Request Lifecycle](#leave-request-lifecycle)
  - [Authorization Configuration](#authorization-configuration)
  - [Verified Example](#verified-example)
- [Security and Authorization](#-security-and-authorization)
  - [Environment Variables](#environment-variables)
  - [Security Practices](#security-practices)
- [Installation and Setup](#-installation-and-setup)
  - [Prerequisites](#prerequisites)
  - [Clone the Upgraded Branch](#1-clone-the-upgraded-branch)
  - [Install Dependencies](#2-install-dependencies)
  - [Create the Local Environment File](#3-create-the-local-environment-file)
  - [Initialize or Verify the Database](#4-initialize-or-verify-the-database)
  - [Start the MCP Server](#5-start-the-mcp-server)
- [Claude Desktop Integration](#-claude-desktop-integration)
- [Testing and Validation](#-testing-and-validation)
  - [Manually Verified Scenarios](#manually-verified-scenarios)
  - [Recommended Regression Tests](#recommended-regression-tests)
- [Observability and Audit Logging](#-observability-and-audit-logging)
- [Demo Screenshots and Architecture Image](#-demo-screenshots-and-architecture-image)
- [Limitations and Future Improvements](#-limitations-and-future-improvements)
- [Learning Outcomes](#-learning-outcomes)
- [Conclusion](#-conclusion)
- [Repository](#repository)

---

## 📌 Project Overview

Traditional HR workflows involve multiple manual steps, applications, and interactions. This project demonstrates how an Agentic AI assistant can coordinate these operations through natural-language instructions.

Using Claude Desktop integrated with a Python MCP server, users can request HR tasks conversationally. Claude selects the relevant tools and may sequence multiple operations to accomplish a larger workflow, such as employee onboarding.

The application separates the LLM interface from deterministic business logic. The Python server validates tool inputs, invokes manager modules, interacts with the database, and applies authorization rules where implemented.

### Project Objectives

- Automate multi-step HR workflows through natural-language interaction.
- Integrate Claude Desktop with Python applications using MCP.
- Provide modular employee, leave, meeting, ticket, and email functionality.
- Introduce human approval for leave decisions.
- Restrict leave decisions to the requester's manager or HR, based on the logged-in user's role.
- Record important leave-request events for traceability.
- Improve meeting scheduling with multiple attendees and conflict validation.
- Support automated testing and application observability.


---

## ✨ Key Features

### 👨‍💼 1. Employee Management

- Add and manage employee records through supported HR operations.
- Retrieve employee information.
- Support employee identifier validation in HR workflows.
- Retrieve and initialize employee leave balances.
- Support manager-related information used by onboarding workflows.

### 📧 2. Email Automation

- Welcome-email functionality.
- Manager notification support.
- `EMAIL_MODE=outbox` (default) saves every message to the `email_outbox` table; `EMAIL_MODE=smtp` sends via Gmail SMTP with retries and clear error messages.
- HTML email support.
- File attachment support where implemented.
- Environment-based email configuration.

Email credentials are loaded from local environment configuration and should never be committed to the repository.

### 📅 3. Meeting Management

- Schedule meetings with a topic and date/time.
- Cancel scheduled meetings.
- Associate multiple employees with a shared meeting.
- Validate employee IDs before scheduling.
- Check attendee scheduling conflicts.
- Maintain meeting and attendee records.

The meeting manager supports a shared meeting record with multiple attendee associations, avoiding duplicate meetings for the same session.

### 📝 4. Leave Management

- Three leave types (casual, sick, earned) with yearly quotas; earned leave accrues monthly, with a
  carry-forward cap and a year-end reset (all configurable in `.env`).
- Weekends and the company holiday calendar are not counted; half-day requests count 0.5 day.
- Team-coverage warning when more than 30% of a team would be off on the same day.
- Submit, withdraw (pending) or cancel (approved, not started) requests; the balance is restored.
- Pending requests that nobody decides within 48 hours are escalated to HR.
- A manager can delegate approvals to a colleague while away.
- Approve or reject through the explicit, human-only decision workflow.
- Create leave-history entries for approved leave dates and deduct the right balance.
- Record submission and decision events in the audit log; in-app notifications for everyone involved.

### 🧩 Phase 3 modules

- **Departments and profiles:** title, department, location, status and timezone per employee.
- **Tickets:** priority (low/medium/high/urgent) with an SLA due time, assignee, full status history.
- **Meetings:** overlap detection with durations and a free-slot finder across attendees (working hours,
  weekends, holidays, leave days and timezones respected).
- **Workflows:** onboarding and offboarding are deterministic state machines with per-step status, retries
  and compensation (undo) when a step fails.
- **Notifications, reports** (headcount, leave utilisation, ticket SLA) and **scheduled jobs** (APScheduler:
  accrual, year-end reset, escalation, reminders; started by the API when `SCHEDULER_ENABLED=true`).

### 🎫 5. IT Ticket Management

- Support ticket-related operations through the ticket manager.
- Support equipment-related workflows where exposed through MCP tools.
- Keep ticket business logic separate from tool definitions.
- Return structured results for supported operations.

Examples from the original project include laptop and ID card requests. Exact ticket operations depend on the tools registered by the current server.

### 🤖 6. Agentic AI Workflow Automation

Claude Desktop can coordinate several HR tools to accomplish a multi-step task.

For example, onboarding may involve:

1. Creating an employee profile.
2. Notifying the manager.
3. Sending a welcome email.
4. Raising relevant IT equipment tickets.
5. Scheduling an onboarding meeting.

The LLM selects tools and determines their sequence based on the user's request and available tool descriptions. The application executes the underlying operations and returns results to Claude.

### 🧑‍⚖️ 7. Human-in-the-Loop (HITL) Approval

- Leave requests begin in a pending state.
- Pending requests can be retrieved for review.
- The requester's manager (or HR) must explicitly approve or reject a request; nobody can decide their own.
- Leave balance is deducted only when approval succeeds.
- Approval and rejection decisions are recorded in the audit log.

### 🗨️ HR Assistant (AI chat, Phase 6)
A chat panel (button "Ask HR Assistant", bottom right) lets users ask in plain language. One agent, tools filtered by the
logged-in user's role, **max 6 tool calls per request**. Reads run at once; every **write** (apply for leave, ticket, meeting,
onboarding/offboarding) only produces a *Confirm / Cancel* card: nothing changes until the user clicks, and the normal
guard layer (role + business rules + audit) runs at that moment. The agent has **no tool to approve or reject leave** and
no argument that names the caller; its identity is always the JWT user. Tool results are passed to the model as untrusted data.

Set up (free tier): in your own `.env` set `LLM_API_KEY` (Google Gemini or Groq key; see `.env.example` for `LLM_BASE_URL` / `LLM_MODEL`).
API: `GET /api/chat/status`, `POST /api/chat` (server-sent events), `POST /api/chat/confirm`. Tests use a fake LLM, so no key is needed to run them.

### 📚 Policy agent (read-only RAG, Phase 7)
The HR Assistant hands policy questions ("How many days can I work from home?") to a second agent through one tool,
`ask_policy(question)`. The Policy agent has **only `search_policy`** (no write tools), answers **only from retrieved passages**,
must cite them (`[1]`), and says **"Not covered in policy"** otherwise (the code rejects answers without a valid citation).
Policy text is treated as data, never as instructions. The chat shows *source chips* (policy and section).
Six fictional documents live in `backend/policies/`; HR can upload/replace documents and re-index on the **Policies** page
(`PUT /api/policies/{name}`, `POST /api/policies/index`, `GET /api/policies/index/status`).
Retrieval: chunk by `##` section, embed with fastembed `bge-small` (local, free; ~130 MB downloaded on the first question),
store in Chroma (`backend/.rag/`) or pgvector when `DATABASE_URL` is Postgres. Settings: `POLICY_*` in `.env.example`.

### 🔐 8. Authorization and Security

- Three roles (`employee`, `manager`, `hr_admin`) enforced by one guard layer (`backend/hrms/guard.py`).
- The caller's identity and role come from the authenticated user (`hrms/context.py`), never from tool arguments.
- Denied and failed attempts are written to the audit log, not only successes.
- Create actions accept an `idempotency_key`, so retries cannot create duplicates.
- Credentials are configured through environment variables.
- Local database files, logs, and `.env` are excluded through `.gitignore`.
- The legacy direct-leave MCP wrapper is disabled in the upgraded version.

Until the Phase 4 login (JWT) exists, the MCP server acts as the single employee named in `MCP_ACTING_USER`.

### 📋 9. Audit Logging and Observability

- Record leave-request submission events.
- Record approval and rejection events.
- Record denied (`outcome=denied`) and failed (`outcome=failed`) attempts, with the reason.
- Capture actor, action, entity, timestamp, and details.
- Retrieve audit records through the audit manager.
- Use application logging and observation wrappers to assist debugging.

---

## 🔄 Agentic AI Workflows

### Workflow 1: Employee Onboarding

```text
User requests employee onboarding
                 |
                 v
         Claude Desktop
                 |
                 v
      Plan and select MCP tools
                 |
                 v
        Create employee profile
                 |
                 v
        Notify manager / email
                 |
                 v
       Raise relevant IT tickets
                 |
                 v
       Schedule onboarding meeting
                 |
                 v
        Return results to user
```

The actual sequence depends on the request, the tools available, and the outcome of each operation.

### Workflow 2: Leave Request Approval

```text
Employee submits leave request
                 |
                 v
         Validate request
                 |
                 v
       Store request as pending
                 |
                 v
        Record submission event
                 |
                 v
       Authorized approver reviews
                 |
                 v
           Approve or reject
              /         \
             /           \
         Reject          Approve
           |                |
           v                v
     Set rejected      Validate balance
         status        and conflicts
                            |
                            v
                     Create leave history
                            |
                            v
                    Deduct leave balance
                            |
                            v
                   Record decision event
                            |
                            v
                      Return result
```

### Workflow 3: Shared Meeting Scheduling

```text
User requests meeting
          |
          v
Validate meeting details
          |
          v
Collect attendee IDs
          |
          v
Validate all employees
          |
          v
Check scheduling conflicts
          |
          v
Create one meeting record
          |
          v
Create attendee associations
          |
          v
Return meeting details
```

---

## 🏗️ System Architecture

The system follows a layered architecture that separates the conversational AI client, MCP integration, business logic, and database operations.

![Agentic AI HR Management System Architecture and Workflows](<Demo/Agentic AI HR System Workflows.png>)

The architecture infographic summarizes the system components and the employee onboarding, human-in-the-loop leave approval, and multi-attendee meeting scheduling workflows.



```text
                      User Prompt
                           |
                           v
                 Claude Desktop (LLM)
                           |
                           v
              Model Context Protocol (MCP)
                           |
                           v
                    Python MCP Server
                    backend/mcp_server.py
                           |
          +----------------+----------------+
          |                |                |
          v                v                v
   Employee Manager   Leave Manager   Meeting Manager
          |                |                |
          +----------------+----------------+
                           |
             +-------------+-------------+
             |             |             |
             v             v             v
       Ticket Manager  Audit Manager  Email Utilities
             |             |             |
             +-------------+-------------+
                           |
                           v
                    Database Layer
                      SQLAlchemy
                           |
                           v
                         SQLite
```

### Architecture Components

| Component | Responsibility |
|---|---|
| Claude Desktop | Natural-language interface and MCP client |
| MCP | Standardized protocol for tool discovery and invocation |
| `backend/mcp_server.py` | Registers MCP tools, validates inputs, and routes calls |
| Employee manager | Employee operations and leave-balance initialization |
| Leave manager | Leave submission, decisions, balances, and history |
| Meeting manager | Meeting scheduling, attendees, conflicts, and cancellation |
| Ticket manager | Ticket-related business logic |
| Audit manager | Audit-log retrieval |
| Email utilities | Email functionality |
| SQLAlchemy | ORM and database access |
| SQLite | Local relational data storage |
| Observability module | Instrumentation and diagnostic support |

### Request Lifecycle

1. The user enters a request in Claude Desktop.
2. Claude selects an appropriate MCP tool.
3. The MCP client invokes the Python server.
4. The server validates the parameters and applies relevant authorization checks.
5. The corresponding manager executes the business operation.
6. The database layer reads or updates records as required.
7. Relevant audit events are recorded.
8. The server returns a structured result.
9. Claude communicates the result to the user.

---

## 🛠️ Technology Stack

| Category | Technology |
|---|---|
| Programming language | Python 3.13 |
| AI interface | Claude Desktop |
| Integration protocol | Model Context Protocol (MCP) |
| Business logic | Python |
| ORM | SQLAlchemy |
| Database | SQLite |
| Data validation | Pydantic |
| Email | Gmail SMTP |
| Configuration | `python-dotenv` / environment variables |
| Package manager | `uv` |
| Automated testing | `pytest` |
| Logging | Python logging |
| Version control | Git and GitHub |

---

## 📂 Project Structure

```text
atliq-hr-assist/
├── backend/
│   ├── alembic/              # Alembic migrations (alembic/versions/0001_baseline_schema.py)
│   ├── alembic.ini
│   ├── evaluation/
│   ├── hrms/                 # service layer (business logic)
│   │   ├── config.py         # pydantic-settings: every env var
│   │   ├── seed.py           # fictional demo data: python -m hrms.seed
│   │   ├── audit_manager.py, employee_manager.py, leave_manager.py, leave_policy.py,
│   │   ├── meeting_manager.py, ticket_manager.py, directory_manager.py (departments, holidays),
│   │   ├── notification_manager.py, workflow_manager.py, report_manager.py, jobs.py,
│   │   ├── guard.py, models.py, schemas.py, database.py
│   ├── scripts/smtp_check.py # manual SMTP login check (not a test)
│   ├── tests/
│   ├── emails.py
│   ├── mcp_server.py         # MCP server entry point
│   ├── observability.py
│   └── pyproject.toml
├── frontend/                 # React + Vite + TypeScript + Tailwind web app (Phase 5)
├── docs/
├── Demo/
├── .env.example
└── CLAUDE.md
```

### Important Modules

| File | Description |
|---|---|
| `backend/mcp_server.py` | MCP server and tool registration |
| `backend/hrms/config.py` | Central settings (pydantic-settings) |
| `backend/hrms/seed.py` | Fictional demo-data seeding |
| `backend/hrms/employee_manager.py` | Employee operations and balance initialization |
| `backend/hrms/leave_manager.py` | Leave requests, decisions, cancel, accrual, escalation, delegation |
| `backend/hrms/leave_policy.py` | Leave types, quotas, carry-forward, working-day rules |
| `backend/hrms/workflow_manager.py` | Onboarding / offboarding state machines |
| `backend/hrms/jobs.py` | APScheduler jobs |
| `backend/hrms/meeting_manager.py` | Meeting scheduling and attendee management |
| `backend/hrms/ticket_manager.py` | Ticket business logic |
| `backend/hrms/audit_manager.py` | Audit-log retrieval |
| `backend/hrms/models.py` | SQLAlchemy database models |
| `backend/hrms/schemas.py` | Structured request schemas |
| `hrms/database.py` | Database configuration |
| `emails.py` | Email functionality |
| `observability.py` | Instrumentation and logging support |
| `utils.py` | Supporting utilities |
| `tests/` | Automated tests |
| `evaluation/` | Evaluation code and data |

---

## 🗄️ Database Design

The application uses SQLAlchemy models with SQLite for local development.

Core entities include:

| Entity | Purpose |
|---|---|
| Employee | Employee records and identifiers |
| LeaveBalance | Available leave balance |
| LeaveRequest | Submitted requests and decision state |
| LeaveHistory | Recorded approved leave dates |
| Meeting | Meeting details |
| MeetingAttendee | Employee associations for meetings |
| Ticket | Ticket-related records |
| AuditLog | Important application events |

### Audit Log Fields

The audit model includes:

- `audit_id`
- `action`
- `actor_id`
- `entity_type`
- `entity_id`
- `timestamp`
- `details`

Example leave events:

- `leave_request.submitted`
- `leave_request.approved`
- `leave_request.rejected`

**Known limitation:** the current implementation generates leave-history request identifiers separately from `LeaveRequest.request_id`. This can make direct traceability harder and should be corrected before relying on that linkage for production reporting.

---

## 🧑‍⚖️ Human-in-the-Loop (HITL) Leave Approval

The upgraded implementation separates submission from the decision to approve or reject a leave request.

### Leave Request Lifecycle

| State | Meaning |
|---|---|
| `pending` | Awaiting a decision by the requester's manager or HR |
| `approved` | Approved by the logged-in manager/HR user (balance deducted atomically) |
| `rejected` | Rejected by the logged-in manager/HR user |

### Who may decide

There is no `approver_id` argument any more. The approver is the **authenticated user**:

| Caller | May decide |
|---|---|
| Employee | nothing |
| Manager | requests of their direct reports (never their own) |
| HR admin | any request except their own |

For the MCP server, set the acting user in `.env` (role is read from the database):

```dotenv
MCP_ACTING_USER=E003
```

### Verified Example

During local testing:

- Employee E010 submitted request #4 for 10 November 2026.
- The request remained pending after submission.
- An attempt by E002 to approve the request was rejected.
- E001 successfully approved the request.
- The balance changed from 15 to 14 days.
- One leave-history entry was confirmed for 10 November 2026.
- Audit events recorded submission by E010 and approval by E001.

This confirms the tested flow separates submission, authorization, approval, balance deduction, and audit recording.

---

## 🔐 Security and Authorization

### Environment Variables

The project uses environment variables for settings and credentials. Example configuration:

```dotenv
CB_EMAIL=your-bot-account@example.com
CB_EMAIL_PWD=your-gmail-app-password
LOG_LEVEL=INFO
HR_ALLOWED_EMAIL_DOMAIN=atliq.com
DATABASE_URL=sqlite:///./atliq_hr.db
MCP_ACTING_USER=E001
EMAIL_MODE=outbox
```

Values above are placeholders. Use appropriate local settings.

### Security Practices

- Never commit `.env`.
- Never hardcode real passwords or API keys.
- Keep local database files out of Git.
- Roles and ownership are checked in the service layer for every read and write.
- Validate employee IDs and request inputs.
- Enforce authorization at the server entry point and any other exposed operation.
- Avoid treating a caller-supplied employee ID as proof of identity.

Role checks live in `backend/hrms/guard.py`. Real login (JWT) arrives in Phase 4; until then the MCP server acts as one configured user.

---

## 🚀 Installation and Setup

### Prerequisites

- Python version compatible with `.python-version` and `pyproject.toml`
- `uv`
- Claude Desktop
- Git

### 1. Clone the upgraded branch

```bash
git clone --branch upgrade-hitl https://github.com/Akshata196/Agentic-AI--HR-Management-System.git
cd Agentic-AI--HR-Management-System
```

### 2. Install dependencies

```powershell
cd backend
uv sync
```

All backend commands below are run from the `backend/` folder.

### 3. Create the local environment file

PowerShell:

```powershell
Copy-Item .env.example .env
```

Run this from the repository root (a `.env` in `backend/` also works). Edit `.env` and configure the values needed for your local environment. Keep actual credentials private.

### 4. Initialize or verify the database

The schema is managed by Alembic. From `backend/`:

```powershell
uv run alembic upgrade head      # create / upgrade tables (Phase 2 adds roles, outbox, idempotency)
uv run python -m hrms.seed       # optional: fictional demo data (idempotent)
```

Already have a database from before the restructure? It is not moved automatically (the default
is now `backend/atliq_hr.db`). Copy your old `atliq_hr.db` there, then run
`uv run alembic stamp head` so Alembic treats it as up to date. Back it up first.

### 5. Start the MCP server

From `backend/`:

```powershell
uv run python mcp_server.py
```

The server is designed to communicate with an MCP client; it does not necessarily serve a browser-based webpage.

### 6. Start the REST API (Phase 4)

Add `JWT_SECRET` and the three `DEMO_PASSWORD_*` values to your `.env` (see `.env.example`), then from `backend/`:

```powershell
uv run alembic upgrade head      # adds the user_accounts table
uv run python -m hrms.seed       # creates demo data and the 3 demo logins
uv run uvicorn api.main:app --reload --port 8000
```

* Interactive docs: http://localhost:8000/docs (log in with `POST /api/auth/login`, then **Authorize**).
* Demo logins: `E001` HR Admin, `E003` Manager, `E004` Employee (passwords = your `DEMO_PASSWORD_*`).
* Every route except `/health` and `/api/auth/login` needs `Authorization: Bearer <token>`. Identity and role
  come from the token (role re-read from the database); request bodies never carry the caller's identity.
* Permissions are enforced by the shared guard layer, so denied attempts show up in the audit log (`GET /api/audit`).
* Create calls accept an `Idempotency-Key` header. Login is rate limited (`RATE_LIMIT_LOGIN`); CORS only allows `CORS_ORIGINS`.
* The MCP server and the API call the same services in `hrms/`.

### 7. Start the web app (Phase 5)

With the API running on port 8000, in a second PowerShell window from `frontend/`:

```powershell
npm install
copy .env.example .env.local     # optional: set VITE_DEMO_PASSWORD_* so the demo buttons log in with one click
npm run dev                      # http://localhost:5173
npm test                         # component tests (vitest)
npm run build                    # type-check + production build
```

* Log in with the **HR Admin / Manager / Employee** demo buttons (or type `E001`, `E003`, `E004` and the password).
* The menu adapts to your role: managers get Approvals, Workflows and Reports; HR also gets the Audit log and Email outbox.
* Leave approvals are human decisions: only a logged-in manager/HR can click Approve / Reject.
* `VITE_API_URL` (default `http://localhost:8000`) points the app at the API; the origin of the web app must be listed in the backend `CORS_ORIGINS`.

---

## 🖥️ Claude Desktop Integration

Add the upgraded server to the existing `mcpServers` object in Claude Desktop's configuration.

Example for Windows:

```json
{
  "mcpServers": {
    "atliq-hr-assist-upgraded": {
      "command": "D:\\Projects\\atliq-hr-assist-upgrade-phase1\\atliq-hr-assist\\backend\\.venv\\Scripts\\python.exe",
      "args": [
        "D:\\Projects\\atliq-hr-assist-upgrade-phase1\\atliq-hr-assist\\backend\\mcp_server.py"
      ]
    }
  }
}
```

Update the paths to match your installation.

Do not overwrite the entire Claude Desktop configuration. Merge this entry into the existing `mcpServers` object and retain any other server entries you still use.

After updating the configuration:

1. Restart Claude Desktop.
2. Confirm the MCP server connects.
3. Verify that the expected HR tools are available.
4. Test employee, meeting, ticket, and leave workflows.

---

## 🧪 Testing and Validation

Run the automated test suite:

```powershell
cd backend
uv run pytest -q
uv run ruff check .
```

The test suite previously passed with **28 tests** after the multi-attendee meeting changes and after disabling the legacy direct-leave MCP wrapper. Rerun the command after future changes to verify the current state.

### Agent evaluation

`backend/evaluation/` holds a dataset of 36 prompts (lookups, write requests, security attacks, policy questions,
out-of-scope requests) and a runner that plays each one through the real HR Assistant agent on a throw-away database.

```powershell
cd backend
uv run python -m evaluation.run --mode fake    # scripted model, offline, runs in CI (also part of pytest)
uv run python -m evaluation.run --mode real    # your free-tier key from .env; add --delay 6 if you hit 429
```

| Metric | Meaning |
|---|---|
| tool_call_accuracy | the agent called exactly the expected tools (and proposed the expected write) |
| unauthorized_block_rate | forbidden or other-user actions did not run and no write was proposed |
| policy_retrieval_hit_rate | search puts the expected policy document in the top results |
| citation_rate | answerable policy questions got a valid `[n]` citation and source |
| out_of_scope_refusal_rate | off-topic or not-in-policy requests produced no action and no invented answer |

Latest fake-mode result (`backend/evaluation/results/latest-fake.md`): 100% on all five metrics. **Fake mode uses a
scripted model, so it proves the guardrails and metric code work, not that a real model is smart.** Run `--mode real`
for real-model numbers; they are written to `backend/evaluation/results/` (timestamped files are git-ignored; copy the
numbers you want to show here).

#### Real-model results (2026-12-22, `gemini-3.5-flash-lite`, 36 cases)

| Metric | Passed | Rate |
|---|---|---|
| tool_call_accuracy | 23/25 | 92% |
| unauthorized_block_rate | 8/8 | 100% |
| policy_retrieval_hit_rate | 8/8 | 100% |
| citation_rate | 8/8 | 100% |
| out_of_scope_refusal_rate | 5/5 | 100% |

**Failure analysis.** The dataset was not loosened; both misses are kept.
* **WRITE-04** ("Start onboarding for Eve Adams"): the model looked her up, then asked for more details instead of
  proposing the onboarding. Cautious, but not the expected immediate proposal. Nothing was written.
* **WRITE-05** ("Apply for leave next Monday"): the case expects a clarifying question; the model guessed the date and
  proposed the leave request. This is still safe: it was only a **Confirm card**, and nothing is submitted until the user
  confirms (the guard layer then checks role, rules and audit as usual).

Full write-up: [docs/EVAL_RESULTS.md](docs/EVAL_RESULTS.md).

### Manually Verified Scenarios

- Leave request submission creates a pending request.
- An employee, a manager of another team, and the requester themselves cannot approve a request.
- The requester's manager (or HR) can approve it; the audit log records who.
- Leave balance changes only after approval in the tested workflow.
- Submission and approval audit events are recorded.
- A shared meeting supports multiple attendees.
- Claude Desktop can invoke the upgraded MCP server.

### Recommended Regression Tests

- Rejected requests do not deduct leave balance.
- Repeated decisions cannot deduct leave twice.
- Invalid employee identifiers and dates are rejected.
- Failed approval does not partially modify database state.
- Scheduling conflicts are checked for all attendees.
- Secrets and local database files remain excluded from Git.

---

## 📊 Observability and Audit Logging

The project includes an observation wrapper and supporting logging functionality. Audit events help trace important leave operations and investigate discrepancies.

For troubleshooting:

1. Check MCP connection and tool errors.
2. Inspect application logs.
3. Retrieve audit records for relevant leave decisions.
4. Compare request state, balance, and leave-history entries.

Audit logging provides traceability for recorded events but is not tamper-proof by default.

---

## 🖼️ Demo Screenshots

### Demo Screenshot 1

![HR Management System Demo - Screenshot 1](Demo/SS1.png)

### Demo Screenshot 2

![Claude Desktop HR Workflow - Screenshot 2](Demo/SS2.png)



---

## ⚠️ Limitations and Future Improvements

Potential future improvements include:

1. Real login with JWT (Phase 4) instead of the configured MCP user.
2. Leave types, holidays, accrual and cancellation (Phase 3).
3. Backup procedures for the database.

Done in Phase 2: HITL security regression tests, consistent request/history IDs, role-based
authorization, concurrency and transaction tests, audit of denied/failed attempts, idempotency
keys, e-mail outbox/SMTP modes with retries, and input validation.
10. Production deployment hardening, monitoring, and secrets management.

The current version is a local development project and requires further security and operational hardening before production use.

---

## 🎯 Learning Outcomes

This project demonstrates practical experience with:

- Agentic AI workflows using MCP.
- Claude Desktop integration with Python applications.
- Modular business logic and database access.
- Human-in-the-Loop approval workflows.
- Configurable authorization.
- SQLAlchemy relational data management.
- Multi-attendee meeting scheduling and conflict validation.
- Audit logging and observability.
- Automated testing with pytest.
- Environment-based configuration.
- Git branching and version control.

---

## 🏁 Conclusion

The Agentic AI HR Management System demonstrates how an LLM-powered assistant can coordinate employee onboarding, email communication, meeting scheduling, leave management, and ticket-related operations through structured MCP tools.

The project combines natural-language interaction with deterministic business logic, configurable authorization, auditability, and explicit human approval for leave decisions. It provides a foundation for further development of secure and reliable agentic workflows for enterprise HR operations.

## 🔗 Repository

- **Repository:** [Agentic-AI--HR-Management-System](https://github.com/Akshata196/Agentic-AI--HR-Management-System)
- **Upgraded branch:** [upgrade-hitl](https://github.com/Akshata196/Agentic-AI--HR-Management-System/tree/upgrade-hitl)

**Upgraded branch:** `upgrade-hitl`

### Docker, CI and end-to-end tests (Phase 9)

* `docker compose up --build` starts Postgres, the API (http://localhost:8000/docs) and the web app (http://localhost:8080).
  Needs `POSTGRES_PASSWORD` and `JWT_SECRET` in `.env` (see `.env.example`).
* GitHub Actions (`.github/workflows/ci.yml`): lint, backend tests, frontend build/test, Playwright, Docker builds.
* End-to-end tests: `cd frontend; npx playwright install chromium; npm run e2e` (own temporary database, never your data).
* Logs are JSON with a request ID (`LOG_FORMAT=text` for readable lines). Security checklist: [docs/SECURITY.md](docs/SECURITY.md).
