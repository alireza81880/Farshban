"""تست‌های آزمایشگاه سناریو: بازه/دقیق، نقش‌ها و محاسبهٔ HTMX."""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from farshban.db import get_engine
from farshban.engine.promise import CapacityInfo, ColorLine, MaterialInfo, RequirementInfo, SupplyInfo, compute_promise
from farshban.models import AuditLog, LabDraft, OrderSnapshot, SupplyQuote

DEMO_ORDER_REF = "ORD-1405-012"


def _order_id() -> int:
    with Session(get_engine()) as session:
        order = session.exec(
            select(OrderSnapshot).where(OrderSnapshot.source_order_id == DEMO_ORDER_REF)
        ).one()
        assert order.id is not None
        return order.id


def _order():
    with Session(get_engine()) as session:
        order = session.exec(
            select(OrderSnapshot).where(OrderSnapshot.source_order_id == DEMO_ORDER_REF)
        ).one()
        return order


def _actions() -> list[str]:
    with Session(get_engine()) as session:
        logs = session.exec(
            select(AuditLog).where(AuditLog.order_ref == DEMO_ORDER_REF).order_by(AuditLog.id)
        ).all()
    return [log.action for log in logs]


def _lab_compute(client: TestClient, **fields: str):
    data = {
        "order_id": str(_order_id()),
        "role": "industrial",
        "step": "4",
        "mode": "guided",
    }
    data.update(fields)
    return client.post("/lab/compute", data=data, headers={"HX-Request": "true"})


# ---------- موتور: بازه و دقیق ----------
def test_engine_range_supply_returns_min_and_max():
    result = compute_promise(
        lines=[ColorLine("sermei", 20), ColorLine("cream", 20)],
        requirement=RequirementInfo(
            yarn_kg_by_color={"sermei": 9.0, "cream": 7.5},
            weave_hours_per_piece=6.5,
        ),
        materials=[
            MaterialInfo(color="sermei", on_hand=120, reserved=30, inbound=100, expected_arrival="1405-09-25"),
            MaterialInfo(color="cream", on_hand=200),
        ],
        capacity=CapacityInfo(
            machine_ref="M03", planned_load_hours=40, available_hours_per_day=16
        ),
        supplies=[SupplyInfo(color="sermei", kind="range", lead_min=3, lead_max=10)],
        today="1405-09-18",
        post_process_days=2,
    )
    assert result.material_ready_min == "1405-09-21"
    assert result.material_ready_max == "1405-09-28"
    assert result.promised_min == "1405-10-10"
    assert result.promised_max == "1405-10-17"
    assert result.promise_text == "1405-10-10..1405-10-17"
    assert result.is_range is True
    assert any("بازهٔ پیشنهادی" in reason for reason in result.reasons)


def test_engine_exact_supply_is_single_date():
    result = compute_promise(
        lines=[ColorLine("sermei", 20)],
        requirement=RequirementInfo(
            yarn_kg_by_color={"sermei": 9.0}, weave_hours_per_piece=6.5
        ),
        materials=[MaterialInfo(color="sermei", on_hand=120, reserved=30)],
        capacity=CapacityInfo(
            machine_ref="M03", planned_load_hours=40, available_hours_per_day=16
        ),
        supplies=[SupplyInfo(color="sermei", lead_days=7, eta="1405-09-25")],
        today="1405-09-18",
        post_process_days=2,
    )
    assert result.promised_min == result.promised_max == "1405-10-06"
    assert result.promise_text == "1405-10-06"
    assert result.is_range is False


# ---------- صفحهٔ آزمایشگاه ----------
def test_lab_page_renders_wizard_and_demo_badges(client: TestClient):
    response = client.get("/lab")
    assert response.status_code == 200
    body = response.text
    assert "آزمایشگاه سناریو" in body
    for title in ("موجودی هر رنگ", "فرمول نخ", "ظرفیت ماشین", "برگهٔ محاسبه"):
        assert title in body
    assert "badge-demo" in body
    assert 'hx-post="/lab/compute"' in body
    assert "data-debounce-compute" in body
    assert "در حال تحلیل محدودیت‌های مواد" in body
    assert "حالت تست مرحله‌ای" in body


def test_lab_empty_state_without_order(client: TestClient):
    with Session(get_engine()) as session:
        for order in session.exec(select(OrderSnapshot)).all():
            session.delete(order)
        session.commit()

    response = client.get("/lab")
    assert response.status_code == 200
    assert "هنوز سفارشی برای آزمایش نیست" in response.text
    assert "/orders/new" in response.text


def test_lab_test_mode_renders_all_steps(client: TestClient):
    response = client.get("/lab", params={"mode": "test", "step": "1"})
    assert response.status_code == 200
    body = response.text
    assert 'id="step-1"' in body
    assert 'id="step-6"' in body
    assert "تأیید و ارجاع" in body


def test_lab_compute_htmx_persists_override_and_recomputes(client: TestClient):
    response = _lab_compute(client, on_hand_sermei="1000")
    assert response.status_code == 200
    body = response.text
    assert "برگهٔ محاسبه" in body
    assert "1405-10-10" in body
    assert "کسری" not in body or "کسری 0" not in body

    with Session(get_engine()) as session:
        draft = session.exec(select(LabDraft)).one()
        assert draft.payload["materials"]["sermei"]["on_hand"] == 1000


