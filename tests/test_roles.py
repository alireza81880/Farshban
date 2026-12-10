"""تست‌های PR-10: نمای نقش‌محور، لایهٔ هوشمند، بازخورد و منوی موبایل."""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from farshban.db import get_engine
from farshban.models import AuditLog, OrderSnapshot, ScenarioFeedback

DEMO_ORDER_REF = "ORD-1405-012"


def _order_id() -> int:
    with Session(get_engine()) as session:
        order = session.exec(
            select(OrderSnapshot).where(OrderSnapshot.source_order_id == DEMO_ORDER_REF)
        ).one()
        assert order.id is not None
        return order.id


def _detail(client: TestClient, role: str) -> str:
    response = client.get(f"/orders/{_order_id()}?role={role}")
    assert response.status_code == 200
    return response.text


# ---------- UI نقش‌محور ----------
def test_customer_view_hides_technical_details(client: TestClient):
    body = _detail(client, "customer")
    assert "تاریخ تخمینی تحویل" in body
    assert "درخواست بررسی مجدد" in body
    for hidden in ("کسری", "ظرفیت", "ماشین", "سناریوهای تحویل", "چرا این پیشنهاد"):
        assert hidden not in body


def test_sales_view_is_simple_too(client: TestClient):
    body = _detail(client, "sales")
    assert "تاریخ تخمینی تحویل" in body
    assert "سناریوهای تحویل" not in body


def test_industrial_view_shows_all_scenarios_and_intelligence(client: TestClient):
    body = _detail(client, "industrial")
    assert "سناریوهای تحویل" in body
    assert "A ·" in body and "B ·" in body and "C ·" in body
    assert "پیشنهاد سیستم" in body
    assert "اطمینان" in body
    assert "چرا این پیشنهاد؟" in body
    assert "عوامل ریسک" in body
    assert "این پیشنهاد کمک کرد؟" in body
    assert "جریان تصمیم" in body


def test_manager_view_has_audit_and_settings_access(client: TestClient):
    body = _detail(client, "manager")
    assert "/audit?order_ref=" in body
    assert "/settings?role=manager" in body
    assert "اطلاعات مدل رتبه‌بندی" in body


def test_commercial_view_only_needs_and_supply(client: TestClient):
    body = _detail(client, "commercial")
    assert "چه چیزی لازم است" in body
    assert "ثبت زمان تأمین" in body
    assert "سناریوهای تحویل" not in body
    assert "چرا این پیشنهاد" not in body


# ---------- فیلتر سمت سرور ----------
def test_decision_endpoint_filters_by_role(client: TestClient):
    order_id = _order_id()

    customer = client.get(f"/orders/{order_id}/decision?role=customer").json()
    assert customer["view"] == "simple"
    assert "message" in customer
    assert "scenarios" not in customer and "colors" not in customer

    commercial = client.get(f"/orders/{order_id}/decision?role=commercial").json()
    assert commercial["view"] == "commercial"
    assert "needs" in commercial
    assert "scenarios" not in commercial

    industrial = client.get(f"/orders/{order_id}/decision?role=industrial").json()
    assert industrial["view"] == "full"
    assert len(industrial["scenarios"]) == 3
    assert all("confidence" in row and "risk_level" in row for row in industrial["scenarios"])
    assert "model_info" not in industrial

    manager = client.get(f"/orders/{order_id}/decision?role=manager").json()
    assert "model_info" in manager


def test_decision_endpoint_404(client: TestClient):
    response = client.get("/orders/9999/decision?role=manager")
    assert response.status_code == 404
    assert response.json()["error"] == "order_not_found"


# ---------- بازخورد و اقدام مشتری ----------
def test_feedback_records_audit_and_loop(client: TestClient):
    response = client.post(
        f"/orders/{_order_id()}/feedback",
        data={"role": "industrial", "scenario_type": "A", "vote": "helpful", "note": "خوب"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    with Session(get_engine()) as session:
        feedback = session.exec(select(ScenarioFeedback)).all()
        assert len(feedback) == 1 and feedback[0].vote == "helpful"
        logs = session.exec(select(AuditLog).where(AuditLog.action == "scenario_feedback")).all()
        assert len(logs) == 1


def test_feedback_rejected_for_customer(client: TestClient):
    response = client.post(
        f"/orders/{_order_id()}/feedback",
        data={"role": "customer", "scenario_type": "A", "vote": "helpful"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    with Session(get_engine()) as session:
        assert session.exec(select(ScenarioFeedback)).all() == []


def test_customer_can_request_review(client: TestClient):
    response = client.post(
        f"/orders/{_order_id()}/customer-action",
        data={"role": "customer", "action": "review"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    with Session(get_engine()) as session:
        logs = session.exec(select(AuditLog).where(AuditLog.action == "customer_review")).all()
        assert len(logs) == 1


# ---------- منوی موبایل ----------
def test_mobile_menu_markup_and_active_state(client: TestClient):
    body = client.get("/").text
    assert "data-nav-toggle" in body
    assert "data-nav-backdrop" in body
    assert 'aria-controls="primary-nav"' in body
    assert "nav-item is-active" in body
