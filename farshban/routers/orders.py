"""روتر سفارش‌ها: cockpit، intake، جزئیات، سناریوها و اقدام‌های تأیید/ارجاع/تأمین."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from sqlmodel import Session, select

from farshban.config import DEFAULT_ROLE, ROLES, get_settings
from farshban.db import get_session
from farshban.engine.promise import (
    CAPACITY,
    CapacityInfo,
    ColorLine,
    MaterialInfo,
    PromiseResult,
    RequirementInfo,
    SupplyInfo,
    compute_promise,
)
from farshban.engine.scenarios import Scenario, build_scenarios
from farshban.formulas import Formulas, get_formulas, weave_hours_for_product, yarn_rate
from farshban.jalali import JalaliDate
from farshban.models import (
    ApprovalDecision,
    AuditLog,
    CapacitySnapshot,
    MaterialSnapshot,
    OrderItem,
    OrderSnapshot,
    Product,
    PromiseScenario,
    RequirementSnapshot,
    ScenarioFeedback,
    SupplyQuote,
)
from farshban.templating import templates
from farshban.views import page_context

router = APIRouter()

QTY_RANGE = (1, 200)

APPROVER_ROLES = {"industrial", "manager"}
ROUTE_ROLES = {"industrial", "manager"}
SUPPLY_ROLES = {"commercial", "manager"}
FULL_VIEW_ROLES = {"industrial", "manager", "dev"}
SIMPLE_VIEW_ROLES = {"sales", "customer"}
INTELLIGENCE_ROLES = {"industrial", "manager", "dev"}


def _view_mode(role: str) -> str:
    if role in FULL_VIEW_ROLES:
        return "full"
    if role == "commercial":
        return "commercial"
    return "simple"


def _role(value: str) -> str:
    return value if value in ROLES else DEFAULT_ROLE


# ---------- خواندن داده برای موتور ----------
@dataclass
class EngineInputs:
    items: list[OrderItem]
    requirement_model: RequirementSnapshot | None
    lines: list[ColorLine]
    requirement: RequirementInfo | None
    materials: list[MaterialInfo]
    capacity: CapacityInfo | None
    supplies: list[SupplyInfo]


def _order_items(session: Session, order_ref: str) -> list[OrderItem]:
    return list(
        session.exec(
            select(OrderItem).where(OrderItem.order_ref == order_ref).order_by(OrderItem.id)
        ).all()
    )


def _order_requirement(session: Session, order_ref: str) -> RequirementSnapshot | None:
    return session.exec(
        select(RequirementSnapshot).where(RequirementSnapshot.order_ref == order_ref)
    ).first()


def _supply_by_color(session: Session, order_ref: str) -> dict[str, SupplyQuote]:
    quotes = session.exec(select(SupplyQuote)).all()
    chosen: dict[str, SupplyQuote] = {}
    for quote in quotes:
        current = chosen.get(quote.color)
        if current is None or quote.order_ref == order_ref:
            chosen[quote.color] = quote
    return chosen


def _engine_inputs(session: Session, order: OrderSnapshot) -> EngineInputs:
    items = _order_items(session, order.source_order_id)
    requirement_model = _order_requirement(session, order.source_order_id)
    capacity_model = session.exec(select(CapacitySnapshot).order_by(CapacitySnapshot.id)).first()
    materials = session.exec(select(MaterialSnapshot)).all()
    supplies = _supply_by_color(session, order.source_order_id)
    formulas = get_formulas(session)

    supply_infos = [
        SupplyInfo(
            color=quote.color,
            lead_days=quote.lead_days,
            eta=quote.eta,
            kind=quote.kind,
            lead_min=quote.lead_min,
            lead_max=quote.lead_max,
        )
        for quote in supplies.values()
    ]
    quoted = {row.color for row in supply_infos}
    for color in sorted({item.color for item in items} - quoted):
        supply_infos.append(
            SupplyInfo(
                color=color,
                lead_days=formulas.supply_lead_days_default,
                kind="exact",
            )
        )

    return EngineInputs(
        items=items,
        requirement_model=requirement_model,
        lines=[ColorLine(color=item.color, qty=item.qty) for item in items],
        requirement=(
            RequirementInfo(
                yarn_kg_by_color=requirement_model.yarn_kg_by_color,
                weave_hours_per_piece=requirement_model.weave_hours_per_piece,
            )
            if requirement_model
            else None
        ),
        materials=[
            MaterialInfo(
                color=row.color,
                on_hand=row.on_hand,
                reserved=row.reserved,
                blocked=row.blocked,
                inbound=row.inbound,
                expected_arrival=row.expected_arrival,
            )
            for row in materials
        ],
        capacity=(
            CapacityInfo(
                machine_ref=capacity_model.machine_ref,
                planned_load_hours=formulas.planned_load_hours,
                available_hours_per_day=formulas.available_hours_per_day,
                alt_machine_ref=formulas.alt_machine,
                alt_compatible=capacity_model.alt_compatible,
                alt_available=formulas.alt_available_hours_per_day,
            )
            if capacity_model
            else None
        ),
        supplies=supply_infos,
    )


def _compute(
    inputs: EngineInputs, formulas: Formulas | None = None
) -> PromiseResult | None:
    if not inputs.lines or inputs.requirement is None or inputs.capacity is None:
        return None
    formulas = formulas or get_formulas()
    return compute_promise(
        lines=inputs.lines,
        requirement=inputs.requirement,
        materials=inputs.materials,
        capacity=inputs.capacity,
        supplies=inputs.supplies,
        today=get_settings().demo_today,
        post_process_days=formulas.post_process_days,
    )


def _scenarios(
    inputs: EngineInputs,
    base: PromiseResult | None,
    formulas: Formulas | None = None,
    *,
    cache_key: str | None = None,
) -> list[Scenario]:
    if base is None or inputs.requirement is None or inputs.capacity is None:
        return []
    formulas = formulas or get_formulas()
    return build_scenarios(
        base=base,
        lines=inputs.lines,
        requirement=inputs.requirement,
        materials=inputs.materials,
        capacity=inputs.capacity,
        supplies=inputs.supplies,
        today=get_settings().demo_today,
        post_process_days=formulas.post_process_days,
        allow_split=formulas.allow_split,
        cache_key=cache_key,
    )


def _feedback_summary(session: Session, order_ref: str) -> dict[str, dict[str, int]]:
    summary = {
        key: {"helpful": 0, "not_helpful": 0} for key in ("A", "B", "C")
    }
    rows = session.exec(
        select(ScenarioFeedback).where(ScenarioFeedback.order_ref == order_ref)
    ).all()
    for row in rows:
        bucket = summary.setdefault(row.scenario_type, {"helpful": 0, "not_helpful": 0})
        if row.vote in bucket:
            bucket[row.vote] += 1
    return summary


def _decision_payload(
    role: str,
    order: OrderSnapshot,
    result: PromiseResult | None,
    scenarios: list[Scenario],
) -> dict[str, object]:
    """پاسخ JSON با فیلدهای مجاز هر نقش؛ منبع فیلتر همین سرور است، نه CSS."""
    mode = _view_mode(role)
    payload: dict[str, object] = {
        "order_ref": order.source_order_id,
        "status": order.status,
        "role": role,
        "view": mode,
        "promise": None,
    }
    if result is not None:
        payload["promise"] = {
            "date": result.promised_date,
            "min": result.promised_min,
            "max": result.promised_max,
            "is_range": result.is_range,
            "text": result.promise_text,
        }

    if mode == "simple":
        split = next(
            (row for row in scenarios if row.scenario_type == "B" and row.allowed),
            None,
        )
        payload["message"] = (
            f"تاریخ تخمینی تحویل: {result.promise_text}. این تاریخ پیشنهاد است و "
            "پس از بررسی کارخانه نهایی می‌شود."
            if result is not None and result.promise_text
            else "هنوز تاریخ تخمینی نداریم؛ می‌توانی درخواست بررسی مجدد بدهی."
        )
        payload["split_suggestion"] = (
            {
                "date": split.suggested_date,
                "message": "بخشی از سفارش آماده است و می‌تواند زودتر تحویل شود.",
            }
            if split is not None
            else None
        )
        return payload

    colors = []
    if result is not None:
        colors = [
            {
                "color": row.color,
                "shortage_kg": row.shortage_kg,
                "free_kg": row.free_kg,
                "required_kg": row.required_kg,
                "supply_eta": row.supply_eta,
                "supply_eta_min": row.supply_eta_min,
                "supply_eta_max": row.supply_eta_max,
            }
            for row in result.colors
        ]
    if mode == "commercial":
        payload["needs"] = [
            row for row in colors if float(row["shortage_kg"]) > 0  # type: ignore[arg-type]
        ]
        return payload

    payload["colors"] = colors
    payload["capacity"] = None
    if result is not None:
        payload["capacity"] = {
            "machine_free_date": result.machine_free_date,
            "weave_hours": result.weave_hours,
            "weave_days": result.weave_days,
            "bottleneck": result.bottleneck,
        }
    payload["scenarios"] = [
        {
            "type": row.scenario_type,
            "title": row.title,
            "allowed": row.allowed,
            "suggested_date": row.suggested_date,
            "bottleneck": row.bottleneck,
            "material_constraint": row.material_constraint,
            "capacity_constraint": row.capacity_constraint,
            "score": row.score,
            "confidence": row.confidence,
            "risk_level": row.risk_level,
            "risk_factors": row.risk_factors,
            "why": row.why,
            "rank": row.rank,
            "is_recommended": row.is_recommended,
        }
        for row in scenarios
    ]
    if mode == "full" and role in {"manager", "dev"}:
        payload["model_info"] = {
            "name": "رتبه‌بندی قطعی دمو",
            "version": "1.0",
            "inputs": "موعد هر سناریو، کسری مواد، گلوگاه ظرفیت/مواد، پوشش سفارش",
            "note": "هیچ مدل آماری یا دادهٔ بیرونی استفاده نمی‌شود؛ امتیازها قابل توضیح‌اند.",
        }
    return payload


def _phase(result: PromiseResult | None) -> str:
    """حال‌وهوای رنگی صفحه را از نتیجهٔ موتور می‌سازد."""
    if result is None or result.promised_date is None:
        return "blocked"
    if any(row.shortage_kg > 0 for row in result.colors):
        return "shortage"
    if result.bottleneck == CAPACITY:
        return "alt"
    return "ok"


def _pipeline(
    result: PromiseResult | None, requirement: RequirementSnapshot | None
) -> list[dict[str, str]]:
    if requirement is None:
        requirement_step = {"state": "blocked", "note": "دادهٔ نیاز موجود نیست"}
    else:
        requirement_step = {"state": "done", "note": "نخ و ساعت بافت خوانده شد"}

    if result is None:
        return [
            {"num": "۱", "label": "نیاز بوریا", **requirement_step},
            {"num": "۲", "label": "موجودی انبار", "state": "blocked", "note": "محاسبه ممکن نیست"},
            {"num": "۳", "label": "ظرفیت ماشین", "state": "", "note": "در انتظار محاسبه"},
            {"num": "۴", "label": "موعد پیشنهادی", "state": "blocked", "note": "نامشخص"},
        ]

    has_shortage = any(row.shortage_kg > 0 for row in result.colors)
    material_step = {
        "state": "blocked" if has_shortage else "done",
        "note": "کسری مواد" if has_shortage else "موجودی آزاد",
    }
    capacity_step = {
        "state": "active" if result.bottleneck == CAPACITY else "done",
        "note": "گلوگاه ظرفیت" if result.bottleneck == CAPACITY else "ظرفیت آزاد",
    }
    promise_step = {
        "state": "active" if result.promised_date else "blocked",
        "note": result.promised_date or "در انتظار تأمین",
    }
    return [
        {"num": "۱", "label": "نیاز بوریا", **requirement_step},
        {"num": "۲", "label": "موجودی انبار", **material_step},
        {"num": "۳", "label": "ظرفیت ماشین", **capacity_step},
        {"num": "۴", "label": "موعد پیشنهادی", **promise_step},
    ]


# ---------- helperهای پاسخ ----------
def _error_page(
    request: Request,
    session: Session,
    *,
    status: int,
    title: str,
    message: str,
    role: str = DEFAULT_ROLE,
) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "error.html",
        page_context(session, role=role, title=title, message=message),
        status_code=status,
    )


def _redirect_detail(
    role: str,
    order: OrderSnapshot,
    message: str,
    *,
    tone: str = "ok",
    undo: bool = False,
) -> RedirectResponse:
    params = {"toast": message, "tone": tone, "role": role}
    if undo:
        params["undo"] = "1"
    return RedirectResponse(url=f"/orders/{order.id}?{urlencode(params)}", status_code=303)


def _audit(
    session: Session,
    *,
    order_ref: str,
    role: str,
    action: str,
    reason: str | None,
    data: dict[str, object],
    now: datetime,
) -> None:
    session.add(
        AuditLog(
            order_ref=order_ref,
            actor_role=role,
            action=action,
            reason=reason,
            data_refs=json.dumps(data, ensure_ascii=False),
            timestamp=now,
        )
    )


# ---------- صفحات ----------
@router.get("/", response_class=HTMLResponse, name="cockpit")
def cockpit(
    request: Request,
    role: str = DEFAULT_ROLE,
    session: Session = Depends(get_session),
) -> HTMLResponse:
    orders = session.exec(select(OrderSnapshot).order_by(OrderSnapshot.id.desc())).all()
    formulas = get_formulas(session)
    rows = [
        {"order": order, "result": _compute(_engine_inputs(session, order), formulas)}
        for order in orders
    ]
    phases = [_phase(row["result"]) for row in rows]
    if not rows:
        cockpit_phase = "idle"
    elif "shortage" in phases:
        cockpit_phase = "shortage"
    elif "blocked" in phases:
        cockpit_phase = "blocked"
    elif "alt" in phases:
        cockpit_phase = "alt"
    else:
        cockpit_phase = "ok"
    return templates.TemplateResponse(
        request,
        "cockpit.html",
        page_context(
            session,
            role=_role(role),
            phase=cockpit_phase,
            order_rows=rows,
            toast=request.query_params.get("toast"),
            toast_tone=request.query_params.get("tone", "ok"),
        ),
    )


def _product_list(session: Session) -> list[Product]:
    return list(session.exec(select(Product).order_by(Product.id)).all())


def _default_row(product: Product, color: str | None = None) -> dict[str, object]:
    keys = [str(row.get("key", "")) for row in product.colors or []]
    return {
        "product": product,
        "color": color if color in keys else (keys[0] if keys else ""),
        "size": product.sizes[0] if product.sizes else "",
        "qty": 20,
    }


def _intake_data(product: Product | None, session: Session) -> dict[str, object]:
    """دادهٔ پیش‌نمایش زنده برای JS: نرخ نخ هر رنگ و ساعت بافت محصول."""
    formulas = get_formulas(session)
    yarn: dict[str, float | None] = {}
    labels: dict[str, str] = {}
    if product is not None:
        for row in product.colors or []:
            key = str(row.get("key", ""))
            yarn[key] = yarn_rate(formulas, key)
            labels[key] = str(row.get("label", key))
    return {
        "yarn": yarn,
        "labels": labels,
        "weave_hours": (
            weave_hours_for_product(formulas, product.product_ref) if product else None
        ),
    }


def _intake_page(
    request: Request,
    session: Session,
    *,
    role: str,
    products: list[Product],
    active_product: Product | None,
    rows: list[dict[str, object]],
    errors: list[str] | None = None,
    status_code: int = 200,
) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "intake.html",
        page_context(
            session,
            role=role,
            phase="idle",
            products=products,
            active_product=active_product,
            rows=rows,
            errors=errors or [],
            intake_data=_intake_data(active_product, session),
        ),
        status_code=status_code,
    )


@router.get("/orders/new", response_class=HTMLResponse, name="order_new")
def order_new(
    request: Request,
    product: int | None = None,
    color: str | None = None,
    role: str = DEFAULT_ROLE,
    session: Session = Depends(get_session),
) -> HTMLResponse:
    products = _product_list(session)
    active = next((row for row in products if row.id == product), None)
    if active is None and products:
        active = products[0]
    rows = [_default_row(active, color)] if active else []
    return _intake_page(
        request,
        session,
        role=_role(role),
        products=products,
        active_product=active,
        rows=rows,
    )


def _parse_int(raw: str) -> int | None:
    try:
        return int(raw.strip())
    except (TypeError, ValueError):
        return None


@router.post("/orders", name="order_create")
async def order_create(
    request: Request,
    session: Session = Depends(get_session),
) -> Response:
    form = await request.form()
    role = _role(str(form.get("role") or DEFAULT_ROLE))
    product_id = _parse_int(str(form.get("product_id") or ""))
    colors = [str(value).strip() for value in form.getlist("color")]
    sizes = [str(value).strip() for value in form.getlist("size")]
    qty_raw = [str(value).strip() for value in form.getlist("qty")]

    products = _product_list(session)
    product = next((row for row in products if row.id == product_id), None)
    formulas = get_formulas(session)

    errors: list[str] = []
    rows: list[dict[str, object]] = []
    if product is None:
        errors.append("محصول انتخاب‌شده معتبر نیست.")
    else:
        color_keys = {str(row.get("key")) for row in product.colors or []}
        if not colors:
            errors.append("حداقل یک ردیف با رنگ انتخاب‌شده لازم است.")
        if not (len(colors) == len(sizes) == len(qty_raw)):
            errors.append("ردیف‌های سفارش کامل نیست؛ صفحه را دوباره بارگذاری کنید.")
        for index, raw_color in enumerate(colors):
            size = sizes[index] if index < len(sizes) else ""
            qty_text = qty_raw[index] if index < len(qty_raw) else "1"
            qty = _parse_int(qty_text)
            rows.append(
                {"product": product, "color": raw_color, "size": size, "qty": qty_text}
            )
            if raw_color not in color_keys:
                errors.append(f"ردیف {index + 1}: رنگ انتخاب‌شده معتبر نیست.")
            elif yarn_rate(formulas, raw_color) is None:
                errors.append(f"ردیف {index + 1}: نرخ نخ این رنگ در فرمول‌ها تعریف نشده است.")
            if size not in product.sizes:
                errors.append(f"ردیف {index + 1}: سایز انتخاب‌شده معتبر نیست.")
            if qty is None or not QTY_RANGE[0] <= qty <= QTY_RANGE[1]:
                errors.append(
                    f"ردیف {index + 1}: تعداد باید عددی بین {QTY_RANGE[0]} تا {QTY_RANGE[1]} باشد."
                )
        weave = weave_hours_for_product(formulas, product.product_ref)
        if weave is None:
            errors.append("ساعت بافت این محصول در فرمول‌ها تعریف نشده است.")

    if errors:
        fallback = product if product is not None else (products[0] if products else None)
        if not rows and fallback is not None:
            rows = [_default_row(fallback)]
        return _intake_page(
            request,
            session,
            role=role,
            products=products,
            active_product=fallback,
            rows=rows,
            errors=errors,
            status_code=422,
        )

    assert product is not None
    weave = weave_hours_for_product(formulas, product.product_ref) or 0.0
    color_qty: dict[str, int] = {}
    for row in rows:
        color = str(row["color"])
        color_qty[color] = color_qty.get(color, 0) + int(row["qty"])
    yarn_by_color = {
        color: float(yarn_rate(formulas, color) or 0.0) for color in color_qty
    }

    now = datetime.now()
    order_ref = f"ORD-DEMO-{uuid.uuid4().hex[:6].upper()}"
    order = OrderSnapshot(
        source_order_id=order_ref,
        customer_ref_masked="CUST-***",
        status="registered",
        requested_date=None,
        current_promised_date=None,
        snapshot_time=now,
        source_system="farshban-intake",
        imported_at=now,
        validation_status="valid",
    )
    session.add(order)
    for row in rows:
        session.add(
            OrderItem(
                order_ref=order_ref,
                design_ref=product.product_ref,
                product_ref=product.product_ref,
                color=str(row["color"]),
                size=str(row["size"]),
                density=product.density,
                qty=int(row["qty"]),
                source_system="farshban-intake",
                imported_at=now,
                validation_status="valid",
            )
        )
    session.add(
        RequirementSnapshot(
            order_ref=order_ref,
            yarn_kg_by_color=yarn_by_color,
            weave_hours_per_piece=weave,
            source_system="farshban-intake-demo",
            imported_at=now,
            validation_status="valid",
        )
    )
    session.commit()
    session.refresh(order)
    return RedirectResponse(
        url=f"/orders/{order.id}?" + urlencode({"role": role}),
        status_code=303,
    )


@router.get("/orders/{order_id}", response_class=HTMLResponse, name="order_detail")
def order_detail(
    request: Request,
    order_id: int,
    role: str = DEFAULT_ROLE,
    session: Session = Depends(get_session),
) -> HTMLResponse:
    current_role = _role(role)
    order = session.get(OrderSnapshot, order_id)
    if order is None:
        return _error_page(
            request,
            session,
            status=404,
            title="سفارش پیدا نشد",
            message=f"سفارشی با شناسهٔ {order_id} در پایگاه داده نیست.",
            role=current_role,
        )

    inputs = _engine_inputs(session, order)
    formulas = get_formulas(session)
    result = _compute(inputs, formulas)
    scenarios = _scenarios(inputs, result, formulas, cache_key=str(order.id))
    has_shortage = bool(result and any(row.shortage_kg > 0 for row in result.colors))
    view_mode = _view_mode(current_role)

    return templates.TemplateResponse(
        request,
        "order_detail.html",
        page_context(
            session,
            role=current_role,
            phase=_phase(result),
            order=order,
            items=inputs.items,
            requirement=inputs.requirement_model,
            result=result,
            pipeline=_pipeline(result, inputs.requirement_model),
            scenarios=scenarios,
            has_allowed_scenario=any(scenario.allowed for scenario in scenarios),
            has_shortage=has_shortage,
            can_approve=current_role in APPROVER_ROLES,
            can_route=current_role in ROUTE_ROLES,
            can_supply=current_role in SUPPLY_ROLES,
            view_mode=view_mode,
            is_full_view=view_mode == "full",
            is_commercial_view=view_mode == "commercial",
            is_simple_view=view_mode == "simple",
            show_intelligence=current_role in INTELLIGENCE_ROLES,
            can_customer_action=current_role in SIMPLE_VIEW_ROLES,
            feedback=_feedback_summary(session, order.source_order_id),
            toast=request.query_params.get("toast"),
            toast_tone=request.query_params.get("tone", "ok"),
            undo=request.query_params.get("undo") == "1",
            audit_url=f"/audit?order_ref={order.source_order_id}&role={current_role}",
        ),
    )


# ---------- اقدام‌های گردش‌کار ----------
@router.get("/orders/{order_id}/audit", name="order_audit")
def order_audit(
    order_id: int,
    role: str = DEFAULT_ROLE,
    session: Session = Depends(get_session),
) -> Response:
    order = session.get(OrderSnapshot, order_id)
    if order is None:
        return RedirectResponse(url=f"/audit?role={_role(role)}", status_code=303)
    return RedirectResponse(
        url=f"/audit?order_ref={order.source_order_id}&role={_role(role)}",
        status_code=303,
    )


@router.get("/orders/{order_id}/decision", name="order_decision")
def order_decision(
    order_id: int,
    role: str = DEFAULT_ROLE,
    session: Session = Depends(get_session),
) -> Response:
    """خروجی JSON فیلترشده بر اساس نقش؛ برای مصرف کلاینت‌های آینده."""
    current_role = _role(role)
    order = session.get(OrderSnapshot, order_id)
    if order is None:
        return JSONResponse({"error": "order_not_found", "order_id": order_id}, status_code=404)
    inputs = _engine_inputs(session, order)
    formulas = get_formulas(session)
    result = _compute(inputs, formulas)
    scenarios = _scenarios(inputs, result, formulas, cache_key=str(order.id))
    return JSONResponse(_decision_payload(current_role, order, result, scenarios))


@router.post("/orders/{order_id}/feedback", name="order_feedback")
def order_feedback(
    order_id: int,
    scenario_type: str = Form(""),
    vote: str = Form(""),
    note: str = Form(""),
    role: str = Form(DEFAULT_ROLE),
    session: Session = Depends(get_session),
) -> Response:
    current_role = _role(role)
    order = session.get(OrderSnapshot, order_id)
    if order is None:
        return RedirectResponse(url="/", status_code=303)
    if current_role not in INTELLIGENCE_ROLES:
        return _redirect_detail(
            current_role, order, "بازخورد به پیشنهادها فقط برای نقش صنعتی، مدیر یا توسعه‌دهنده است.", tone="err"
        )
    if scenario_type not in {"A", "B", "C"} or vote not in {"helpful", "not_helpful"}:
        return _redirect_detail(current_role, order, "بازخورد نامعتبر است.", tone="err")

    now = datetime.now()
    session.add(
        ScenarioFeedback(
            order_ref=order.source_order_id,
            scenario_type=scenario_type,
            vote=vote,
            note=note.strip() or None,
            actor_role=current_role,
            created_at=now,
        )
    )
    _audit(
        session,
        order_ref=order.source_order_id,
        role=current_role,
        action="scenario_feedback",
        reason="بازخورد مثبت" if vote == "helpful" else "بازخورد منفی",
        data={"scenario_type": scenario_type, "vote": vote, "note": note.strip() or None},
        now=now,
    )
    session.commit()
    message = "بازخورد ثبت شد؛ در حلقهٔ بهبود پیشنهادها استفاده می‌شود."
    return _redirect_detail(current_role, order, message)


@router.post("/orders/{order_id}/customer-action", name="order_customer_action")
def order_customer_action(
    order_id: int,
    action: str = Form(""),
    role: str = Form(DEFAULT_ROLE),
    session: Session = Depends(get_session),
) -> Response:
    current_role = _role(role)
    order = session.get(OrderSnapshot, order_id)
    if order is None:
        return RedirectResponse(url="/", status_code=303)
    if current_role not in SIMPLE_VIEW_ROLES:
        return _redirect_detail(
            current_role, order, "این اقدام فقط از نمای مشتری/فروش در دسترس است.", tone="err"
        )
    if action not in {"review", "split_agree"}:
        return _redirect_detail(current_role, order, "اقدام نامعتبر است.", tone="err")

    now = datetime.now()
    if action == "review":
        audit_action = "customer_review"
        message = "درخواست بررسی مجدد ثبت شد؛ نتیجه پس از بررسی کارخانه به‌روز می‌شود."
    else:
        inputs = _engine_inputs(session, order)
        formulas = get_formulas(session)
        result = _compute(inputs, formulas)
        scenarios = _scenarios(inputs, result, formulas, cache_key=str(order.id))
        split = next((row for row in scenarios if row.scenario_type == "B" and row.allowed), None)
        if split is None:
            return _redirect_detail(
                current_role, order, "در شرایط فعلی تحویل مرحله‌ای پیشنهاد نمی‌شود.", tone="err"
            )
        audit_action = "customer_split_agree"
        message = "توافق با تحویل مرحله‌ای ثبت شد؛ برای هماهنگی نهایی بررسی می‌شود."
    _audit(
        session,
        order_ref=order.source_order_id,
        role=current_role,
        action=audit_action,
        reason="درخواست از نمای مشتری",
        data={"action": action},
        now=now,
    )
    session.commit()
    return _redirect_detail(current_role, order, message)


@router.post("/orders/{order_id}/approve", name="order_approve")
def order_approve(
    order_id: int,
    scenario_type: str = Form(""),
    note: str = Form(""),
    role: str = Form(DEFAULT_ROLE),
    session: Session = Depends(get_session),
) -> Response:
    current_role = _role(role)
    order = session.get(OrderSnapshot, order_id)
    if order is None:
        return RedirectResponse(url="/", status_code=303)
    if current_role not in APPROVER_ROLES:
        return _redirect_detail(current_role, order, "این نقش اجازهٔ تأیید موعد ندارد.", tone="err")
    if order.status == "approved":
        return _redirect_detail(
            current_role,
            order,
            "این سفارش قبلاً تأیید شده است؛ برای تغییر، تأیید را بازگردانید.",
            tone="err",
        )

    inputs = _engine_inputs(session, order)
    formulas = get_formulas(session)
    base = _compute(inputs, formulas)
    scenarios = _scenarios(inputs, base, formulas, cache_key=str(order.id))
    chosen = next((row for row in scenarios if row.scenario_type == scenario_type), None)
    if chosen is None or not chosen.allowed or chosen.suggested_date is None:
        return _redirect_detail(current_role, order, "سناریوی انتخاب‌شده معتبر یا مجاز نیست.", tone="err")

    now = datetime.now()
    scenario = PromiseScenario(
        order_ref=order.source_order_id,
        scenario_type=chosen.scenario_type,
        assumptions="\n".join(chosen.assumptions),
        material_constraint=chosen.material_constraint,
        capacity_constraint=chosen.capacity_constraint,
        suggested_date=chosen.suggested_date,
        explanation=chosen.explanation,
        bottleneck=chosen.bottleneck,
        created_at=now,
    )
    session.add(scenario)
    session.flush()

    previous_status = order.status
    previous_promised = order.current_promised_date
    order.status = "approved"
    order.current_promised_date = chosen.suggested_date
    session.add(order)

    session.add(
        ApprovalDecision(
            scenario_ref=str(scenario.id),
            approver_role=current_role,
            decision="approved",
            note=note or None,
            approved_promise_date=chosen.suggested_date,
            timestamp=now,
        )
    )
    _audit(
        session,
        order_ref=order.source_order_id,
        role=current_role,
        action="approve",
        reason=note or f"تأیید سناریوی {chosen.scenario_type}",
        data={
            "scenario_id": scenario.id,
            "scenario_type": chosen.scenario_type,
            "previous_status": previous_status,
            "previous_promised": previous_promised,
            "promised": chosen.suggested_date,
            "basis": {
                "feasibility": base.feasibility if base else None,
                "bottleneck": chosen.bottleneck,
                "material_constraint": chosen.material_constraint,
                "capacity_constraint": chosen.capacity_constraint,
                "assumptions": chosen.assumptions,
            },
        },
        now=now,
    )
    session.commit()
    return _redirect_detail(
        current_role,
        order,
        f"موعد {chosen.suggested_date} برای سناریوی {chosen.scenario_type} تأیید شد.",
        undo=True,
    )


@router.post("/orders/{order_id}/route", name="order_route")
def order_route(
    order_id: int,
    reason: str = Form(""),
    qty: str = Form(""),
    role: str = Form(DEFAULT_ROLE),
    session: Session = Depends(get_session),
) -> Response:
    current_role = _role(role)
    order = session.get(OrderSnapshot, order_id)
    if order is None:
        return RedirectResponse(url="/", status_code=303)
    if current_role not in ROUTE_ROLES:
        return _redirect_detail(current_role, order, "این نقش اجازهٔ ارجاع به بازرگانی ندارد.", tone="err")
    if not reason.strip():
        return _redirect_detail(current_role, order, "علت ارجاع الزامی است.", tone="err")

    now = datetime.now()
    previous_status = order.status
    previous_promised = order.current_promised_date
    order.status = "awaiting_supply"
    session.add(order)
    session.add(
        ApprovalDecision(
            scenario_ref="-",
            approver_role=current_role,
            decision="routed",
            note=reason.strip(),
            approved_promise_date=None,
            timestamp=now,
        )
    )
    _audit(
        session,
        order_ref=order.source_order_id,
        role=current_role,
        action="route_to_commercial",
        reason=reason.strip(),
        data={
            "qty_requested": qty,
            "previous_status": previous_status,
            "previous_promised": previous_promised,
        },
        now=now,
    )
    session.commit()
    return _redirect_detail(current_role, order, "سفارش برای تأمین به بازرگانی ارجاع شد.")


@router.post("/orders/{order_id}/supply", name="order_supply")
def order_supply(
    order_id: int,
    kind: str = Form("exact"),
    lead_days: str = Form("7"),
    eta: str = Form(""),
    lead_min: str = Form(""),
    lead_max: str = Form(""),
    role: str = Form(DEFAULT_ROLE),
    session: Session = Depends(get_session),
) -> Response:
    current_role = _role(role)
    order = session.get(OrderSnapshot, order_id)
    if order is None:
        return RedirectResponse(url="/", status_code=303)
    if current_role not in SUPPLY_ROLES:
        return _redirect_detail(current_role, order, "این نقش اجازهٔ ثبت زمان تأمین ندارد.", tone="err")

    kind_value = kind if kind in {"exact", "range"} else "exact"
    parsed_min: int | None = None
    parsed_max: int | None = None
    eta_value: str | None = None

    if kind_value == "range":
        parsed_min = _parse_int(lead_min)
        parsed_max = _parse_int(lead_max)
        if (
            parsed_min is None
            or parsed_max is None
            or not 0 <= parsed_min <= 365
            or not 0 <= parsed_max <= 365
            or parsed_min > parsed_max
        ):
            return _redirect_detail(
                current_role,
                order,
                "بازهٔ تأمین باید دو عدد بین ۰ تا ۳۶۵ و کف کوچک‌تر یا مساوی سقف باشد.",
                tone="err",
            )
        parsed_lead = parsed_max
    else:
        parsed_lead = _parse_int(lead_days)
        if parsed_lead is None or not 0 <= parsed_lead <= 365:
            return _redirect_detail(
                current_role, order, "Lead time باید عددی بین ۰ تا ۳۶۵ روز باشد.", tone="err"
            )
        eta_value = eta.strip() or None
        if eta_value is not None:
            try:
                JalaliDate.parse(eta_value)
            except ValueError:
                return _redirect_detail(
                    current_role,
                    order,
                    "تاریخ رسیدن باید مثل 1405-09-25 باشد.",
                    tone="err",
                )

    inputs = _engine_inputs(session, order)
    base = _compute(inputs, get_formulas(session))
    shortage_colors = (
        [row.color for row in base.colors if row.shortage_kg > 0] if base else []
    )
    if not shortage_colors:
        return _redirect_detail(
            current_role, order, "این سفارش کسری مواد ندارد؛ ثبت تأمین لازم نیست.", tone="err"
        )

    now = datetime.now()
    for color in shortage_colors:
        quote = session.exec(
            select(SupplyQuote).where(
                SupplyQuote.order_ref == order.source_order_id,
                SupplyQuote.color == color,
            )
        ).first()
        if quote is None:
            quote = SupplyQuote(
                order_ref=order.source_order_id,
                color=color,
                lead_days=parsed_lead,
                source_system="commercial-demo",
                imported_at=now,
                validation_status="valid",
            )
        quote.lead_days = parsed_lead
        quote.eta = eta_value
        quote.kind = kind_value
        quote.lead_min = parsed_min
        quote.lead_max = parsed_max
        quote.entered_by = current_role
        quote.source_system = "commercial-demo"
        quote.imported_at = now
        quote.validation_status = "valid"
        session.add(quote)

    previous_status = order.status
    order.status = "awaiting_industrial"
    session.add(order)
    reason = (
        f"بازهٔ تأمین {parsed_min}..{parsed_max} روز"
        if kind_value == "range"
        else f"lead={parsed_lead} روز" + (f"، ETA {eta_value}" if eta_value else "")
    )
    _audit(
        session,
        order_ref=order.source_order_id,
        role=current_role,
        action="supply_update",
        reason=reason,
        data={
            "colors": shortage_colors,
            "kind": kind_value,
            "lead_days": parsed_lead,
            "lead_min": parsed_min,
            "lead_max": parsed_max,
            "eta": eta_value,
            "previous_status": previous_status,
        },
        now=now,
    )
    session.commit()
    return _redirect_detail(
        current_role,
        order,
        "زمان تأمین ثبت شد؛ موعد دوباره محاسبه شد و در انتظار تأیید صنعتی است.",
    )


@router.post("/orders/{order_id}/undo", name="order_undo")
def order_undo(
    order_id: int,
    role: str = Form(DEFAULT_ROLE),
    session: Session = Depends(get_session),
) -> Response:
    current_role = _role(role)
    order = session.get(OrderSnapshot, order_id)
    if order is None:
        return RedirectResponse(url="/", status_code=303)
    if current_role not in APPROVER_ROLES:
        return _redirect_detail(current_role, order, "این نقش اجازهٔ بازگردانی ندارد.", tone="err")

    last = session.exec(
        select(AuditLog)
        .where(AuditLog.order_ref == order.source_order_id)
        .order_by(AuditLog.id.desc())
    ).first()
    if last is None or last.action != "approve":
        return _redirect_detail(current_role, order, "آخرین اقدام قابل بازگردانی نیست.", tone="err")

    undo_logs = session.exec(
        select(AuditLog).where(
            AuditLog.order_ref == order.source_order_id,
            AuditLog.action == "undo",
        )
    ).all()
    for log in undo_logs:
        try:
            undo_data = json.loads(log.data_refs or "{}")
        except json.JSONDecodeError:
            continue
        if undo_data.get("undone_log_id") == last.id:
            return _redirect_detail(current_role, order, "این تأیید قبلاً بازگردانی شده است.", tone="err")

    try:
        data = json.loads(last.data_refs or "{}")
    except json.JSONDecodeError:
        data = {}

    order.status = data.get("previous_status") or "registered"
    order.current_promised_date = data.get("previous_promised")
    session.add(order)

    now = datetime.now()
    if data.get("scenario_id") is not None:
        session.add(
            ApprovalDecision(
                scenario_ref=str(data["scenario_id"]),
                approver_role=current_role,
                decision="revoked",
                note="بازگردانی تأیید",
                approved_promise_date=None,
                timestamp=now,
            )
        )
    _audit(
        session,
        order_ref=order.source_order_id,
        role=current_role,
        action="undo",
        reason="بازگردانی آخرین تأیید",
        data={"undone_log_id": last.id},
        now=now,
    )
    session.commit()
    return _redirect_detail(current_role, order, "آخرین تأیید بازگردانده شد.")
