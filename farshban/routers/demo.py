"""اکشن‌های دمو: ساخت سفارش فرضی و بازنشانی کامل برای ارائه."""

from __future__ import annotations

import uuid
from datetime import datetime
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form
from fastapi.responses import RedirectResponse
from sqlmodel import Session, select

from farshban.config import DEFAULT_ROLE
from farshban.connectors.demo import DemoConnector
from farshban.db import get_session
from farshban.formulas import (
    get_formulas,
    reset_formulas,
    weave_hours_for_product,
    yarn_rate,
)
from farshban.models import (
    ApprovalDecision,
    AuditLog,
    LabDraft,
    OrderItem,
    OrderSnapshot,
    Product,
    PromiseScenario,
    RequirementSnapshot,
    ScenarioFeedback,
    SupplyQuote,
)
from farshban.views import normalize_role

router = APIRouter()

#: جدول‌هایی که «بازنشانی دمو» پاک می‌کند (کاتالوگ و دادهٔ منبع می‌مانند).
_RESET_MODELS = (
    AuditLog,
    ScenarioFeedback,
    ApprovalDecision,
    PromiseScenario,
    LabDraft,
    SupplyQuote,
    RequirementSnapshot,
    OrderItem,
    OrderSnapshot,
)


@router.post("/demo/seed", name="demo_seed")
def demo_seed(
    role: str = Form(DEFAULT_ROLE),
    session: Session = Depends(get_session),
) -> RedirectResponse:
    """سفارش فرضی با محصول/رنگ/سایز/تعداد پیش‌فرض و snapshotهای لازم می‌سازد."""
    current = normalize_role(role)
    now = datetime.now()
    # مواد، ظرفیت، محصول و سفارش نمونهٔ اولیه را تضمین کن (idempotent).
    DemoConnector().import_all(session)

    formulas = get_formulas(session)
    product = session.exec(select(Product).order_by(Product.id)).first()
    if product is None or not product.colors or not product.sizes:
        return RedirectResponse(
            url="/orders/new?" + urlencode({"role": current}),
            status_code=303,
        )

    color_keys = [
        str(row.get("key"))
        for row in product.colors
        if yarn_rate(formulas, str(row.get("key"))) is not None
    ]
    color = "sermei" if "sermei" in color_keys else (color_keys[0] if color_keys else "")
    size = product.sizes[0]
    qty = 20
    weave = weave_hours_for_product(formulas, product.product_ref) or 0.0

    order_ref = f"ORD-DEMO-{uuid.uuid4().hex[:6].upper()}"
    order = OrderSnapshot(
        source_order_id=order_ref,
        customer_ref_masked="CUST-***",
        status="registered",
        requested_date=None,
        current_promised_date=None,
        snapshot_time=now,
        source_system="farshban-demo",
        imported_at=now,
        validation_status="valid",
    )
    session.add(order)
    session.add(
        OrderItem(
            order_ref=order_ref,
            design_ref=product.product_ref,
            product_ref=product.product_ref,
            color=color,
            size=size,
            density=product.density,
            qty=qty,
            source_system="farshban-demo",
            imported_at=now,
            validation_status="valid",
        )
    )
    session.add(
        RequirementSnapshot(
            order_ref=order_ref,
            yarn_kg_by_color={color: float(yarn_rate(formulas, color) or 0.0)},
            weave_hours_per_piece=weave,
            source_system="farshban-demo",
            imported_at=now,
            validation_status="valid",
        )
    )
    session.commit()
    session.refresh(order)

    return RedirectResponse(
        url=f"/orders/{order.id}?"
        + urlencode(
            {
                "role": current,
                "toast": "سفارش فرضی دمو با محصول، رنگ و تعداد پیش‌فرض ساخته شد.",
            }
        ),
        status_code=303,
    )


@router.post("/demo/reset", name="demo_reset")
def demo_reset(
    role: str = Form(DEFAULT_ROLE),
    session: Session = Depends(get_session),
) -> RedirectResponse:
    """همهٔ اقدام‌ها و سفارش‌ها را پاک و دمو را از نو seed می‌کند."""
    current = normalize_role(role)
    for model in _RESET_MODELS:
        for row in session.exec(select(model)).all():
            session.delete(row)
    session.flush()

    reset_formulas(session)
    DemoConnector().import_all(session)
    session.commit()

    return RedirectResponse(
        url="/?" + urlencode({"role": current, "toast": "دمو بازنشانی شد؛ از نو شروع کنید."}),
        status_code=303,
    )
