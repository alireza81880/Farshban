"""ساخت سناریوهای A/B/C روی نتیجهٔ موتور موعد.

A: تولید کامل پس از تأمین (همیشه).
B: تحویل مرحله‌ای، فقط اگر ALLOW_SPLIT و رنگی آماده باشد.
C: ماشین جایگزین، فقط اگر ماشین دوم سازگار و در دسترس باشد.

همهٔ سناریوها توضیح فارسی و فرضیات شفاف دارند و موعدشان «پیشنهاد» است.
"""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Sequence
from copy import deepcopy
from dataclasses import dataclass, field

from farshban.engine.promise import (
    CAPACITY,
    MATERIAL,
    AWAITING_SUPPLY,
    CapacityInfo,
    ColorLine,
    MaterialInfo,
    PromiseResult,
    RequirementInfo,
    SupplyInfo,
    compute_promise,
)
from farshban.jalali import JalaliDate
from farshban.labels import bottleneck_label, color_label, scenario_label

A = "A"
B = "B"
C = "C"


@dataclass
class Scenario:
    scenario_type: str
    allowed: bool
    suggested_date: str | None
    explanation: str
    assumptions: list[str] = field(default_factory=list)
    reason: str | None = None
    bottleneck: str = MATERIAL
    material_constraint: str | None = None
    capacity_constraint: str | None = None
    # لایهٔ هوشمند دمو: رتبه‌بندی قطعی، اطمینان، ریسک و توضیح.
    score: int = 0
    confidence: int = 0
    risk_level: str = "high"
    risk_factors: list[str] = field(default_factory=list)
    why: list[str] = field(default_factory=list)
    rank: int | None = None
    is_recommended: bool = False

    @property
    def title(self) -> str:
        return scenario_label(self.scenario_type)


_SCENARIO_CACHE: OrderedDict[tuple[str, str], list[Scenario]] = OrderedDict()
_SCENARIO_CACHE_LIMIT = 128


def _constraints(result: PromiseResult) -> tuple[str | None, str | None]:
    material = result.material_ready_date if result.bottleneck == MATERIAL else None
    capacity = result.machine_free_date if result.bottleneck == CAPACITY else None
    return material, capacity


def _not_allowed(scenario_type: str, reason: str) -> Scenario:
    return Scenario(
        scenario_type=scenario_type,
        allowed=False,
        suggested_date=None,
        explanation="",
        reason=reason,
    )


def _rough_day(value: str) -> int:
    """شمارهٔ تقریبی روز برای رتبه‌بندی؛ فقط مقایسهٔ ترتیب تاریخ‌ها لازم است."""
    parsed = JalaliDate.parse(value)
    return parsed.year * 372 + parsed.month * 31 + parsed.day


def _risk_level(confidence: int) -> str:
    if confidence >= 75:
        return "low"
    if confidence >= 50:
        return "medium"
    return "high"


