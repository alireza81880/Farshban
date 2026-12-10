"""تست‌های صفحهٔ تنظیمات و اثر فرمول‌ها روی محاسبات."""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from farshban.db import get_engine
from farshban.formulas import default_formulas, get_formulas
from farshban.models import AppSetting, AuditLog, OrderSnapshot, RequirementSnapshot

DEMO_ORDER_REF = "ORD-1405-012"


def _order_id_by_ref(ref: str) -> int:
    with Session(get_engine()) as session:
        order = session.exec(
            select(OrderSnapshot).where(OrderSnapshot.source_order_id == ref)
        ).one()
        assert order.id is not None
        return order.id


def _settings_payload(**overrides: str) -> dict[str, str]:
    formulas = default_formulas()
    data: dict[str, str] = {
        "role": "manager",
        "post_process_days": str(formulas.post_process_days),
        "available_hours_per_day": str(formulas.available_hours_per_day),
        "planned_load_hours": str(formulas.planned_load_hours),
        "supply_lead_days_default": str(formulas.supply_lead_days_default),
        "alt_machine": formulas.alt_machine,
        "alt_available_hours_per_day": str(formulas.alt_available_hours_per_day),
    }
    for color, value in formulas.yarn_kg_by_color.items():
        data[f"yarn_{color}"] = str(value)
    for ref, value in formulas.weave_hours_by_product.items():
        data[f"weave_{ref}"] = str(value)
    data.update(overrides)
    return data


def test_settings_page_is_role_gated(client: TestClient):
    assert client.get("/settings").status_code == 403
    assert client.get("/settings?role=sales").status_code == 403

    manager = client.get("/settings?role=manager")
    assert manager.status_code == 200
    assert "تنظیمات فرمول‌ها" in manager.text

    dev = client.get("/settings?role=dev")
    assert dev.status_code == 200
    assert "تنظیمات فرمول‌ها" in dev.text


def test_settings_nav_only_for_privileged_roles(client: TestClient):
    assert 'href="/settings' not in client.get("/?role=sales").text
    assert 'href="/settings' in client.get("/?role=manager").text


def test_defaults_are_loaded_at_startup(client: TestClient):
    with Session(get_engine()) as session:
        rows = session.exec(select(AppSetting)).all()
        assert len(rows) == 9
        formulas = get_formulas(session)
        assert formulas.post_process_days == 2
        assert formulas.available_hours_per_day == 16.0
        assert formulas.planned_load_hours == 40.0
        assert formulas.supply_lead_days_default == 7
        assert formulas.allow_split is False
        assert formulas.alt_machine == "M07"
        assert formulas.alt_available_hours_per_day == 8.0
        assert formulas.yarn_kg_by_color["sermei"] == 9.0
        assert formulas.weave_hours_by_product["P-12517"] == 6.5


def test_save_persists_formula_and_writes_audit(client: TestClient):
    response = client.post(
        "/settings",
        data=_settings_payload(post_process_days="5"),
        follow_redirects=False,
    )
    assert response.status_code == 303

    with Session(get_engine()) as session:
        assert get_formulas(session).post_process_days == 5
        log = session.exec(
            select(AuditLog).where(AuditLog.action == "formula_update")
        ).one()
        assert log.actor_role == "manager"
        assert "post_process_days" in (log.data_refs or "")


def test_saved_formula_recomputes_promise(client: TestClient):
    order_id = _order_id_by_ref(DEMO_ORDER_REF)
    before = client.get(f"/orders/{order_id}?role=manager").text
    assert "2 روز تکمیل" in before

    client.post("/settings", data=_settings_payload(post_process_days="10"))
    after = client.get(f"/orders/{order_id}?role=manager").text
    assert "10 روز تکمیل" in after
    assert "2 روز تکمیل" not in after


def test_saved_yarn_rate_feeds_intake_bom(client: TestClient):
    client.post("/settings", data=_settings_payload(yarn_sermei="11.5"))

    with Session(get_engine()) as session:
        from farshban.models import Product

        product = session.exec(select(Product).where(Product.code == "12517")).one()
        assert product.id is not None
        product_id = product.id

    response = client.post(
        "/orders",
        data={
            "product_id": str(product_id),
            "role": "sales",
            "color": ["sermei"],
            "size": ["12متری"],
            "qty": ["4"],
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    order_id = int(response.headers["location"].split("?")[0].rsplit("/", 1)[-1])

    with Session(get_engine()) as session:
        order = session.get(OrderSnapshot, order_id)
        assert order is not None
        requirement = session.exec(
            select(RequirementSnapshot).where(
                RequirementSnapshot.order_ref == order.source_order_id
            )
        ).one()
        assert requirement.yarn_kg_by_color["sermei"] == 11.5


def test_reset_restores_defaults_and_audits(client: TestClient):
    client.post("/settings", data=_settings_payload(post_process_days="9"))
    response = client.post(
        "/settings/reset",
        data={"role": "manager"},
        follow_redirects=False,
    )
    assert response.status_code == 303

    with Session(get_engine()) as session:
        assert get_formulas(session).post_process_days == 2
        log = session.exec(
            select(AuditLog).where(AuditLog.action == "formula_reset")
        ).one()
        assert log.actor_role == "manager"


def test_save_rejects_invalid_values(client: TestClient):
    response = client.post(
        "/settings",
        data=_settings_payload(post_process_days="-1", yarn_sermei="0"),
    )
    assert response.status_code == 422
    assert "روز تکمیل و بسته‌بندی باید عددی بین" in response.text
    assert "نرخ نخ «سرمه‌ای» باید عددی بزرگ‌تر از صفر باشد." in response.text


def test_reset_is_role_gated(client: TestClient):
    response = client.post(
        "/settings/reset",
        data={"role": "sales"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"].startswith("/?role=sales")
