"""ساخت context مشترک صفحه‌ها و پنل همگام‌سازی."""

from __future__ import annotations

from datetime import datetime

from sqlmodel import Session, select

from farshban import __version__
from farshban.config import DEFAULT_ROLE, ROLES, get_settings
from farshban.models import SourceRecord


def format_time(value: datetime | None) -> str | None:
    return value.strftime("%H:%M") if value else None


def normalize_role(value: str | None) -> str:
    """نقش معتبر دمو را برمی‌گرداند؛ نقش ناشناخته به فروش برمی‌گردد."""
    return value if value in ROLES else DEFAULT_ROLE


def build_sync_context(session: Session) -> dict[str, object]:
    """خلاصهٔ آخرین وضعیت هر منبع از روی SourceRecordها."""
    records = session.exec(select(SourceRecord)).all()

    grouped: dict[str, list[SourceRecord]] = {}
    for record in records:
        grouped.setdefault(record.source_system, []).append(record)

    sources: list[dict[str, object]] = []
    for system, rows in sorted(grouped.items()):
        latest = max(row.imported_at for row in rows)
        valid = all(row.validation_status == "valid" for row in rows)
        sources.append(
            {
                "system": system,
                "records": len(rows),
                "time": format_time(latest),
                "status": "معتبر" if valid else "جزئی",
                "tone": "ok" if valid else "warn",
            }
        )

    latest_all = max(
        (max(row.imported_at for row in rows) for rows in grouped.values()),
        default=None,
    )
    return {
        "sync_sources": sources,
        "sync_latest": format_time(latest_all),
        "sync_error": None,
        "sync_toast": None,
    }


def page_context(
    session: Session,
    *,
    role: str = DEFAULT_ROLE,
    **extra: object,
) -> dict[str, object]:
    """context پایهٔ هر صفحه: نقش، حالت دمو، نسخه و پنل sync."""
    settings = get_settings()
    current_role = role if role in ROLES else DEFAULT_ROLE
    context: dict[str, object] = {
        "app_name": settings.app_name,
        "demo_mode": settings.demo_mode,
        "demo_today": settings.demo_today,
        "roles": ROLES,
        "current_role": current_role,
        "can_settings": current_role in {"manager", "dev"},
        "phase": "idle",
        "version": __version__,
        **build_sync_context(session),
    }
    context.update(extra)
    return context