def _apply_intelligence(scenarios: list[Scenario], base: PromiseResult) -> None:
    """امتیاز، اطمینان، ریسک و «چرا» را قطعی و قابل تکرار محاسبه می‌کند."""
    shortage_colors = [row.color for row in base.colors if row.shortage_kg > 0]
    allowed_dates = [
        _rough_day(row.suggested_date)
        for row in scenarios
        if row.allowed and row.suggested_date
    ]
    earliest = min(allowed_dates) if allowed_dates else None

    for row in scenarios:
        if not row.allowed:
            row.score = 0
            row.confidence = 0
            row.risk_level = "high"
            row.risk_factors = [row.reason or "این گزینه در شرایط فعلی مجاز نیست."]
            row.why = ["این گزینه با دادهٔ فعلی کارخانه قابل اجرا نیست."]
            continue

        confidence = 92
        if shortage_colors:
            confidence -= min(30, len(shortage_colors) * 9)
        if row.material_constraint is None and base.feasibility == AWAITING_SUPPLY:
            confidence -= 30
        if row.bottleneck == CAPACITY:
            confidence -= 8
        if row.scenario_type == B:
            confidence -= 12
        if row.scenario_type == C:
            confidence -= 6
        row.confidence = max(35, min(95, confidence))
        row.risk_level = _risk_level(row.confidence)

        factors: list[str] = []
        if shortage_colors:
            names = "، ".join(color_label(color) for color in shortage_colors)
            factors.append(f"کسری مواد برای رنگ‌های {names}؛ موعد به تأمین وابسته است.")
        if row.material_constraint is None and base.feasibility == AWAITING_SUPPLY:
            factors.append("زمان تأمین هنوز اعلام نشده و موعد قابل محاسبه نیست.")
        if row.bottleneck == CAPACITY:
            factors.append("ظرفیت ماشین گلوگاه است؛ تأخیر ظرفیت مستقیماً روی موعد می‌آید.")
        if row.scenario_type == B:
            factors.append("تاریخ این گزینه فقط بخش اول سفارش را پوشش می‌دهد.")
        if row.scenario_type == C:
            factors.append("نتیجه وابسته به سازگاری و ساعت در دسترس ماشین جایگزین است.")
        row.risk_factors = factors or ["ریسک خاصی از دادهٔ فعلی شناسایی نشد."]

        why: list[str] = []
        if earliest is not None and row.suggested_date:
            delta = _rough_day(row.suggested_date) - earliest
            if delta <= 0:
                why.append("زودترین موعد بین گزینه‌های مجاز را دارد.")
            else:
                why.append(f"{delta} روز دیرتر از زودترین گزینهٔ مجاز است.")
        if row.scenario_type == A:
            why.append("کامل‌ترین پوشش سفارش را دارد: همهٔ رنگ‌ها با هم.")
        elif row.scenario_type == B:
            why.append("بخش آماده را زودتر تحویل می‌دهد، ولی کل سفارش را پوشش نمی‌دهد.")
        elif row.scenario_type == C:
            why.append("از ظرفیت ماشین جایگزین استفاده می‌کند تا بار ماشین اصلی کم شود.")
        if row.bottleneck == MATERIAL:
            why.append("گلوگاه اصلی مواد است، نه ظرفیت ماشین.")
        else:
            why.append("گلوگاه اصلی ظرفیت ماشین است.")
        row.why = why

        score = 55 + (row.confidence - 50) // 2
        if earliest is not None and row.suggested_date:
            score += max(0, 20 - (_rough_day(row.suggested_date) - earliest))
        score += {A: 10, B: -4, C: -2}.get(row.scenario_type, 0)
        row.score = max(1, min(99, score))

    ranked = sorted(
        (row for row in scenarios if row.allowed),
        key=lambda row: (-row.score, row.scenario_type),
    )
    for index, row in enumerate(ranked, start=1):
        row.rank = index
        row.is_recommended = index == 1


