"""P3 tests: Gemini tool loop with fake adapter, hallucinated IDs, timeouts, fallback, session isolation & approvals."""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest

from app.agent import run_decision_agent
from app.data_loader import load_dataset
from app.session_store import SessionError, SessionStore

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def _make_full_tool_fake_adapter(pick_winner: bool = True, override_candidate: str | None = None, bad_evidence: str | None = None):
    """Fake model adapter executing all 4 allowed tools then returning structured JSON."""
    seq = ["get_forecast", "get_limits", "analyze_segments", "evaluate_offers"]

    def step(transcript, turn_num):
        if turn_num <= len(seq):
            return {"type": "tool_call", "name": seq[turn_num - 1], "args": {}}
        tool_results = {t["name"]: t["result"] for t in transcript if t["role"] == "tool_result"}
        ev = tool_results["evaluate_offers"]
        cid = override_candidate if override_candidate is not None else (ev["winner_candidate_id"] if pick_winner else None)
        ev_ids = [
            tool_results["get_forecast"]["evidence_id"],
            tool_results["get_limits"]["evidence_id"],
            tool_results["analyze_segments"]["evidence_id"],
            ev["evidence_id"],
        ]
        if bad_evidence:
            ev_ids.append(bad_evidence)
        return {
            "type": "final",
            "content": {
                "candidate_id": cid,
                "evidence_ids": ev_ids,
                "rejected_alternatives": [],
                "reason_codes": ["TOP_OFFER"],
                "change_summary": "Verified via tool loop.",
                "approval_required": False,  # Server MUST force True!
                "summary": f"Recommended {cid} based on tool results.",
                "data_request": None,
            },
        }

    return step


def test_fake_gemini_tool_loop_validates_and_forces_approval():
    ds = load_dataset(DATA_DIR)
    store = SessionStore()
    session = store.create(ds.policy, ds.forecast)

    result = run_decision_agent(ds, session, model_step_fn=_make_full_tool_fake_adapter())
    assert result["mode"] == "gemini_adapter_test"
    assert result["decision"]["approval_required"] is True
    assert result["decision"]["candidate_id"] == "rain_chai_bundle_10"
    assert [r["tool"] for r in result["tool_receipts"]] == [
        "get_forecast",
        "get_limits",
        "analyze_segments",
        "evaluate_offers",
    ]


def test_hallucinated_candidate_id_triggers_honest_fallback():
    ds = load_dataset(DATA_DIR)
    store = SessionStore()
    session = store.create(ds.policy, ds.forecast)

    fake = _make_full_tool_fake_adapter(override_candidate="invented_super_deal_99")
    result = run_decision_agent(ds, session, model_step_fn=fake)
    assert result["mode"] == "local_fallback"
    assert result["mode_label"] == "Local rules · Gemini unavailable"
    assert "invented_super_deal_99" in result["fallback_reason"]
    # Fallback still returns verified winner from tool evaluation
    assert result["decision"]["candidate_id"] == "rain_chai_bundle_10"


def test_hallucinated_evidence_id_triggers_fallback():
    ds = load_dataset(DATA_DIR)
    store = SessionStore()
    session = store.create(ds.policy, ds.forecast)

    fake = _make_full_tool_fake_adapter(bad_evidence="fake-evidence-999")
    result = run_decision_agent(ds, session, model_step_fn=fake)
    assert result["mode"] == "local_fallback"
    assert "fake-evidence-999" in result["fallback_reason"]


def test_unknown_tool_and_override_args_rejected_and_fallback():
    ds = load_dataset(DATA_DIR)
    store = SessionStore()
    session = store.create(ds.policy, ds.forecast)

    def bad_tool(transcript, turn_num):
        return {"type": "tool_call", "name": "send_sms_blast", "args": {}}

    r1 = run_decision_agent(ds, session, model_step_fn=bad_tool)
    assert r1["mode"] == "local_fallback"
    assert "send_sms_blast" in r1["fallback_reason"]

    def bad_args(transcript, turn_num):
        return {"type": "tool_call", "name": "evaluate_offers", "args": {"budget_pkr": 999999}}

    r2 = run_decision_agent(ds, session, model_step_fn=bad_args)
    assert r2["mode"] == "local_fallback"
    assert "budget_pkr" in r2["fallback_reason"]


