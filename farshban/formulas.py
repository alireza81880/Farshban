"""فرمول‌های تولید: پیش‌فرض‌ها، خواندن از تنظیمات و ذخیرهٔ تغییرات.

مقادیر مؤثر در جدول ``AppSetting`` ذخیره می‌شوند و همهٔ محاسبات (موعد، BOM،
پیش‌نمایش نخ) از همین ماژول عبور می‌کنند تا hard-code در روترها نماند.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime

from sqlmodel import Session, select

from farshban.models import AppSetting

DEFAULT_YARN_KG_PER_PIECE: dict[str, float] = {
    "sermei": 9.0,
    "cream": 7.5,
    "kerm": 7.5,
    "sabz": 9.0,
    "ghermez": 9.0,
    "zereshki": 9.0,
    "firoozeh": 8.0,
    "talayi": 8.0,
    "meshki": 9.0,
}

DEFAULT_WEAVE_HOURS_PER_PRODUCT: dict[str, float] = {
    "P-12517": 6.5,
    "P-12518": 6.0,
}

#: کلید ذخیره‌سازی ← نام فیلد در :class:`Formulas`
SETTING_FIELDS: tuple[tuple[str, str], ...] = (
    ("yarn_kg_per_piece_by_color", "yarn_kg_by_color"),
    ("weave_hours_per_piece_by_product", "weave_hours_by_product"),
    ("post_process_days", "post_process_days"),
    ("available_hours_per_day", "available_hours_per_day"),
    ("planned_load_hours", "planned_load_hours"),
    ("supply_lead_days_default", "supply_lead_days_default"),
    ("allow_split", "allow_split"),
    ("alt_machine", "alt_machine"),
    ("alt_available_hours_per_day", "alt_available_hours_per_day"),
)


@dataclass(frozen=True)
class Formulas:
    """مقادیر مؤثر فرمول‌ها؛ یک نمونهٔ immutable برای هر درخواست."""

    yarn_kg_by_color: dict[str, float] = field(
        default_factory=lambda: dict(DEFAULT_YARN_KG_PER_PIECE)
    )
    weave_hours_by_product: dict[str, float] = field(
        default_factory=lambda: dict(DEFAULT_WEAVE_HOURS_PER_PRODUCT)
    )
    post_process_days: int = 2
    available_hours_per_day: float = 16.0
    planned_load_hours: float = 40.0
    supply_lead_days_default: int = 7
    allow_split: bool = False
    alt_machine: str = "M07"
    alt_available_hours_per_day: float = 8.0


def default_formulas() -> Formulas:
    return Formulas()


def _encode(value: object) -> str:
    return json.dumps(value, ensure_ascii=False)


def _decode(raw: str) -> object:
    try:
        return json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return raw


def get_formulas(session: Session | None = None) -> Formulas:
    """مقادیر مؤثر؛ بدون session پیش‌فرض‌ها، با session مقدارهای ذخیره‌شده."""
    base = default_formulas()
    if session is None:
        return base

    stored = {row.key: _decode(row.value) for row in session.exec(select(AppSetting)).all()}
    if not stored:
        return base

    values: dict[str, object] = {}
    for setting_key, attr in SETTING_FIELDS:
        values[attr] = stored.get(setting_key, getattr(base, attr))

    yarn = dict(base.yarn_kg_by_color)
    yarn.update({str(k): float(v) for k, v in dict(values["yarn_kg_by_color"]).items()})
    weave = dict(base.weave_hours_by_product)
    weave.update({str(k): float(v) for k, v in dict(values["weave_hours_by_product"]).items()})

    return Formulas(
        yarn_kg_by_color=yarn,
        weave_hours_by_product=weave,
        post_process_days=int(values["post_process_days"]),
        available_hours_per_day=float(values["available_hours_per_day"]),
        planned_load_hours=float(values["planned_load_hours"]),
        supply_lead_days_default=int(values["supply_lead_days_default"]),
        allow_split=bool(values["allow_split"]),
        alt_machine=str(values["alt_machine"]),
        alt_available_hours_per_day=float(values["alt_available_hours_per_day"]),
    )


def _insert_defaults(session: Session, now: datetime) -> None:
    defaults = default_formulas()
    for setting_key, attr in SETTING_FIELDS:
        session.add(
            AppSetting(
                key=setting_key,
                value=_encode(getattr(defaults, attr)),
                updated_at=now,
            )
        )


def ensure_default_formulas(session: Session) -> None:
    """در startup: اگر هیچ تنظیمی ذخیره نشده، پیش‌فرض‌های ارائه load شوند."""
    existing = {row.key for row in session.exec(select(AppSetting)).all()}
    if existing:
        missing = [key for key, _ in SETTING_FIELDS if key not in existing]
        if not missing:
            return
        defaults = default_formulas()
        now = datetime.now()
        for setting_key, attr in SETTING_FIELDS:
            if setting_key in missing:
                session.add(
                    AppSetting(
                        key=setting_key,
                        value=_encode(getattr(defaults, attr)),
                        updated_at=now,
                    )
                )
    else:
        _insert_defaults(session, datetime.now())
    session.commit()


def apply_formulas(
    session: Session,
    values: dict[str, object],
    *,
    now: datetime,
) -> dict[str, list[object]]:
    """ذخیرهٔ مقادیر (بدون commit) و برگرداندن تغییرها برای AuditLog."""
    current = get_formulas(session)
    changes: dict[str, list[object]] = {}
    for setting_key, attr in SETTING_FIELDS:
        new_value = values[attr]
        old_value = getattr(current, attr)
        if new_value != old_value:
            changes[attr] = [old_value, new_value]
        row = session.exec(
            select(AppSetting).where(AppSetting.key == setting_key)
        ).first()
        if row is None:
            row = AppSetting(key=setting_key, value=_encode(new_value), updated_at=now)
        else:
            row.value = _encode(new_value)
            row.updated_at = now
        session.add(row)
    return changes


def reset_formulas(session: Session) -> None:
    """حذف تنظیمات ذخیره‌شده و برگشت به پیش‌فرض‌ها (بدون commit)."""
    for row in session.exec(select(AppSetting)).all():
        session.delete(row)
    session.flush()
    _insert_defaults(session, datetime.now())


def yarn_rate(formulas: Formulas, color: str) -> float | None:
    """نرخ نخ هر تخته برای رنگ؛ «کرم» با دو کلید ``cream``/``kerm`` هم‌معنی است."""
    if color in formulas.yarn_kg_by_color:
        return formulas.yarn_kg_by_color[color]
    alias = {"cream": "kerm", "kerm": "cream"}.get(color)
    if alias is not None:
        return formulas.yarn_kg_by_color.get(alias)
    return None


def weave_hours_for_product(formulas: Formulas, product_ref: str) -> float | None:
    return formulas.weave_hours_by_product.get(product_ref)
