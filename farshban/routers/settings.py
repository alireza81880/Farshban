"""تنظیمات فرمول‌ها: نمایش و ویرایش فقط برای نقش مدیر یا توسعه‌دهنده."""

from __future__ import annotations

import json
from datetime import datetime
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlmodel import Session

from farshban.config import DEFAULT_ROLE
from farshban.db import get_session
from farshban.formulas import (
    Formulas,
    apply_formulas,
    get_formulas,
    reset_formulas,
)
from farshban.labels import COLOR_LABELS
from farshban.models import AuditLog
from farshban.templating import templates
from farshban.views import normalize_role, page_context

router = APIRouter()

SETTINGS_ROLES = {"manager", "dev"}

POST_PROCESS_RANGE = (0, 30)
AVAILABLE_HOURS_RANGE = (1.0, 24.0)
PLANNED_LOAD_RANGE = (0.0, 1000.0)
SUPPLY_LEAD_RANGE = (0, 365)
ALT_AVAILABLE_RANGE = (0.0, 24.0)


def _denied(request: Request, session: Session, role: str) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "error.html",
        page_context(
            session,
            role=role,
            title="دسترسی ندارید",
            message="تنظیمات فرمول‌ها فقط برای نقش مدیر یا توسعه‌دهنده باز است.",
        ),
        status_code=403,
    )


def _view(formulas: Formulas) -> dict[str, object]:
    return {
        "yarn": dict(formulas.yarn_kg_by_color),
        "weave": dict(formulas.weave_hours_by_product),
        "post_process_days": formulas.post_process_days,
        "available_hours_per_day": formulas.available_hours_per_day,
        "planned_load_hours": formulas.planned_load_hours,
        "supply_lead_days_default": formulas.supply_lead_days_default,
        "allow_split": formulas.allow_split,
        "alt_machine": formulas.alt_machine,
        "alt_available_hours_per_day": formulas.alt_available_hours_per_day,
    }


def _render(
    request: Request,
    session: Session,
    *,
    role: str,
    view: dict[str, object],
    errors: list[str] | None = None,
    toast: str | None = None,
    tone: str = "ok",
    status_code: int = 200,
) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "settings.html",
        page_context(
            session,
            role=role,
            phase="idle",
            formulas_view=view,
            errors=errors or [],
            toast=toast,
            toast_tone=tone,
        ),
        status_code=status_code,
    )


@router.get("/settings", response_class=HTMLResponse, name="settings")
def settings_page(
    request: Request,
    role: str = DEFAULT_ROLE,
    toast: str | None = None,
    tone: str = "ok",
    session: Session = Depends(get_session),
) -> HTMLResponse:
    current = normalize_role(role)
    if current not in SETTINGS_ROLES:
        return _denied(request, session, current)
    return _render(
        request,
        session,
        role=current,
        view=_view(get_formulas(session)),
        toast=toast,
        tone=tone,
    )


def _parse_float(raw: str) -> float | None:
    try:
        return float(raw.strip().replace("٫", "."))
    except (TypeError, ValueError):
        return None


def _parse_int(raw: str) -> int | None:
    try:
        return int(raw.strip())
    except (TypeError, ValueError):
        return None


