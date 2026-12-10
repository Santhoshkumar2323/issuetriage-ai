"""Test setup: fake settings, so tests never need real keys, a database or Redis."""
import os

os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://test:test@127.0.0.1:5434/test")
os.environ.setdefault("REDIS_URL", "redis://127.0.0.1:6379/0")

import pytest  # noqa: E402

from app.config import get_settings  # noqa: E402


@pytest.fixture
def settings(monkeypatch):
    """The app's settings with fixed test values. monkeypatch puts the old values back."""
    s = get_settings()
    monkeypatch.setattr(s, "github_webhook_secret", "test-secret")
    monkeypatch.setattr(s, "post_repos", "owner/playground")
    monkeypatch.setattr(s, "dry_run", True)
    monkeypatch.setattr(s, "rate_limit_per_minute", 3)
    monkeypatch.setattr(s, "max_job_tries", 3)
    monkeypatch.setattr(s, "min_confidence", 0.6)
    return s