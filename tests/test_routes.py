"""تست‌های مسیرهای HTTP: cockpit، intake، detail و sync."""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from farshban.connectors.demo import DemoConnector
from farshban.db import get_engine
from farshban.models import (
    ApprovalDecision,
    AuditLog,
    OrderItem,
    OrderSnapshot,
    Product,
    RequirementSnapshot,
    SupplyQuote,
)

DEMO_ORDER_REF = "ORD-1405-012"


def _order_id_by_ref(ref: str) -> int:
    with Session(get_engine()) as session:
        order = session.exec(
            select(OrderSnapshot).where(OrderSnapshot.source_order_id == ref)
        ).one()
        assert order.id is not None
        return order.id


def _product_id(code: str = "12517") -> int:
    with Session(get_engine()) as session:
        product = session.exec(select(Product).where(Product.code == code)).one()
        assert product.id is not None
        return product.id


def _intake_payload(**overrides: object) -> dict[str, object]:
    values: dict[str, object] = {
        "product_id": str(_product_id()),
        "role": "sales",
        "color": ["sermei", "kerm"],
        "size": ["12متری", "9متری"],
        "qty": ["20", "10"],
    }
    values.update(overrides)
    return values


# ---------- cockpit ----------
def test_cockpit_lists_demo_order(client: TestClient):
    body = client.get("/").text
    assert DEMO_ORDER_REF in body
    assert "1405-10-14" in body
    assert "کسری مواد" in body
    assert "badge-demo" in body


def test_cockpit_empty_state(client: TestClient):
    with Session(get_engine()) as session:
        for order in session.exec(select(OrderSnapshot)).all():
            session.delete(order)
        session.commit()

    body = client.get("/").text
    assert "هنوز سفارشی ثبت نشده است" in body
    assert "/orders/new" in body


# ---------- catalog ----------
def test_product_catalog_lists_products(client: TestClient):
    response = client.get("/products")
    assert response.status_code == 200
    body = response.text
    assert "کاتالوگ محصولات" in body
    assert "فرش ماشینی طرح سنتی" in body
    assert "فرش ماشینی طرح کلاسیک" in body
    assert "12517" in body
    assert "/static/img/products/p1.webp" in body
    assert "فروش ویژه" in body
    assert "badge-demo" in body


def test_product_detail_shows_specs_and_colors(client: TestClient):
    response = client.get(f"/products/{_product_id()}")
    assert response.status_code == 200
    body = response.text
    assert "فرش ماشینی طرح سنتی" in body
    assert "نوع بافت" in body
    assert "شکل هندسی" in body
    assert "تعداد رنگ" in body
    assert "سرمه‌ای" in body
    assert "6متری" in body


def test_product_detail_404(client: TestClient):
    response = client.get("/products/9999")
    assert response.status_code == 404
    assert "محصول پیدا نشد" in response.text


def test_cockpit_shows_locked_roadmap(client: TestClient):
    body = client.get("/").text
    assert body.count("roadmap-tile") == 3
    for label in ("کد/بارکد یکتا", "QR / ردیابی آنلاین", "تحلیل کیفیت"):
        assert label in body
        assert body.count(label) >= 2  # sidebar + roadmap panel
    assert "فاز ۲" in body
    assert "فاز ۳" in body
    assert "در نقشه راه؛ پس از MVP" in body
    assert 'href="/roadmap' not in body
    assert client.get("/roadmap").status_code == 404


# ---------- intake ----------
def test_intake_form_renders(client: TestClient):
    response = client.get("/orders/new")
    assert response.status_code == 200
    body = response.text
    assert 'name="product_id"' in body
    assert "data-color-input" in body
    assert "پیش‌نمایش نیاز نخ" in body
    assert "ثبت و بررسی" in body
    assert "data-loading" in body
    assert 'name="design_ref"' not in body
    assert 'name="density"' not in body


def test_intake_creates_multi_row_order(client: TestClient):
    response = client.post("/orders", data=_intake_payload(), follow_redirects=False)
    assert response.status_code == 303
    location = response.headers["location"]
    assert location.startswith("/orders/")

    # نمای فروش خلاصه است؛ جزئیات فنی با نقش صنعتی دیده می‌شود.
    detail = client.get(f"{location.split('?')[0]}?role=industrial")
    assert detail.status_code == 200
    assert "ORD-DEMO-" in detail.text
    assert "جریان تصمیم" in detail.text

    order_id = int(location.split("?")[0].rsplit("/", 1)[-1])
    with Session(get_engine()) as session:
        order = session.get(OrderSnapshot, order_id)
        assert order is not None
        items = session.exec(
            select(OrderItem).where(OrderItem.order_ref == order.source_order_id)
        ).all()
        assert len(items) == 2
        assert {item.color for item in items} == {"sermei", "kerm"}
        assert all(item.product_ref == "P-12517" for item in items)
        requirement = session.exec(
            select(RequirementSnapshot).where(
                RequirementSnapshot.order_ref == order.source_order_id
            )
        ).one()
        assert set(requirement.yarn_kg_by_color) == {"sermei", "kerm"}
        assert requirement.weave_hours_per_piece == 6.5


