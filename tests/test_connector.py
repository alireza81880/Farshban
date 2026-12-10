"""تست‌های connector دمو و stub زنده."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from farshban.config import get_settings
from farshban.connectors.demo import DemoConnector
from farshban.connectors.live import LiveConnector
from farshban.db import get_engine
from farshban.models import (
    CapacitySnapshot,
    MaterialSnapshot,
    OrderItem,
    OrderSnapshot,
    Product,
    RequirementSnapshot,
    SourceRecord,
    SupplyQuote,
)

MODELS = (
    OrderSnapshot,
    OrderItem,
    RequirementSnapshot,
    MaterialSnapshot,
    CapacitySnapshot,
    SupplyQuote,
    Product,
    SourceRecord,
)


def _counts(session: Session) -> dict[str, int]:
    return {model.__name__: len(session.exec(select(model)).all()) for model in MODELS}


def test_demo_import_populates_snapshots(client: TestClient):
    with Session(get_engine()) as session:
        order = session.exec(select(OrderSnapshot)).one()
        assert order.source_order_id == "ORD-1405-012"
        assert order.requested_date == "1405-09-20"
        assert order.source_system == "boria-demo"
        assert order.imported_at is not None
        assert order.validation_status == "valid"

        items = session.exec(select(OrderItem)).all()
        assert len(items) == 2

        materials = session.exec(select(MaterialSnapshot)).all()
        assert {row.source_system for row in materials} == {"warehouse-demo"}
        sermei = next(row for row in materials if row.color == "sermei")
        assert sermei.expected_arrival == "1405-09-25"

        capacity = session.exec(select(CapacitySnapshot)).one()
        assert capacity.machine_ref == "M03"
        assert capacity.alt_machine_ref == "M07"

        quote = session.exec(select(SupplyQuote)).one()
        assert quote.color == "sermei"
        assert quote.eta == "1405-09-25"

        records = session.exec(select(SourceRecord)).all()
        assert len(records) == 8
        assert all(r.source_system and r.imported_at and r.validation_status for r in records)

        products = session.exec(select(Product)).all()
        assert {row.code for row in products} == {"12517", "12518"}
        assert all(row.colors and row.sizes for row in products)


def test_demo_import_is_idempotent(client: TestClient):
    with Session(get_engine()) as session:
        before = _counts(session)
        DemoConnector().import_all(session)
        DemoConnector().import_all(session)
        after = _counts(session)
    assert before == after


def test_live_connector_is_gated(monkeypatch):
    monkeypatch.delenv("LIVE_ENABLED", raising=False)
    get_settings.cache_clear()
    with pytest.raises(PermissionError):
        LiveConnector().read("order")

    monkeypatch.setenv("LIVE_ENABLED", "true")
    get_settings.cache_clear()
    with pytest.raises(NotImplementedError):
        LiveConnector().read("order")

    get_settings.cache_clear()
