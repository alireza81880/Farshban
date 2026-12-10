"""روتر Audit: چه کسی، چه زمانی و چرا موعد را تغییر داد."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlmodel import Session, select

from farshban.config import DEFAULT_ROLE
from farshban.db import get_session
from farshban.labels import audit_action_label
from farshban.models import AuditLog, OrderSnapshot
from farshban.templating import templates
from farshban.views import normalize_role, page_context

router = APIRouter()


@router.get("/audit", response_class=HTMLResponse, name="audit")
def audit_page(
    request: Request,
    order_ref: str | None = None,
    role: str = DEFAULT_ROLE,
    session: Session = Depends(get_session),
) -> HTMLResponse:
    current_role = normalize_role(role)

    query = select(AuditLog).order_by(AuditLog.id.desc())
    if order_ref:
        query = query.where(AuditLog.order_ref == order_ref)
    logs = session.exec(query).all()

    orders = session.exec(select(OrderSnapshot).order_by(OrderSnapshot.id.desc())).all()
    order_ids = {order.source_order_id: order.id for order in orders}

    rows = [
        {
            "log": log,
            "order_id": order_ids.get(log.order_ref),
            "time": log.timestamp.strftime("%Y-%m-%d %H:%M"),
            "action": audit_action_label(log.action),
        }
        for log in logs
    ]

    return templates.TemplateResponse(
        request,
        "audit.html",
        page_context(
            session,
            role=current_role,
            rows=rows,
            filter_ref=order_ref,
            order_options=[order.source_order_id for order in orders],
        ),
    )
