"""تست‌های قطعی موتور موعد: کسری، گلوگاه و تاریخ پیشنهادی."""

from __future__ import annotations

import pytest

from farshban.engine.promise import (
    CAPACITY,
    MATERIAL,
    CapacityInfo,
    ColorLine,
    MaterialInfo,
    RequirementInfo,
    SupplyInfo,
    compute_promise,
)


def demo_inputs(**overrides):
    values = {
        "lines": [ColorLine("sermei", 20), ColorLine("cream", 20)],
        "requirement": RequirementInfo(
            yarn_kg_by_color={"sermei": 9.0, "cream": 7.5},
            weave_hours_per_piece=6.5,
        ),
        "materials": [
            MaterialInfo(
                color="sermei",
                on_hand=120,
                reserved=30,
                blocked=0,
                inbound=100,
                expected_arrival="1405-09-25",
            ),
            MaterialInfo(color="cream", on_hand=200),
        ],
        "capacity": CapacityInfo(
            machine_ref="M03",
            planned_load_hours=40,
            available_hours_per_day=16,
        ),
        "supplies": [SupplyInfo(color="sermei", lead_days=7, eta="1405-09-25")],
        "today": "1405-09-18",
        "post_process_days": 2,
    }
    values.update(overrides)
    return values


def test_shortage_of_sermei_is_90_kg():
    result = compute_promise(**demo_inputs())
    assert result.shortage_by_color["sermei"] == pytest.approx(90)
    assert result.shortage_by_color["cream"] == pytest.approx(0)


def test_material_bottleneck_and_promised_date():
    result = compute_promise(**demo_inputs())
    assert result.bottleneck == MATERIAL
    assert result.material_ready_date == "1405-09-25"
    assert result.machine_free_date == "1405-09-21"
    assert result.weave_hours == pytest.approx(260)
    assert result.weave_days == 17
    assert result.promised_date == "1405-10-14"


def test_inbound_counts_only_when_arrived():
    arrived = demo_inputs(
        materials=[
            MaterialInfo(
                color="sermei",
                on_hand=120,
                reserved=30,
                inbound=100,
                expected_arrival="1405-09-17",
            ),
            MaterialInfo(color="cream", on_hand=200),
        ]
    )
    result = compute_promise(**arrived)
    assert result.shortage_by_color["sermei"] == pytest.approx(0)
    assert result.bottleneck == CAPACITY
    assert result.promised_date == "1405-10-10"


def test_missing_supply_info_blocks_promise():
    result = compute_promise(**demo_inputs(supplies=[]))
    assert result.feasibility == "awaiting_supply"
    assert result.promised_date is None
    assert result.bottleneck == MATERIAL
    assert any("زمان تأمین اعلام نشده" in reason for reason in result.reasons)


def test_capacity_bottleneck_for_small_order():
    result = compute_promise(**demo_inputs(lines=[ColorLine("sermei", 2)]))
    assert result.bottleneck == CAPACITY
    assert result.weave_days == 1
    assert result.promised_date == "1405-09-24"


def test_promise_is_worded_as_proposal_not_commitment():
    result = compute_promise(**demo_inputs())
    assert any("نه تعهد" in reason for reason in result.reasons)


def test_invalid_capacity_rejected():
    with pytest.raises(ValueError):
        compute_promise(
            **demo_inputs(
                capacity=CapacityInfo(
                    machine_ref="M03",
                    planned_load_hours=40,
                    available_hours_per_day=0,
                )
            )
        )
