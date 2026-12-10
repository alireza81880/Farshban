"""روتر آزمایشگاه سناریو: ویزارد شش‌گامی، محاسبهٔ زنده و گردش نقش‌ها.

همهٔ داده‌ها دمو هستند؛ override موجودی/فرمول/ظرفیت فقط در ``LabDraft`` ذخیره می‌شود
و روی snapshotهای منبع نوشته نمی‌شود. تأمین و تأیید، مثل مسیر عادی، AuditLog دارند.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlmodel import Session, select
from starlette.concurrency import run_in_threadpool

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
from farshban.formulas import Formulas, get_formulas
from farshban.jalali import JalaliDate
from farshban.models import (
    ApprovalDecision,
    AuditLog,
    CapacitySnapshot,
    LabDraft,
    MaterialSnapshot,
    OrderItem,
    OrderSnapshot,
    PromiseScenario,
    RequirementSnapshot,
    SupplyQuote,
)
from farshban.templating import templates
from farshban.views import page_context

router = APIRouter(prefix="/lab")

APPROVER_ROLES = {"industrial", "manager"}
ROUTE_ROLES = {"industrial", "manager"}
SUPPLY_ROLES = {"commercial", "manager"}

STEP_TITLES: list[tuple[str, str]] = [
    ("stock", "موجودی هر رنگ"),
    ("yarn", "فرمول نخ"),
    ("capacity", "ظرفیت ماشین"),
    ("worksheet", "برگهٔ محاسبه"),
    ("scenario", "سناریوهای A/B/C"),
    ("confirm", "تأیید و ارجاع"),
]
MAX_STEP = len(STEP_TITLES)


def _role(value: str | None) -> str:
    return value if value in ROLES else DEFAULT_ROLE


def _clamp_step(value: str | None) -> int:
    try:
        step = int(value or "1")
    except (TypeError, ValueError):
        return 1
    return min(MAX_STEP, max(1, step))


def _order(session: Session, order_id: str | None) -> OrderSnapshot | None:
    parsed: int | None = None
    try:
        parsed = int(order_id or "")
    except (TypeError, ValueError):
        parsed = None
    if parsed is not None:
        found = session.get(OrderSnapshot, parsed)
        if found is not None:
            return found
    return session.exec(select(OrderSnapshot).order_by(OrderSnapshot.id)).first()


def _items(session: Session, order_ref: str) -> list[OrderItem]:
    return list(
        session.exec(
            select(OrderItem).where(OrderItem.order_ref == order_ref).order_by(OrderItem.id)
        ).all()
    )


def _requirement(session: Session, order_ref: str) -> RequirementSnapshot | None:
    return session.exec(
        select(RequirementSnapshot).where(RequirementSnapshot.order_ref == order_ref)
    ).first()


def _capacity(session: Session) -> CapacitySnapshot | None:
    return session.exec(select(CapacitySnapshot).order_by(CapacitySnapshot.id)).first()


def _quotes(session: Session, order_ref: str) -> dict[str, SupplyQuote]:
    chosen: dict[str, SupplyQuote] = {}
    for quote in session.exec(select(SupplyQuote)).all():
        current = chosen.get(quote.color)
        if current is None or quote.order_ref == order_ref:
            chosen[quote.color] = quote
    return chosen


def _supply_infos(session: Session, order_ref: str) -> list[SupplyInfo]:
    return [
        SupplyInfo(
            color=quote.color,
            lead_days=quote.lead_days,
            eta=quote.eta,
            kind=quote.kind,
            lead_min=quote.lead_min,
            lead_max=quote.lead_max,
        )
        for quote in _quotes(session, order_ref).values()
    ]


def _base_payload(session: Session, order: OrderSnapshot) -> dict[str, object]:
    """پیش‌نویس اولیه از snapshotهای واقعی دمو؛ فقط‌خواندنی از منبع."""
    items = _items(session, order.source_order_id)
    requirement = _requirement(session, order.source_order_id)
    capacity = _capacity(session)
    materials = {
        row.color: {
            "on_hand": row.on_hand,
            "reserved": row.reserved,
            "blocked": row.blocked,
            "inbound": row.inbound,
            "expected_arrival": row.expected_arrival,
        }
        for row in session.exec(select(MaterialSnapshot)).all()
    }
    colors = sorted({item.color for item in items or []})
    return {
        "materials": {
            color: materials.get(
                color,
                {
                    "on_hand": 0.0,
                    "reserved": 0.0,
                    "blocked": 0.0,
                    "inbound": 0.0,
                    "expected_arrival": None,
                },
            )
            for color in colors
        },
        "yarn": {
            color: float(requirement.yarn_kg_by_color.get(color, 0.0)) if requirement else 0.0
            for color in colors
        },
        "weave_hours_per_piece": (
            float(requirement.weave_hours_per_piece) if requirement else 0.0
        ),
        "capacity": {
            "machine_ref": capacity.machine_ref if capacity else "M03",
            "planned_load_hours": float(capacity.planned_load_hours) if capacity else 0.0,
            "available_hours_per_day": (
                float(capacity.available_hours_per_day) if capacity else 0.0
            ),
            "alt_machine_ref": capacity.alt_machine_ref if capacity else None,
            "alt_compatible": bool(capacity.alt_compatible) if capacity else False,
            "alt_available": float(capacity.alt_available) if capacity else 0.0,
        },
        "scenario": "A",
    }


def _load_draft(session: Session, order: OrderSnapshot) -> dict[str, object]:
    draft = session.exec(
        select(LabDraft).where(LabDraft.order_ref == order.source_order_id)
    ).first()
    base = _base_payload(session, order)
    if draft is None:
        draft = LabDraft(
            order_ref=order.source_order_id,
            payload=base,
            imported_at=datetime.now(),
            updated_at=datetime.now(),
        )
        session.add(draft)
        session.commit()
        return base

    payload = dict(draft.payload or {})
    changed = False
    for key, value in base.items():
        if key not in payload:
            payload[key] = value
            changed = True
    for color, row in base["materials"].items():  # type: ignore[union-attr]
        if color not in payload.get("materials", {}):  # type: ignore[union-attr]
            payload.setdefault("materials", {})[color] = row  # type: ignore[index]
            changed = True
    if changed:
        draft.payload = payload
        draft.updated_at = datetime.now()
        session.add(draft)
        session.commit()
    return payload


def _save_draft(
    session: Session, order: OrderSnapshot, payload: dict[str, object]
) -> None:
    draft = session.exec(
        select(LabDraft).where(LabDraft.order_ref == order.source_order_id)
    ).first()
    now = datetime.now()
    if draft is None:
        draft = LabDraft(
            order_ref=order.source_order_id,
            payload=payload,
            imported_at=now,
            updated_at=now,
        )
    else:
        draft.payload = payload
        draft.updated_at = now
    session.add(draft)
    session.commit()


@dataclass
class LabInputs:
    lines: list[ColorLine]
    requirement: RequirementInfo
    materials: list[MaterialInfo]
    capacity: CapacityInfo
    supplies: list[SupplyInfo]
    formulas: Formulas

    @property
    def ready(self) -> bool:
        return bool(self.lines) and self.capacity.available_hours_per_day > 0


def _inputs_from_payload(
    session: Session, order: OrderSnapshot, payload: dict[str, object]
) -> LabInputs:
    items = _items(session, order.source_order_id)
    materials_raw = payload.get("materials", {})
    yarn_raw = payload.get("yarn", {})
    capacity_raw = payload.get("capacity", {})
    materials: list[MaterialInfo] = []
    for color, row in dict(materials_raw or {}).items():  # type: ignore[arg-type]
        materials.append(
            MaterialInfo(
                color=color,
                on_hand=float(row.get("on_hand", 0) or 0),
                reserved=float(row.get("reserved", 0) or 0),
                blocked=float(row.get("blocked", 0) or 0),
                inbound=float(row.get("inbound", 0) or 0),
                expected_arrival=row.get("expected_arrival") or None,
            )
        )
    return LabInputs(
        lines=[ColorLine(color=item.color, qty=item.qty) for item in items],
        requirement=RequirementInfo(
            yarn_kg_by_color={
                color: float(value or 0)
                for color, value in dict(yarn_raw or {}).items()  # type: ignore[arg-type]
            },
            weave_hours_per_piece=float(payload.get("weave_hours_per_piece", 0) or 0),
        ),
        materials=materials,
        capacity=CapacityInfo(
            machine_ref=str(dict(capacity_raw or {}).get("machine_ref", "M03")),  # type: ignore[arg-type]
            planned_load_hours=float(
                dict(capacity_raw or {}).get("planned_load_hours", 0) or 0  # type: ignore[arg-type]
            ),
            available_hours_per_day=float(
                dict(capacity_raw or {}).get("available_hours_per_day", 0) or 0  # type: ignore[arg-type]
            ),
            alt_machine_ref=dict(capacity_raw or {}).get("alt_machine_ref"),  # type: ignore[arg-type]
            alt_compatible=bool(dict(capacity_raw or {}).get("alt_compatible")),  # type: ignore[arg-type]
            alt_available=float(dict(capacity_raw or {}).get("alt_available", 0) or 0),  # type: ignore[arg-type]
        ),
        supplies=_supply_infos(session, order.source_order_id),
        formulas=get_formulas(session),
    )


def _compute(inputs: LabInputs) -> PromiseResult | None:
    if not inputs.ready:
        return None
    settings = get_settings()
    try:
        return compute_promise(
            lines=inputs.lines,
            requirement=inputs.requirement,
            materials=inputs.materials,
            capacity=inputs.capacity,
            supplies=inputs.supplies,
            today=settings.demo_today,
            post_process_days=inputs.formulas.post_process_days,
        )
    except ValueError:
        return None


def _scenarios(
    inputs: LabInputs, base: PromiseResult | None, *, cache_key: str | None = None
) -> list[Scenario]:
    if base is None or not inputs.ready:
        return []
    settings = get_settings()
    return build_scenarios(
        base=base,
        lines=inputs.lines,
        requirement=inputs.requirement,
        materials=inputs.materials,
        capacity=inputs.capacity,
        supplies=inputs.supplies,
        today=settings.demo_today,
        post_process_days=inputs.formulas.post_process_days,
        allow_split=inputs.formulas.allow_split,
        cache_key=cache_key,
    )


def _phase(result: PromiseResult | None) -> str:
    if result is None or result.promised_date is None:
        return "blocked"
    if any(row.shortage_kg > 0 for row in result.colors):
        return "shortage"
    if result.bottleneck == CAPACITY:
        return "alt"
    return "ok"


def _shortages(inputs: LabInputs, result: PromiseResult | None) -> list[dict[str, object]]:
    if result is None:
        return []
    return [
        {
            "color": row.color,
            "shortage_kg": row.shortage_kg,
            "required_kg": row.required_kg,
            "free_kg": row.free_kg,
        }
        for row in result.colors
        if row.shortage_kg > 0
    ]


def _wizard(step: int, mode: str, order_id: int | None, role: str) -> list[dict[str, object]]:
    links: list[dict[str, object]] = []
    for index, (key, title) in enumerate(STEP_TITLES):
        params: dict[str, object] = {"step": index + 1, "role": role}
        if order_id is not None:
            params["order_id"] = order_id
        if mode == "test":
            params["mode"] = "test"
        links.append(
            {
                "num": index + 1,
                "key": key,
                "title": title,
                "is_current": index + 1 == step,
                "is_done": index + 1 < step,
                "href": f"/lab?{urlencode(params)}",
            }
        )
    return links


def _stage_context(
    request: Request,
    session: Session,
    *,
    order: OrderSnapshot,
    role: str,
    payload: dict[str, object],
    step: int,
    mode: str,
    toast: str | None = None,
    tone: str = "ok",
    lab_error: str | None = None,
    computed: tuple[PromiseResult | None, list[Scenario]] | None = None,
) -> dict[str, object]:
    inputs = _inputs_from_payload(session, order, payload)
    if computed is None:
        result = _compute(inputs)
        scenarios = _scenarios(inputs, result, cache_key=str(order.id))
    else:
        result, scenarios = computed
    shortages = _shortages(inputs, result)
    scenario_choice = str(payload.get("scenario", "A"))
    if scenario_choice not in {"A", "B", "C"}:
        scenario_choice = "A"
    colors = list((payload.get("materials") or {}).keys())  # type: ignore[union-attr]
    quotes = _quotes(session, order.source_order_id)
    first_quote = None
    for row in shortages:
        if row["color"] in quotes:
            first_quote = quotes[str(row["color"])]
            break
    supply_kind = first_quote.kind if first_quote else "range"
    supply_min = (
        first_quote.lead_min
        if first_quote and first_quote.lead_min is not None
        else 3
    )
    supply_max = (
        first_quote.lead_max
        if first_quote and first_quote.lead_max is not None
        else 7
    )
    return {
        "order": order,
        "payload": payload,
        "colors": colors,
        "step": step,
        "mode": mode,
        "step_numbers": range(1, MAX_STEP + 1) if mode == "test" else [step],
        "step_titles": {index + 1: title for index, (_, title) in enumerate(STEP_TITLES)},
        "result": result,
        "scenarios": scenarios,
        "scenario_choice": scenario_choice,
        "shortages": shortages,
        "has_shortage": bool(shortages),
        "blocked": result is None or result.promised_date is None,
        "supply_kind": supply_kind,
        "supply_min": supply_min,
        "supply_max": supply_max,
        "supply_lead": first_quote.lead_days if first_quote else 7,
        "supply_eta": (first_quote.eta or "") if first_quote else "",
        "can_approve": role in APPROVER_ROLES,
        "can_route": role in ROUTE_ROLES,
        "can_supply": role in SUPPLY_ROLES,
        "toast": toast,
        "tone": tone,
        "lab_error": lab_error,
        "audit_url": f"/audit?order_ref={order.source_order_id}",
        "phase": _phase(result),
        "current_role": role,
    }


def _render_stage(
    request: Request,
    session: Session,
    *,
    computed: tuple[PromiseResult | None, list[Scenario]] | None = None,
    **kwargs: object,
) -> HTMLResponse:
    context = _stage_context(request, session, computed=computed, **kwargs)  # type: ignore[arg-type]
    return templates.TemplateResponse(request, "partials/lab_stage.html", context)


def _redirect_lab(
    order: OrderSnapshot,
    *,
    step: int,
    mode: str,
    role: str,
    toast: str | None = None,
    tone: str = "ok",
) -> RedirectResponse:
    params: dict[str, object] = {
        "order_id": order.id,
        "step": step,
        "role": role,
    }
    if mode == "test":
        params["mode"] = "test"
    if toast:
        params["toast"] = toast
        params["tone"] = tone
    return RedirectResponse(url=f"/lab?{urlencode(params)}", status_code=303)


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


# ---------- GET ----------
@router.get("", response_class=HTMLResponse, name="lab")
def lab_page(
    request: Request,
    order_id: str | None = None,
    step: str = "1",
    role: str = DEFAULT_ROLE,
    mode: str = "guided",
    session: Session = Depends(get_session),
) -> HTMLResponse:
    current_role = _role(role)
    order = _order(session, order_id)
    if order is None:
        return templates.TemplateResponse(
            request,
            "lab.html",
            page_context(
                session,
                role=current_role,
                phase="idle",
                order=None,
                orders=[],
                wizard=[],
                step=1,
                mode=mode,
                stage_html=None,
                toast="برای ورود به آزمایشگاه ابتدا یک سفارش ثبت کنید.",
                tone="err",
            ),
            status_code=200,
        )

    current_step = _clamp_step(step)
    payload = _load_draft(session, order)
    inputs = _inputs_from_payload(session, order, payload)
    result = _compute(inputs)
    context = page_context(
        session,
        role=current_role,
        phase=_phase(result),
        orders=session.exec(select(OrderSnapshot).order_by(OrderSnapshot.id.desc())).all(),
        wizard=_wizard(current_step, mode, order.id, current_role),
        step=current_step,
        mode=mode,
        order_options=session.exec(
            select(OrderSnapshot).order_by(OrderSnapshot.id.desc())
        ).all(),
        toast=request.query_params.get("toast"),
        tone=request.query_params.get("tone", "ok"),
    )
    context.update(
        _stage_context(
            request,
            session,
            order=order,
            role=current_role,
            payload=payload,
            step=current_step,
            mode=mode,
            toast=request.query_params.get("toast"),
            tone=request.query_params.get("tone", "ok"),
        )
    )
    return templates.TemplateResponse(request, "lab.html", context)


# ---------- محاسبهٔ زنده ----------
def _number(form: object, key: str, *, label: str) -> float | None:
    raw = form.get(key)  # type: ignore[attr-defined]
    if raw is None or str(raw).strip() == "":
        return None
    try:
        return float(str(raw).strip())
    except ValueError as exc:
        raise ValueError(f"{label} باید عدد باشد.") from exc


def _merge_form(
    payload: dict[str, object], form: object, colors: list[str]
) -> dict[str, object]:
    merged = json.loads(json.dumps(payload))
    materials = merged.setdefault("materials", {})
    for color in colors:
        row = materials.setdefault(
            color,
            {
                "on_hand": 0.0,
                "reserved": 0.0,
                "blocked": 0.0,
                "inbound": 0.0,
                "expected_arrival": None,
            },
        )
        for field, label in (
            ("on_hand", "موجودی"),
            ("reserved", "رزرو"),
            ("blocked", "مسدود"),
            ("inbound", "ورودی"),
        ):
            value = _number(form, f"{field}_{color}", label=f"{label} ({color})")
            if value is not None:
                row[field] = value
        expected_key = f"expected_{color}"
        if expected_key in form:  # type: ignore[operator]
            raw = str(form[expected_key]).strip()  # type: ignore[index]
            if raw:
                JalaliDate.parse(raw)
            row["expected_arrival"] = raw or None

    yarn = merged.setdefault("yarn", {})
    for color in colors:
        value = _number(form, f"yarn_{color}", label=f"نخ ({color})")
        if value is not None:
            yarn[color] = value

    weave = _number(form, "weave_hours", label="ساعت بافت هر تخته")
    if weave is not None:
        merged["weave_hours_per_piece"] = weave

    capacity = merged.setdefault("capacity", {})
    for key, label in (
        ("planned_load_hours", "بار برنامه‌ریزی‌شده"),
        ("available_hours_per_day", "ساعت آزاد روزانه"),
        ("alt_available", "ساعت ماشین جایگزین"),
    ):
        value = _number(form, key, label=label)
        if value is not None:
            capacity[key] = value

    if "scenario" in form:  # type: ignore[operator]
        choice = str(form["scenario"]).strip()  # type: ignore[index]
        if choice in {"A", "B", "C"}:
            merged["scenario"] = choice

    if float(capacity.get("available_hours_per_day", 0) or 0) <= 0:
        raise ValueError("ساعت آزاد روزانهٔ ماشین باید بزرگ‌تر از صفر باشد.")
    return merged


@router.post("/compute", response_class=HTMLResponse, name="lab_compute")
async def lab_compute(
    request: Request,
    session: Session = Depends(get_session),
) -> Response:
    form = await request.form()
    order = _order(session, str(form.get("order_id") or ""))
    if order is None:
        return RedirectResponse(url="/lab", status_code=303)
    current_role = _role(str(form.get("role") or DEFAULT_ROLE))
    mode = "test" if form.get("mode") == "test" else "guided"
    step = _clamp_step(str(form.get("step") or "1"))
    advance_raw = form.get("advance")
    target = _clamp_step(str(advance_raw)) if advance_raw is not None else step

    payload = _load_draft(session, order)
    colors = list((payload.get("materials") or {}).keys())  # type: ignore[union-attr]
    error: str | None = None
    try:
        merged = _merge_form(payload, form, colors)
    except ValueError as exc:
        error = str(exc)
        merged = payload
        target = step
    else:
        _save_draft(session, order, merged)
        payload = merged

    if request.headers.get("HX-Request") == "true":
        inputs = _inputs_from_payload(session, order, payload)
        result = await run_in_threadpool(_compute, inputs)
        scenarios = await run_in_threadpool(
            _scenarios, inputs, result, cache_key=str(order.id)
        )
        return _render_stage(
            request,
            session,
            computed=(result, scenarios),
            order=order,
            role=current_role,
            payload=payload,
            step=target,
            mode=mode,
            lab_error=error,
            tone="err" if error else "ok",
        )
    return _redirect_lab(
        order,
        step=target,
        mode=mode,
        role=current_role,
        toast=error,
        tone="err" if error else "ok",
    )


# ---------- ثبت تأمین ----------
@router.post("/supply", name="lab_supply")
async def lab_supply(
    request: Request,
    session: Session = Depends(get_session),
) -> Response:
    form = await request.form()
    order = _order(session, str(form.get("order_id") or ""))
    if order is None:
        return RedirectResponse(url="/lab", status_code=303)
    current_role = _role(str(form.get("role") or DEFAULT_ROLE))
    mode = "test" if form.get("mode") == "test" else "guided"
    if current_role not in SUPPLY_ROLES:
        return _redirect_lab(
            order,
            step=6,
            mode=mode,
            role=current_role,
            toast="این نقش اجازهٔ ثبت زمان تأمین ندارد.",
            tone="err",
        )

    payload = _load_draft(session, order)
    inputs = _inputs_from_payload(session, order, payload)
    result = await run_in_threadpool(_compute, inputs)
    shortage_colors = [row.color for row in (result.colors if result else []) if row.shortage_kg > 0]
    if not shortage_colors:
        return _redirect_lab(
            order,
            step=6,
            mode=mode,
            role=current_role,
            toast="این سفارش کسری مواد ندارد؛ ثبت تأمین لازم نیست.",
            tone="err",
        )

    kind = "range" if form.get("kind") == "range" else "exact"
    parsed_min: int | None = None
    parsed_max: int | None = None
    parsed_lead: int | None = None
    eta_value: str | None = None
    try:
        if kind == "range":
            preset = str(form.get("preset") or "").strip()
            if preset and preset != "custom":
                low, high = preset.split("-")
                parsed_min, parsed_max = int(low), int(high)
            else:
                parsed_min = int(str(form.get("lead_min") or "").strip())
                parsed_max = int(str(form.get("lead_max") or "").strip())
            if not 0 <= parsed_min <= 365 or not 0 <= parsed_max <= 365:
                raise ValueError
            if parsed_min > parsed_max:
                raise ValueError("کف بازه نباید از سقف بزرگ‌تر باشد.")
            parsed_lead = parsed_max
        else:
            parsed_lead = int(str(form.get("lead_days") or "").strip())
            if not 0 <= parsed_lead <= 365:
                raise ValueError
            eta_value = str(form.get("eta") or "").strip() or None
            if eta_value is not None:
                JalaliDate.parse(eta_value)
    except (TypeError, ValueError):
        message = "بازهٔ تأمین باید دو عدد ۰ تا ۳۶۵ و کف ≤ سقف باشد."
        if kind == "exact":
            message = "Lead time باید عددی بین ۰ تا ۳۶۵ و تاریخ مثل 1405-09-25 باشد."
        return _redirect_lab(
            order, step=6, mode=mode, role=current_role, toast=message, tone="err"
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
                lead_days=int(parsed_lead or 0),
                source_system="commercial-demo",
                imported_at=now,
                validation_status="valid",
            )
        quote.kind = kind
        quote.lead_days = int(parsed_lead or 0)
        quote.lead_min = parsed_min
        quote.lead_max = parsed_max
        quote.eta = eta_value
        quote.entered_by = current_role
        quote.source_system = "commercial-demo"
        quote.imported_at = now
        quote.validation_status = "valid"
        session.add(quote)

    previous_status = order.status
    order.status = "awaiting_approval"
    session.add(order)
    _audit(
        session,
        order_ref=order.source_order_id,
        role=current_role,
        action="supply_update",
        reason=(
            f"بازهٔ {parsed_min}..{parsed_max} روز"
            if kind == "range"
            else f"lead={parsed_lead} روز" + (f"، ETA {eta_value}" if eta_value else "")
        ),
        data={
            "lab": True,
            "colors": shortage_colors,
            "kind": kind,
            "lead_min": parsed_min,
            "lead_max": parsed_max,
            "lead_days": parsed_lead,
            "eta": eta_value,
            "previous_status": previous_status,
        },
        now=now,
    )
    session.commit()
    return _redirect_lab(
        order,
        step=6,
        mode=mode,
        role=current_role,
        toast="زمان تأمین ثبت شد؛ صنعتی می‌تواند موعد را دوباره ببیند و تأیید کند.",
    )


# ---------- تأیید ----------
def _chosen_scenario(
    inputs: LabInputs,
    order_id: str,
    scenario_type: str,
) -> tuple[PromiseResult | None, Scenario | None]:
    result = _compute(inputs)
    scenarios = _scenarios(inputs, result, cache_key=order_id)
    chosen = next((row for row in scenarios if row.scenario_type == scenario_type), None)
    return result, chosen


@router.post("/approve", name="lab_approve")
async def lab_approve(
    request: Request,
    session: Session = Depends(get_session),
) -> Response:
    form = await request.form()
    order = _order(session, str(form.get("order_id") or ""))
    if order is None:
        return RedirectResponse(url="/lab", status_code=303)
    current_role = _role(str(form.get("role") or DEFAULT_ROLE))
    mode = "test" if form.get("mode") == "test" else "guided"
    if current_role not in APPROVER_ROLES:
        return _redirect_lab(
            order,
            step=6,
            mode=mode,
            role=current_role,
            toast="این نقش اجازهٔ تأیید موعد ندارد.",
            tone="err",
        )

    payload = _load_draft(session, order)
    scenario_type = str(form.get("scenario_type") or payload.get("scenario") or "A")
    inputs = _inputs_from_payload(session, order, payload)
    result, chosen = await run_in_threadpool(
        _chosen_scenario, inputs, str(order.id), scenario_type
    )
    if chosen is None or not chosen.allowed or chosen.suggested_date is None:
        return _redirect_lab(
            order,
            step=6,
            mode=mode,
            role=current_role,
            toast="سناریوی انتخاب‌شده معتبر یا مجاز نیست.",
            tone="err",
        )

    now = datetime.now()
    promise_text = result.promise_text if result else chosen.suggested_date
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
    order.current_promised_date = promise_text
    session.add(order)
    session.add(
        ApprovalDecision(
            scenario_ref=str(scenario.id),
            approver_role=current_role,
            decision="approved",
            note=str(form.get("note") or "") or None,
            approved_promise_date=promise_text,
            timestamp=now,
        )
    )
    _audit(
        session,
        order_ref=order.source_order_id,
        role=current_role,
        action="approve",
        reason=str(form.get("note") or "") or f"تأیید سناریوی {chosen.scenario_type} از آزمایشگاه",
        data={
            "lab": True,
            "scenario_id": scenario.id,
            "scenario_type": chosen.scenario_type,
            "previous_status": previous_status,
            "previous_promised": previous_promised,
            "promised": chosen.suggested_date,
            "promised_min": result.promised_min if result else None,
            "promised_max": result.promised_max if result else None,
        },
        now=now,
    )
    session.commit()
    return _redirect_lab(
        order,
        step=6,
        mode=mode,
        role=current_role,
        toast=f"موعد {promise_text} تأیید شد و در Audit ثبت شد.",
    )


# ---------- ارجاع ----------
@router.post("/route", name="lab_route")
async def lab_route(
    request: Request,
    session: Session = Depends(get_session),
) -> Response:
    form = await request.form()
    order = _order(session, str(form.get("order_id") or ""))
    if order is None:
        return RedirectResponse(url="/lab", status_code=303)
    current_role = _role(str(form.get("role") or DEFAULT_ROLE))
    mode = "test" if form.get("mode") == "test" else "guided"
    if current_role not in ROUTE_ROLES:
        return _redirect_lab(
            order,
            step=6,
            mode=mode,
            role=current_role,
            toast="این نقش اجازهٔ ارجاع به بازرگانی ندارد.",
            tone="err",
        )
    reason = str(form.get("reason") or "").strip()
    if not reason:
        return _redirect_lab(
            order, step=6, mode=mode, role=current_role, toast="علت ارجاع الزامی است.", tone="err"
        )

    payload = _load_draft(session, order)
    inputs = _inputs_from_payload(session, order, payload)
    result = await run_in_threadpool(_compute, inputs)
    if result is not None and not any(row.shortage_kg > 0 for row in result.colors):
        return _redirect_lab(
            order,
            step=6,
            mode=mode,
            role=current_role,
            toast="این سفارش کسری یا تعارض فعال ندارد؛ ارجاع لازم نیست.",
            tone="err",
        )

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
            note=reason,
            approved_promise_date=None,
            timestamp=now,
        )
    )
    _audit(
        session,
        order_ref=order.source_order_id,
        role=current_role,
        action="route_to_commercial",
        reason=reason,
        data={
            "lab": True,
            "qty_requested": str(form.get("qty") or ""),
            "previous_status": previous_status,
            "previous_promised": previous_promised,
            "promised_min": result.promised_min if result else None,
            "promised_max": result.promised_max if result else None,
        },
        now=now,
    )
    session.commit()
    return _redirect_lab(
        order,
        step=6,
        mode=mode,
        role=current_role,
        toast="سفارش برای تأمین به بازرگانی ارجاع شد.",
    )