def test_lab_compute_rejects_non_numeric(client: TestClient):
    response = _lab_compute(client, on_hand_sermei="abc")
    assert response.status_code == 200
    assert "باید عدد باشد" in response.text


# ---------- تأمین: بازه و دقیق ----------
def test_lab_supply_range_recomputes_promise_pill(client: TestClient):
    response = client.post(
        "/lab/supply",
        data={
            "order_id": str(_order_id()),
            "role": "commercial",
            "kind": "range",
            "lead_min": "3",
            "lead_max": "10",
        },
        follow_redirects=False,
    )
    assert response.status_code == 303

    with Session(get_engine()) as session:
        quote = session.exec(
            select(SupplyQuote).where(SupplyQuote.order_ref == DEMO_ORDER_REF)
        ).one()
        assert quote.kind == "range"
        assert quote.lead_min == 3
        assert quote.lead_max == 10

    page = client.get("/lab", params={"order_id": _order_id(), "step": 6})
    assert "1405-10-10" in page.text
    assert "1405-10-17" in page.text
    assert "lab-range-pill" in page.text
    assert "1405-10-10..1405-10-17" in page.text


def test_order_detail_shows_range_after_lab_supply(client: TestClient):
    client.post(
        "/lab/supply",
        data={
            "order_id": str(_order_id()),
            "role": "commercial",
            "kind": "range",
            "lead_min": "3",
            "lead_max": "10",
        },
    )
    detail = client.get(f"/orders/{_order_id()}?role=industrial")
    assert detail.status_code == 200
    assert "1405-10-10" in detail.text
    assert "1405-10-17" in detail.text
    assert "lab-range-pill" in detail.text


def test_lab_supply_exact_is_single_date(client: TestClient):
    response = client.post(
        "/lab/supply",
        data={
            "order_id": str(_order_id()),
            "role": "commercial",
            "kind": "exact",
            "lead_days": "3",
            "eta": "1405-09-20",
        },
        follow_redirects=False,
    )
    assert response.status_code == 303

    with Session(get_engine()) as session:
        quote = session.exec(
            select(SupplyQuote).where(SupplyQuote.order_ref == DEMO_ORDER_REF)
        ).one()
        assert quote.kind == "exact"
        assert quote.eta == "1405-09-20"

    page = client.get("/lab", params={"order_id": _order_id(), "step": 6})
    assert "lab-exact" in page.text
    assert "1405-10-10" in page.text


def test_lab_supply_forbidden_for_industrial(client: TestClient):
    response = client.post(
        "/lab/supply",
        data={
            "order_id": str(_order_id()),
            "role": "industrial",
            "kind": "range",
            "lead_min": "3",
            "lead_max": "7",
        },
    )
    assert "اجازهٔ ثبت زمان تأمین" in response.text
    assert _actions() == []


def test_lab_supply_rejects_inverted_range(client: TestClient):
    response = client.post(
        "/lab/supply",
        data={
            "order_id": str(_order_id()),
            "role": "commercial",
            "kind": "range",
            "lead_min": "20",
            "lead_max": "5",
        },
    )
    assert "کف ≤ سقف" in response.text
    assert _actions() == []


# ---------- تأیید و ارجاع ----------
def test_lab_approve_writes_audit_and_range_promise(client: TestClient):
    client.post(
        "/lab/supply",
        data={
            "order_id": str(_order_id()),
            "role": "commercial",
            "kind": "range",
            "lead_min": "3",
            "lead_max": "10",
        },
    )
    response = client.post(
        "/lab/approve",
        data={
            "order_id": str(_order_id()),
            "role": "industrial",
            "scenario_type": "A",
            "note": "تأیید آزمایشگاه",
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    order = _order()
    assert order.status == "approved"
    assert order.current_promised_date == "1405-10-10..1405-10-17"
    assert _actions() == ["supply_update", "approve"]


def test_lab_approve_forbidden_for_commercial(client: TestClient):
    response = client.post(
        "/lab/approve",
        data={"order_id": str(_order_id()), "role": "commercial", "scenario_type": "A"},
    )
    assert "اجازهٔ تأیید موعد" in response.text
    assert _order().status != "approved"


def test_lab_route_requires_shortage_and_role(client: TestClient):
    forbidden = client.post(
        "/lab/route",
        data={"order_id": str(_order_id()), "role": "commercial", "reason": "دلیل"},
    )
    assert "اجازهٔ ارجاع" in forbidden.text
    assert _actions() == []

    ok = client.post(
        "/lab/route",
        data={"order_id": str(_order_id()), "role": "industrial", "reason": "کسری نخ"},
        follow_redirects=False,
    )
    assert ok.status_code == 303
    assert _order().status == "awaiting_supply"
    assert _actions() == ["route_to_commercial"]


def test_lab_route_without_shortage_is_rejected(client: TestClient):
    _lab_compute(client, on_hand_sermei="1000")
    response = client.post(
        "/lab/route",
        data={"order_id": str(_order_id()), "role": "industrial", "reason": "دلیل"},
    )
    assert "ارجاع لازم نیست" in response.text
    assert _actions() == []
