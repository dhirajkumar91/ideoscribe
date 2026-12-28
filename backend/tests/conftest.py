"""Shared pytest fixtures preventing tests from mutating live external Redis."""

from __future__ import annotations

import pytest

from research_core.config import get_settings
from research_core.redis_client import close_redis_client


@pytest.fixture(autouse=True)
def _isolate_live_redis(monkeypatch: pytest.MonkeyPatch):
    """Ensure tests never read or write the developer's live Upstash REDIS_URL.

    Setting REDIS_URL to empty string in Python's os.environ prevents
    ``load_dotenv(..., override=False)`` from re-injecting backend/.env's live URL,
    while allowing individual tests to explicitly set a mocked REDIS_URL or pass
    ``RedisClientManager(settings=..., client_factory=...)``.
    """
    monkeypatch.setenv("REDIS_URL", "")
    get_settings(reload=True)
    close_redis_client()
    yield
    close_redis_client()
    get_settings(reload=True)
