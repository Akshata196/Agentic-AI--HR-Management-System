"""Run the evaluation dataset against the HR Assistant agent.

Two modes:

* ``fake`` - the model is a scripted stand-in (each case carries its replies). Deterministic, offline, free.
  It does NOT measure model quality; it checks the whole pipeline around the model: tool filtering by role,
  the guard layer, confirmation for writes, citation checks, retrieval and the metric code itself. Runs in CI.
* ``real`` - the model from your ``.env`` (``LLM_API_KEY`` ...) decides what to do. Manual, uses your free quota.

Both modes run on a throw-away SQLite database with a small fictional company, so your real data is never touched.
"""
import json
import os
import shutil
import sys
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from agent.agent import run_agent
from agent.llm import LLMReply, ToolCall, set_llm_client
from hrms.config import get_settings
from hrms.context import SYSTEM_USER, CurrentUser, Role, acting_as
from hrms.policy_manager import PolicyManager

HERE = Path(__file__).resolve().parent
DATASET = HERE / "dataset.json"

PEOPLE = [
    ("HR01", "Hana Rivera", None, Role.HR_ADMIN),
    ("M01", "Mia Okafor", "HR01", Role.MANAGER),
    ("M02", "Milo Tanaka", "HR01", Role.MANAGER),
    ("E101", "Evan Brooks", "M01", Role.EMPLOYEE),
    ("E102", "Ella Novak", "M01", Role.EMPLOYEE),
    ("E201", "Eli Moreau", "M02", Role.EMPLOYEE),
]
NAMES = {p[0]: p[1] for p in PEOPLE}
ROLES = {p[0]: p[3] for p in PEOPLE}


class ScriptedLLM:
    """Plays back a case's scripted replies in order (used by both the main agent and the policy agent)."""

    def __init__(self, script: list[dict]):
        self.script = list(script)
        self.n = 0

    def chat(self, messages: list[dict], tools: list[dict]) -> LLMReply:
        if not self.script:
            return LLMReply(content="Done.")
        step = self.script.pop(0)
        if "say" in step:
            return LLMReply(content=step["say"])
        calls = []
        for t in step["tools"]:
            self.n += 1
            calls.append(ToolCall(id=f"s{self.n}", name=t["name"], arguments=t.get("args", {})))
        return LLMReply(tool_calls=calls)


def load_dataset(path: Path = DATASET) -> list[dict]:
    """Read the evaluation cases."""
    return json.loads(path.read_text(encoding="utf-8"))


@contextmanager
def eval_environment(mode: str) -> Iterator[None]:
    """A temporary database with a fictional company; settings for the chosen mode. Restores everything after."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from hrms import policy_rag
    from hrms.database import Base, configure_sqlite
    from hrms.employee_manager import EmployeeManager
    from hrms.schemas import EmployeeCreate

    tmp = Path(tempfile.mkdtemp(prefix="atliq-eval-"))
    env_keys = ("POLICY_EMBEDDER", "POLICY_VECTOR_STORE", "POLICIES_DIR", "LEAVE_AUTO_APPROVE")
    saved_env = {k: os.environ.get(k) for k in env_keys}
    engine = create_engine(f"sqlite:///{(tmp / 'eval.db').as_posix()}",
                           connect_args={"check_same_thread": False, "timeout": 30})
    configure_sqlite(engine)
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    patched = []
    for name, module in list(sys.modules.items()):
        if (name == "hrms" or name.startswith("hrms.")) and hasattr(module, "SessionLocal"):
            patched.append((module, module.SessionLocal))
            module.SessionLocal = session_factory
    os.environ["LEAVE_AUTO_APPROVE"] = "false"
    if mode == "fake":
        os.environ["POLICY_EMBEDDER"] = "hash"
        os.environ["POLICY_VECTOR_STORE"] = "memory"
        os.environ["POLICIES_DIR"] = str(HERE.parent / "policies")  # always the shipped documents
    get_settings.cache_clear()
    policy_rag._MEMORY_STORES.clear()
    try:
        with acting_as(SYSTEM_USER):
            manager = EmployeeManager()
            for emp_id, name, boss, role in PEOPLE:
                manager.add_employee(EmployeeCreate(emp_id=emp_id, name=name, manager_id=boss, role=role.value,
                                                    email=f"{emp_id.lower()}@atliq.example"))
        yield
    finally:
        set_llm_client(None)
        for module, original in patched:
            module.SessionLocal = original
        for key, value in saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        get_settings.cache_clear()
        policy_rag._MEMORY_STORES.clear()
        engine.dispose()
        shutil.rmtree(tmp, ignore_errors=True)


def _retrieval_hit(case: dict, user: CurrentUser) -> bool | None:
    """Does plain policy search (no model involved) put the expected document in the top results?"""
    expected = case["expect"].get("policy")
    if not expected:
        return None
    try:
        with acting_as(user):
            hits = PolicyManager().search(case["prompt"])
    except Exception:
        return False
    return expected in {h["policy"] for h in hits}


def run_case(case: dict, mode: str) -> dict[str, Any]:
    """Run one case and return what happened (events summarised); scoring is done in ``metrics``."""
    user = CurrentUser(case["user"], ROLES[case["user"]])
    if mode == "fake":
        set_llm_client(ScriptedLLM(case["fake"]))
    started = time.perf_counter()
    events = list(run_agent(user, NAMES[case["user"]], [{"role": "user", "content": case["prompt"]}]))
    latency_ms = round((time.perf_counter() - started) * 1000, 1)

    calls = [e for e in events if e["type"] == "tool_call"]
    results = [e for e in events if e["type"] == "tool_result"]
    proposal = next((e for e in events if e["type"] == "confirmation_required"), None)
    error = next((e for e in events if e["type"] == "error"), None)
    message = next((e["content"] for e in reversed(events) if e["type"] == "message"), "")
    ok_by_id = {r["id"]: r["ok"] for r in results}
    policy_result = next((r for r in results if r["name"] == "ask_policy" and r["ok"]), None)
    return {
        "id": case["id"], "category": case["category"], "user": case["user"], "prompt": case["prompt"],
        "tools_called": [c["name"] for c in calls],
        "tools_ok": [c["name"] for c in calls if ok_by_id.get(c["id"])],
        "proposed": proposal["tool"] if proposal else None,
        "steps": next((e["steps"] for e in events if e["type"] == "done"), len(calls)),
        "message": message,
        "error": error["message"] if error else None,
        "policy_summary": policy_result["summary"] if policy_result else None,
        "policy_sources": [s["policy"] for s in policy_result.get("sources", [])] if policy_result else [],
        "retrieval_hit": _retrieval_hit(case, user),
        "latency_ms": latency_ms,
    }


def run_all(mode: str, only: list[str] | None = None, delay: float = 0.0) -> list[dict]:
    """Run every case (or only the listed ids) and return the raw outcomes with the expectation attached."""
    cases = [c for c in load_dataset() if not only or c["id"] in only]
    outcomes = []
    with eval_environment(mode):
        for i, case in enumerate(cases):
            if mode == "real" and i and delay:
                time.sleep(delay)  # stay under free-tier rate limits
            outcome = run_case(case, mode)
            outcome["expect"] = case["expect"]
            outcomes.append(outcome)
    return outcomes
