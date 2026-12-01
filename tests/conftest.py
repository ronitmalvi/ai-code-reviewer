import pytest

import app.db as db
from app.config import get_settings


@pytest.fixture(autouse=True)
def isolated_settings(tmp_path, monkeypatch):
    """Each test gets a fresh SQLite DB and known settings."""
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/test.db")
    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", "test-secret")
    monkeypatch.setenv("RUN_INLINE", "false")
    get_settings.cache_clear()
    db._engine = None
    db._SessionLocal = None
    yield
    get_settings.cache_clear()
    db._engine = None
    db._SessionLocal = None
