"""اتصال دمو: خواندن seed/*.json و نوشتن snapshotها با برچسب منبع و زمان."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlmodel import Session, select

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

SEED_FILES: dict[str, str] = {
    "order": "order.json",
    "requirement": "requirement.json",
    "material": "material.json",
    "capacity": "capacity.json",
    "supply": "supply.json",
    "product": "products.json",
}

DEFAULT_SEED_DIR = Path(__file__).resolve().parents[2] / "seed"


@dataclass(frozen=True)
class SyncSummary:
    imported_at: datetime
    systems: tuple[str, ...]


class DemoConnector:
    """منبع دمو روی فایل‌های seed؛ برچسب همهٔ رکوردها «نمونه نمایشی» است."""

    name = "demo"

    def __init__(self, seed_dir: Path | None = None) -> None:
        self.seed_dir = seed_dir or Path(os.getenv("SEED_DIR", DEFAULT_SEED_DIR))

    def read(self, dataset: str) -> dict[str, Any]:
        filename = SEED_FILES[dataset]
        path = self.seed_dir / filename
        with path.open(encoding="utf-8") as handle:
            data = json.load(handle)
        if not isinstance(data, dict):
            raise ValueError(f"دیتاست {filename} باید یک آبجکت JSON باشد.")
        return data

    def import_all(self, session: Session) -> SyncSummary:
        now = datetime.now()
        systems: set[str] = set()

        systems.add(self._import_order(session, now))
        systems.add(self._import_requirement(session, now))
        systems.update(self._import_materials(session, now))
        systems.add(self._import_capacity(session, now))
        systems.add(self._import_supply(session, now))
        systems.add(self._import_products(session, now))

        session.commit()
        return SyncSummary(imported_at=now, systems=tuple(sorted(systems)))

    # ---------- دیتاست‌ها ----------
    def _import_order(self, session: Session, now: datetime) -> str:
        data = self.read("order")
        system = "boria-demo"
        ref = data["source_order_id"]

        order = session.exec(
            select(OrderSnapshot).where(OrderSnapshot.source_order_id == ref)
        ).first()
        if order is None:
            order = OrderSnapshot(
                source_order_id=ref,
                customer_ref_masked=data.get("customer_ref_masked", "CUST-***"),
                status=data.get("status", "registered"),
                requested_date=data.get("requested_date"),
                current_promised_date=None,
                snapshot_time=now,
                source_system=system,
                imported_at=now,
                validation_status="valid",
            )
        else:
            # وضعیت گردش‌کار (تأیید/ارجاع) با sync منبع بازنویسی نمی‌شود.
            order.customer_ref_masked = data.get("customer_ref_masked", order.customer_ref_masked)
            order.requested_date = data.get("requested_date", order.requested_date)
            order.snapshot_time = now
            order.source_system = system
            order.imported_at = now
            order.validation_status = "valid"
        session.add(order)

        for item in session.exec(
            select(OrderItem).where(OrderItem.order_ref == ref)
        ).all():
            session.delete(item)
        for row in data.get("items", []):
            session.add(
                OrderItem(
                    order_ref=ref,
                    design_ref=row["design_ref"],
                    color=row["color"],
                    size=row["size"],
                    density=int(row["density"]),
                    qty=int(row["qty"]),
                    source_system=system,
                    imported_at=now,
                    validation_status="valid",
                )
            )

        self._touch_source(session, now, system, "order", ref)
        return system

    def _import_requirement(self, session: Session, now: datetime) -> str:
        data = self.read("requirement")
        system = data.get("source", "boria-demo")
        ref = data["order_ref"]

        requirement = session.exec(
            select(RequirementSnapshot).where(RequirementSnapshot.order_ref == ref)
        ).first()
        if requirement is None:
            requirement = RequirementSnapshot(
                order_ref=ref,
                yarn_kg_by_color={},
                weave_hours_per_piece=0.0,
                source_system=system,
                imported_at=now,
                validation_status="valid",
            )
        requirement.yarn_kg_by_color = {
            color: float(kg) for color, kg in data["yarn_kg_per_piece"].items()
        }
        requirement.weave_hours_per_piece = float(data["weave_hours_per_piece"])
        requirement.source_system = system
        requirement.imported_at = now
        requirement.validation_status = "valid"
        session.add(requirement)

        self._touch_source(session, now, system, "requirement", ref)
        return system

    def _import_materials(self, session: Session, now: datetime) -> set[str]:
        data = self.read("material")
        system = data.get("source", "warehouse-demo")
        systems: set[str] = set()

        for color, row in data.items():
            if color == "source" or not isinstance(row, dict):
                continue
            material_ref = f"YRN-{color.upper()}"
            material = session.exec(
                select(MaterialSnapshot).where(MaterialSnapshot.material_ref == material_ref)
            ).first()
            if material is None:
                material = MaterialSnapshot(
                    material_ref=material_ref,
                    color=color,
                    on_hand=0.0,
                    source_system=system,
                    imported_at=now,
                    validation_status="valid",
                )
            material.color = color
            material.on_hand = float(row.get("on_hand", 0))
            material.reserved = float(row.get("reserved", 0))
            material.blocked = float(row.get("blocked", 0))
            material.inbound = float(row.get("inbound", 0))
            material.expected_arrival = row.get("expected_arrival")
            material.source_system = system
            material.imported_at = now
            material.validation_status = "valid"
            session.add(material)
            self._touch_source(session, now, system, "material", material_ref)
            systems.add(system)

        return systems

    def _import_capacity(self, session: Session, now: datetime) -> str:
        data = self.read("capacity")
        system = data.get("source", "boria-demo")
        machine_ref = data["machine_ref"]

        capacity = session.exec(
            select(CapacitySnapshot).where(CapacitySnapshot.machine_ref == machine_ref)
        ).first()
        if capacity is None:
            capacity = CapacitySnapshot(
                machine_ref=machine_ref,
                planned_load_hours=0.0,
                available_hours_per_day=0.0,
                source_system=system,
                imported_at=now,
                validation_status="valid",
            )
        capacity.compatible = bool(data.get("compatible", True))
        capacity.shift_calendar = data.get("shift_calendar", "2shift")
        capacity.planned_load_hours = float(data.get("planned_load_hours", 0))
        capacity.available_hours_per_day = float(data.get("available_hours_per_day", 0))
        capacity.alt_machine_ref = data.get("alt_machine_ref")
        capacity.alt_compatible = bool(data.get("alt_compatible", False))
        capacity.alt_available = float(data.get("alt_available_hours_per_day", 0))
        capacity.source_system = system
        capacity.imported_at = now
        capacity.validation_status = "valid"
        session.add(capacity)

        self._touch_source(session, now, system, "capacity", machine_ref)
        return system

    def _import_supply(self, session: Session, now: datetime) -> str:
        data = self.read("supply")
        system = data.get("source", "commercial-demo")

        for color, row in data.items():
            if color == "source" or not isinstance(row, dict):
                continue
            quote = session.exec(
                select(SupplyQuote).where(
                    SupplyQuote.order_ref == "*", SupplyQuote.color == color
                )
            ).first()
            if quote is None:
                quote = SupplyQuote(
                    order_ref="*",
                    color=color,
                    lead_days=0,
                    source_system=system,
                    imported_at=now,
                    validation_status="valid",
                )
            quote.lead_days = int(row.get("lead_days", 0))
            quote.eta = row.get("eta")
            quote.entered_by = "demo"
            quote.source_system = system
            quote.imported_at = now
            quote.validation_status = "valid"
            session.add(quote)
            self._touch_source(session, now, system, "supply_quote", color)

        return system

    # ---------- منبع ----------
    def _import_products(self, session: Session, now: datetime) -> str:
        data = self.read("product")
        system = data.get("source", "catalog-demo")

        for row in data.get("items", []):
            product = session.exec(
                select(Product).where(Product.code == str(row["code"]))
            ).first()
            if product is None:
                product = Product(
                    code=str(row["code"]),
                    name=row["name"],
                    image=row["image"],
                    source_system=system,
                    imported_at=now,
                    validation_status="valid",
                )
            product.name = row["name"]
            product.image = row["image"]
            product.weave = row.get("weave", "ماشینی")
            product.shape = row.get("shape", "مستطیل")
            product.color_count = int(row.get("color_count", len(row.get("colors", []))))
            product.badge_sale = bool(row.get("badge_sale", False))
            product.badge_new = bool(row.get("badge_new", False))
            product.density = int(row.get("density", 1200))
            product.sizes = [str(size) for size in row.get("sizes", [])]
            product.colors = list(row.get("colors", []))
            product.source_system = system
            product.imported_at = now
            product.validation_status = "valid"
            session.add(product)
            self._touch_source(session, now, system, "product", str(row["code"]))

        return system

    def _touch_source(
        self,
        session: Session,
        now: datetime,
        system: str,
        record_type: str,
        record_id: str,
    ) -> None:
        record = session.exec(
            select(SourceRecord).where(
                SourceRecord.source_system == system,
                SourceRecord.source_record_type == record_type,
                SourceRecord.source_record_id == record_id,
            )
        ).first()
        if record is None:
            record = SourceRecord(
                source_system=system,
                source_record_type=record_type,
                source_record_id=record_id,
                imported_at=now,
                validation_status="valid",
            )
        else:
            record.imported_at = now
            record.validation_status = "valid"
        session.add(record)
