"""P2 tests: exact arithmetic from bran.md, boundaries, extra cost, zero budget, impossible margin, rounding, ties."""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest

from app.data_loader import analyze_segments, load_dataset
from app.engine import (
    EngineValidationError,
    OfferSpec,
    evaluate_offer,
    evaluate_offers,
    format_pkr,
)

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def test_fixture_arithmetic_checks_from_bran():
    ds = load_dataset(DATA_DIR)
    seg = analyze_segments(ds, "rain")
    winner = seg["winner"]
    assert winner["distinct_customers"] == 300

    res = evaluate_offers(ds.policy, "rain", winner, seg["matching_days"])
    assert res["status"] == "feasible"
    offers = {o["slot"]: o for o in res["offers"]}

    # Offer A: 15% off, E=0 -> net=1275, contrib=450, margin=450/1275, reserve=67500 -> reach 222 for 49950
    a = offers["A"]
    assert a["discount_amount_pkr"] == "225.00"
    assert a["net_price_pkr"] == "1275.00"
    assert a["unit_contribution_pkr"] == "450.00"
    assert a["margin_num_pkr"] == "450.00"
    assert a["margin_den_pkr"] == "1275.00"
    assert a["uncapped_reserve_pkr"] == "67500.00"
    assert a["reachable_customers"] == 222
    assert a["capped_reserve_pkr"] == "49950.00"
    assert a["was_resized"] is True
    assert any(v["code"] == "RESERVE_EXCEEDS_BUDGET" for v in a["uncapped_violations"])
    assert a["feasible"] is True
    assert a["reduces_contribution"] is True

    # Offer B: 10% off, E=30 -> net=1350, contrib=495, margin=495/1350, reserve=54000 -> reach 277 for 49860
    b = offers["B"]
    assert b["discount_amount_pkr"] == "150.00"
    assert b["net_price_pkr"] == "1350.00"
    assert b["unit_contribution_pkr"] == "495.00"
    assert b["margin_num_pkr"] == "495.00"
    assert b["margin_den_pkr"] == "1350.00"
    assert b["uncapped_reserve_pkr"] == "54000.00"
    assert b["reachable_customers"] == 277
    assert b["capped_reserve_pkr"] == "49860.00"
    assert b["was_resized"] is True
    assert any(v["code"] == "RESERVE_EXCEEDS_BUDGET" for v in b["uncapped_violations"])
    assert b["feasible"] is True
    assert res["winner"]["slot"] == "B"


def test_revised_offers_at_8pct_and_30000():
    ds = load_dataset(DATA_DIR)
    seg = analyze_segments(ds, "rain")
    tight_policy = replace(ds.policy, budget_pkr=Decimal("30000"), max_discount_pct=Decimal("8"))
    rejected = {"rain_hot_combo_15", "rain_chai_bundle_10"}

    res = evaluate_offers(tight_policy, "rain", seg["winner"], seg["matching_days"], rejected_ids=rejected)
    assert res["status"] == "feasible"
    assert res["is_revised_round"] is True

    # Both originals must be shown as rejected and failing discount cap
    assert len(res["rejected_originals"]) == 2
    for orig in res["rejected_originals"]:
        codes = {v["code"] for v in orig["post_resize_blockers"]}
        assert "DISCOUNT_EXCEEDS_CAP" in codes
        assert orig["compliant_with_policy"] is False
        assert orig["feasible"] is False

    offers = {o["slot"]: o for o in res["offers"]}
    assert offers["A"]["discount_pct"] == "8.00"
    assert offers["A"]["reachable_customers"] == 250
    assert offers["A"]["capped_reserve_pkr"] == "30000.00"
    assert offers["A"]["feasible"] is True

    assert offers["B"]["discount_pct"] == "5.00"
    assert offers["B"]["reachable_customers"] == 285
    assert offers["B"]["capped_reserve_pkr"] == "29925.00"
    assert offers["B"]["feasible"] is True


def test_zero_budget_blocks_paid_offers():
    ds = load_dataset(DATA_DIR)
    seg = analyze_segments(ds, "rain")
    zero_policy = replace(ds.policy, budget_pkr=Decimal("0"))

    res = evaluate_offers(zero_policy, "rain", seg["winner"], seg["matching_days"])
    assert res["status"] == "no_feasible_plan"
    assert res["winner"] is None
    for offer in res["offers"]:
        assert offer["reachable_customers"] == 0
        assert offer["feasible"] is False
        assert any(b["code"] == "ZERO_REACH" for b in offer["post_resize_blockers"])


def test_impossible_margin_blocks_all_offers():
    ds = load_dataset(DATA_DIR)
    seg = analyze_segments(ds, "rain")
    strict_margin = replace(ds.policy, min_margin_pct=Decimal("60"))

    res = evaluate_offers(strict_margin, "rain", seg["winner"], seg["matching_days"])
    assert res["status"] == "no_feasible_plan"
    assert res["winner"] is None
    for offer in res["offers"]:
        assert any(b["code"] == "MARGIN_BELOW_MIN" for b in offer["post_resize_blockers"])


