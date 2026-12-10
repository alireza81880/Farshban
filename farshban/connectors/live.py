"""اتصال واقعی: فقط stub با گیت مجوز؛ در MVP هیچ اتصالی انجام نمی‌شود."""

from __future__ import annotations

from typing import Any

from farshban.config import get_settings


class LiveConnector:
    """هیچ اتصال واقعی به بوریا/انبار ندارد؛ فقط گیت مجوز را نشان می‌دهد."""

    name = "live"

    def read(self, dataset: str) -> dict[str, Any]:
        settings = get_settings()
        if not settings.live_enabled:
            raise PermissionError(
                "اتصال واقعی غیرفعال است؛ فعال‌سازی تنها با LIVE_ENABLED و مجوز فنی/کتبی ممکن است."
            )
        raise NotImplementedError(
            "اتصال واقعی در MVP پیاده‌سازی نشده است؛ از DemoConnector استفاده کنید."
        )
