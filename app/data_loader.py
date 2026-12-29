"""Strict loaders, validators, joins, and weather-segment analytics (P1)."""

from __future__ import annotations

import csv
import hashlib
import json
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Any

PAISA = Decimal("0.01")
MIN_ORDERS_FOR_CLASSIFICATION = 4
SENSITIVITY_THRESHOLD = Decimal("0.65")
SUPPORTED_CONDITIONS = ("rain", "sunny")


class DataValidationError(ValueError):
    """Raised when input data or merchant policy fails validation."""

    def __init__(self, message: str, code: str = "DATA_VALIDATION_ERROR", details: dict[str, Any] | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _to_decimal(value: Any, field_name: str) -> Decimal:
    if isinstance(value, bool) or value is None or value == "":
        raise DataValidationError(f"Invalid numeric value for {field_name}: {value!r}", code="INVALID_NUMBER")
    try:
        dec = Decimal(str(value).strip())
    except (InvalidOperation, ValueError) as exc:
        raise DataValidationError(f"Invalid numeric value for {field_name}: {value!r}", code="INVALID_NUMBER") from exc
    if not dec.is_finite():
        raise DataValidationError(f"Non-finite numeric value for {field_name}: {value!r}", code="INVALID_NUMBER")
    return dec


def _parse_iso_date(value: Any, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise DataValidationError(f"Invalid date for {field_name}: {value!r}", code="INVALID_DATE")
    raw = value.strip()
    try:
        parsed = date.fromisoformat(raw)
    except ValueError as exc:
        raise DataValidationError(f"Invalid ISO date for {field_name}: {raw!r}", code="INVALID_DATE") from exc
    return parsed.isoformat()


def _normalize_condition(value: Any, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise DataValidationError(f"Invalid weather condition for {field_name}: {value!r}", code="INVALID_CONDITION")
    return value.strip().lower()


def _round_paisa(val: Decimal) -> Decimal:
    return val.quantize(PAISA, rounding=ROUND_HALF_UP)


def _round_2(val: Decimal) -> float:
    return float(val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _round_4(val: Decimal) -> float:
    return float(val.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP))


@dataclass(frozen=True)
class MerchantPolicy:
    merchant_id: str
    merchant_name: str
    budget_pkr: Decimal
    max_discount_pct: Decimal
    min_margin_pct: Decimal
    regular_price_pkr: Decimal
    base_cost_pkr: Decimal
    bundle_extra_cost_pkr: Decimal

    def to_dict(self) -> dict[str, Any]:
        return {
            "merchant_id": self.merchant_id,
            "merchant_name": self.merchant_name,
            "budget_pkr": str(_round_paisa(self.budget_pkr)),
            "max_discount_pct": str(_round_paisa(self.max_discount_pct)),
            "min_margin_pct": str(_round_paisa(self.min_margin_pct)),
            "regular_price_pkr": str(_round_paisa(self.regular_price_pkr)),
            "base_cost_pkr": str(_round_paisa(self.base_cost_pkr)),
            "bundle_extra_cost_pkr": str(_round_paisa(self.bundle_extra_cost_pkr)),
        }


@dataclass(frozen=True)
class ForecastEvent:
    date: str
    condition: str
    temp_c: int | float | None
    source: str = "baseline"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class CustomerRecord:
    customer_id: str
    merchant_id: str
    area: str


@dataclass(frozen=True)
class SaleRecord:
    sale_id: str
    customer_id: str
    date: str
    amount_pkr: Decimal
    item: str
    weather_condition: str | None


@dataclass(frozen=True)
class LoadedDataset:
    policy: MerchantPolicy
    history: dict[str, str]
    condition_days: dict[str, int]
    forecast: ForecastEvent
    replacement: ForecastEvent
    customers_by_id: dict[str, CustomerRecord]
    sales: list[SaleRecord]
    sales_by_customer: dict[str, list[SaleRecord]]
    unknown_weather_sales_count: int
    ignored_other_merchant_customers: int
    ignored_other_merchant_sales: int
    fixture_digest: str


def validate_policy(raw: dict[str, Any]) -> MerchantPolicy:
    """Validate merchant financial policy and campaign guardrails."""
    if not isinstance(raw, dict):
        raise DataValidationError("Merchant config must be a JSON object.", code="INVALID_POLICY")

    required = [
        "merchant_id",
        "merchant_name",
        "budget_pkr",
        "max_discount_pct",
        "min_margin_pct",
        "regular_price_pkr",
        "base_cost_pkr",
        "bundle_extra_cost_pkr",
    ]
    missing = [k for k in required if k not in raw]
    if missing:
        raise DataValidationError(
            f"Merchant config missing required fields: {', '.join(missing)}",
            code="INVALID_POLICY",
            details={"missing_fields": missing},
        )

    merchant_id = str(raw["merchant_id"]).strip()
    merchant_name = str(raw["merchant_name"]).strip()
    if not merchant_id or not merchant_name:
        raise DataValidationError("merchant_id and merchant_name must be non-empty.", code="INVALID_POLICY")

    budget = _to_decimal(raw["budget_pkr"], "budget_pkr")
    max_discount = _to_decimal(raw["max_discount_pct"], "max_discount_pct")
    min_margin = _to_decimal(raw["min_margin_pct"], "min_margin_pct")
    regular_price = _to_decimal(raw["regular_price_pkr"], "regular_price_pkr")
    base_cost = _to_decimal(raw["base_cost_pkr"], "base_cost_pkr")
    extra_cost = _to_decimal(raw["bundle_extra_cost_pkr"], "bundle_extra_cost_pkr")

    if budget < 0:
        raise DataValidationError("budget_pkr cannot be negative.", code="INVALID_POLICY")
    if regular_price <= 0:
        raise DataValidationError("regular_price_pkr must be positive.", code="INVALID_POLICY")
    if base_cost < 0:
        raise DataValidationError("base_cost_pkr cannot be negative.", code="INVALID_POLICY")
    if extra_cost < 0:
        raise DataValidationError("bundle_extra_cost_pkr cannot be negative.", code="INVALID_POLICY")
    if max_discount < 0 or max_discount > 100:
        raise DataValidationError("max_discount_pct must be between 0 and 100.", code="INVALID_POLICY")
    if min_margin < 0 or min_margin > 100:
        raise DataValidationError("min_margin_pct must be between 0 and 100.", code="INVALID_POLICY")

    return MerchantPolicy(
        merchant_id=merchant_id,
        merchant_name=merchant_name,
        budget_pkr=budget,
        max_discount_pct=max_discount,
        min_margin_pct=min_margin,
        regular_price_pkr=regular_price,
        base_cost_pkr=base_cost,
        bundle_extra_cost_pkr=extra_cost,
    )


def _read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise DataValidationError(f"Required input file not found: {path.name}", code="MISSING_FILE")
    try:
        content = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DataValidationError(f"Could not parse JSON file {path.name}: {exc}", code="INVALID_JSON") from exc
    if not isinstance(content, dict):
        raise DataValidationError(f"Expected JSON object in {path.name}", code="INVALID_JSON")
    return content


def _load_weather(path: Path) -> tuple[dict[str, str], dict[str, int], ForecastEvent, ForecastEvent]:
    data = _read_json(path)
    history_raw = data.get("history")
    if not isinstance(history_raw, list):
        raise DataValidationError("weather_mock.json 'history' must be a list.", code="INVALID_WEATHER")

    history: dict[str, str] = {}
    condition_days: dict[str, int] = defaultdict(int)
    for idx, entry in enumerate(history_raw):
        if not isinstance(entry, dict):
            raise DataValidationError(f"Weather history entry {idx} must be an object.", code="INVALID_WEATHER")
        dt = _parse_iso_date(entry.get("date"), f"history[{idx}].date")
        if dt in history:
            raise DataValidationError(f"Duplicate weather history date: {dt}", code="DUPLICATE_WEATHER_DATE")
        cond = _normalize_condition(entry.get("condition"), f"history[{idx}].condition")
        history[dt] = cond
        condition_days[cond] += 1

    def parse_event(key: str, source: str) -> ForecastEvent:
        raw_evt = data.get(key)
        if not isinstance(raw_evt, dict):
            raise DataValidationError(f"weather_mock.json '{key}' must be an object.", code="INVALID_WEATHER")
        dt = _parse_iso_date(raw_evt.get("date"), f"{key}.date")
        cond = _normalize_condition(raw_evt.get("condition"), f"{key}.condition")
        temp = raw_evt.get("temp_c")
        if temp is not None:
            if isinstance(temp, bool) or not isinstance(temp, (int, float)):
                raise DataValidationError(f"Invalid temp_c in {key}: {temp!r}", code="INVALID_WEATHER")
        return ForecastEvent(date=dt, condition=cond, temp_c=temp, source=source)

    forecast = parse_event("forecast", "baseline")
    replacement = parse_event("replacement", "replacement")
    if forecast.date != replacement.date:
        raise DataValidationError(
            "Forecast and replacement events must describe the same target date.",
            code="MISMATCHED_FORECAST_DATE",
        )
    return history, dict(condition_days), forecast, replacement


def _compute_digest(paths: list[Path]) -> str:
    h = hashlib.sha256()
    for p in paths:
        h.update(p.name.encode("utf-8"))
        h.update(p.read_bytes())
    return h.hexdigest()[:12]


def load_dataset(data_dir: Path | str, strict_weather_dates: bool = False) -> LoadedDataset:
    """Load, validate, and join the four synthetic fixture files."""
    base = Path(data_dir)
    config_path = base / "merchant_config.json"
    weather_path = base / "weather_mock.json"
    customers_path = base / "customers.csv"
    sales_path = base / "sales.csv"

    policy = validate_policy(_read_json(config_path))
    history, condition_days, forecast, replacement = _load_weather(weather_path)

    for csv_path in (customers_path, sales_path):
        if not csv_path.is_file():
            raise DataValidationError(f"Required input file not found: {csv_path.name}", code="MISSING_FILE")

    all_customer_ids: set[str] = set()
    customers_by_id: dict[str, CustomerRecord] = {}
    ignored_other_merchant_customers = 0

    with customers_path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        required_cols = {"customer_id", "merchant_id", "area"}
        if not reader.fieldnames or not required_cols.issubset(set(reader.fieldnames)):
            raise DataValidationError(
                f"customers.csv must contain columns {sorted(required_cols)}",
                code="INVALID_SCHEMA",
            )
        for row_num, row in enumerate(reader, start=2):
            cid = (row.get("customer_id") or "").strip()
            mid = (row.get("merchant_id") or "").strip()
            area = (row.get("area") or "").strip()
            if not cid or not mid:
                raise DataValidationError(f"Empty customer_id or merchant_id at customers.csv row {row_num}", code="INVALID_CUSTOMER")
            if cid in all_customer_ids:
                raise DataValidationError(f"Duplicate customer_id {cid} at customers.csv row {row_num}", code="DUPLICATE_CUSTOMER")
            all_customer_ids.add(cid)
            if mid == policy.merchant_id:
                customers_by_id[cid] = CustomerRecord(customer_id=cid, merchant_id=mid, area=area or "Unknown")
            else:
                ignored_other_merchant_customers += 1

    seen_sale_ids: set[str] = set()
    sales: list[SaleRecord] = []
    sales_by_customer: dict[str, list[SaleRecord]] = defaultdict(list)
    unknown_weather_sales_count = 0
    ignored_other_merchant_sales = 0

    with sales_path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        required_cols = {"sale_id", "customer_id", "date", "amount_pkr", "item"}
        if not reader.fieldnames or not required_cols.issubset(set(reader.fieldnames)):
            raise DataValidationError(
                f"sales.csv must contain columns {sorted(required_cols)}",
                code="INVALID_SCHEMA",
            )
        for row_num, row in enumerate(reader, start=2):
            sid = (row.get("sale_id") or "").strip()
            cid = (row.get("customer_id") or "").strip()
            dt = _parse_iso_date(row.get("date"), f"sales.csv row {row_num} date")
            amount = _to_decimal(row.get("amount_pkr"), f"sales.csv row {row_num} amount_pkr")
            item = (row.get("item") or "").strip()

            if not sid:
                raise DataValidationError(f"Empty sale_id at sales.csv row {row_num}", code="INVALID_SALE")
            if sid in seen_sale_ids:
                raise DataValidationError(f"Duplicate sale_id {sid} at sales.csv row {row_num}", code="DUPLICATE_SALE")
            seen_sale_ids.add(sid)

            if not cid or cid not in all_customer_ids:
                raise DataValidationError(
                    f"Sale {sid} references missing customer_id {cid!r} at sales.csv row {row_num}",
                    code="MISSING_CUSTOMER_FK",
                    details={"sale_id": sid, "customer_id": cid},
                )
            if amount <= 0:
                raise DataValidationError(
                    f"Sale {sid} must have positive amount_pkr, got {amount}",
                    code="NONPOSITIVE_AMOUNT",
                    details={"sale_id": sid, "amount_pkr": str(amount)},
                )
            if not item:
                raise DataValidationError(f"Empty item at sales.csv row {row_num}", code="INVALID_SALE")

            if cid not in customers_by_id:
                ignored_other_merchant_sales += 1
                continue

            weather_cond = history.get(dt)
            if weather_cond is None:
                if strict_weather_dates:
                    raise DataValidationError(
                        f"Sale {sid} date {dt} has no weather history observation.",
                        code="MISSING_WEATHER_OBSERVATION",
                        details={"sale_id": sid, "date": dt},
                    )
                unknown_weather_sales_count += 1

            record = SaleRecord(
                sale_id=sid,
                customer_id=cid,
                date=dt,
                amount_pkr=_round_paisa(amount),
                item=item,
                weather_condition=weather_cond,
            )
            sales.append(record)
            sales_by_customer[cid].append(record)

    return LoadedDataset(
        policy=policy,
        history=history,
        condition_days=condition_days,
        forecast=forecast,
        replacement=replacement,
        customers_by_id=customers_by_id,
        sales=sales,
        sales_by_customer=dict(sales_by_customer),
        unknown_weather_sales_count=unknown_weather_sales_count,
        ignored_other_merchant_customers=ignored_other_merchant_customers,
        ignored_other_merchant_sales=ignored_other_merchant_sales,
        fixture_digest=_compute_digest([config_path, weather_path, customers_path, sales_path]),
    )


def _classify_customers(
    dataset: LoadedDataset,
    min_orders: int = MIN_ORDERS_FOR_CLASSIFICATION,
) -> tuple[dict[str, list[str]], dict[str, str]]:
    """Classify merchant customers strictly from observed weather-normalized purchase rates."""
    rain_days = dataset.condition_days.get("rain", 0)
    sunny_days = dataset.condition_days.get("sunny", 0)
    both_observed = rain_days > 0 and sunny_days > 0

    groups: dict[str, list[str]] = {
        "rainy_day_buyers": [],
        "sunny_day_buyers": [],
        "neutral": [],
    }
    customer_group: dict[str, str] = {}

    for cid in sorted(dataset.customers_by_id.keys()):
        csales = dataset.sales_by_customer.get(cid, [])
        rain_orders = sum(1 for s in csales if s.weather_condition == "rain")
        sunny_orders = sum(1 for s in csales if s.weather_condition == "sunny")
        known_total = rain_orders + sunny_orders

        if not both_observed or known_total < min_orders:
            gid = "neutral"
        else:
            r_rate = Decimal(rain_orders) / Decimal(rain_days)
            s_rate = Decimal(sunny_orders) / Decimal(sunny_days)
            denom = r_rate + s_rate
            if denom <= 0:
                gid = "neutral"
            else:
                rain_share = r_rate / denom
                sunny_share = s_rate / denom
                if rain_share >= SENSITIVITY_THRESHOLD:
                    gid = "rainy_day_buyers"
                elif sunny_share >= SENSITIVITY_THRESHOLD:
                    gid = "sunny_day_buyers"
                else:
                    gid = "neutral"

        groups[gid].append(cid)
        customer_group[cid] = gid

    return groups, customer_group


def _group_label(group_id: str) -> str:
    return {
        "rainy_day_buyers": "Rainy-day buyers",
        "sunny_day_buyers": "Sunny-day buyers",
        "neutral": "Neutral",
    }.get(group_id, group_id)


def analyze_segments(
    dataset: LoadedDataset,
    forecast_condition: str,
    min_orders: int = MIN_ORDERS_FOR_CLASSIFICATION,
) -> dict[str, Any]:
    """Build weather-linked segment stats and rank eligible groups for a forecast condition."""
    cond = _normalize_condition(forecast_condition, "forecast_condition")
    rain_days = dataset.condition_days.get("rain", 0)
    sunny_days = dataset.condition_days.get("sunny", 0)
    matching_days = dataset.condition_days.get(cond, 0)
    total_history_days = len(dataset.history)
    evidence_id = f"seg-{cond}-{dataset.fixture_digest[:8]}"

    data_notes = [
        "Synthetic historical orders joined by customer_id and weather history date; forecast kept separate from history.",
        "Historical correlation does not prove weather causes sales lift.",
    ]
    if dataset.unknown_weather_sales_count > 0:
        data_notes.append(
            f"{dataset.unknown_weather_sales_count} sale(s) had dates outside weather history and were kept separate."
        )
    if rain_days != sunny_days:
        data_notes.append(
            f"Unequal exposure ({rain_days} rain days vs {sunny_days} sunny days); normalized by orders per observed day before computing shares."
        )

    if total_history_days == 0 or matching_days == 0:
        return {
            "status": "insufficient_data",
            "evidence_id": evidence_id,
            "forecast_condition": cond,
            "observed_days": dict(dataset.condition_days),
            "total_history_days": total_history_days,
            "matching_days": matching_days,
            "unknown_weather_sales_count": dataset.unknown_weather_sales_count,
            "total_customers": len(dataset.customers_by_id),
            "total_sales": len(dataset.sales),
            "segments": [],
            "winner": None,
            "runner_up": None,
            "runner_up_reason": f"No observed history days for '{cond}' weather. Provide historical observations before targeting.",
            "data_notes": data_notes + [f"Missing history coverage for weather condition '{cond}'."],
            "fixture_digest": dataset.fixture_digest,
        }

    partial_coverage = (rain_days == 0 or sunny_days == 0)
    if partial_coverage:
        data_notes.append(
            "Only one weather type was observed in history; comparative rainy/sunny segmentation is unavailable, so all buyers remain Neutral."
        )

    groups, _ = _classify_customers(dataset, min_orders=min_orders)
    segments: list[dict[str, Any]] = []

    for gid in ("rainy_day_buyers", "sunny_day_buyers", "neutral"):
        cids = groups[gid]
        distinct_customers = len(cids)
        group_sales = [s for cid in cids for s in dataset.sales_by_customer.get(cid, [])]
        orders = len(group_sales)
        rain_orders = sum(1 for s in group_sales if s.weather_condition == "rain")
        sunny_orders = sum(1 for s in group_sales if s.weather_condition == "sunny")
        unknown_orders = sum(1 for s in group_sales if s.weather_condition is None)
        matching_orders = sum(1 for s in group_sales if s.weather_condition == cond)
        sales_sum = sum((s.amount_pkr for s in group_sales), Decimal("0.00"))
        avg_ticket = (sales_sum / Decimal(orders)) if orders > 0 else Decimal("0.00")

        orders_per_rain_day = (Decimal(rain_orders) / Decimal(rain_days)) if rain_days > 0 else Decimal("0")
        orders_per_sunny_day = (Decimal(sunny_orders) / Decimal(sunny_days)) if sunny_days > 0 else Decimal("0")
        orders_per_matching_day = (Decimal(matching_orders) / Decimal(matching_days)) if matching_days > 0 else Decimal("0")
        orders_per_matching_day_per_customer = (
            orders_per_matching_day / Decimal(distinct_customers) if distinct_customers > 0 else Decimal("0")
        )

        # Normalized shares when both rain and sunny exist
        if rain_days > 0 and sunny_days > 0 and (orders_per_rain_day + orders_per_sunny_day) > 0:
            denom = orders_per_rain_day + orders_per_sunny_day
            rain_share_pct = _round_2(orders_per_rain_day / denom * Decimal("100"))
            sunny_share_pct = _round_2(orders_per_sunny_day / denom * Decimal("100"))
        else:
            rain_share_pct = None
            sunny_share_pct = None

        matching_share_pct = (
            rain_share_pct if cond == "rain" else sunny_share_pct if cond == "sunny" else None
        )

        matching_sample = [s for s in group_sales if s.weather_condition == cond]
        matching_sample.sort(key=lambda s: (s.date, s.sale_id))
        sample_rows = [
            {
                "sale_id": s.sale_id,
                "customer_id": s.customer_id,
                "area": dataset.customers_by_id[s.customer_id].area,
                "date": s.date,
                "amount_pkr": str(_round_paisa(s.amount_pkr)),
                "item": s.item,
                "condition": s.weather_condition,
            }
            for s in matching_sample[:12]
        ]
        matching_dates = sorted({s.date for s in matching_sample})

        segments.append(
            {
                "group_id": gid,
                "label": _group_label(gid),
                "evidence_id": f"{evidence_id}-{gid}",
                "distinct_customers": distinct_customers,
                "orders": orders,
                "sales_sum_pkr": str(_round_paisa(sales_sum)),
                "avg_ticket_pkr": str(_round_paisa(avg_ticket)),
                "rain_orders": rain_orders,
                "sunny_orders": sunny_orders,
                "unknown_orders": unknown_orders,
                "matching_orders": matching_orders,
                "orders_per_rain_day": _round_2(orders_per_rain_day),
                "orders_per_sunny_day": _round_2(orders_per_sunny_day),
                "orders_per_matching_day": _round_2(orders_per_matching_day),
                "orders_per_matching_day_per_customer": _round_4(orders_per_matching_day_per_customer),
                "rain_share_pct": rain_share_pct,
                "sunny_share_pct": sunny_share_pct,
                "matching_share_pct": matching_share_pct,
                "contributing_dates": matching_dates,
                "contributing_customer_ids_sample": cids[:15],
                "contributing_sample": sample_rows,
                "eligible": distinct_customers > 0 and matching_days > 0,
            }
        )

    eligible = [s for s in segments if s["eligible"]]
    # Deterministic sort: rate desc, sample size desc, group_id asc
    eligible.sort(
        key=lambda s: (
            -Decimal(str(s["orders_per_matching_day_per_customer"])),
            -s["orders"],
            s["group_id"],
        )
    )

    for rank, seg in enumerate(eligible, start=1):
        seg["rank"] = rank
    for seg in segments:
        if "rank" not in seg:
            seg["rank"] = None

    winner = eligible[0] if eligible else None
    runner_up = eligible[1] if len(eligible) > 1 else None
    runner_up_reason = ""
    if winner and runner_up:
        w_rate = Decimal(str(winner["orders_per_matching_day_per_customer"]))
        r_rate = Decimal(str(runner_up["orders_per_matching_day_per_customer"]))
        diff = (w_rate - r_rate).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
        if w_rate > r_rate:
            runner_up_reason = (
                f"{runner_up['label']} averaged {runner_up['orders_per_matching_day_per_customer']:.4f} orders/"
                f"{cond} day/customer vs {winner['label']} at {winner['orders_per_matching_day_per_customer']:.4f} "
                f"({diff} lower per observed {cond} day per buyer)."
            )
        else:
            runner_up_reason = (
                f"{runner_up['label']} tied {winner['label']} on rate ({runner_up['orders_per_matching_day_per_customer']:.4f}) "
                f"and lost on sample size ({runner_up['orders']} vs {winner['orders']} orders) or deterministic tie-break."
            )
    elif winner:
        runner_up_reason = "Only one eligible segment has observed customers."

    # Keep canonical display order with rank attached
    return {
        "status": "ok",
        "evidence_id": evidence_id,
        "forecast_condition": cond,
        "observed_days": dict(dataset.condition_days),
        "total_history_days": total_history_days,
        "matching_days": matching_days,
        "partial_weather_coverage": partial_coverage,
        "unknown_weather_sales_count": dataset.unknown_weather_sales_count,
        "min_orders_for_classification": min_orders,
        "sensitivity_threshold_pct": 65,
        "total_customers": len(dataset.customers_by_id),
        "total_sales": len(dataset.sales),
        "ignored_other_merchant_customers": dataset.ignored_other_merchant_customers,
        "ignored_other_merchant_sales": dataset.ignored_other_merchant_sales,
        "segments": segments,
        "winner": winner,
        "runner_up": runner_up,
        "runner_up_reason": runner_up_reason,
        "data_notes": data_notes,
        "fixture_digest": dataset.fixture_digest,
    }


def get_segment_drilldown(
    dataset: LoadedDataset,
    forecast_condition: str,
    group_id: str,
    limit: int = 30,
    offset: int = 0,
) -> dict[str, Any]:
    """Return traceable contributing orders and dates for a segment."""
    cond = _normalize_condition(forecast_condition, "forecast_condition")
    groups, _ = _classify_customers(dataset)
    if group_id not in groups:
        raise DataValidationError(f"Unknown segment group_id: {group_id}", code="UNKNOWN_GROUP")

    cids = set(groups[group_id])
    rows = [
        s
        for s in dataset.sales
        if s.customer_id in cids and (s.weather_condition == cond or cond == "all")
    ]
    rows.sort(key=lambda s: (s.date, s.sale_id))
    safe_limit = max(1, min(int(limit), 100))
    safe_offset = max(0, int(offset))
    page = rows[safe_offset : safe_offset + safe_limit]

    return {
        "group_id": group_id,
        "label": _group_label(group_id),
        "forecast_condition": cond,
        "total_matching_orders": len(rows),
        "offset": safe_offset,
        "limit": safe_limit,
        "dates": sorted({r.date for r in rows}),
        "rows": [
            {
                "sale_id": r.sale_id,
                "customer_id": r.customer_id,
                "area": dataset.customers_by_id[r.customer_id].area,
                "date": r.date,
                "amount_pkr": str(_round_paisa(r.amount_pkr)),
                "item": r.item,
                "condition": r.weather_condition or "unknown",
            }
            for r in page
        ],
    }
