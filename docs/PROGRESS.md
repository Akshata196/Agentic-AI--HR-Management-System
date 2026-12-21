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