def build_scenarios(
    *,
    base: PromiseResult,
    lines: Sequence[ColorLine],
    requirement: RequirementInfo,
    materials: Sequence[MaterialInfo],
    capacity: CapacityInfo,
    supplies: Sequence[SupplyInfo],
    today: str,
    post_process_days: int,
    allow_split: bool,
    cache_key: str | None = None,
) -> list[Scenario]:
    cache_id = None
    if cache_key is not None:
        fingerprint = repr(
            (
                base,
                tuple(lines),
                requirement,
                tuple(materials),
                capacity,
                tuple(supplies),
                today,
                post_process_days,
                allow_split,
            )
        )
        cache_id = (cache_key, fingerprint)
        cached = _SCENARIO_CACHE.get(cache_id)
        if cached is not None:
            _SCENARIO_CACHE.move_to_end(cache_id)
            return deepcopy(cached)

    common = {
        "lines": lines,
        "requirement": requirement,
        "materials": materials,
        "capacity": capacity,
        "supplies": supplies,
        "today": today,
        "post_process_days": post_process_days,
    }

    def run(**overrides: object) -> PromiseResult:
        values = dict(common)
        values.update(overrides)
        return compute_promise(**values)  # type: ignore[arg-type]

    # ---------- A ----------
    material_a, capacity_a = _constraints(base)
    scenario_a = Scenario(
        scenario_type=A,
        allowed=True,
        suggested_date=base.promised_date,
        explanation=(
            f"تولید کامل پس از تأمین همهٔ رنگ‌ها؛ موعد پیشنهادی "
            f"{base.promised_date or 'نامشخص'} با گلوگاه {bottleneck_label(base.bottleneck)}."
        ),
        assumptions=[
            "همهٔ رنگ‌ها با هم بافته می‌شوند.",
            "ظرفیت ماشین اصلی و بار برنامه‌ریزی‌شدهٔ فعلی در نظر گرفته شده است.",
            "موعد خروجی پیشنهاد است، نه تعهد؛ تا تأیید انسان نهایی نمی‌شود.",
        ],
        bottleneck=base.bottleneck,
        material_constraint=material_a,
        capacity_constraint=capacity_a,
    )

    # ---------- B ----------
    ready_lines = [line for line in lines if base.shortage_by_color.get(line.color, 0.0) <= 0]
    late_lines = [line for line in lines if base.shortage_by_color.get(line.color, 0.0) > 0]

    if not allow_split:
        scenario_b = _not_allowed(B, "سیاست کارخانه تحویل مرحله‌ای را مجاز نمی‌داند (ALLOW_SPLIT=false).")
    elif not ready_lines:
        scenario_b = _not_allowed(B, "هیچ رنگی در انبار آزاد نیست؛ تحویل مرحله‌ای معنا ندارد.")
    elif not late_lines:
        scenario_b = Scenario(
            scenario_type=B,
            allowed=True,
            suggested_date=base.promised_date,
            explanation="همهٔ رنگ‌ها آماده‌اند؛ تحویل مرحله‌ای تفاوتی با A ندارد.",
            assumptions=[
                "تحویل مرحله‌ای مجاز است.",
                "همهٔ اقلام در انبار آزادند.",
            ],
            bottleneck=base.bottleneck,
        )
    else:
        first = run(lines=ready_lines)
        rest = run(lines=late_lines)
        ready_qty = sum(line.qty for line in ready_lines)
        scenario_b = Scenario(
            scenario_type=B,
            allowed=True,
            suggested_date=first.promised_date,
            explanation=(
                f"ابتدا {ready_qty} تخته از رنگ‌های آماده تا {first.promised_date}; "
                f"بخش نیازمند تأمین پس از تأمین تا {rest.promised_date}. "
                "تاریخ نمایش‌داده‌شده موعد بخش اول است، نه کل سفارش."
            ),
            assumptions=[
                "تحویل مرحله‌ای مجاز است (ALLOW_SPLIT).",
                "بافت دو مرحله‌ای با توقف و تنظیم ماشین ممکن است.",
                "تاریخ کارت، موعد بخش اول است و کل سفارش را پوشش نمی‌دهد.",
            ],
            bottleneck=first.bottleneck,
            material_constraint=rest.material_ready_date,
            capacity_constraint=first.machine_free_date,
        )

    # ---------- C ----------
    alt_ok = (
        capacity.alt_machine_ref is not None
        and capacity.alt_compatible
        and capacity.alt_available > 0
    )
    if not alt_ok:
        scenario_c = _not_allowed(C, "ماشین جایگزین سازگار و در دسترس ثبت نشده است.")
    else:
        alt_capacity = CapacityInfo(
            machine_ref=capacity.alt_machine_ref or "",
            planned_load_hours=capacity.planned_load_hours,
            available_hours_per_day=capacity.alt_available,
        )
        alt = run(capacity=alt_capacity)
        material_c, capacity_c = _constraints(alt)
        extra = ""
        if alt.promised_date == base.promised_date:
            extra = " این ماشین موعد را جلو نمی‌اندازد چون گلوگاه مواد است."
        scenario_c = Scenario(
            scenario_type=C,
            allowed=True,
            suggested_date=alt.promised_date,
            explanation=(
                f"روی ماشین جایگزین {alt_capacity.machine_ref} با "
                f"{capacity.alt_available:g} ساعت در روز؛ موعد پیشنهادی "
                f"{alt.promised_date or 'نامشخص'}.{extra}"
            ),
            assumptions=[
                "ماشین جایگزین برای این طرح سازگار است.",
                "بار برنامه‌ریزی‌شده همان بار ماشین اصلی فرض شده است.",
                "ساعت در دسترس ماشین جایگزین جداگانه و محدودتر است.",
            ],
            bottleneck=alt.bottleneck,
            material_constraint=material_c,
            capacity_constraint=capacity_c,
        )

    scenarios = [scenario_a, scenario_b, scenario_c]
    _apply_intelligence(scenarios, base)
    if cache_id is not None:
        _SCENARIO_CACHE[cache_id] = deepcopy(scenarios)
        _SCENARIO_CACHE.move_to_end(cache_id)
        while len(_SCENARIO_CACHE) > _SCENARIO_CACHE_LIMIT:
            _SCENARIO_CACHE.popitem(last=False)
    return scenarios
