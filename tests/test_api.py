"""P5 end-to-end API tests covering all 6 custom challenge steps, security headers, and nondefault PORT."""

from __future__ import annotations

import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from app.server import create_app

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def test_healthz_and_security_headers():
    app = create_app(data_dir=DATA_DIR)
    client = app.test_client()

    r = client.get("/healthz")
    assert r.status_code == 200
    body = r.get_json()
    assert body["status"] == "ok"
    assert body["customers"] == 900
    assert body["sales"] == 5400
    assert body["history_days"] == 20
    assert r.headers.get("X-Content-Type-Options") == "nosniff"
    assert r.headers.get("X-Frame-Options") == "DENY"
    assert "script-src 'self'" in (r.headers.get("Content-Security-Policy") or "")

    home = client.get("/")
    assert home.status_code == 200
    assert b"Weather-Triggered AIOps Campaign Agent" in home.data


def test_full_six_step_custom_challenge_flow():
    app = create_app(data_dir=DATA_DIR)
    client = app.test_client()

    # Create session
    st = client.get("/api/state").get_json()
    sid = st["session_id"]

    # Step 1: Analyze rain -> rainy buyers, two costed offers, evidence, no automatic launch
    r1 = client.post("/api/analyze", json={"session_id": sid})
    assert r1.status_code == 200
    d1 = r1.get_json()
    assert d1["revision"] == 1
    assert d1["forecast"]["condition"] == "rain"
    assert d1["segments"]["winner"]["group_id"] == "rainy_day_buyers"
    assert len(d1["evaluation"]["offers"]) == 2
    assert d1["receipts"] == []  # No automatic launch
    assert d1["mode"] == "local_fallback"
    assert d1["mode_label"] == "Local rules · Gemini unavailable"

    # Drill-down works for contributing IDs and dates
    dd = client.get(f"/api/drilldown?session_id={sid}&group_id=rainy_day_buyers&limit=5&offset=0")
    assert dd.status_code == 200
    assert len(dd.get_json()["rows"]) == 5

    # Approve rain once first? Let's test changing forecast invalidates it when replaced
    rain_win = d1["evaluation"]["winner"]["candidate_id"]
    ap_rain = client.post("/api/approve", json={"session_id": sid, "candidate_id": rain_win, "revision": d1["revision"]})
    assert ap_rain.status_code == 200
    assert ap_rain.get_json()["receipt"]["state"] == "active_simulated"

    # Step 2: Replace forecast with sunny -> same date, updated temp, sunny audience & menu, old approval blocked
    r2 = client.post("/api/forecast", json={"session_id": sid, "event": "replacement"})
    assert r2.status_code == 200
    d2 = r2.get_json()
    assert d2["revision"] == 2
    assert d2["forecast"]["date"] == "2026-12-29"
    assert d2["forecast"]["condition"] == "sunny"
    assert d2["forecast"]["temp_c"] == 26
    assert d2["segments"]["winner"]["group_id"] == "sunny_day_buyers"
    names = " ".join(o["name"] for o in d2["evaluation"]["offers"])
    assert "Iced Coffee" in names and "Lemonade" in names
    assert d2["receipts"][0]["state"] == "historical"

    # Attempt stale rain approval -> blocked!
    stale_ap = client.post("/api/approve", json={"session_id": sid, "candidate_id": rain_win, "revision": 1})
    assert stale_ap.status_code == 409

    # Step 3: Reject and set 8% plus Rs 30,000 -> both originals fail discount check, new feasible alternatives
    r3 = client.post(
        "/api/reject",
        json={
            "session_id": sid,
            "reason": "Too expensive and discount too high",
            "max_discount_pct": 8,
            "budget_pkr": 30000,
        },
    )
    assert r3.status_code == 200
    d3 = r3.get_json()
    assert d3["revision"] == 3
    assert len(d3["evaluation"]["rejected_originals"]) == 2
    for ro in d3["evaluation"]["rejected_originals"]:
        codes = {b["code"] for b in ro["post_resize_blockers"]}
        assert "DISCOUNT_EXCEEDS_CAP" in codes
        assert ro["compliant_with_policy"] is False

    offers3 = {o["slot"]: o for o in d3["evaluation"]["offers"]}
    assert offers3["A"]["discount_pct"] == "8.00"
    assert offers3["A"]["reachable_customers"] == 250
    assert offers3["B"]["discount_pct"] == "5.00"
    assert offers3["B"]["reachable_customers"] == 285

    # Step 4: Approve valid revision TWICE -> one in-app receipt, zero external sends
    rev3_winner = d3["evaluation"]["winner"]["candidate_id"]
    ap1 = client.post("/api/approve", json={"session_id": sid, "candidate_id": rev3_winner, "revision": 3})
    assert ap1.status_code == 200
    body1 = ap1.get_json()
    assert body1["duplicate_blocked"] is False
    assert body1["receipt"]["external_sends"] == 0
    receipt_id_1 = body1["receipt"]["receipt_id"]

    ap2 = client.post("/api/approve", json={"session_id": sid, "candidate_id": rev3_winner, "revision": 3})
    assert ap2.status_code == 409
    body2 = ap2.get_json()
    assert body2["duplicate_blocked"] is True
    assert body2["receipt"]["receipt_id"] == receipt_id_1
    assert len([r for r in body2["receipts"] if r["revision"] == 3]) == 1

    # Step 4b: Change forecast again -> old receipt becomes historical, new campaign requires fresh approval
    r4b = client.post("/api/forecast", json={"session_id": sid, "event": "baseline"})
    assert r4b.status_code == 200
    d4b = r4b.get_json()
    assert d4b["revision"] == 4
    assert d4b["forecast"]["condition"] == "rain"
    rev3_receipt = next(r for r in d4b["receipts"] if r["revision"] == 3)
    assert rev3_receipt["state"] == "historical"
    assert d4b["decision"]["approval_required"] is True
    stale_rev3 = client.post("/api/approve", json={"session_id": sid, "candidate_id": rev3_winner, "revision": 3})
    assert stale_rev3.status_code == 409

    # Step 5: Reset, set zero budget -> no eligible paid offer, approval blocked
    r_reset = client.post("/api/reset", json={"session_id": sid}).get_json()
    assert r_reset["revision"] == 1
    assert r_reset["forecast"]["condition"] == "rain"

    r5 = client.post("/api/limits", json={"session_id": sid, "budget_pkr": 0})
    assert r5.status_code == 200
    d5 = r5.get_json()
    assert d5["evaluation"]["status"] == "no_feasible_plan"
    assert d5["evaluation"]["winner"] is None

    blocked_ap = client.post("/api/approve", json={"session_id": sid, "candidate_id": "rain_chai_bundle_10", "revision": d5["revision"]})
    assert blocked_ap.status_code == 409

    # Step 6: Simulate model timeout then retry
    r6a = client.post("/api/analyze", json={"session_id": sid, "simulate_timeout": True})
    assert r6a.status_code == 200
    assert r6a.get_json()["mode"] == "local_fallback"
    assert "timeout" in r6a.get_json()["fallback_reason"].lower()

    r6b = client.post("/api/analyze", json={"session_id": sid, "simulate_timeout": False})
    assert r6b.status_code == 200
    assert r6b.get_json()["mode"] == "local_fallback"  # Honest because live Gemini not configured locally


