"""Pure Decimal/paisa decision engine for Weather-Triggered Campaign offers (P2)."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_DOWN, ROUND_HALF_UP
from typing import Any

from app.data_loader import MerchantPolicy

PAISA = Decimal("0.01")
FOUR_DP = Decimal("0.0001")
HUNDRED = Decimal("100")


class EngineValidationError(ValueError):
    """Raised when decision-engine inputs are invalid."""


@dataclass(frozen=True)
class OfferSpec:
    candidate_id: str
    slot: str  # "A" or "B"
    name: str
    description: str
    weather_condition: str
    discount_pct: Decimal
    extra_cost_pkr: Decimal
    base_lift_pct: Decimal
    base_discount_pct: Decimal
    is_revision: bool = False
    replaces_id: str | None = None


def _to_dec(value: Any, field: str) -> Decimal:
    if isinstance(value, bool) or value is None or value == "":
        raise EngineValidationError(f"Invalid numeric value for {field}: {value!r}")
    try:
        d = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise EngineValidationError(f"Invalid numeric value for {field}: {value!r}") from exc
    if not d.is_finite():
        raise EngineValidationError(f"Non-finite numeric value for {field}: {value!r}")
    return d


def round_paisa(value: Decimal) -> Decimal:
    """Round once to integer paisa (2 decimal places, half-up)."""
    return value.quantize(PAISA, rounding=ROUND_HALF_UP)


def format_pkr(value: Decimal | str | int | float) -> str:
    """Format PKR cleanly for merchant display."""
    d = round_paisa(_to_dec(value, "pkr"))
    sign = "-" if d < 0 else ""
    d_abs = abs(d)
    if d_abs == d_abs.to_integral_value():
        return f"{sign}Rs {int(d_abs):,}"
    return f"{sign}Rs {d_abs:,.2f}"


def _short_hash(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:8]


def _menu_templates(weather_condition: str, extra_cost_b: Decimal) -> dict[str, dict[str, Any]]:
    cond = weather_condition.strip().lower()
    if cond == "sunny":
        return {
            "A": {
                "prefix": "sunny_iced_coffee",
                "name": "Iced Coffee Combo",
                "description": "Chilled iced coffee combo for sunny-day buyers.",
                "orig_discount": Decimal("15"),
                "extra_cost": Decimal("0"),
                "base_lift_pct": Decimal("15"),
                "base_discount_pct": Decimal("15"),
            },
            "B": {
                "prefix": "sunny_lemonade_bundle",
                "name": "Lemonade Bundle + Add-on",
                "description": "Lemonade bundle with a light snack add-on (extra item cost included).",
                "orig_discount": Decimal("10"),
                "extra_cost": extra_cost_b,
                "base_lift_pct": Decimal("10"),
                "base_discount_pct": Decimal("10"),
            },
        }
    return {
        "A": {
            "prefix": "rain_hot_combo",
            "name": "Hot-Drink Combo",
            "description": "Warm hot-drink combo designed for rainy-day buyers.",
            "orig_discount": Decimal("15"),
            "extra_cost": Decimal("0"),
            "base_lift_pct": Decimal("15"),
            "base_discount_pct": Decimal("15"),
        },
        "B": {
            "prefix": "rain_chai_bundle",
            "name": "Chai Bundle + Add-on",
            "description": "Chai bundle with a warm snack add-on (extra item cost included).",
            "orig_discount": Decimal("10"),
            "extra_cost": extra_cost_b,
            "base_lift_pct": Decimal("10"),
            "base_discount_pct": Decimal("10"),
        },
    }


def _pct_slug(val: Decimal) -> str:
    clean = val.normalize()
    text = format(clean, "f").replace(".", "p")
    return text


def build_offer_specs(
    weather_condition: str,
    policy: MerchantPolicy,
    rejected_ids: set[str] | None = None,
    force_revised: bool = False,
) -> tuple[list[OfferSpec], list[OfferSpec]]:
    """Return (active_specs, original_specs) for the current weather and rejection state."""
    cond = weather_condition.strip().lower()
    rejected = set(rejected_ids or set())
    tpl = _menu_templates(cond, policy.bundle_extra_cost_pkr)

    originals = [
        OfferSpec(
            candidate_id=f"{tpl['A']['prefix']}_15",
            slot="A",
            name=tpl["A"]["name"],
            description=tpl["A"]["description"],
            weather_condition=cond,
            discount_pct=tpl["A"]["orig_discount"],
            extra_cost_pkr=tpl["A"]["extra_cost"],
            base_lift_pct=tpl["A"]["base_lift_pct"],
            base_discount_pct=tpl["A"]["base_discount_pct"],
            is_revision=False,
        ),
        OfferSpec(
            candidate_id=f"{tpl['B']['prefix']}_10",
            slot="B",
            name=tpl["B"]["name"],
            description=tpl["B"]["description"],
            weather_condition=cond,
            discount_pct=tpl["B"]["orig_discount"],
            extra_cost_pkr=tpl["B"]["extra_cost"],
            base_lift_pct=tpl["B"]["base_lift_pct"],
            base_discount_pct=tpl["B"]["base_discount_pct"],
            is_revision=False,
        ),
    ]

    orig_ids = {o.candidate_id for o in originals}
    need_revision = force_revised or bool(orig_ids & rejected) or any(
        o.discount_pct > policy.max_discount_pct for o in originals
    )
    if not need_revision:
        return originals, originals

    # Generate valid revised candidates within the current discount cap and avoiding rejected IDs
    cap = policy.max_discount_pct
    if cap >= Decimal("8"):
        start_a, start_b = Decimal("8"), Decimal("5")
    elif cap >= Decimal("5"):
        start_a, start_b = cap, max(Decimal("0"), cap - Decimal("3"))
    elif cap > Decimal("0"):
        start_a = cap
        start_b = max(Decimal("0"), cap - Decimal("2"))
    else:
        start_a, start_b = Decimal("0"), Decimal("0")

    def pick_unrejected(slot: str, start: Decimal, orig: OfferSpec, step: Decimal = Decimal("2")) -> OfferSpec | None:
        cand = start
        seen_attempts = 0
        while cand >= Decimal("0") and seen_attempts < 10:
            seen_attempts += 1
            cid = f"{tpl[slot]['prefix']}_{_pct_slug(cand)}_rev"
            if cid not in rejected:
                return OfferSpec(
                    candidate_id=cid,
                    slot=slot,
                    name=f"{orig.name} (Revised {format(cand.normalize(), 'f')}%)",
                    description=f"Revised lower-discount option within {format(cap.normalize(), 'f')}% cap.",
                    weather_condition=cond,
                    discount_pct=cand,
                    extra_cost_pkr=orig.extra_cost_pkr,
                    base_lift_pct=orig.base_lift_pct,
                    base_discount_pct=orig.base_discount_pct,
                    is_revision=True,
                    replaces_id=orig.candidate_id,
                )
            cand -= step
        return None

    active: list[OfferSpec] = []
    rev_a = pick_unrejected("A", start_a, originals[0])
    if rev_a is not None:
        active.append(rev_a)
    rev_b = pick_unrejected("B", start_b, originals[1])
    if rev_b is not None:
        active.append(rev_b)
    return active, originals


def evaluate_offer(
    spec: OfferSpec,
    policy: MerchantPolicy,
    target_customers: int,
    segment_matching_orders: int,
    matching_days: int,
    excluded_ids: set[str] | None = None,
    assume_lift: bool = True,
) -> dict[str, Any]:
    """Evaluate one offer with exact Decimal/paisa arithmetic.

    Checks all constraints on the ORIGINAL full audience before resizing to fit budget.
    """
    excluded = set(excluded_ids or set())
    price = _to_dec(policy.regular_price_pkr, "regular_price_pkr")
    cost = _to_dec(policy.base_cost_pkr, "base_cost_pkr")
    extra = _to_dec(spec.extra_cost_pkr, "extra_cost_pkr")
    budget = _to_dec(policy.budget_pkr, "budget_pkr")
    max_disc = _to_dec(policy.max_discount_pct, "max_discount_pct")
    min_margin = _to_dec(policy.min_margin_pct, "min_margin_pct")
    disc_pct = _to_dec(spec.discount_pct, "discount_pct")

    if price <= 0:
        raise EngineValidationError("regular_price_pkr must be positive.")
    if cost < 0 or extra < 0 or budget < 0:
        raise EngineValidationError("Costs and budget cannot be negative.")
    if disc_pct < 0 or disc_pct > HUNDRED:
        raise EngineValidationError("discount_pct must be between 0 and 100.")
    if max_disc < 0 or max_disc > HUNDRED or min_margin < 0 or min_margin > HUNDRED:
        raise EngineValidationError("Policy percentages must be between 0 and 100.")
    if isinstance(target_customers, bool) or target_customers < 0:
        raise EngineValidationError("target_customers cannot be negative.")
    if isinstance(segment_matching_orders, bool) or segment_matching_orders < 0:
        raise EngineValidationError("segment_matching_orders cannot be negative.")
    if isinstance(matching_days, bool) or matching_days < 0:
        raise EngineValidationError("matching_days cannot be negative.")

    # Round discount to paisa ONCE per sale
    discount_amount = round_paisa(price * (disc_pct / HUNDRED))
    net_price = price - discount_amount
    unit_contribution = net_price - cost - extra
    unit_cost = discount_amount + extra

    margin_fraction = (unit_contribution / net_price) if net_price > 0 else None
    margin_pct = (margin_fraction * HUNDRED) if margin_fraction is not None else None

    # Original uncapped full-audience check
    n_full = int(target_customers)
    uncapped_reserve = round_paisa(Decimal(n_full) * unit_cost)
    uncapped_violations: list[dict[str, str]] = []

    if net_price <= 0:
        uncapped_violations.append({
            "code": "NONPOSITIVE_NET_PRICE",
            "message": f"Net price {format_pkr(net_price)} must be greater than zero.",
        })
    if disc_pct > max_disc:
        uncapped_violations.append({
            "code": "DISCOUNT_EXCEEDS_CAP",
            "message": f"Discount {disc_pct.normalize():f}% exceeds cap {max_disc.normalize():f}%.",
        })
    if uncapped_reserve > budget:
        uncapped_violations.append({
            "code": "RESERVE_EXCEEDS_BUDGET",
            "message": (
                f"Full-audience reserve {format_pkr(uncapped_reserve)} for {n_full} buyers "
                f"exceeds budget {format_pkr(budget)}."
            ),
        })
    if margin_pct is None or margin_pct < min_margin:
        shown_margin = "N/A" if margin_pct is None else f"{margin_pct.quantize(PAISA, rounding=ROUND_HALF_UP)}%"
        uncapped_violations.append({
            "code": "MARGIN_BELOW_MIN",
            "message": f"Margin {shown_margin} is below minimum {min_margin.normalize():f}%.",
        })
    if spec.candidate_id in excluded:
        uncapped_violations.append({
            "code": "EXCLUDED_BY_REJECTION",
            "message": "Merchant previously rejected this candidate.",
        })

    # Budget-capped reach with enforceable coupon count
    if unit_cost == 0:
        max_reachable = n_full
        capped_reserve = Decimal("0.00")
    else:
        max_reachable = int((budget / unit_cost).to_integral_value(rounding=ROUND_DOWN))
        capped_reserve = round_paisa(Decimal(min(n_full, max_reachable)) * unit_cost)

    reachable = min(n_full, max_reachable) if n_full > 0 else 0
    was_resized = reachable < n_full
    if unit_cost > 0 and reachable == 0:
        capped_reserve = Decimal("0.00")

    # Post-resize hard blockers (discount, margin, net price, zero reach, rejection)
    post_resize_blockers: list[dict[str, str]] = []
    if net_price <= 0:
        post_resize_blockers.append({
            "code": "NONPOSITIVE_NET_PRICE",
            "message": f"Net price {format_pkr(net_price)} must be greater than zero.",
        })
    if disc_pct > max_disc:
        post_resize_blockers.append({
            "code": "DISCOUNT_EXCEEDS_CAP",
            "message": f"Discount {disc_pct.normalize():f}% exceeds cap {max_disc.normalize():f}%.",
        })
    if margin_pct is None or margin_pct < min_margin:
        shown_margin = "N/A" if margin_pct is None else f"{margin_pct.quantize(PAISA, rounding=ROUND_HALF_UP)}%"
        post_resize_blockers.append({
            "code": "MARGIN_BELOW_MIN",
            "message": f"Margin {shown_margin} is below minimum {min_margin.normalize():f}%.",
        })
    if reachable <= 0:
        reason = (
            f"Budget {format_pkr(budget)} cannot cover even 1 redemption at unit cost {format_pkr(unit_cost)}."
            if unit_cost > 0
            else "No reachable customers in the selected segment."
        )
        post_resize_blockers.append({"code": "ZERO_REACH", "message": reason})
    if capped_reserve > budget:
        post_resize_blockers.append({
            "code": "RESERVE_EXCEEDS_BUDGET",
            "message": f"Reserved budget {format_pkr(capped_reserve)} exceeds {format_pkr(budget)}.",
        })
    if spec.candidate_id in excluded:
        post_resize_blockers.append({
            "code": "EXCLUDED_BY_REJECTION",
            "message": "Merchant previously rejected this candidate.",
        })

    # Illustrative baseline & linear lift assumption
    if assume_lift and spec.base_discount_pct > 0:
        assumed_lift_pct = (spec.base_lift_pct * (disc_pct / spec.base_discount_pct)).quantize(
            FOUR_DP, rounding=ROUND_HALF_UP
        )
    else:
        assumed_lift_pct = Decimal("0.0000")

    seg_orders_per_day = (
        Decimal(segment_matching_orders) / Decimal(matching_days) if matching_days > 0 else Decimal("0")
    )
    no_offer_unit_contrib = price - cost

    def calc_scenario(audience_n: int) -> dict[str, Any]:
        frac = (Decimal(audience_n) / Decimal(n_full)) if n_full > 0 else Decimal("0")
        baseline = seg_orders_per_day * frac
        expected_orders = min(Decimal(audience_n), baseline * (Decimal("1") + assumed_lift_pct / HUNDRED))
        expected_revenue = round_paisa(expected_orders * net_price)
        discount_cost = round_paisa(expected_orders * unit_cost)
        expected_contrib = round_paisa(expected_orders * unit_contribution)
        no_offer_contrib = round_paisa(baseline * no_offer_unit_contrib)
        delta = expected_contrib - no_offer_contrib
        break_even_lift_pct = (
            ((no_offer_unit_contrib / unit_contribution) - Decimal("1")) * HUNDRED
            if unit_contribution > 0
            else None
        )
        return {
            "audience_count": audience_n,
            "baseline_orders": str(baseline.quantize(PAISA, rounding=ROUND_HALF_UP)),
            "assumed_lift_pct": str(assumed_lift_pct.quantize(PAISA, rounding=ROUND_HALF_UP)),
            "expected_orders": str(expected_orders.quantize(PAISA, rounding=ROUND_HALF_UP)),
            "expected_revenue_pkr": str(expected_revenue),
            "discount_cost_pkr": str(discount_cost),
            "expected_contribution_pkr": str(expected_contrib),
            "no_offer_unit_contribution_pkr": str(round_paisa(no_offer_unit_contrib)),
            "no_offer_contribution_pkr": str(no_offer_contrib),
            "contribution_delta_pkr": str(delta),
            "reduces_contribution": delta < 0,
            "break_even_lift_pct": (
                str(break_even_lift_pct.quantize(PAISA, rounding=ROUND_HALF_UP))
                if break_even_lift_pct is not None
                else None
            ),
        }

    capped_scenario = calc_scenario(reachable)
    uncapped_scenario = calc_scenario(n_full)
    budget_utilization_pct = (
        (capped_reserve / budget * HUNDRED).quantize(PAISA, rounding=ROUND_HALF_UP)
        if budget > 0
        else Decimal("0.00")
    )
    if unit_contribution <= 0:
        financial_risk = "High"
    elif capped_scenario["reduces_contribution"] or budget_utilization_pct >= Decimal("95"):
        financial_risk = "Moderate"
    else:
        financial_risk = "Low"

    warnings: list[str] = []
    if was_resized and reachable > 0:
        warnings.append(
            f"Audience capped from {n_full} to {reachable} coupons to stay within {format_pkr(budget)} budget."
        )
    if capped_scenario["reduces_contribution"]:
        warnings.append(
            f"Under the illustrative lift assumption, this deal reduces contribution by "
            f"{format_pkr(abs(Decimal(capped_scenario['contribution_delta_pkr'])))} vs running no offer."
        )
    if unit_contribution < 0:
        warnings.append(
            f"Negative unit contribution ({format_pkr(unit_contribution)} per sale)."
        )

    policy_blockers = [b for b in post_resize_blockers if b["code"] != "EXCLUDED_BY_REJECTION"]
    compliant_with_policy = len(policy_blockers) == 0
    feasible = len(post_resize_blockers) == 0

    evidence_payload = {
        "candidate_id": spec.candidate_id,
        "discount_pct": str(disc_pct),
        "extra_cost_pkr": str(extra),
        "policy": policy.to_dict(),
        "target_customers": n_full,
        "matching_days": matching_days,
        "segment_matching_orders": segment_matching_orders,
        "reachable": reachable,
        "capped_reserve": str(capped_reserve),
    }
    evidence_id = f"off-{spec.slot.lower()}-{_short_hash(evidence_payload)}"

    return {
        "candidate_id": spec.candidate_id,
        "evidence_id": evidence_id,
        "slot": spec.slot,
        "name": spec.name,
        "description": spec.description,
        "weather_condition": spec.weather_condition,
        "is_revision": spec.is_revision,
        "replaces_id": spec.replaces_id,
        "regular_price_pkr": str(round_paisa(price)),
        "base_cost_pkr": str(round_paisa(cost)),
        "extra_cost_pkr": str(round_paisa(extra)),
        "discount_pct": str(disc_pct.quantize(PAISA, rounding=ROUND_HALF_UP)),
        "discount_amount_pkr": str(discount_amount),
        "net_price_pkr": str(round_paisa(net_price)),
        "unit_contribution_pkr": str(round_paisa(unit_contribution)),
        "unit_cost_pkr": str(round_paisa(unit_cost)),
        "margin_num_pkr": str(round_paisa(unit_contribution)),
        "margin_den_pkr": str(round_paisa(net_price)),
        "margin_pct": str(margin_pct.quantize(PAISA, rounding=ROUND_HALF_UP)) if margin_pct is not None else None,
        "margin_exact_fraction": str(margin_fraction.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP))
        if margin_fraction is not None
        else None,
        "full_audience_count": n_full,
        "uncapped_reserve_pkr": str(uncapped_reserve),
        "uncapped_violations": uncapped_violations,
        "uncapped_scenario": uncapped_scenario,
        "max_reachable_by_budget": max_reachable,
        "reachable_customers": reachable,
        "coupon_cap_enforced": was_resized,
        "was_resized": was_resized,
        "capped_reserve_pkr": str(capped_reserve),
        "post_resize_blockers": post_resize_blockers,
        "compliant_with_policy": compliant_with_policy,
        "feasible": feasible,
        "excluded_by_rejection": spec.candidate_id in excluded,
        "baseline_orders": capped_scenario["baseline_orders"],
        "assumed_lift_pct": capped_scenario["assumed_lift_pct"],
        "base_lift_assumption_pct": str(spec.base_lift_pct.quantize(PAISA, rounding=ROUND_HALF_UP)),
        "base_discount_assumption_pct": str(spec.base_discount_pct.quantize(PAISA, rounding=ROUND_HALF_UP)),
        "expected_orders": capped_scenario["expected_orders"],
        "expected_revenue_pkr": capped_scenario["expected_revenue_pkr"],
        "discount_cost_pkr": capped_scenario["discount_cost_pkr"],
        "expected_contribution_pkr": capped_scenario["expected_contribution_pkr"],
        "no_offer_unit_contribution_pkr": capped_scenario["no_offer_unit_contribution_pkr"],
        "no_offer_contribution_pkr": capped_scenario["no_offer_contribution_pkr"],
        "contribution_delta_pkr": capped_scenario["contribution_delta_pkr"],
        "reduces_contribution": capped_scenario["reduces_contribution"],
        "break_even_lift_pct": capped_scenario["break_even_lift_pct"],
        "budget_utilization_pct": str(budget_utilization_pct),
        "financial_risk": financial_risk,
        "warnings": warnings,
        "rank": None,
        "status_label": (
            "Feasible (coupon-capped)" if (feasible and was_resized)
            else "Feasible" if feasible
            else "Rejected" if (spec.candidate_id in excluded and compliant_with_policy)
            else "Blocked"
        ),
    }


def evaluate_offers(
    policy: MerchantPolicy,
    weather_condition: str,
    target_segment: dict[str, Any] | None,
    matching_days: int,
    rejected_ids: set[str] | None = None,
    force_revised: bool = False,
    assume_lift: bool = True,
    objective: str = "balanced",
) -> dict[str, Any]:
    """Evaluate active candidate offers and any rejected originals, then rank feasible winners."""
    rejected = set(rejected_ids or set())
    if not target_segment or matching_days <= 0 or target_segment.get("distinct_customers", 0) <= 0:
        return {
            "status": "insufficient_data",
            "evidence_id": f"eval-nodata-{weather_condition}",
            "weather_condition": weather_condition,
            "policy": policy.to_dict(),
            "target_group_id": None,
            "target_group_label": None,
            "offers": [],
            "rejected_originals": [],
            "winner": None,
            "runner_up": None,
            "runner_up_reason": "Insufficient weather-linked sales history to evaluate offers.",
            "blockers": [{"code": "INSUFFICIENT_DATA", "message": "No eligible target segment or weather history."}],
            "assumptions": _build_assumptions(),
        }

    n_target = int(target_segment["distinct_customers"])
    seg_matching_orders = int(target_segment["matching_orders"])

    active_specs, original_specs = build_offer_specs(
        weather_condition=weather_condition,
        policy=policy,
        rejected_ids=rejected,
        force_revised=force_revised,
    )

    evaluated_active = [
        evaluate_offer(
            spec=spec,
            policy=policy,
            target_customers=n_target,
            segment_matching_orders=seg_matching_orders,
            matching_days=matching_days,
            excluded_ids=rejected,
            assume_lift=assume_lift,
        )
        for spec in active_specs
    ]

    # Always evaluate originals under the CURRENT policy when active offers are revised
    active_ids = {s.candidate_id for s in active_specs}
    rejected_originals: list[dict[str, Any]] = []
    for orig in original_specs:
        if orig.candidate_id not in active_ids:
            rejected_originals.append(
                evaluate_offer(
                    spec=orig,
                    policy=policy,
                    target_customers=n_target,
                    segment_matching_orders=seg_matching_orders,
                    matching_days=matching_days,
                    excluded_ids=rejected | {orig.candidate_id},
                    assume_lift=assume_lift,
                )
            )

    # Rank feasible offers AFTER applying constraints
    feasible_offers = [o for o in evaluated_active if o["feasible"]]
    obj = (objective or "balanced").strip().lower()
    if obj == "grow_volume":
        feasible_offers.sort(
            key=lambda o: (
                -o["reachable_customers"],
                -Decimal(o["expected_contribution_pkr"]),
                Decimal(o["capped_reserve_pkr"]),
                o["candidate_id"],
            )
        )
    else:
        feasible_offers.sort(
            key=lambda o: (
                -Decimal(o["expected_contribution_pkr"]),
                Decimal(o["capped_reserve_pkr"]),
                o["candidate_id"],
            )
        )
    for rank, offer in enumerate(feasible_offers, start=1):
        offer["rank"] = rank

    winner = feasible_offers[0] if feasible_offers else None
    runner_up = feasible_offers[1] if len(feasible_offers) > 1 else None
    no_campaign_recommended = bool(
        obj == "maximize_profit" and winner is not None and winner.get("reduces_contribution")
    )

    if winner and runner_up:
        w_contrib = Decimal(winner["expected_contribution_pkr"])
        r_contrib = Decimal(runner_up["expected_contribution_pkr"])
        diff = w_contrib - r_contrib
        if diff > 0:
            runner_up_reason = (
                f"{runner_up['name']} delivers {format_pkr(r_contrib)} expected contribution vs "
                f"{format_pkr(w_contrib)} for {winner['name']} ({format_pkr(diff)} lower under illustrative lift)."
            )
        else:
            runner_up_reason = (
                f"{runner_up['name']} tied on expected contribution ({format_pkr(r_contrib)}) and ranked lower "
                f"by reserved budget ({format_pkr(runner_up['capped_reserve_pkr'])} vs {format_pkr(winner['capped_reserve_pkr'])})."
            )
    elif winner:
        blocked = [o for o in evaluated_active if not o["feasible"]]
        if blocked:
            codes = ", ".join(b["code"] for b in blocked[0]["post_resize_blockers"])
            runner_up_reason = f"{blocked[0]['name']} was ineligible ({codes})."
        else:
            runner_up_reason = "Only one feasible candidate remained."
    else:
        runner_up_reason = "No candidate satisfied all current budget, discount, and margin limits."

    blockers: list[dict[str, str]] = []
    if not feasible_offers:
        seen_codes: set[str] = set()
        for o in evaluated_active:
            for b in o["post_resize_blockers"]:
                key = f"{o['candidate_id']}:{b['code']}"
                if key not in seen_codes:
                    seen_codes.add(key)
                    blockers.append({"code": b["code"], "message": f"{o['name']}: {b['message']}"})
        if not evaluated_active:
            blockers.append({
                "code": "NO_CANDIDATES_REMAIN",
                "message": "All candidate offers were rejected or exhausted within the current discount cap.",
            })

    eval_evidence_id = f"eval-{weather_condition}-{_short_hash({'p': policy.to_dict(), 'r': sorted(rejected), 'ids': sorted(active_ids)})}"

    return {
        "status": "feasible" if winner else "no_feasible_plan",
        "objective": obj,
        "no_campaign_recommended": no_campaign_recommended,
        "recommended_action": "no_campaign" if no_campaign_recommended else ("run_offer" if winner else "blocked"),
        "evidence_id": eval_evidence_id,
        "weather_condition": weather_condition,
        "policy": policy.to_dict(),
        "target_group_id": target_segment["group_id"],
        "target_group_label": target_segment["label"],
        "target_customers": n_target,
        "offers": evaluated_active,
        "rejected_originals": rejected_originals,
        "winner": winner,
        "runner_up": runner_up,
        "runner_up_reason": runner_up_reason,
        "blockers": blockers,
        "is_revised_round": bool(rejected_originals),
        "assumptions": _build_assumptions(),
    }


def build_campaign_preview(
    winner: dict[str, Any] | None,
    forecast: dict[str, Any],
    target_label: str,
    receipts: list[dict[str, Any]],
    revision: int,
    merchant_name: str = "Chai Khana & Co.",
    no_campaign: bool = False,
) -> dict[str, Any]:
    """Build an in-app campaign preview card (never sends SMS/WhatsApp/emails)."""
    if not winner or no_campaign:
        return {
            "title": "No Campaign Recommended" if no_campaign else "No Eligible Campaign",
            "promo_message": (
                "Under your current Maximize Profit objective, running a discount reduces expected contribution "
                "below the no-offer baseline. Keep regular menu pricing unless sales lift exceeds break-even."
                if no_campaign
                else "No offer currently satisfies all budget, discount, and margin guardrails."
            ),
            "target_audience": target_label,
            "discount_pct": "0.00",
            "estimated_cost_pkr": "0.00",
            "weather_justification": f"Synthetic {forecast.get('condition', 'rain')} forecast ({forecast.get('temp_c', '—')}°C on {forecast.get('date', '—')}).",
            "approval_status": "No launch recommended",
            "simulation_only": True,
            "external_sends": 0,
        }

    approved = any(
        r.get("revision") == revision and r.get("candidate_id") == winner["candidate_id"] and r.get("state") == "active_simulated"
        for r in receipts
    )
    cond = str(forecast.get("condition", "rain")).lower()
    weather_word = "rainy" if cond == "rain" else "sunny"
    return {
        "title": winner["name"],
        "promo_message": (
            f"Enjoy {winner['discount_pct']}% off our {winner['name']} at {merchant_name} this {weather_word} "
            f"{forecast.get('date', '')}! Reserved for the first {winner['reachable_customers']} eligible {target_label.lower()}."
        ),
        "target_audience": f"{target_label} ({winner['reachable_customers']} capped coupons)",
        "discount_pct": winner["discount_pct"],
        "estimated_cost_pkr": winner["capped_reserve_pkr"],
        "weather_justification": (
            f"Matched to synthetic {cond} forecast ({forecast.get('temp_c', '—')}°C on {forecast.get('date', '—')}); "
            "not live weather."
        ),
        "approval_status": "Approved (simulated receipt issued)" if approved else "Awaiting merchant approval",
        "simulation_only": True,
        "external_sends": 0,
    }


def _build_assumptions() -> list[str]:
    return [
        "Illustrative one-day lift assumption (NOT measured or guaranteed): 15% relative lift for Offer A at 15% off and 10% for Offer B at 10% off, scaled linearly with discount rate.",
        "One redemption per targeted customer; worst-case budget reserve covers all reachable coupons.",
        "Discount is rounded once per sale to integer paisa (ROUND_HALF_UP).",
        "No-offer baseline assumes the segment's historical orders per matching weather day scale proportionally to the targeted audience size.",
    ]
