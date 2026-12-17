"""Tests use a temporary database and never read real keys from .env."""
import os
import tempfile
from pathlib import Path

_dir = Path(tempfile.mkdtemp(prefix="maharshi_test_"))
os.environ.update({"DATABASE_URL": f"sqlite:///{(_dir / 'test.db').as_posix()}", "GEMINI_API_KEY": "",
                   "DEMO_ALLOWED_EMAILS": "a@x.example", "LLM_API_KEY": "", "LLM_BASE_URL": "",
                   "LLM_PROVIDER": "anthropic", "LLM_MODEL": "claude-opus-5-5", "LLM_EFFORT": "low", "SEND_MODE": "dry_run",
                   "GMAIL_USER": "", "GMAIL_APP_PASSWORD": "", "GOOGLE_SHEET_ID": "", "GOOGLE_SERVICE_ACCOUNT_FILE": "",
                   "API_KEY": "", "LOAD_DEMO_DATA": "false", "RUN_SCHEDULER_IN_APP": "false", "TIMEZONE": "Asia/Kolkata"})

import pytest  # noqa: E402

from core import llm  # noqa: E402
from core.config import settings  # noqa: E402
from core.db import init_db, reset_db, session_scope  # noqa: E402
from core.models import User  # noqa: E402
from data.seed import USERS  # noqa: E402

settings.out_dir = _dir / "out"


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    init_db()
    reset_db()
    monkeypatch.setattr(llm, "_down_until", 0.0)
    with session_scope() as s:
        s.add_all(User(name=n, email=e, role=r) for n, e, r in USERS)


@pytest.fixture
def ai(monkeypatch):
    """Switch AI on with scripted replies. Returns the list of prompts that were sent."""
    def install(*replies):
        prompts, queue = [], list(replies)

        def fake(schema, system, user):
            prompts.append(user)
            reply = queue.pop(0) if len(queue) > 1 else queue[0]
            if isinstance(reply, Exception):
                raise reply
            return reply if isinstance(reply, str) else reply.model_dump_json()

        monkeypatch.setattr(settings, "gemini_key", "test-key")
        monkeypatch.setattr(llm, "_call_provider", fake)
        return prompts
    return install
