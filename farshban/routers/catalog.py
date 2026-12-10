"""روتر کاتالوگ محصول: فهرست و جزئیات محصول."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlmodel import Session, select

from farshban.config import DEFAULT_ROLE
from farshban.db import get_session
from farshban.models import Product
from farshban.templating import templates
from farshban.views import normalize_role, page_context

router = APIRouter()


def _selected_color(product: Product, color: str | None) -> dict | None:
    colors = product.colors or []
    if color:
        for row in colors:
            if row.get("key") == color:
                return row
    return colors[0] if colors else None


@router.get("/products", response_class=HTMLResponse, name="products")
def product_list(
    request: Request,
    role: str = DEFAULT_ROLE,
    session: Session = Depends(get_session),
) -> HTMLResponse:
    products = session.exec(select(Product).order_by(Product.id)).all()
    return templates.TemplateResponse(
        request,
        "products.html",
        page_context(
            session,
            role=normalize_role(role),
            phase="idle",
            products=products,
        ),
    )


@router.get("/products/{product_id}", response_class=HTMLResponse, name="product_detail")
def product_detail(
    request: Request,
    product_id: int,
    color: str | None = None,
    role: str = DEFAULT_ROLE,
    session: Session = Depends(get_session),
) -> HTMLResponse:
    current_role = normalize_role(role)
    product = session.get(Product, product_id)
    if product is None:
        return templates.TemplateResponse(
            request,
            "error.html",
            page_context(
                session,
                role=current_role,
                title="محصول پیدا نشد",
                message=f"محصولی با شناسهٔ {product_id} در کاتالوگ نیست.",
            ),
            status_code=404,
        )

    selected = _selected_color(product, color)
    return templates.TemplateResponse(
        request,
        "product_detail.html",
        page_context(
            session,
            role=current_role,
            phase="idle",
            product=product,
            selected_color=selected,
            selected_color_key=selected.get("key") if selected else None,
        ),
    )
