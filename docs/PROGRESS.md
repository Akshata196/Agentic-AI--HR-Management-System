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
