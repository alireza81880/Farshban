"""پیکربندی برنامه از متغیرهای محیطی با پیش‌فرض‌های امن دمو."""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache

ROLES: dict[str, str] = {
    "sales": "فروش / نماینده",
    "customer": "مشتری",
    "industrial": "صنعتی",
    "commercial": "بازرگانی",
    "manager": "مدیر",
    "dev": "توسعه‌دهنده",
}
DEFAULT_ROLE = "sales"

# ساعت ثابت دمو برای تکرارپذیری محاسبات موعد.
DEMO_TODAY_DEFAULT = "1405-09-18"


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    app_name: str
    demo_mode: bool
    live_enabled: bool
    db_url: str
    post_process_days: int
    demo_today: str
    allow_split: bool
    host: str
    port: int


@lru_cache
def get_settings() -> Settings:
    """پیکربندی را یک‌بار می‌خواند؛ در تست‌ها با get_settings.cache_clear() تازه کن."""
    return Settings(
        app_name="فرش‌بان تصمیم‌یار",
        demo_mode=_env_bool("DEMO_MODE", True),
        live_enabled=_env_bool("LIVE_ENABLED", False),
        db_url=os.getenv("DB_URL", "sqlite:///farshban.db"),
        post_process_days=int(os.getenv("POST_PROCESS_DAYS", "2")),
        demo_today=os.getenv("DEMO_TODAY", DEMO_TODAY_DEFAULT),
        allow_split=_env_bool("ALLOW_SPLIT", True),
        host=os.getenv("HOST", "127.0.0.1"),
        port=int(os.getenv("PORT", "8000")),
    )