def test_cross_origin_post_blocked():
    app = create_app(data_dir=DATA_DIR)
    client = app.test_client()
    r = client.post(
        "/api/analyze",
        json={},
        headers={"Origin": "https://evil.example"},
    )
    assert r.status_code == 403
    assert r.get_json()["code"] == "CROSS_ORIGIN_BLOCKED"


def test_expired_session_endpoint_and_recovery():
    app = create_app(data_dir=DATA_DIR)
    client = app.test_client()
    sid = client.get("/api/state").get_json()["session_id"]

    exp = client.post("/api/simulate_expire", json={"session_id": sid})
    assert exp.status_code == 200

    check = client.get(f"/api/state?session_id={sid}")
    assert check.status_code == 410
    assert check.get_json()["code"] == "SESSION_EXPIRED"


def test_nondefault_port_startup():
    env = os.environ.copy()
    env["PORT"] = "8097"
    proc = subprocess.Popen(
        [sys.executable, "-m", "app.server"],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=str(Path(__file__).resolve().parent.parent),
    )
    try:
        ok = False
        for _ in range(30):
            try:
                with urllib.request.urlopen("http://127.0.0.1:8097/healthz", timeout=1) as resp:
                    if resp.status == 200:
                        ok = True
                        break
            except Exception:
                time.sleep(0.2)
        assert ok, "Server did not start on nondefault PORT=8097"
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