def test_intake_rejects_invalid_qty(client: TestClient):
    response = client.post(
        "/orders",
        data=_intake_payload(color=["sermei"], size=["12متری"], qty=["0"]),
    )
    assert response.status_code == 422
    assert "تعداد باید عددی بین" in response.text


def test_intake_rejects_unknown_color(client: TestClient):
    response = client.post(
        "/orders",
        data=_intake_payload(color=["unknown"], size=["12متری"], qty=["5"]),
    )
    assert response.status_code == 422
    assert "رنگ انتخاب‌شده معتبر نیست" in response.text


def test_intake_rejects_unknown_product(client: TestClient):
    response = client.post("/orders", data=_intake_payload(product_id="9999"))
    assert response.status_code == 422
    assert "محصول انتخاب‌شده معتبر نیست" in response.text


# ---------- order detail ----------
def test_order_detail_shows_pipeline_and_promise(client: TestClient):
    order_id = _order_id_by_ref(DEMO_ORDER_REF)
    response = client.get(f"/orders/{order_id}?role=industrial")
    assert response.status_code == 200
    body = response.text
    assert "جریان تصمیم" in body
    assert "1405-10-14" in body
    assert "گلوگاه" in body
    assert "is-bottleneck" in body
    assert "پیشنهاد است، نه تعهد" in body
    assert "step blocked" in body


def test_order_detail_404(client: TestClient):
    response = client.get("/orders/9999")
    assert response.status_code == 404
    assert "سفارش پیدا نشد" in response.text


