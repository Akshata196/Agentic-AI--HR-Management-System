"""Phase 10: demo auto-seed / reset, Postgres URL handling and the deployment files."""
import json
from pathlib import Path

import pytest
from sqlalchemy import func, select

from hrms import database
from hrms.config import Settings, get_settings
from hrms.demo import DemoResetRefused, ensure_demo_data, reset_demo_data, run_startup_tasks
from hrms.models import Employee, Ticket

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def settings(monkeypatch):
    """Override settings fields on the cached settings object for one test."""
    get_settings.cache_clear()
    current = get_settings()

    def apply(**values):
        for key, value in values.items():
            monkeypatch.setattr(current, key, value, raising=False)
        return current

    yield apply
    get_settings.cache_clear()


def _count(model) -> int:
    with database.SessionLocal() as db:
        return db.scalar(select(func.count()).select_from(model)) or 0


@pytest.mark.parametrize("url, expected", [
    ("postgres://u:p@host/db?sslmode=require", "postgresql+psycopg://u:p@host/db?sslmode=require"),
    ("postgresql://u:p@host/db", "postgresql+psycopg://u:p@host/db"),
    ("postgresql+psycopg://u:p@host/db", "postgresql+psycopg://u:p@host/db"),
    ("sqlite:///./x.db", "sqlite:///./x.db"),
])
def test_database_url_uses_psycopg_driver(url, expected):
    assert Settings(database_url=url).database_url == expected


def test_ensure_demo_data_is_repeatable():
    ensure_demo_data()
    first = _count(Employee)
    assert first >= 9
    ensure_demo_data()
    assert _count(Employee) == first


def test_reset_refused_without_demo_mode(settings):
    settings(demo_mode=False)
    ensure_demo_data()
    with database.SessionLocal() as db:
        db.add(Ticket(ticket_id="T-KEEP", emp_id="E004", item="Keep me", reason="test", status="open"))
        db.commit()
    with pytest.raises(DemoResetRefused):
        reset_demo_data()
    assert _count(Employee) >= 9  # nothing was wiped


def test_reset_wipes_user_data_and_reseeds(settings):
    settings(demo_mode=True)
    ensure_demo_data()
    baseline = _count(Ticket)
    with database.SessionLocal() as db:
        db.add(Ticket(ticket_id="T-VISITOR", emp_id="E004", item="Added by a visitor", reason="test", status="open"))
        db.commit()
    assert _count(Ticket) == baseline + 1
    reset_demo_data()
    assert _count(Ticket) == baseline
    assert _count(Employee) >= 9


def test_startup_tasks_follow_the_flags(settings):
    settings(auto_seed=False, demo_reset_on_start=False)
    run_startup_tasks()
    assert _count(Employee) == 0
    settings(auto_seed=True)
    run_startup_tasks()
    assert _count(Employee) >= 9


def test_startup_reset_ignored_without_demo_mode(settings):
    settings(auto_seed=False, demo_mode=False, demo_reset_on_start=True)
    run_startup_tasks()  # must not raise or wipe
    assert _count(Employee) == 0


def test_nightly_reset_job_only_registered_in_demo_mode(settings):
    from hrms.jobs import build_scheduler

    settings(demo_mode=False, demo_reset_nightly=True)
    assert build_scheduler().get_job("demo_reset") is None
    settings(demo_mode=True, demo_reset_nightly=True, demo_reset_hour_utc=4)
    assert build_scheduler().get_job("demo_reset") is not None


def test_render_blueprint_is_native_python_with_uv():
    yaml = pytest.importorskip("yaml")
    blueprint = yaml.safe_load((REPO / "render.yaml").read_text(encoding="utf-8"))
    (service,) = blueprint["services"]
    assert service["runtime"] == "python" and service["plan"] == "free"
    assert "docker" not in json.dumps(service).lower()
    assert service["rootDir"] == "backend"
    assert "uv sync" in service["buildCommand"]
    assert "$PORT" in service["startCommand"] and service["healthCheckPath"] == "/health"
    env = {item["key"]: item for item in service["envVars"]}
    for secret in ("DATABASE_URL", "LLM_API_KEY", "DEMO_PASSWORD_HR", "CORS_ORIGINS"):
        assert env[secret].get("sync") is False and "value" not in env[secret]
    assert env["JWT_SECRET"].get("generateValue") is True
    assert env["EMAIL_MODE"]["value"] == "outbox"


def test_vercel_config_rewrites_to_the_spa():
    config = json.loads((REPO / "frontend" / "vercel.json").read_text(encoding="utf-8"))
    assert config["outputDirectory"] == "dist"
    assert {"source": "/(.*)", "destination": "/index.html"} in config["rewrites"]


def test_generated_eval_results_are_not_tracked():
    ignore = (REPO / ".gitignore").read_text(encoding="utf-8")
    assert "backend/evaluation/results/*" in ignore
    assert "!backend/evaluation/results/latest-fake" not in ignore


def test_env_example_documents_new_settings():
    example = (REPO / ".env.example").read_text(encoding="utf-8")
    for name in ("AUTO_SEED", "DEMO_MODE", "DEMO_RESET_ON_START", "DEMO_RESET_NIGHTLY", "DEMO_RESET_HOUR_UTC"):
        assert f"{name}=" in example
