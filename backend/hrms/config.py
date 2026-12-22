"""Central application settings (pydantic-settings).

Every environment variable the backend understands is declared here and documented
in ``.env.example``. Values are read from the process environment first, then from a
``.env`` file located in the repository root or in ``backend/``.
"""
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent


class Settings(BaseSettings):
    """Typed settings. Secrets (``cb_email_pwd``) must only come from the environment."""

    model_config = SettingsConfigDict(
        env_file=(REPO_ROOT / ".env", BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    database_url: str = f"sqlite:///{(BACKEND_DIR / 'atliq_hr.db').as_posix()}"
    log_level: str = "INFO"
    log_dir: Path = BACKEND_DIR / "logs"
    # json = one JSON object per line (production / containers); text = readable lines for local work.
    log_format: Literal["json", "text"] = "json"

    # Leave engine. ``default_leave_balance`` is the yearly CASUAL quota (kept for compatibility).
    default_leave_balance: int = Field(default=20, ge=0, le=365)
    leave_quota_sick: int = Field(default=10, ge=0, le=365)
    leave_quota_earned: int = Field(default=15, ge=0, le=365)
    # Most days that may be carried into the next year (casual / sick expire at year end).
    leave_carry_forward_casual: int = Field(default=0, ge=0, le=365)
    leave_carry_forward_sick: int = Field(default=0, ge=0, le=365)
    leave_carry_forward_earned: int = Field(default=10, ge=0, le=365)
    # Warn when more than this share of a team is off on the same day.
    team_coverage_threshold: float = Field(default=0.30, gt=0, le=1)
    # Policy: a request within the employee's balance (and without team-coverage warnings) is approved
    # automatically by the system. Requests above the balance, or with warnings, wait for a human.
    # Set false to require a manager/HR decision for every request.
    leave_auto_approve: bool = True
    # Pending leave requests older than this are escalated to HR.
    leave_escalation_hours: int = Field(default=48, ge=1, le=720)

    # Meetings: working hours are local to each employee's timezone.
    work_day_start_hour: int = Field(default=9, ge=0, le=23)
    work_day_end_hour: int = Field(default=18, ge=1, le=24)

    # Background jobs (APScheduler). The API process starts them when this is true (Phase 4).
    scheduler_enabled: bool = False

    # Email. EMAIL_MODE=outbox (default) only stores messages in the DB; smtp really sends them.
    email_mode: Literal["outbox", "smtp"] = "outbox"
    email_max_retries: int = Field(default=2, ge=0, le=10)
    email_retry_delay_seconds: float = Field(default=2.0, ge=0, le=60)

    # Email (SMTP credentials are optional; only needed when sending real mail).
    cb_email: str | None = None
    cb_email_pwd: str | None = Field(default=None, repr=False)
    smtp_server: str = "smtp.gmail.com"
    smtp_port: int = 587
    hr_allowed_email_domain: str = "atliq.com"

    # The employee the MCP stdio server acts as (e.g. E001). Roles come from the employees table.
    # Without it every MCP tool refuses to run. The web app uses the JWT user instead (Phase 4).
    mcp_acting_user: str | None = None

    # --- REST API / authentication (Phase 4) ---------------------------------
    # Secret used to sign JWTs (at least 32 characters). If unset, a random one is generated at start-up
    # and every restart logs everybody out. Always set it in .env for anything but quick experiments.
    jwt_secret: SecretStr | None = None
    jwt_expire_minutes: int = Field(default=60, ge=1, le=1440)
    # Comma-separated list of browser origins allowed to call the API (the Vite dev server by default).
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    rate_limit_enabled: bool = True
    rate_limit_default: str = "120/minute"
    rate_limit_login: str = "10/minute"
    # Folder with the HR policy documents (Markdown files).
    policies_dir: Path = BACKEND_DIR / "policies"
    # --- Policy agent / RAG (Phase 7) ----------------------------------------
    # fastembed = local bge-small model (downloads ~130 MB on first use); hash = tiny offline fallback (tests).
    policy_embedder: Literal["fastembed", "hash"] = "fastembed"
    # auto = pgvector when DATABASE_URL is Postgres, otherwise Chroma on local disk. memory is for tests.
    policy_vector_store: Literal["auto", "chroma", "pgvector", "memory"] = "auto"
    # Where Chroma and the downloaded embedding model are kept (git-ignored).
    rag_data_dir: Path = BACKEND_DIR / ".rag"
    policy_top_k: int = Field(default=4, ge=1, le=10)
    # Passages scoring below this cosine similarity are ignored. Empty = the embedder's own default.
    policy_min_score: float | None = Field(default=None, ge=0, le=1)
    # Passwords of the three demo accounts, used ONLY by ``python -m hrms.seed``. Without a value the
    # matching account is not created (so no default password ever exists).
    demo_password_hr: SecretStr | None = None
    demo_password_manager: SecretStr | None = None
    demo_password_employee: SecretStr | None = None
    # Optional 4th demo login: the CEO (E100), who approves the HR Director's leave.
    demo_password_ceo: SecretStr | None = None

    # --- HR Assistant agent (Phase 6) ----------------------------------------
    # Any OpenAI-compatible chat API. Free options: Google Gemini
    # (https://generativelanguage.googleapis.com/v1beta/openai) or Groq (https://api.groq.com/openai/v1).
    llm_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai"
    llm_model: str = "gemini-2.0-flash"
    llm_api_key: SecretStr | None = None
    llm_timeout_seconds: float = Field(default=60, ge=1, le=300)
    # Hard cap on tool calls per chat request (CLAUDE.md: max 6).
    agent_max_tool_steps: int = Field(default=6, ge=1, le=6)
    # How long a "please confirm" card stays valid.
    agent_confirm_ttl_seconds: int = Field(default=600, ge=30, le=3600)
    rate_limit_chat: str = "20/minute"

    # --- Demo hosting (Phase 10) ---------------------------------------------
    # Create missing tables and load the fictional demo data when the API starts (safe to repeat).
    auto_seed: bool = False
    # Marks this deployment as a public demo. Only then may the data be wiped and re-seeded.
    demo_mode: bool = False
    # DEMO_MODE only: wipe everything and re-seed each time the API starts (free hosts restart often).
    demo_reset_on_start: bool = False
    # DEMO_MODE + SCHEDULER_ENABLED: wipe and re-seed every night at DEMO_RESET_HOUR_UTC.
    demo_reset_nightly: bool = False
    demo_reset_hour_utc: int = Field(default=3, ge=0, le=23)

    @field_validator("database_url")
    @classmethod
    def _use_psycopg_driver(cls, value: str) -> str:
        """Hosted Postgres (Neon, Render) hands out ``postgres://`` / ``postgresql://`` URLs; use psycopg 3."""
        value = value.strip()
        for prefix in ("postgres://", "postgresql://"):
            if value.startswith(prefix):
                return "postgresql+psycopg://" + value[len(prefix):]
        return value

    @property
    def cors_origin_list(self) -> list[str]:
        """The CORS origins as a clean list (``*`` is not allowed because the API uses bearer tokens)."""
        return [o.strip() for o in self.cors_origins.split(",") if o.strip() and o.strip() != "*"]

    @property
    def allowed_email_domain(self) -> str:
        """Normalised allowed recipient domain, e.g. ``atliq.com``."""
        return self.hr_allowed_email_domain.strip().lower().lstrip("@")


@lru_cache
def get_settings() -> Settings:
    """Return the cached settings instance."""
    return Settings()
