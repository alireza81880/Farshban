"""برچسب‌های فارسی مشترک UI و موتور."""

from __future__ import annotations

COLOR_LABELS: dict[str, str] = {
    "sermei": "سرمه‌ای",
    "cream": "کرم",
    "kerm": "کرم",
    "sabz": "سبز",
    "ghermez": "قرمز",
    "zereshki": "زرشکی",
    "firoozeh": "فیروزه‌ای",
    "talayi": "طلایی",
    "meshki": "مشکی",
}

ORDER_STATUS_LABELS: dict[str, str] = {
    "registered": "ثبت‌شده",
    "awaiting_supply": "در انتظار تأمین",
    "awaiting_industrial": "در انتظار تأیید صنعتی",
    "awaiting_approval": "در انتظار تأیید",
    "approved": "تأییدشده",
    "rejected": "ردشده",
}

AUDIT_ACTION_LABELS: dict[str, str] = {
    "approve": "تأیید موعد",
    "route_to_commercial": "ارجاع به بازرگانی",
    "supply_update": "ثبت زمان تأمین",
    "scenario_feedback": "بازخورد سناریو",
    "customer_review": "درخواست بررسی مشتری",
    "customer_split_agree": "توافق تحویل مرحله‌ای",
    "undo": "بازگردانی",
    "formula_update": "تغییر فرمول‌ها",
    "formula_reset": "بازگردانی فرمول‌ها",
}

SCENARIO_LABELS: dict[str, str] = {
    "A": "A · تولید کامل پس از تأمین",
    "B": "B · تحویل مرحله‌ای",
    "C": "C · ماشین جایگزین",
}

FEASIBILITY_LABELS: dict[str, str] = {
    "ready": "آماده",
    "shortage": "کسری مواد",
    "awaiting_supply": "در انتظار تأمین",
}

FEASIBILITY_TONES: dict[str, str] = {
    "ready": "ok",
    "shortage": "warn",
    "awaiting_supply": "err",
}

BOTTLENECK_LABELS: dict[str, str] = {
    "material": "تأمین مواد",
    "capacity": "ظرفیت ماشین",
}

RISK_LABELS: dict[str, str] = {
    "low": "کم",
    "medium": "متوسط",
    "high": "زیاد",
}


def color_label(color: str) -> str:
    return COLOR_LABELS.get(color, color)


def status_label(status: str) -> str:
    return ORDER_STATUS_LABELS.get(status, status)


def feasibility_label(feasibility: str) -> str:
    return FEASIBILITY_LABELS.get(feasibility, feasibility)


def feasibility_tone(feasibility: str) -> str:
    return FEASIBILITY_TONES.get(feasibility, "idle")


def bottleneck_label(bottleneck: str) -> str:
    return BOTTLENECK_LABELS.get(bottleneck, bottleneck)


def risk_label(risk: str) -> str:
    return RISK_LABELS.get(risk, risk)


def audit_action_label(action: str) -> str:
    return AUDIT_ACTION_LABELS.get(action, action)


def scenario_label(scenario_type: str) -> str:
    return SCENARIO_LABELS.get(scenario_type, scenario_type)
