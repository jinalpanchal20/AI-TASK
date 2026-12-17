"""Application settings, read once from the environment / .env file."""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _s(name: str, default: str = "") -> str:
    return (os.getenv(name) or default).strip()


def _i(name: str, default: int) -> int:
    return int(_s(name, str(default)))


def _f(name: str, default: float) -> float:
    return float(_s(name, str(default)))


@dataclass
class Settings:
    database_url: str = field(default_factory=lambda: _s("DATABASE_URL", "sqlite:///data/maharshi.db"))
    gemini_key: str = field(default_factory=lambda: _s("GEMINI_API_KEY"), repr=False)
    gemini_model: str = field(default_factory=lambda: _s("GEMINI_MODEL", "gemini-3.8-flash"))
    llm_provider: str = field(default_factory=lambda: _s("LLM_PROVIDER", "anthropic").lower())
    llm_model: str = field(default_factory=lambda: _s("LLM_MODEL", "claude-opus-5-5"))
    llm_api_key: str = field(default_factory=lambda: _s("LLM_API_KEY"), repr=False)
    llm_base_url: str = field(default_factory=lambda: _s("LLM_BASE_URL"))
    llm_effort: str = field(default_factory=lambda: os.getenv("LLM_EFFORT", "low").strip())
    llm_timeout: float = field(default_factory=lambda: _f("LLM_TIMEOUT_SECONDS", 45))
    send_mode: str = field(default_factory=lambda: _s("SEND_MODE", "dry_run").lower())
    gmail_user: str = field(default_factory=lambda: _s("GMAIL_USER"))
    gmail_password: str = field(default_factory=lambda: _s("GMAIL_APP_PASSWORD"), repr=False)
    allowed_raw: str = field(default_factory=lambda: _s("DEMO_ALLOWED_EMAILS"))
    sheet_id: str = field(default_factory=lambda: _s("GOOGLE_SHEET_ID"))
    service_account_file: str = field(default_factory=lambda: _s("GOOGLE_SERVICE_ACCOUNT_FILE"))
    api_key: str = field(default_factory=lambda: _s("API_KEY"), repr=False)
    cors_origins: str = field(default_factory=lambda: _s("CORS_ORIGINS", "http://localhost:8000"))
    days_high: int = field(default_factory=lambda: _i("FOLLOWUP_DAYS_HIGH", 1))
    days_medium: int = field(default_factory=lambda: _i("FOLLOWUP_DAYS_MEDIUM", 3))
    days_low: int = field(default_factory=lambda: _i("FOLLOWUP_DAYS_LOW", 7))
    escalate_days: int = field(default_factory=lambda: _i("ESCALATE_AFTER_DAYS", 2))
    max_attempts: int = field(default_factory=lambda: _i("MAX_UNANSWERED_ATTEMPTS", 3))
    min_confidence: float = field(default_factory=lambda: _f("MIN_CONFIDENCE", 0.60))
    kb_min_coverage: float = field(default_factory=lambda: _f("KB_MIN_COVERAGE", 0.65))
    dedup_hours: int = field(default_factory=lambda: _i("DEDUP_WINDOW_HOURS", 72))
    timezone: str = field(default_factory=lambda: _s("TIMEZONE", "Asia/Kolkata"))
    report_hour: int = field(default_factory=lambda: _i("DAILY_REPORT_HOUR", 9))
    poll_seconds: int = field(default_factory=lambda: max(10, _i("INBOX_POLL_SECONDS", 30)))
    scheduler_in_app: bool = field(
        default_factory=lambda: _s("RUN_SCHEDULER_IN_APP", "true").lower() in ("1", "true", "yes"))
    demo_data: bool = field(default_factory=lambda: _s("LOAD_DEMO_DATA", "false").lower() in ("1", "true", "yes"))
    out_dir: Path = BASE_DIR / "data" / "out"

    @property
    def mock_mode(self) -> bool:
        return not (self.gemini_key or self.llm_api_key)

    @property
    def provider(self) -> str:
        """Gemini is used whenever its key is set."""
        return "gemini" if self.gemini_key else self.llm_provider

    @property
    def ai_name(self) -> str:
        return {"gemini": "Gemini", "anthropic": "Claude", "openai": "OpenAI"}.get(self.provider, self.provider)

    @property
    def allowed_emails(self) -> set[str]:
        """The only addresses that can receive real email. Empty means nobody."""
        return {a.strip().lower() for a in self.allowed_raw.split(",") if a.strip()}

    @property
    def is_live(self) -> bool:
        """Only the exact value 'live' sends real email; anything else is a dry run."""
        return self.send_mode == "live"

    @property
    def gmail_ready(self) -> bool:
        return bool(self.gmail_user and self.gmail_password)

    @property
    def sheets_ready(self) -> bool:
        return bool(self.sheet_id and self.service_account_file)

    def due_days(self, priority: str) -> int:
        return {"High": self.days_high, "Medium": self.days_medium}.get(priority, self.days_low)


settings = Settings()


def utcnow() -> datetime:
    """Naive UTC. All timestamps are stored this way and converted only for display."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def to_local(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(settings.timezone))


def fmt(dt: datetime | None, pattern: str = "%d %b %Y %H:%M") -> str:
    return to_local(dt).strftime(pattern) if dt else "-"


def end_of_local_day(now: datetime) -> datetime:
    end = to_local(now).replace(hour=23, minute=59, second=59, microsecond=0)
    return end.astimezone(timezone.utc).replace(tzinfo=None)


def setup_logging() -> None:
    if not logging.getLogger().handlers:
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    for noisy in ("httpx", "httpx2", "apscheduler.executors.default"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
