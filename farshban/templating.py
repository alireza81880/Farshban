"""یک نمونهٔ مشترک Jinja برای همهٔ روترها."""

from __future__ import annotations

from pathlib import Path

from fastapi.templating import Jinja2Templates

from farshban.labels import (
    COLOR_LABELS,
    audit_action_label,
    bottleneck_label,
    color_label,
    feasibility_label,
    feasibility_tone,
    risk_label,
    status_label,
)
from farshban.config import ROLES

BASE_DIR = Path(__file__).resolve().parent


def fmt_num(value: float) -> str:
    """عدد بدون صفرهای اضافی؛ ارقام لاتین با فونت mono در قالب."""
    return f"{value:g}"


def role_label(key: str) -> str:
    return ROLES.get(key, key)


def product_image_url(image: str) -> str:
    """آدرس عکس محصول؛ اگر پسوند نداشته باشد webp فرض می‌شود."""
    name = image if "." in image.rsplit("/", 1)[-1] else f"{image}.webp"
    return f"/static/img/{name}"


templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
templates.env.globals.update(
    COLOR_LABELS=COLOR_LABELS,
    fmt_num=fmt_num,
    role_label=role_label,
    product_image_url=product_image_url,
    audit_action_label=audit_action_label,
    color_label=color_label,
    status_label=status_label,
    feasibility_label=feasibility_label,
    feasibility_tone=feasibility_tone,
    bottleneck_label=bottleneck_label,
    risk_label=risk_label,
)
