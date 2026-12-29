"""P1 tests: fixture loading, strict validation, joins, unequal exposure, mutated fixture."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from app.data_loader import (
    DataValidationError,
    analyze_segments,
    get_segment_drilldown,
    load_dataset,
)

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def _copy_fixture(tmp_path: Path) -> Path:
    dest = tmp_path / "data"
    shutil.copytree(DATA_DIR, dest)
    return dest


def test_baseline_fixture_counts_and_groups():
    ds = load_dataset(DATA_DIR)
    assert len(ds.customers_by_id) == 900
    assert len(ds.sales) == 5400
    assert len(ds.history) == 20
    assert ds.condition_days == {"rain": 10, "sunny": 10}
    assert ds.unknown_weather_sales_count == 0
    assert ds.forecast.date == "2026-12-29"
    assert ds.forecast.condition == "rain"
    assert ds.forecast.temp_c == 14
    assert ds.replacement.date == "2026-12-29"
    assert ds.replacement.condition == "sunny"
    assert ds.replacement.temp_c == 26
    assert ds.forecast.date not in ds.history

    rain_seg = analyze_segments(ds, "rain")
    assert rain_seg["status"] == "ok"
    counts = {s["group_id"]: s["distinct_customers"] for s in rain_seg["segments"]}
    assert counts == {"rainy_day_buyers": 300, "sunny_day_buyers": 300, "neutral": 300}
    assert rain_seg["winner"]["group_id"] == "rainy_day_buyers"
    assert rain_seg["runner_up"]["group_id"] == "neutral"
    assert "lower per observed rain day" in rain_seg["runner_up_reason"]

    sunny_seg = analyze_segments(ds, "sunny")
    assert sunny_seg["winner"]["group_id"] == "sunny_day_buyers"
    assert sunny_seg["runner_up"]["group_id"] == "neutral"


def test_drilldown_returns_traceable_ids_and_dates():
    ds = load_dataset(DATA_DIR)
    dd = get_segment_drilldown(ds, "rain", "rainy_day_buyers", limit=10, offset=0)
    assert dd["total_matching_orders"] == 1357
    assert len(dd["rows"]) == 10
    assert len(dd["dates"]) == 10
    first = dd["rows"][0]
    assert {"sale_id", "customer_id", "date", "amount_pkr", "item", "condition"}.issubset(first.keys())
    assert first["condition"] == "rain"


def test_duplicate_sale_id_rejected(tmp_path: Path):
    dest = _copy_fixture(tmp_path)
    sales_file = dest / "sales.csv"
    lines = sales_file.read_text(encoding="utf-8").splitlines()
    lines.append(lines[1])  # duplicate S00001
    sales_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

    with pytest.raises(DataValidationError) as exc:
        load_dataset(dest)
    assert exc.value.code == "DUPLICATE_SALE"


def test_missing_customer_fk_rejected(tmp_path: Path):
    dest = _copy_fixture(tmp_path)
    sales_file = dest / "sales.csv"
    lines = sales_file.read_text(encoding="utf-8").splitlines()
    lines.append("S99999,C9999,2026-12-01,1500,chai")
    sales_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

    with pytest.raises(DataValidationError) as exc:
        load_dataset(dest)
    assert exc.value.code == "MISSING_CUSTOMER_FK"


def test_duplicate_customer_id_rejected(tmp_path: Path):
    dest = _copy_fixture(tmp_path)
    cust_file = dest / "customers.csv"
    lines = cust_file.read_text(encoding="utf-8").splitlines()
    lines.append(lines[1])
    cust_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

    with pytest.raises(DataValidationError) as exc:
        load_dataset(dest)
    assert exc.value.code == "DUPLICATE_CUSTOMER"


def test_nonpositive_sale_amount_rejected(tmp_path: Path):
    dest = _copy_fixture(tmp_path)
    sales_file = dest / "sales.csv"
    lines = sales_file.read_text(encoding="utf-8").splitlines()
    lines.append("S99998,C0001,2026-12-01,-500,chai")
    sales_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

    with pytest.raises(DataValidationError) as exc:
        load_dataset(dest)
    assert exc.value.code == "NONPOSITIVE_AMOUNT"


def test_invalid_policy_rejected(tmp_path: Path):
    dest = _copy_fixture(tmp_path)
    cfg_path = dest / "merchant_config.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    cfg["max_discount_pct"] = 120
    cfg_path.write_text(json.dumps(cfg), encoding="utf-8")

    with pytest.raises(DataValidationError) as exc:
        load_dataset(dest)
    assert exc.value.code == "INVALID_POLICY"


def test_no_observations_returns_insufficient_data(tmp_path: Path):
    dest = _copy_fixture(tmp_path)
    w_path = dest / "weather_mock.json"
    w = json.loads(w_path.read_text(encoding="utf-8"))
    w["history"] = [h for h in w["history"] if h["condition"] == "sunny"]  # zero rain days
    w_path.write_text(json.dumps(w), encoding="utf-8")

    ds = load_dataset(dest)
    assert ds.condition_days.get("rain", 0) == 0
    assert ds.unknown_weather_sales_count > 0

    rain_seg = analyze_segments(ds, "rain")
    assert rain_seg["status"] == "insufficient_data"
    assert rain_seg["winner"] is None
    assert "No observed history days" in rain_seg["runner_up_reason"]


def test_mutated_fixture_changes_digest_and_counts(tmp_path: Path):
    base_ds = load_dataset(DATA_DIR)
    dest = _copy_fixture(tmp_path)

    # Add a new customer belonging to another merchant (should be filtered out)
    # and add 2 extra rain orders for a Neutral buyer -> verify live recomputation
    cust_file = dest / "customers.csv"
    with cust_file.open("a", encoding="utf-8") as f:
        f.write("C9001,OTHER-999,Saddar\n")
        f.write("C9002,PES-001,Saddar\n")

    sales_file = dest / "sales.csv"
    with sales_file.open("a", encoding="utf-8") as f:
        f.write("S90001,C9001,2026-12-01,1500,chai\n")
        for i, dt in enumerate(["2026-12-01", "2026-12-03", "2026-12-05", "2026-12-07"]):
            f.write(f"S9001{i},C9002,{dt},1600,chai\n")

    mod_ds = load_dataset(dest)
    assert mod_ds.fixture_digest != base_ds.fixture_digest
    assert len(mod_ds.customers_by_id) == 901
    assert mod_ds.ignored_other_merchant_customers == 1
    assert mod_ds.ignored_other_merchant_sales == 1

    seg = analyze_segments(mod_ds, "rain")
    rain_group = next(s for s in seg["segments"] if s["group_id"] == "rainy_day_buyers")
    assert rain_group["distinct_customers"] == 301


def test_unequal_weather_exposure_normalized_rates(tmp_path: Path):
    dest = tmp_path / "unequal"
    dest.mkdir()
    (dest / "merchant_config.json").write_text(
        json.dumps(
            {
                "merchant_id": "M1",
                "merchant_name": "Test Cafe",
                "budget_pkr": 10000,
                "max_discount_pct": 20,
                "min_margin_pct": 15,
                "regular_price_pkr": 1000,
                "base_cost_pkr": 500,
                "bundle_extra_cost_pkr": 50,
            }
        ),
        encoding="utf-8",
    )
    # 10 sunny days, only 2 rain days
    history = [{"date": f"2026-12-{d:02d}", "condition": "sunny"} for d in range(1, 11)]
    history += [{"date": "2026-12-11", "condition": "rain"}, {"date": "2026-12-12", "condition": "rain"}]
    (dest / "weather_mock.json").write_text(
        json.dumps(
            {
                "history": history,
                "forecast": {"date": "2026-12-20", "condition": "rain", "temp_c": 12},
                "replacement": {"date": "2026-12-20", "condition": "sunny", "temp_c": 24},
            }
        ),
        encoding="utf-8",
    )
    (dest / "customers.csv").write_text("customer_id,merchant_id,area\nC1,M1,A\n", encoding="utf-8")
    # C1 buys 2 times on rain days (1.0/day) and 2 times on sunny days (0.2/day)
    # Raw share would be 50/50 (Neutral), normalized share is 1.0/(1.0+0.2) = 83.33% (Rainy-day buyer!)
    (dest / "sales.csv").write_text(
        "sale_id,customer_id,date,amount_pkr,item\n"
        "S1,C1,2026-12-11,1000,chai\n"
        "S2,C1,2026-12-12,1000,chai\n"
        "S3,C1,2026-12-01,1000,iced tea\n"
        "S4,C1,2026-12-02,1000,iced tea\n",
        encoding="utf-8",
    )

    ds = load_dataset(dest)
    seg = analyze_segments(ds, "rain")
    assert seg["partial_weather_coverage"] is False
    assert seg["winner"]["group_id"] == "rainy_day_buyers"
    assert seg["winner"]["rain_share_pct"] == 83.33
    assert any("Unequal exposure" in n for n in seg["data_notes"])
