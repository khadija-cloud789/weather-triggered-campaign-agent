"""Regression & feature tests for Phase A–G upgrades."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from app.agent import run_decision_agent
from app.data_loader import load_dataset
from app.server import create_app
from app.session_store import SessionStore

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def test_evaluate_offers_disallowed_args_triggers_bounded_retry_and_recovers():
    """Regression test for production DecisionValidationError: model sends disallowed args once, then corrects."""
    ds = load_dataset(DATA_DIR)
    store = SessionStore()
    session = store.create(ds.policy, ds.forecast)

    def retrying_adapter(transcript, turn_num):
        if turn_num == 1:
            return {"type": "tool_call", "name": "get_forecast", "args": {}}
        if turn_num == 2:
            return {"type": "tool_call", "name": "get_limits", "args": {}}
        if turn_num == 3:
            return {"type": "tool_call", "name": "analyze_segments", "args": {}}
        if turn_num == 4:
            # Simulates the exact production bug: model sends disallowed arg on evaluate_offers
            return {"type": "tool_call", "name": "evaluate_offers", "args": {"forecast": "rain"}}
        if turn_num == 5:
            # Model self-corrects after receiving structured retry instruction
            return {"type": "tool_call", "name": "evaluate_offers", "args": {}}

        results = {t["name"]: t["result"] for t in transcript if t["role"] == "tool_result" and "evidence_id" in t["result"]}
        ev = results["evaluate_offers"]
        return {
            "type": "final",
            "content": {
                "candidate_id": ev["winner_candidate_id"],
                "evidence_ids": [
                    results["get_forecast"]["evidence_id"],
                    results["get_limits"]["evidence_id"],
                    results["analyze_segments"]["evidence_id"],
                    ev["evidence_id"],
                ],
                "rejected_alternatives": [],
                "reason_codes": ["RETRY_RECOVERED"],
                "change_summary": "Recovered after corrective tool retry.",
                "approval_required": True,
                "summary": f"Recommended {ev['winner_candidate_id']}.",
                "data_request": None,
            },
        }

    out = run_decision_agent(ds, session, model_step_fn=retrying_adapter)
    assert out["mode"] == "gemini_adapter_test"
    assert out["decision"]["candidate_id"] == "rain_chai_bundle_10"
    assert any(r["result_ref"] == "RETRY_REJECTED" for r in out["tool_receipts"])


def test_initial_state_shows_ready_to_analyze():
    app = create_app(data_dir=DATA_DIR)
    client = app.test_client()
    st = client.get("/api/state").get_json()
    assert st["mode"] == "ready"
    assert st["mode_label"] == "Ready to analyze"


def test_profit_optimization_recommends_no_campaign_when_delta_negative():
    app = create_app(data_dir=DATA_DIR)
    client = app.test_client()
    sid = client.get("/api/state").get_json()["session_id"]

    res = client.post(
        "/api/limits",
        json={
            "session_id": sid,
            "budget_pkr": 30000,
            "max_discount_pct": 8,
            "min_margin_pct": 20,
            "objective": "maximize_profit",
            "label": "Profit optimization test",
        },
    )
    assert res.status_code == 200
    data = res.get_json()
    ev = data["evaluation"]
    assert ev["objective"] == "maximize_profit"
    assert ev["no_campaign_recommended"] is True
    assert ev["recommended_action"] == "no_campaign"
    assert "NO_CAMPAIGN_RECOMMENDED" in data["decision"]["reason_codes"]

    winner = ev["winner"]
    assert winner["expected_revenue_pkr"] is not None
    assert winner["discount_cost_pkr"] is not None
    assert winner["break_even_lift_pct"] is not None
    assert Decimal(winner["break_even_lift_pct"]) > 0
    assert winner["budget_utilization_pct"] is not None
    assert winner["financial_risk"] in ("Low", "Moderate", "High")


def test_interactive_controls_assistant_copy_and_csv():
    app = create_app(data_dir=DATA_DIR)
    client = app.test_client()
    sid = client.get("/api/state").get_json()["session_id"]

    # Custom selling price, cost, budget & segment
    r = client.post(
        "/api/limits",
        json={
            "session_id": sid,
            "budget_pkr": 20000,
            "max_discount_pct": 12,
            "min_margin_pct": 20,
            "regular_price_pkr": 1800,
            "base_cost_pkr": 900,
            "objective": "balanced",
            "target_group_id": "sunny_day_buyers",
        },
    )
    assert r.status_code == 200
    d = r.get_json()
    assert Decimal(d["policy"]["budget_pkr"]) == Decimal("20000")
    assert Decimal(d["policy"]["regular_price_pkr"]) == Decimal("1800")
    assert d["target_segment_override"] == "sunny_day_buyers"
    assert d["evaluation"]["target_group_id"] == "sunny_day_buyers"

    # Assistant (Roman Urdu & English)
    a1 = client.post("/api/assistant", json={"session_id": sid, "message": "Mera budget Rs 20,000 hai"})
    assert a1.status_code == 200
    assert "20,000" in a1.get_json()["reply"]
    assert a1.get_json()["simulation_only"] is True

    a2 = client.post("/api/assistant", json={"session_id": sid, "message": "Compare both campaigns"})
    assert a2.status_code == 200
    assert "break-even" in a2.get_json()["reply"].lower()

    # Promo copy preview
    cp = client.post("/api/copy", json={"session_id": sid})
    assert cp.status_code == 200
    cp_data = cp.get_json()
    assert cp_data["simulation_only"] is True
    assert cp_data["external_sends"] == 0
    assert cp_data["promo_message"]

    # CSV export
    csv_r = client.get(f"/api/export/csv?session_id={sid}")
    assert csv_r.status_code == 200
    assert "text/csv" in csv_r.headers["Content-Type"]
    text = csv_r.data.decode("utf-8")
    assert "Break-Even Lift %" in text
    assert "Incremental Delta PKR" in text

    # Favicon returns 204
    assert client.get("/favicon.ico").status_code == 204
