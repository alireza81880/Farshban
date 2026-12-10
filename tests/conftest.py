"""فیکسچر مشترک تست‌ها: پایگاه‌دادهٔ موقت و ساعت ثابت دمو."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch) -> Iterator[TestClient]:
    db_path = (tmp_path / "test.db").as_posix()
    monkeypatch.setenv("DB_URL", f"sqlite:///{db_path}")
    monkeypatch.setenv("DEMO_MODE", "true")
    monkeypatch.setenv("LIVE_ENABLED", "false")
    monkeypatch.setenv("DEMO_TODAY", "1405-09-18")

    from farshban.config import get_settings
    from farshban.db import get_engine

    get_settings.cache_clear()
    get_engine.cache_clear()

    from farshban.main import app

    with TestClient(app) as test_client:
        yield test_client

    get_settings.cache_clear()
    get_engine.cache_clear()
