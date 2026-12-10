"""موتور قطعی پیشنهاد موعد قول تحویل (ATP/CTP ساده).

ورودی‌ها دادهٔ ساختاریافته‌اند و خروجی هم قطعی و قابل تست است؛ هیچ حدس یا مدل آماری
در MVP وجود ندارد. موعد خروجی «پیشنهاد» است و تا تأیید انسان تعهد محسوب نمی‌شود.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from farshban.jalali import JalaliDate
from farshban.labels import color_label

MATERIAL = "material"
CAPACITY = "capacity"

READY = "ready"
SHORTAGE = "shortage"
AWAITING_SUPPLY = "awaiting_supply"


@dataclass(frozen=True)
class ColorLine:
    color: str
    qty: int


@dataclass(frozen=True)
class RequirementInfo:
    yarn_kg_by_color: Mapping[str, float]
    weave_hours_per_piece: float


@dataclass(frozen=True)
class MaterialInfo:
    color: str
    on_hand: float = 0.0
    reserved: float = 0.0
    blocked: float = 0.0
    inbound: float = 0.0
    expected_arrival: str | None = None


@dataclass(frozen=True)
class CapacityInfo:
    machine_ref: str
    planned_load_hours: float
    available_hours_per_day: float
    alt_machine_ref: str | None = None
    alt_compatible: bool = False
    alt_available: float = 0.0


@dataclass(frozen=True)
class SupplyInfo:
    color: str
    lead_days: int | None = None
    eta: str | None = None
    lead_min: int | None = None
    lead_max: int | None = None
    kind: str = "exact"


@dataclass
class ColorResult:
    color: str
    qty: int
    required_kg: float
    free_kg: float
    inbound_arrived_kg: float
    shortage_kg: float
    supply_eta: str | None
    supply_lead_days: int | None
    material_ready_date: str | None
    supply_eta_min: str | None = None
    supply_eta_max: str | None = None
    supply_lead_min: int | None = None
    supply_lead_max: int | None = None


@dataclass
class PromiseResult:
    feasibility: str
    bottleneck: str
    promised_date: str | None
    material_ready_date: str | None
    machine_free_date: str
    start_date: str | None
    weave_hours: float
    weave_days: int
    post_process_days: int
    colors: list[ColorResult] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    promised_min: str | None = None
    promised_max: str | None = None
    material_ready_min: str | None = None
    material_ready_max: str | None = None
    start_min: str | None = None
    start_max: str | None = None

    @property
    def is_range(self) -> bool:
        return bool(
            self.promised_min
            and self.promised_max
            and self.promised_min != self.promised_max
        )

    @property
    def promise_text(self) -> str | None:
        if self.promised_min is None or self.promised_max is None:
            return self.promised_date
        if self.promised_min == self.promised_max:
            return self.promised_min
        return f"{self.promised_min}..{self.promised_max}"

    @property
    def shortage_by_color(self) -> dict[str, float]:
        return {row.color: row.shortage_kg for row in self.colors}

    @property
    def required_by_color(self) -> dict[str, float]:
        return {row.color: row.required_kg for row in self.colors}


def _fmt(value: float) -> str:
    """عدد بدون صفرهای اضافی برای متن فارسی."""
    return f"{value:g}"


def _max_date(first: JalaliDate | None, second: JalaliDate | None) -> JalaliDate | None:
    if first is None or second is None:
        return None
    return max(first, second)


def compute_promise(
    *,
    lines: Sequence[ColorLine],
    requirement: RequirementInfo,
    materials: Sequence[MaterialInfo],
    capacity: CapacityInfo,
    supplies: Sequence[SupplyInfo],
    today: str,
    post_process_days: int,
) -> PromiseResult:
    today_date = JalaliDate.parse(today)
    stock_by_color = {row.color: row for row in materials}
    supply_by_color = {row.color: row for row in supplies}

    qty_by_color: dict[str, int] = {}
    for line in lines:
        qty_by_color[line.color] = qty_by_color.get(line.color, 0) + line.qty
    total_qty = sum(qty_by_color.values())

    if capacity.available_hours_per_day <= 0:
        raise ValueError("ساعت ظرفیت روزانهٔ ماشین باید بزرگ‌تر از صفر باشد.")

    colors: list[ColorResult] = []
    material_ready_min: JalaliDate | None = today_date
    material_ready: JalaliDate | None = today_date

    for color, qty in qty_by_color.items():
        stock = stock_by_color.get(color, MaterialInfo(color=color))
        supply = supply_by_color.get(color)

        required = requirement.yarn_kg_by_color.get(color, 0.0) * qty
        free = stock.on_hand - stock.reserved - stock.blocked

        arrived = 0.0
        if stock.expected_arrival is not None:
            if JalaliDate.parse(stock.expected_arrival) <= today_date:
                arrived = stock.inbound

        shortage = max(0.0, required - free - arrived)

        supply_eta: str | None = None
        supply_lead: int | None = None
        color_ready_min: JalaliDate | None = today_date
        color_ready: JalaliDate | None = today_date
        eta_min: str | None = None
        eta_max: str | None = None
        lead_min: int | None = None
        lead_max: int | None = None

        if shortage > 0:
            if supply is not None:
                supply_lead = supply.lead_days
                if supply.kind == "range":
                    lead_min = supply.lead_min if supply.lead_min is not None else supply.lead_max
                    lead_max = supply.lead_max if supply.lead_max is not None else supply.lead_min
                    if lead_min is None or lead_max is None:
                        color_ready_min = None
                        color_ready = None
                    else:
                        color_ready_min = today_date.add_days(min(lead_min, lead_max))
                        color_ready = today_date.add_days(max(lead_min, lead_max))
                        eta_min = str(color_ready_min)
                        eta_max = str(color_ready)
                        supply_eta = eta_max
                        supply_lead = lead_max
                elif supply.eta:
                    color_ready_min = JalaliDate.parse(supply.eta)
                    color_ready = color_ready_min
                    supply_eta = supply.eta
                    eta_min = supply.eta
                    eta_max = supply.eta
                elif supply.lead_days is not None:
                    color_ready_min = today_date.add_days(supply.lead_days)
                    color_ready = color_ready_min
                    supply_eta = str(color_ready)
                    eta_min = supply_eta
                    eta_max = supply_eta
                    lead_min = supply.lead_days
                    lead_max = supply.lead_days
            else:
                color_ready_min = None
                color_ready = None

            if color_ready is None or color_ready_min is None:
                material_ready = None
                material_ready_min = None
            else:
                if material_ready is not None:
                    material_ready = max(material_ready, color_ready)
                if material_ready_min is not None:
                    material_ready_min = max(material_ready_min, color_ready_min)

        colors.append(
            ColorResult(
                color=color,
                qty=qty,
                required_kg=required,
                free_kg=free,
                inbound_arrived_kg=arrived,
                shortage_kg=shortage,
                supply_eta=supply_eta,
                supply_lead_days=supply_lead,
                material_ready_date=str(color_ready) if color_ready else None,
                supply_eta_min=eta_min,
                supply_eta_max=eta_max,
                supply_lead_min=lead_min,
                supply_lead_max=lead_max,
            )
        )

    machine_free = today_date.add_days(
        math.ceil(capacity.planned_load_hours / capacity.available_hours_per_day)
    )

    weave_hours = requirement.weave_hours_per_piece * total_qty
    weave_days = math.ceil(weave_hours / capacity.available_hours_per_day)

    start = _max_date(material_ready, machine_free)
    start_min = _max_date(material_ready_min, machine_free)
    promised = start.add_days(weave_days + post_process_days) if start else None
    promised_min = (
        start_min.add_days(weave_days + post_process_days) if start_min else None
    )

    if material_ready is None:
        bottleneck = MATERIAL
    elif material_ready >= machine_free:
        bottleneck = MATERIAL
    else:
        bottleneck = CAPACITY

    has_shortage = any(row.shortage_kg > 0 for row in colors)
    if not has_shortage:
        feasibility = READY
    elif promised is None:
        feasibility = AWAITING_SUPPLY
    else:
        feasibility = SHORTAGE

    reasons = _build_reasons(
        colors=colors,
        material_ready=material_ready,
        machine_free=machine_free,
        start=start,
        promised=promised,
        promised_min=promised_min,
        bottleneck=bottleneck,
        weave_hours=weave_hours,
        weave_days=weave_days,
        available_hours=capacity.available_hours_per_day,
        post_process_days=post_process_days,
        feasibility=feasibility,
    )

    return PromiseResult(
        feasibility=feasibility,
        bottleneck=bottleneck,
        promised_date=str(promised) if promised else None,
        material_ready_date=str(material_ready) if material_ready else None,
        machine_free_date=str(machine_free),
        start_date=str(start) if start else None,
        weave_hours=weave_hours,
        weave_days=weave_days,
        post_process_days=post_process_days,
        colors=colors,
        reasons=reasons,
        promised_min=str(promised_min) if promised_min else None,
        promised_max=str(promised) if promised else None,
        material_ready_min=str(material_ready_min) if material_ready_min else None,
        material_ready_max=str(material_ready) if material_ready else None,
        start_min=str(start_min) if start_min else None,
        start_max=str(start) if start else None,
    )


def _build_reasons(
    *,
    colors: Sequence[ColorResult],
    material_ready: JalaliDate | None,
    machine_free: JalaliDate,
    start: JalaliDate | None,
    promised: JalaliDate | None,
    promised_min: JalaliDate | None,
    bottleneck: str,
    weave_hours: float,
    weave_days: int,
    available_hours: float,
    post_process_days: int,
    feasibility: str,
) -> list[str]:
    reasons: list[str] = []

    short = [row for row in colors if row.shortage_kg > 0]
    if short:
        for row in short:
            reasons.append(
                f"کسری {_fmt(row.shortage_kg)} کیلوگرم نخ «{color_label(row.color)}»: "
                f"نیاز {_fmt(row.required_kg)}، موجودی آزاد {_fmt(row.free_kg)}، "
                f"ورودی رسیده {_fmt(row.inbound_arrived_kg)}."
            )
            if row.supply_eta:
                lead = f" (lead {row.supply_lead_days} روز)" if row.supply_lead_days else ""
                reasons.append(
                    f"تأمین «{color_label(row.color)}» تا {row.supply_eta}{lead}."
                )
                if row.supply_eta_min and row.supply_eta_min != row.supply_eta:
                    reasons.append(
                        f"برای «{color_label(row.color)}» بازهٔ تأمین اعلام شده: "
                        f"{row.supply_eta_min} تا {row.supply_eta}; موعد پیشنهادی از "
                        "بدترین حالت بازه محاسبه می‌شود."
                    )
            elif feasibility == AWAITING_SUPPLY:
                reasons.append(
                    f"برای «{color_label(row.color)}» زمان تأمین اعلام نشده؛ "
                    "موعد پیشنهادی قابل محاسبه نیست."
                )
    else:
        reasons.append("همهٔ رنگ‌های سفارش در انبار آزاد هستند؛ شروع از ظرفیت ماشین تعیین می‌شود.")

    bottleneck_label = "تأمین مواد" if bottleneck == MATERIAL else "ظرفیت ماشین"
    material_text = str(material_ready) if material_ready else "نامشخص"
    reasons.append(
        f"گلوگاه: {bottleneck_label}؛ آمادگی مواد {material_text} "
        f"در برابر آزادشدن ظرفیت {machine_free}."
    )

    reasons.append(
        f"بافت: {_fmt(weave_hours)} ساعت ماشین → {weave_days} روز "
        f"با {_fmt(available_hours)} ساعت در روز."
    )

    if promised and start:
        reasons.append(
            f"موعد پیشنهادی {promised} = شروع {start} + {weave_days} روز بافت + "
            f"{post_process_days} روز تکمیل، QC و بسته‌بندی؛ این موعد پیشنهاد است، نه تعهد."
        )
        if promised_min and promised_min != promised:
            reasons.append(
                f"بازهٔ پیشنهادی {promised_min} تا {promised}: کف بازه با خوش‌بینانه‌ترین "
                "زمان تأمین و سقف آن با بدترین زمان تأمین محاسبه شده است."
            )
    else:
        reasons.append("تا اعلام زمان تأمین، موعدی پیشنهاد نمی‌شود و تعهدی ثبت نمی‌گردد.")

    return reasons
