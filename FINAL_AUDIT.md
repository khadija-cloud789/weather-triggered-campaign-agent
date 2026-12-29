# Final Judging Audit — Weather-Triggered AIOps Campaign Agent

**Participant:** Khadija · **Category:** Category 2 — AI Agents for Merchant Growth  
**Audit Basis:** Verified local source, `python -m pytest -q` (`33 passed`), and live browser QA (`1280×800` & `390×844`). Cloud & manual submission items are marked honestly as `BLOCKED` or `PARTIAL` until executed.

---

## 1. Agent Quality (30 Marks)

| Criterion | Status | Supporting Evidence | Gaps / Recommended Action |
|---|---|---|---|
| Multi-step planning | **PASS (local)** | `app/agent.py` (`_run_tool_loop`, max 6 turns, 1 retry) | Verify live Vertex AI multi-turn run in P6 |
| Real tool calling | **PARTIAL** | 4 typed read-only tools (`get_forecast`, `get_limits`, `analyze_segments`, `evaluate_offers`) verified with fake adapter in `tests/test_agent_and_state.py` | Live `google-genai` Vertex AI call blocked until P6 project/ADC |
| Multiple linked data sources | **PASS** | `app/data_loader.py` joins `customers.csv` (900), `sales.csv` (5,400), `weather_mock.json` (20 days), `merchant_config.json` | None |
| Adaptive replanning | **PASS** | Forecast shift (`rain→sunny`), rejection (`8% / Rs 30,000`), and `historical` receipt invalidation verified in `tests/test_api.py` & browser | None |
| Human approval | **PASS** | Server-side recomputation in `POST /api/approve`, blocks stale/cross-session/duplicate/infeasible approvals | None |
| Successful challenge test | **PASS (local)** | Steps 1–6 verified in `tests/test_api.py` and live browser (`http://127.0.0.1:8080`) | Repeat on public Cloud Run URL in P6 |

## 2. Usefulness (25 Marks)

| Criterion | Status | Supporting Evidence | Gaps / Recommended Action |
|---|---|---|---|
| Real merchant problem | **PASS** | Peshawar café promo budgeting (`PES-001`) with non-causal caveats and decline option | None |
| Traceable business calculations | **PASS** | `app/engine.py` uses `Decimal` + integer paisa (`ROUND_HALF_UP`), expandable "Show the math", and drill-down modal (`sale_id`, `customer_id`, `date`) | None |
| Customer targeting | **PASS** | Exposure-normalized classification (`Rainy-day buyers`, `Sunny-day buyers`, `Neutral` — 300 each) + runner-up explanation | None |
| Budget protection | **PASS** | Checks uncapped reserve before resizing to `floor(budget / unit_cost)`, enforces coupon count, blocks zero budget | None |
| Margin protection | **PASS** | Blocks `margin < min_margin_pct` (`60%` test verified) and `net_price <= 0` | None |
| Actionable recommendations | **PASS** | Compares Option A vs B alongside same-audience no-offer contribution & negative-delta warning | None |

## 3. Working Deployment (25 Marks)

| Criterion | Status | Supporting Evidence | Gaps / Recommended Action |
|---|---|---|---|
| Google Cloud Run deployment | **PASS** | `weather-campaign-agent` (`weather-campaign-agent-00001-l5s`) deployed on `gdp-event-voroc6` (`asia-south1`) | None |
| Public URL | **PASS** | `https://weather-campaign-agent-497443113484.asia-south1.run.app` (`HTTP 200`, `19,609` bytes) | None |
| Real Gemini integration | **PASS** | `gemini-3-flash-preview` (`global`, Vertex AI ADC) — verified **`Gemini Live`** on Rain, Sunny, Reject/Revise & Promo Copy | Capture Console API metrics screenshot for `3-deploy/` |
| Organizer credits | **PASS** | `billingEnabled: true` on `014CB1-BDE758-A17373` (`GDP Event Credit`, `OPEN: True`) | Capture `1-credits/` OS-clock screenshot |
| Stable application behavior | **PASS** | `37 passed` pytest; live E2E passed (`SIM-EPWLUF-R3-01`, duplicate `409`, `historical` invalidation, CSV `200`) | None |

## 4. Experience and Demo (20 Marks)

| Criterion | Status | Supporting Evidence | Gaps / Recommended Action |
|---|---|---|---|
| Professional interface | **PASS** | Calm high-contrast dashboard (`app/templates/index.html`, `app/static/styles.css`) | None |
| Clear user experience | **PASS** | Hero decision strip, side-by-side diff panel, rejected originals section, activity timeline | None |
| Responsive design | **PASS** | Verified at `1280×800` and `390×844` (`horizontalScrolled: false`) | Optionally spot-check `1920×1080` and `768px` on live Cloud Run URL |
| Understandable explanations | **PASS** | Runner-up reasons, non-causal caveats, illustrative lift labels, honest fallback badge | None |
| Effective live demonstration | **PARTIAL** | `DEMO_SCRIPT.md` (150s + Roman Urdu rehearsal) prepared | Record 2–3 min video at live Cloud Run URL and capture `>= 8` OS-clock screenshots |
