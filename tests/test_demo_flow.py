"""تست‌های جریان کامل دمو: seed، route، supply (بازه/دقیق) و approve."""

from __future__ import annotations

from urllib.parse import parse_qs, urlparse

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from farshban.db import get_engine
from farshban.models import (
    ApprovalDecision,
    AuditLog,
    OrderSnapshot,
    RequirementSnapshot,
    SupplyQuote,
)

DEMO_ORDER_REF = "ORD-1405-012"


def _seed_order(client: TestClient, role: str = "industrial") -> tuple[int, str]:
    response = client.post("/demo/seed", data={"role": role}, follow_redirects=False)
    assert response.status_code == 303
    location = response.headers["location"]
    order_id = int(urlparse(location).path.rsplit("/", 1)[-1])
    with Session(get_engine()) as session:
        order = session.get(OrderSnapshot, order_id)
        assert order is not None
        return order_id, order.source_order_id


def _status(order_id: int) -> str:
    with Session(get_engine()) as session:
        order = session.get(OrderSnapshot, order_id)
        assert order is not None
        return order.status


def test_demo_seed_creates_order_with_snapshots(client: TestClient):
    order_id, ref = _seed_order(client)
    assert ref.startswith("ORD-DEMO-")

    detail = client.get(f"/orders/{order_id}?role=industrial")
    assert detail.status_code == 200
    assert "جریان تصمیم" in detail.text

    with Session(get_engine()) as session:
        requirement = session.exec(
            select(RequirementSnapshot).where(RequirementSnapshot.order_ref == ref)
        ).one()
        assert requirement.yarn_kg_by_color
        assert requirement.weave_hours_per_piece > 0


def test_demo_reset_clears_created_orders(client: TestClient):
    _seed_order(client)
    response = client.post("/demo/reset", data={"role": "sales"}, follow_redirects=False)
    assert response.status_code == 303

    with Session(get_engine()) as session:
        refs = [
            row.source_order_id for row in session.exec(select(OrderSnapshot)).all()
        ]
        assert not any(ref.startswith("ORD-DEMO-") for ref in refs)
        assert DEMO_ORDER_REF in refs


def test_full_chain_route_supply_range_approve(client: TestClient):
    order_id, ref = _seed_order(client)

    routed = client.post(
        f"/orders/{order_id}/route",
        data={"role": "industrial", "reason": "کسری نخ سرمه‌ای", "qty": "10"},
        follow_redirects=False,
    )
    assert routed.status_code == 303
    assert _status(order_id) == "awaiting_supply"

    supplied = client.post(
        f"/orders/{order_id}/supply",
        data={
            "role": "commercial",
            "kind": "range",
            "lead_min": "5",
            "lead_max": "12",
            "lead_days": "7",
        },
        follow_redirects=False,
    )
    assert supplied.status_code == 303
    assert _status(order_id) == "awaiting_industrial"

    with Session(get_engine()) as session:
        quote = session.exec(
            select(SupplyQuote).where(SupplyQuote.order_ref == ref)
        ).first()
        assert quote is not None
        assert quote.kind == "range"
        assert (quote.lead_min, quote.lead_max) == (5, 12)

    detail = client.get(f"/orders/{order_id}?role=industrial")
    assert detail.status_code == 200
    assert "تأیید نهایی" in detail.text

    approved = client.post(
        f"/orders/{order_id}/approve",
        data={"role": "industrial", "scenario_type": "A", "note": "تأیید دمو"},
        follow_redirects=False,
    )
    assert approved.status_code == 303
    with Session(get_engine()) as session:
        order = session.get(OrderSnapshot, order_id)
        assert order is not None
        assert order.status == "approved"
        assert order.current_promised_date
        decision = session.exec(
            select(ApprovalDecision).where(ApprovalDecision.decision == "approved")
        ).first()
        assert decision is not None
        actions = {
            row.action
            for row in session.exec(select(AuditLog)).all()
            if row.order_ref == order.source_order_id
        }
        assert {"route_to_commercial", "supply_update", "approve"} <= actions

    audit = client.get(f"/audit?order_ref={ref}&role=manager")
    assert audit.status_code == 200


def test_supply_rejects_unauthorized_role(client: TestClient):
    order_id, _ = _seed_order(client)
    client.post(
        f"/orders/{order_id}/route",
        data={"role": "industrial", "reason": "کسری"},
        follow_redirects=False,
    )
    response = client.post(
        f"/orders/{order_id}/supply",
        data={"role": "industrial", "kind": "exact", "lead_days": "3"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    toast = parse_qs(urlparse(response.headers["location"]).query).get("toast", [""])[0]
    assert "اجازهٔ ثبت زمان تأمین" in toast
    assert _status(order_id) == "awaiting_supply"


def test_supply_range_validates_bounds(client: TestClient):
    order_id, _ = _seed_order(client)
    client.post(
        f"/orders/{order_id}/route",
        data={"role": "industrial", "reason": "کسری"},
        follow_redirects=False,
    )
    response = client.post(
        f"/orders/{order_id}/supply",
        data={"role": "commercial", "kind": "range", "lead_min": "9", "lead_max": "3"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    toast = parse_qs(urlparse(response.headers["location"]).query).get("toast", [""])[0]
    assert "بازهٔ تأمین" in toast
    assert _status(order_id) == "awaiting_supply"