def test_model_retry_succeeds_after_single_invalid_json():
    ds = load_dataset(DATA_DIR)
    store = SessionStore()
    session = store.create(ds.policy, ds.forecast)
    seq = ["get_forecast", "get_limits", "analyze_segments", "evaluate_offers"]

    def flaky_step(transcript, turn_num):
        if turn_num <= len(seq):
            return {"type": "tool_call", "name": seq[turn_num - 1], "args": {}}
        if turn_num == 5:
            return {"type": "final", "content": "{not valid json"}
        tool_results = {t["name"]: t["result"] for t in transcript if t["role"] == "tool_result"}
        ev = tool_results["evaluate_offers"]
        return {
            "type": "final",
            "content": {
                "candidate_id": ev["winner_candidate_id"],
                "evidence_ids": [ev["evidence_id"]],
                "rejected_alternatives": [],
                "reason_codes": ["RETRY_OK"],
                "change_summary": "Recovered on retry.",
                "approval_required": True,
                "summary": "Grounded after retry.",
                "data_request": None,
            },
        }

    res = run_decision_agent(ds, session, model_step_fn=flaky_step)
    assert res["mode"] == "gemini_adapter_test"
    assert res["decision"]["reason_codes"] == ["RETRY_OK"]


def test_simulated_timeout_then_recovery():
    ds = load_dataset(DATA_DIR)
    store = SessionStore()
    session = store.create(ds.policy, ds.forecast)

    r_timeout = run_decision_agent(ds, session, simulate_timeout=True)
    assert r_timeout["mode"] == "local_fallback"
    assert "timeout" in r_timeout["fallback_reason"].lower()

    r_retry = run_decision_agent(ds, session, model_step_fn=_make_full_tool_fake_adapter())
    assert r_retry["mode"] == "gemini_adapter_test"
    assert r_retry["fallback_reason"] is None


def test_session_isolation_stale_and_duplicate_approval_blocked():
    ds = load_dataset(DATA_DIR)
    store = SessionStore()
    s1 = store.create(ds.policy, ds.forecast)
    s2 = store.create(ds.policy, ds.forecast)

    r1 = run_decision_agent(ds, s1)
    winner = r1["evaluation"]["winner"]
    rev1 = s1.revision

    # First approval creates 1 receipt
    receipt, created = store.record_approval(s1, winner["candidate_id"], rev1, winner, "Rainy-day buyers")
    assert created is True
    assert receipt["external_sends"] == 0
    assert len(s1.receipts) == 1

    # Second identical click returns existing receipt with created=False
    receipt2, created2 = store.record_approval(s1, winner["candidate_id"], rev1, winner, "Rainy-day buyers")
    assert created2 is False
    assert receipt2["receipt_id"] == receipt["receipt_id"]
    assert len(s1.receipts) == 1

    # Cross-session approval blocked (s2 has no pending decision)
    with pytest.raises(SessionError) as exc:
        store.record_approval(s2, winner["candidate_id"], rev1, winner, "Rainy-day buyers")
    assert exc.value.code == "NO_PENDING_DECISION"

    # Forecast change invalidates old approval & marks receipt historical
    store.apply_forecast_change(s1, ds.replacement)
    assert s1.revision == rev1 + 1
    assert s1.receipts[0]["state"] == "historical"

    # Stale revision approval blocked
    with pytest.raises(SessionError) as exc2:
        store.record_approval(s1, winner["candidate_id"], rev1, winner, "Rainy-day buyers")
    assert exc2.value.code == "STALE_REVISION"


def test_expired_session_rejected():
    ds = load_dataset(DATA_DIR)
    store = SessionStore()
    s = store.create(ds.policy, ds.forecast)
    store.expire_now(s.session_id)

    with pytest.raises(SessionError) as exc:
        store.get(s.session_id)
    assert exc.value.code == "SESSION_EXPIRED"


def test_infeasible_winner_from_model_rejected():
    ds = load_dataset(DATA_DIR)
    store = SessionStore()
    zero_policy = replace(ds.policy, budget_pkr=Decimal("0"))
    session = store.create(zero_policy, ds.forecast)

    fake = _make_full_tool_fake_adapter(override_candidate="rain_chai_bundle_10")
    res = run_decision_agent(ds, session, model_step_fn=fake)
    assert res["mode"] == "local_fallback"
    assert res["decision"]["candidate_id"] is None
    assert res["evaluation"]["status"] == "no_feasible_plan"