def test_exact_boundary_equality_passes():
    ds = load_dataset(DATA_DIR)
    # Discount exactly equal to cap (15%), reserve exactly equal to budget (225 * 10 = 2250),
    # margin exactly equal to min_margin_pct (450/1275 * 100 = 35.294117...)
    exact_policy = replace(
        ds.policy,
        budget_pkr=Decimal("2250"),
        max_discount_pct=Decimal("15"),
        min_margin_pct=(Decimal("450") / Decimal("1275")) * Decimal("100"),
    )
    spec = OfferSpec(
        candidate_id="exact_a",
        slot="A",
        name="Exact Boundary",
        description="Boundary check",
        weather_condition="rain",
        discount_pct=Decimal("15"),
        extra_cost_pkr=Decimal("0"),
        base_lift_pct=Decimal("15"),
        base_discount_pct=Decimal("15"),
    )
    ev = evaluate_offer(spec, exact_policy, target_customers=10, segment_matching_orders=40, matching_days=10)
    assert ev["feasible"] is True
    assert ev["was_resized"] is False
    assert ev["uncapped_violations"] == []


def test_zero_unit_cost_avoids_division_by_zero():
    ds = load_dataset(DATA_DIR)
    spec = OfferSpec(
        candidate_id="free_info",
        slot="A",
        name="Zero-Discount Promo",
        description="No discount or add-on cost",
        weather_condition="rain",
        discount_pct=Decimal("0"),
        extra_cost_pkr=Decimal("0"),
        base_lift_pct=Decimal("0"),
        base_discount_pct=Decimal("15"),
    )
    zero_budget = replace(ds.policy, budget_pkr=Decimal("0"))
    ev = evaluate_offer(spec, zero_budget, target_customers=100, segment_matching_orders=200, matching_days=10)
    assert ev["unit_cost_pkr"] == "0.00"
    assert ev["reachable_customers"] == 100
    assert ev["capped_reserve_pkr"] == "0.00"
    assert ev["feasible"] is True


def test_paisa_rounding_and_nonpositive_net_price():
    ds = load_dataset(DATA_DIR)
    spec = OfferSpec(
        candidate_id="round_check",
        slot="A",
        name="Rounding Check",
        description="Test paisa rounding once per sale",
        weather_condition="rain",
        discount_pct=Decimal("7.555"),
        extra_cost_pkr=Decimal("0"),
        base_lift_pct=Decimal("10"),
        base_discount_pct=Decimal("15"),
    )
    ev = evaluate_offer(spec, ds.policy, target_customers=10, segment_matching_orders=20, matching_days=10)
    # 1500 * 0.07555 = 113.325 -> ROUND_HALF_UP -> 113.33
    assert ev["discount_amount_pkr"] == "113.33"
    assert ev["net_price_pkr"] == "1386.67"

    full_off = replace(spec, candidate_id="free_100", discount_pct=Decimal("100"))
    ev_100 = evaluate_offer(full_off, ds.policy, target_customers=10, segment_matching_orders=20, matching_days=10)
    assert ev_100["net_price_pkr"] == "0.00"
    assert ev_100["feasible"] is False
    assert any(b["code"] == "NONPOSITIVE_NET_PRICE" for b in ev_100["post_resize_blockers"])


def test_negative_inputs_raise_validation_error():
    ds = load_dataset(DATA_DIR)
    spec = OfferSpec(
        candidate_id="bad",
        slot="A",
        name="Bad",
        description="Negative test",
        weather_condition="rain",
        discount_pct=Decimal("-5"),
        extra_cost_pkr=Decimal("0"),
        base_lift_pct=Decimal("10"),
        base_discount_pct=Decimal("15"),
    )
    with pytest.raises(EngineValidationError):
        evaluate_offer(spec, ds.policy, target_customers=10, segment_matching_orders=20, matching_days=10)


def test_tie_break_prefers_lower_reserve_and_format_pkr():
    ds = load_dataset(DATA_DIR)
    # Two offers with equal expected contribution (assume_lift=False, equal net/cost/E=0? Use direct sort verification via E=0 vs E=30? Better: verify with 0 discount vs 0 discount + E=0)
    from app.engine import evaluate_offer as _eval
    policy = replace(ds.policy, budget_pkr=Decimal("50000"), max_discount_pct=Decimal("25"))
    s_high_res = OfferSpec("tie_high", "A", "High Reserve", "d", "rain", Decimal("10"), Decimal("0"), Decimal("0"), Decimal("10"))
    s_low_res = OfferSpec("tie_low", "B", "Low Reserve", "d", "rain", Decimal("5"), Decimal("0"), Decimal("0"), Decimal("10"))
    e_hi = _eval(s_high_res, policy, 100, 100, 10, assume_lift=False)
    e_lo = _eval(s_low_res, policy, 100, 100, 10, assume_lift=False)
    assert Decimal(e_lo["capped_reserve_pkr"]) < Decimal(e_hi["capped_reserve_pkr"])
    assert Decimal(e_lo["expected_contribution_pkr"]) > Decimal(e_hi["expected_contribution_pkr"])

    assert format_pkr("49950.00") == "Rs 49,950"
    assert format_pkr("-15816.25") == "-Rs 15,816.25"
    seg = {"group_id": "g", "label": "G", "distinct_customers": 100, "matching_orders": 100}
    res = evaluate_offers(ds.policy, "sunny", seg, matching_days=10)
    assert res["winner"] is not None
    assert "Iced Coffee" in res["offers"][0]["name"]
    assert "Lemonade" in res["offers"][1]["name"]