def test_order_audit_redirects_to_filtered_log(client: TestClient):
    order_id = _order_id_by_ref(DEMO_ORDER_REF)
    response = client.get(f"/orders/{order_id}/audit", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"].startswith(f"/audit?order_ref={DEMO_ORDER_REF}")
    assert "role=" in response.headers["location"]


def test_htmx_is_served_locally_for_offline_demo(client: TestClient):
    response = client.get("/static/vendor/htmx.min.js")
    assert response.status_code == 200
    assert len(response.content) > 1000


# ---------- sync ----------
def test_sync_partial(client: TestClient):
    response = client.get("/partials/sync")
    assert response.status_code == 200
    body = response.text
    assert "boria-demo" in body
    assert "warehouse-demo" in body
    assert "commercial-demo" in body
    assert 'hx-post="/sync/refresh"' in body
    assert "htmx-indicator" in body
    assert "badge-demo" in body


def test_sync_refresh_htmx(client: TestClient):
    response = client.post("/sync/refresh", headers={"HX-Request": "true"})
    assert response.status_code == 200
    assert "دوباره خوانده شد" in response.text


def test_sync_refresh_without_htmx_redirects(client: TestClient):
    response = client.post("/sync/refresh", follow_redirects=False)
    assert response.status_code == 303


def test_sync_refresh_error_state(client: TestClient, monkeypatch):
    def boom(self, session):
        raise OSError("seed unavailable")

    monkeypatch.setattr(DemoConnector, "import_all", boom)
    response = client.post("/sync/refresh", headers={"HX-Request": "true"})
    assert response.status_code == 200
    assert "ناموفق" in response.text
    assert "seed unavailable" in response.text


# ---------- گردش تأیید/ارجاع/تأمین ----------
def _order(order_id: int) -> OrderSnapshot:
    with Session(get_engine()) as session:
        order = session.get(OrderSnapshot, order_id)
        assert order is not None
        return order


def _audit_actions(order_ref: str) -> list[str]:
    with Session(get_engine()) as session:
        logs = session.exec(
            select(AuditLog).where(AuditLog.order_ref == order_ref).order_by(AuditLog.id)
        ).all()
    return [log.action for log in logs]


def test_approve_sets_promised_date_and_writes_audit(client: TestClient):
    order_id = _order_id_by_ref(DEMO_ORDER_REF)
    response = client.post(
        f"/orders/{order_id}/approve",
        data={"scenario_type": "A", "role": "industrial", "note": "بررسی شد"},
        follow_redirects=False,
    )
    assert response.status_code == 303

    order = _order(order_id)
    assert order.status == "approved"
    assert order.current_promised_date == "1405-10-14"
    assert _audit_actions(DEMO_ORDER_REF) == ["approve"]

    with Session(get_engine()) as session:
        decision = session.exec(select(ApprovalDecision)).one()
        assert decision.decision == "approved"
        assert decision.approver_role == "industrial"
        assert decision.approved_promise_date == "1405-10-14"


def test_approve_forbidden_for_sales_role(client: TestClient):
    order_id = _order_id_by_ref(DEMO_ORDER_REF)
    response = client.post(
        f"/orders/{order_id}/approve",
        data={"scenario_type": "A", "role": "sales"},
    )
    assert "اجازهٔ تأیید" in response.text
    assert _order(order_id).status != "approved"
    assert _audit_actions(DEMO_ORDER_REF) == []


def test_approve_rejects_disallowed_scenario(client: TestClient, monkeypatch):
    monkeypatch.setenv("ALLOW_SPLIT", "false")
    from farshban.config import get_settings

    get_settings.cache_clear()
    order_id = _order_id_by_ref(DEMO_ORDER_REF)
    response = client.post(
        f"/orders/{order_id}/approve",
        data={"scenario_type": "B", "role": "manager"},
    )
    assert "معتبر یا مجاز نیست" in response.text
    assert _order(order_id).status != "approved"


def test_route_to_commercial_requires_reason_and_records(client: TestClient):
    order_id = _order_id_by_ref(DEMO_ORDER_REF)

    missing = client.post(
        f"/orders/{order_id}/route",
        data={"reason": "  ", "role": "industrial"},
    )
    assert "علت ارجاع الزامی است" in missing.text
    assert _order(order_id).status != "awaiting_supply"

    ok = client.post(
        f"/orders/{order_id}/route",
        data={"reason": "کسری نخ سرمه‌ای", "qty": "90", "role": "industrial"},
    )
    assert "ارجاع شد" in ok.text
    assert _order(order_id).status == "awaiting_supply"
    assert _audit_actions(DEMO_ORDER_REF) == ["route_to_commercial"]


def test_route_forbidden_for_commercial_role(client: TestClient):
    order_id = _order_id_by_ref(DEMO_ORDER_REF)
    response = client.post(
        f"/orders/{order_id}/route",
        data={"reason": "دلیل", "role": "commercial"},
    )
    assert "اجازهٔ ارجاع" in response.text
    assert _order(order_id).status != "awaiting_supply"


def test_supply_updates_quote_and_recomputes(client: TestClient):
    order_id = _order_id_by_ref(DEMO_ORDER_REF)
    response = client.post(
        f"/orders/{order_id}/supply",
        data={"lead_days": "3", "eta": "1405-09-20", "role": "commercial"},
    )
    assert response.status_code == 200
    assert "1405-10-10" in response.text
    assert _order(order_id).status == "awaiting_industrial"
    assert _audit_actions(DEMO_ORDER_REF) == ["supply_update"]

    with Session(get_engine()) as session:
        quote = session.exec(
            select(SupplyQuote).where(SupplyQuote.order_ref == DEMO_ORDER_REF)
        ).one()
        assert quote.eta == "1405-09-20"
        assert quote.lead_days == 3
        assert quote.entered_by == "commercial"


def test_supply_validates_eta_and_role(client: TestClient):
    order_id = _order_id_by_ref(DEMO_ORDER_REF)

    bad_date = client.post(
        f"/orders/{order_id}/supply",
        data={"lead_days": "3", "eta": "20-09", "role": "commercial"},
    )
    assert "تاریخ رسیدن" in bad_date.text

    forbidden = client.post(
        f"/orders/{order_id}/supply",
        data={"lead_days": "3", "role": "sales"},
    )
    assert "اجازهٔ ثبت زمان تأمین" in forbidden.text
    assert _audit_actions(DEMO_ORDER_REF) == []


def test_undo_reverts_last_approval(client: TestClient):
    order_id = _order_id_by_ref(DEMO_ORDER_REF)
    client.post(
        f"/orders/{order_id}/approve",
        data={"scenario_type": "A", "role": "manager"},
    )

    response = client.post(f"/orders/{order_id}/undo", data={"role": "manager"})
    assert "بازگردانده شد" in response.text
    order = _order(order_id)
    assert order.status == "registered"
    assert order.current_promised_date is None
    assert _audit_actions(DEMO_ORDER_REF) == ["approve", "undo"]

    with Session(get_engine()) as session:
        decisions = session.exec(select(ApprovalDecision)).all()
        assert [row.decision for row in decisions] == ["approved", "revoked"]


# ---------- صفحهٔ Audit ----------
def test_audit_page_lists_events_and_filters(client: TestClient):
    order_id = _order_id_by_ref(DEMO_ORDER_REF)
    client.post(
        f"/orders/{order_id}/approve",
        data={"scenario_type": "A", "role": "industrial", "note": "تأیید دمو"},
    )

    body = client.get("/audit?role=industrial").text
    assert "تأیید موعد" in body
    assert DEMO_ORDER_REF in body
    assert "تأیید دمو" in body
    assert "badge-demo" in body
    assert 'hx-get="/audit"' in body
    assert 'hx-target="#main"' in body
    assert 'hx-select="#main"' in body
    assert 'name="role" value="industrial"' in body

    filtered = client.get(
        "/audit", params={"order_ref": DEMO_ORDER_REF, "role": "industrial"}
    ).text
    assert DEMO_ORDER_REF in filtered
    assert "۱ رویداد" in filtered or "1 رویداد" in filtered


def test_audit_page_empty_state(client: TestClient):
    body = client.get("/audit").text
    assert "هنوز رویدادی ثبت نشده است" in body

    order_id = _order_id_by_ref(DEMO_ORDER_REF)
    client.post(
        f"/orders/{order_id}/approve",
        data={"scenario_type": "A", "role": "industrial"},
    )
    other = client.get("/audit", params={"order_ref": "ORD-UNKNOWN"}).text
    assert "هنوز رویدادی ثبت نشده است" in other
