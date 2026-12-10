"""روتر همگام‌سازی: پارشال HTMX و تازه‌سازی منبع دمو."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlmodel import Session

from farshban.config import get_settings
from farshban.connectors.demo import DemoConnector
from farshban.db import get_session
from farshban.templating import templates
from farshban.views import build_sync_context

router = APIRouter()


def _render_sync(
    request: Request,
    session: Session,
    *,
    error: str | None = None,
    toast: str | None = None,
) -> HTMLResponse:
    context = build_sync_context(session)
    context["sync_error"] = error
    context["sync_toast"] = toast
    return templates.TemplateResponse(request, "partials/sync.html", context)


@router.get("/partials/sync", response_class=HTMLResponse, name="sync_partial")
def sync_partial(
    request: Request,
    session: Session = Depends(get_session),
) -> HTMLResponse:
    return _render_sync(request, session)


@router.post("/sync/refresh", response_class=HTMLResponse, name="sync_refresh")
def sync_refresh(
    request: Request,
    session: Session = Depends(get_session),
) -> Response:
    settings = get_settings()
    error: str | None = None
    toast: str | None = None

    if not settings.demo_mode:
        error = "حالت دمو غیرفعال است؛ همگام‌سازی منبع واقعی در این نسخه مجاز نیست."
    else:
        try:
            summary = DemoConnector().import_all(session)
            toast = f"داده‌های دمو در {summary.imported_at:%H:%M} دوباره خوانده شد."
        except (OSError, ValueError, KeyError) as exc:
            error = f"همگام‌سازی ناموفق بود: {exc}"

    if request.headers.get("HX-Request") != "true":
        return RedirectResponse(url=request.headers.get("referer", "/"), status_code=303)

    return _render_sync(request, session, error=error, toast=toast)