@router.post("/settings", name="settings_save")
async def settings_save(
    request: Request,
    session: Session = Depends(get_session),
) -> Response:
    form = await request.form()
    role = normalize_role(str(form.get("role") or DEFAULT_ROLE))
    if role not in SETTINGS_ROLES:
        return _denied(request, session, role)

    current = get_formulas(session)
    view = _view(current)
    errors: list[str] = []

    yarn: dict[str, float] = {}
    for color in current.yarn_kg_by_color:
        raw = str(form.get(f"yarn_{color}") or "")
        view["yarn"][color] = raw  # type: ignore[index]
        value = _parse_float(raw)
        if value is None or value <= 0:
            errors.append(
                f"نرخ نخ «{COLOR_LABELS.get(color, color)}» باید عددی بزرگ‌تر از صفر باشد."
            )
        else:
            yarn[color] = value

    weave: dict[str, float] = {}
    for ref in current.weave_hours_by_product:
        raw = str(form.get(f"weave_{ref}") or "")
        view["weave"][ref] = raw  # type: ignore[index]
        value = _parse_float(raw)
        if value is None or value <= 0:
            errors.append(f"ساعت بافت محصول {ref} باید عددی بزرگ‌تر از صفر باشد.")
        else:
            weave[ref] = value

    def number(
        name: str,
        label: str,
        bounds: tuple[float, float],
        *,
        integer: bool,
    ) -> float:
        raw = str(form.get(name) or "")
        view[name] = raw
        value = _parse_int(raw) if integer else _parse_float(raw)
        if value is None or not bounds[0] <= value <= bounds[1]:
            errors.append(f"{label} باید عددی بین {bounds[0]} و {bounds[1]} باشد.")
            return bounds[0]
        return float(value)

    post_process_days = int(
        number("post_process_days", "روز تکمیل و بسته‌بندی", POST_PROCESS_RANGE, integer=True)
    )
    available_hours = number(
        "available_hours_per_day", "ساعت کارکرد روزانه", AVAILABLE_HOURS_RANGE, integer=False
    )
    planned_load = number(
        "planned_load_hours", "بار برنامه‌ریزی‌شدهٔ ماشین", PLANNED_LOAD_RANGE, integer=False
    )
    supply_lead = int(
        number(
            "supply_lead_days_default",
            "زمان پیش‌فرض تأمین",
            SUPPLY_LEAD_RANGE,
            integer=True,
        )
    )
    alt_available = number(
        "alt_available_hours_per_day",
        "ساعت کارکرد ماشین جایگزین",
        ALT_AVAILABLE_RANGE,
        integer=False,
    )

    alt_machine = str(form.get("alt_machine") or "").strip()
    view["alt_machine"] = alt_machine
    if not alt_machine or len(alt_machine) > 20:
        errors.append("نام ماشین جایگزین الزامی و حداکثر ۲۰ کاراکتر است.")

    allow_split = form.get("allow_split") is not None
    view["allow_split"] = allow_split

    if errors:
        return _render(
            request,
            session,
            role=role,
            view=view,
            errors=errors,
            status_code=422,
        )

    now = datetime.now()
    changes = apply_formulas(
        session,
        {
            "yarn_kg_by_color": yarn,
            "weave_hours_by_product": weave,
            "post_process_days": post_process_days,
            "available_hours_per_day": available_hours,
            "planned_load_hours": planned_load,
            "supply_lead_days_default": supply_lead,
            "allow_split": allow_split,
            "alt_machine": alt_machine,
            "alt_available_hours_per_day": alt_available,
        },
        now=now,
    )
    session.add(
        AuditLog(
            order_ref="-",
            actor_role=role,
            action="formula_update",
            reason="تغییر فرمول‌ها از صفحهٔ تنظیمات",
            data_refs=json.dumps({"changes": changes}, ensure_ascii=False, default=str),
            timestamp=now,
        )
    )
    session.commit()
    toast = "فرمول‌ها ذخیره شد؛ موعدها و پیش‌نمایش نخ با مقادیر جدید محاسبه می‌شوند."
    return RedirectResponse(
        url="/settings?" + urlencode({"role": role, "toast": toast}),
        status_code=303,
    )


@router.post("/settings/reset", name="settings_reset")
def settings_reset(
    role: str = Form(DEFAULT_ROLE),
    session: Session = Depends(get_session),
) -> Response:
    current = normalize_role(role)
    if current not in SETTINGS_ROLES:
        return RedirectResponse(url="/?role=" + current, status_code=303)

    reset_formulas(session)
    now = datetime.now()
    session.add(
        AuditLog(
            order_ref="-",
            actor_role=current,
            action="formula_reset",
            reason="بازگردانی فرمول‌ها به پیش‌فرض",
            data_refs="{}",
            timestamp=now,
        )
    )
    session.commit()
    toast = "فرمول‌ها به پیش‌فرض ارائه برگشتند."
    return RedirectResponse(
        url="/settings?" + urlencode({"role": current, "toast": toast}),
        status_code=303,
    )
