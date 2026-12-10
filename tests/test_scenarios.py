"""تست‌های سناریوهای A/B/C و شفافیت فرضیات."""

from __future__ import annotations

from farshban.engine.promise import (
    CapacityInfo,
    ColorLine,
    MaterialInfo,
    RequirementInfo,
    SupplyInfo,
    compute_promise,
)
import farshban.engine.scenarios as scenario_engine
from farshban.engine.scenarios import A, B, C, build_scenarios


def _inputs(**overrides):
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
                inbound=100,
                expected_arrival="1405-09-25",
            ),
            MaterialInfo(color="cream", on_hand=200),
        ],
        "capacity": CapacityInfo(
            machine_ref="M03",
            planned_load_hours=40,
            available_hours_per_day=16,
            alt_machine_ref="M07",
            alt_compatible=True,
            alt_available=8,
        ),
        "supplies": [SupplyInfo(color="sermei", lead_days=7, eta="1405-09-25")],
        "today": "1405-09-18",
        "post_process_days": 2,
        "allow_split": True,
    }
    values.update(overrides)
    return values


def _scenarios(**overrides):
    inputs = _inputs(**overrides)
    base = compute_promise(
        lines=inputs["lines"],
        requirement=inputs["requirement"],
        materials=inputs["materials"],
        capacity=inputs["capacity"],
        supplies=inputs["supplies"],
        today=inputs["today"],
        post_process_days=inputs["post_process_days"],
    )
    rows = build_scenarios(base=base, **inputs)
    return base, {row.scenario_type: row for row in rows}


def test_scenario_cache_is_order_scoped_and_returns_independent_values(monkeypatch):
    inputs = _inputs()
    base, _ = _scenarios()
    calls = 0
    original = scenario_engine.compute_promise

    def counted_compute_promise(**kwargs):
        nonlocal calls
        calls += 1
        return original(**kwargs)

    monkeypatch.setattr(scenario_engine, "compute_promise", counted_compute_promise)
    first = build_scenarios(base=base, **inputs, cache_key="cache-test-order-1")
    calls_after_miss = calls
    first[0].assumptions.append("تغییر نباید در کش بماند")
    second = build_scenarios(base=base, **inputs, cache_key="cache-test-order-1")

    assert calls_after_miss > 0
    assert calls == calls_after_miss
    assert "تغییر نباید در کش بماند" not in second[0].assumptions

    build_scenarios(base=base, **inputs, cache_key="cache-test-order-2")
    assert calls > calls_after_miss


def test_three_scenarios_are_always_returned_in_order():
    base, by_type = _scenarios()
    assert list(by_type) == [A, B, C]
    assert by_type[A].allowed
    assert by_type[A].suggested_date == base.promised_date == "1405-10-14"
    assert by_type[A].material_constraint == "1405-09-25"
    assert by_type[A].capacity_constraint is None


def test_scenarios_explain_and_disclaim_commitment():
    _, by_type = _scenarios()
    assert by_type[A].explanation
    assert any("نه تعهد" in item for item in by_type[A].assumptions)
    assert by_type[A].title.startswith("A")


def test_split_scenario_starts_with_ready_color():
    _, by_type = _scenarios()
    scenario = by_type[B]
    assert scenario.allowed
    # بخش آماده (کرم) فقط با ظرفیت ماشین از 1405-09-21 شروع می‌شود: 9 روز بافت + 2 روز تکمیل
    assert scenario.suggested_date == "1405-10-02"
    assert "تاریخ نمایش‌داده‌شده موعد بخش اول" in scenario.explanation


def test_split_scenario_disabled_by_policy():
    _, by_type = _scenarios(allow_split=False)
    assert not by_type[B].allowed
    assert "ALLOW_SPLIT=false" in (by_type[B].reason or "")


def test_alt_machine_scenario_uses_alt_capacity():
    _, by_type = _scenarios()
    scenario = by_type[C]
    assert scenario.allowed
    assert scenario.suggested_date == "1405-10-30"
    assert "M07" in scenario.explanation


def test_alt_machine_scenario_disabled_when_incompatible():
    capacity = CapacityInfo(
        machine_ref="M03",
        planned_load_hours=40,
        available_hours_per_day=16,
        alt_machine_ref="M07",
        alt_compatible=False,
        alt_available=8,
    )
    _, by_type = _scenarios(capacity=capacity)
    assert not by_type[C].allowed
    assert by_type[C].suggested_date is None
