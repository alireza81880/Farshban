"""تست‌های دود اسکلت: صفحهٔ RTL، تم، برچسب دمو و سوییچ نقش."""

from __future__ import annotations

from fastapi.testclient import TestClient

from farshban.config import DEMO_TODAY_DEFAULT, get_settings


def test_cockpit_renders_rtl_persian(client: TestClient):
    response = client.get("/")
    assert response.status_code == 200
    body = response.text
    assert '<html lang="fa" dir="rtl">' in body
    assert "میز فرمان" in body


def test_cockpit_has_demo_badge(client: TestClient):
    body = client.get("/").text
    assert "badge-demo" in body
    assert "نمونه نمایشی" in body


def test_cockpit_has_full_shell(client: TestClient):
    body = client.get("/").text
    assert 'class="topbar"' in body
    assert 'class="sidebar"' in body
    assert 'class="statusbar"' in body
    assert "/static/css/foxhole.css" in body


def test_primary_navigation_uses_htmx_partial_swap_and_loading_indicator(client: TestClient):
    body = client.get("/").text
    assert 'hx-boost="true"' in body
    assert 'hx-target="#main"' in body
    assert 'hx-select="#main"' in body
    assert 'id="nav-loading"' in body
    assert "در حال بارگذاری صفحه" in body


def test_role_switch_accepts_known_role(client: TestClient):
    body = client.get("/?role=manager").text
    assert 'value="manager" selected' in body


def test_role_switch_rejects_unknown_role(client: TestClient):
    body = client.get("/?role=unknown").text
    assert 'value="sales" selected' in body


def test_static_theme_is_served(client: TestClient):
    response = client.get("/static/css/foxhole.css")
    assert response.status_code == 200
    assert "--fox:" in response.text


def test_static_vendor_htmx_is_served(client: TestClient):
    response = client.get("/static/vendor/htmx.min.js")
    assert response.status_code == 200
    assert "htmx" in response.text


def test_default_settings_are_safe_demo(monkeypatch):
    for key in ("DEMO_MODE", "LIVE_ENABLED", "POST_PROCESS_DAYS", "DEMO_TODAY", "DB_URL"):
        monkeypatch.delenv(key, raising=False)
    get_settings.cache_clear()
    settings = get_settings()
    assert settings.demo_mode is True
    assert settings.live_enabled is False
    assert settings.post_process_days == 2
    assert settings.demo_today == DEMO_TODAY_DEFAULT
    assert settings.db_url == "sqlite:///farshban.db"
    get_settings.cache_clear()
