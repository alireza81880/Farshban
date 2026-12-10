"""مدل‌های دادهٔ فرش‌بان (SQLModel).

همهٔ مدل‌های snapshot فیلدهای منبع را دارند: ``source_system``، ``imported_at`` و
``validation_status``. این دو فیلد اول همان ``source``/``time`` در architecture.md هستند.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Column, UniqueConstraint
from sqlmodel import Field, SQLModel


class SourceFields(SQLModel):
    """فیلدهای مشترک منبع و اعتبارسنجی برای همهٔ snapshotها."""

    source_system: str = Field(index=True)
    imported_at: datetime
    validation_status: str = Field(default="valid", index=True)


class SourceRecord(SQLModel, table=True):
    """یک رکورد مبدأ که از منبع خارجی خوانده شده؛ برای پنل همگام‌سازی."""

    __tablename__ = "source_record"
    __table_args__ = (
        UniqueConstraint(
            "source_system",
            "source_record_type",
            "source_record_id",
            name="uq_source_record",
        ),
    )

    id: int | None = Field(default=None, primary_key=True)
    source_system: str = Field(index=True)
    source_record_type: str
    source_record_id: str
    imported_at: datetime
    source_updated_at: datetime | None = None
    validation_status: str = "valid"


class OrderSnapshot(SourceFields, table=True):
    __tablename__ = "order_snapshot"

    id: int | None = Field(default=None, primary_key=True)
    source_order_id: str = Field(index=True, unique=True)
    customer_ref_masked: str
    status: str = Field(default="registered", index=True)
    requested_date: str | None = None
    current_promised_date: str | None = None
    snapshot_time: datetime


class Product(SourceFields, table=True):
    """محصول کاتالوگ کارخانه؛ عکس، مشخصات و رنگ‌های قابل انتخاب."""

    __tablename__ = "product"

    id: int | None = Field(default=None, primary_key=True)
    code: str = Field(index=True, unique=True)
    name: str
    image: str
    weave: str = "ماشینی"
    shape: str = "مستطیل"
    color_count: int = 0
    badge_sale: bool = False
    badge_new: bool = False
    density: int = 1200
    sizes: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    colors: list[dict] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))

    @property
    def product_ref(self) -> str:
        return f"P-{self.code}"


class OrderItem(SourceFields, table=True):
    __tablename__ = "order_item"

    id: int | None = Field(default=None, primary_key=True)
    order_ref: str = Field(index=True)
    design_ref: str
    product_ref: str | None = Field(default=None, index=True)
    color: str = Field(index=True)
    size: str
    density: int
    qty: int


class RequirementSnapshot(SourceFields, table=True):
    __tablename__ = "requirement_snapshot"

    id: int | None = Field(default=None, primary_key=True)
    order_ref: str = Field(index=True, unique=True)
    yarn_kg_by_color: dict[str, float] = Field(
        default_factory=dict,
        sa_column=Column(JSON, nullable=False),
    )
    weave_hours_per_piece: float


class MaterialSnapshot(SourceFields, table=True):
    __tablename__ = "material_snapshot"

    id: int | None = Field(default=None, primary_key=True)
    material_ref: str = Field(index=True, unique=True)
    color: str = Field(index=True)
    on_hand: float
    reserved: float = 0.0
    blocked: float = 0.0
    inbound: float = 0.0
    expected_arrival: str | None = None


class CapacitySnapshot(SourceFields, table=True):
    __tablename__ = "capacity_snapshot"

    id: int | None = Field(default=None, primary_key=True)
    machine_ref: str = Field(index=True, unique=True)
    compatible: bool = True
    shift_calendar: str = "2shift"
    planned_load_hours: float
    available_hours_per_day: float
    alt_machine_ref: str | None = None
    alt_compatible: bool = False
    alt_available: float = 0.0


class SupplyQuote(SourceFields, table=True):
    __tablename__ = "supply_quote"
    __table_args__ = (UniqueConstraint("order_ref", "color", name="uq_supply_quote"),)

    id: int | None = Field(default=None, primary_key=True)
    order_ref: str = Field(default="*", index=True)
    color: str = Field(index=True)
    lead_days: int = 0
    eta: str | None = None
    entered_by: str = "demo"
    # «حدودی» با بازهٔ lead و «دقیق» با یک تاریخ/lead؛ برای سازگاری پیش‌فرض exact.
    kind: str = Field(default="exact", index=True)
    lead_min: int | None = None
    lead_max: int | None = None


class LabDraft(SQLModel, table=True):
    """پیش‌نویس آزمایشگاه سناریو؛ فقط در حالت دمو و برای حفظ state بین نقش‌ها."""

    __tablename__ = "lab_draft"

    id: int | None = Field(default=None, primary_key=True)
    order_ref: str = Field(index=True, unique=True)
    payload: dict = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    source_system: str = "lab-demo"
    imported_at: datetime
    validation_status: str = "valid"
    updated_at: datetime


class PromiseScenario(SQLModel, table=True):
    """سناریوی محاسبه‌شده؛ ``scenario_type`` همان ``type`` در architecture.md است."""

    __tablename__ = "promise_scenario"

    id: int | None = Field(default=None, primary_key=True)
    order_ref: str = Field(index=True)
    scenario_type: str = Field(index=True)  # A | B | C
    assumptions: str = ""
    material_constraint: str | None = None
    capacity_constraint: str | None = None
    suggested_date: str | None = None
    explanation: str = ""
    bottleneck: str = "material"
    created_at: datetime


class ApprovalDecision(SQLModel, table=True):
    __tablename__ = "approval_decision"

    id: int | None = Field(default=None, primary_key=True)
    scenario_ref: str = Field(index=True)
    approver_role: str
    decision: str = Field(index=True)  # approved | routed | revoked
    note: str | None = None
    approved_promise_date: str | None = None
    timestamp: datetime


class ScenarioFeedback(SQLModel, table=True):
    """بازخورد کاربر به یک سناریوی پیشنهادی؛ حلقهٔ یادگیری دمو."""

    __tablename__ = "scenario_feedback"

    id: int | None = Field(default=None, primary_key=True)
    order_ref: str = Field(index=True)
    scenario_type: str = Field(index=True)
    vote: str = Field(index=True)  # helpful | not_helpful
    note: str | None = None
    actor_role: str
    created_at: datetime


class AuditLog(SQLModel, table=True):
    __tablename__ = "audit_log"

    id: int | None = Field(default=None, primary_key=True)
    order_ref: str = Field(index=True)
    actor_role: str
    action: str = Field(index=True)
    reason: str | None = None
    data_refs: str | None = None
    timestamp: datetime


class AppSetting(SQLModel, table=True):
    """یک مقدار قابل‌ویرایش فرمول‌ها؛ مقدار به‌صورت JSON ذخیره می‌شود."""

    __tablename__ = "app_setting"

    id: int | None = Field(default=None, primary_key=True)
    key: str = Field(index=True, unique=True)
    value: str
    updated_at: datetime

