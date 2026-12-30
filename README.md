# Weather-Triggered AIOps Campaign Agent

- **Participant:** Khadija  
- **Event:** GDG Peshawar BuildSprint 2026  
- **Category:** Category 2 — AI Agents for Merchant Growth  
- **Development Tool:** Google Antigravity  
- **Deployment Target:** Google Cloud Run (`asia-south1`) · **AI Platform:** Gemini via Vertex AI (ADC)  
- **Suggested GitHub Repo:** `weather-triggered-campaign-agent`

---

## 1. Problem Statement
A Peshawar café merchant (*Chai Khana & Co. (fictional)*, `PES-001`) wants to run a one-day weather-triggered offer tomorrow without overspending budget (`Rs 50,000`), breaking discount caps (`25%`), or violating minimum margin (`20%`). When the weather forecast shifts unexpectedly or the owner tightens terms, static campaign plans recommend the wrong audience and menu—or quietly overspend.

## 2. Proposed Solution
**Weather-Triggered AIOps Campaign Agent** is a human-in-the-loop merchant decision agent powered by Gemini on Vertex AI and deterministic `Decimal` financial verification. It joins historical customer and sales records with weather history, evaluates two comparable offers against all limits, adapts automatically when forecasts or constraints change, and requires explicit merchant approval before recording a single in-app simulation receipt.

## 3. Main Features
- **Weather-linked buyer segmentation** across 900 customers and 5,400 historical orders (with exposure normalization and record-level drill-down).
- **Fair two-offer comparison** with uncapped full-audience checks before coupon-cap resizing, plus same-audience no-offer contribution comparison.
- **Adaptive replanning** when rain shifts to sunshine or when a merchant rejects proposals with tighter limits (`8%` cap, `Rs 30,000` budget).
- **Bounded Gemini tool loop** (`get_forecast`, `get_limits`, `analyze_segments`, `evaluate_offers`) with strict server validation and honest **`Gemini Live`** vs **`Local rules · Gemini unavailable`** mode badges.
- **Safe simulation-only approval** with revision tracking, stale/duplicate/cross-session blocking, and zero external messages or payments.

---

## 4. Technical Architecture

```mermaid
flowchart LR
    UI["Merchant Dashboard<br/>(HTML / CSS / JS, safe DOM)"] --> API["Flask Server (app/server.py)<br/>same-origin · CSP · rate limit"]
    API --> STORE["Session Store (app/session_store.py)<br/>locked · TTL · revisions · receipts"]
    API --> AGENT["Agent Orchestrator (app/agent.py)<br/>max 6 turns · 1 retry · fallback"]
    AGENT --> SDK["Google Gen AI SDK (google-genai)<br/>Vertex AI ADC (no API key)"]
    AGENT --> TOOLS["Read-only Session Tools<br/>get_forecast · get_limits<br/>analyze_segments · evaluate_offers"]
    TOOLS --> LOADER["Data Loader (app/data_loader.py)<br/>strict joins · normalization · drill-down"]
    TOOLS --> ENGINE["Decision Engine (app/engine.py)<br/>Decimal / integer paisa arithmetic"]
    LOADER --> DATA["data/ (synthetic fixtures)<br/>customers.csv · sales.csv<br/>weather_mock.json · merchant_config.json"]
```

## 5. Gemini Integration & Agent Workflow
- Configured via `google-genai` (`vertexai=True`) using **Application Default Credentials (ADC)**—no Gemini API key and no client-side secrets.
- Environment variables: `GOOGLE_GENAI_USE_ENTERPRISE=1`, `GOOGLE_CLOUD_PROJECT`, `GOOGLE_CLOUD_LOCATION=global`, configurable `GEMINI_MODEL` (default `gemini-3-flash-preview`), `GEMINI_TIMEOUT_SECONDS=15`.
- **Bounded tool loop (`MAX_MODEL_TURNS=6`, `MAX_OUTPUT_RETRIES=1`):** Gemini plans which read-only tools to invoke, interprets verified aggregate statistics (never raw customer PII tables), and returns structured JSON citing exact `evidence_id` values.
- **Server validation:** Rejects unknown tools, override arguments, invented IDs, stale revisions, and infeasible winners.
- **Honest mode badges:** Displays **`Gemini Live`** *only* when a real Vertex AI request succeeds; otherwise displays **`Local rules · Gemini unavailable`** and falls back deterministically.

## 6. Tools & Data Sources
- `data/merchant_config.json` — `PES-001`, budget `Rs 50,000`, max discount `25%`, min margin `20%`, regular price `Rs 1,500`, base cost `Rs 825`, bundle extra cost `Rs 30`.
- `data/customers.csv` — `900` unique buyers (`PES-001`).
- `data/sales.csv` — `5,400` unique sales joined by `customer_id` and `date`.
- `data/weather_mock.json` — `20` historical days (`10` rain, `10` sunny), baseline forecast (`2026-12-29`, `rain`, `14°C`), and replacement (`2026-12-29`, `sunny`, `26°C`). Forecast events are kept strictly separate from history.

## 7. Customer Segmentation
- Buyers with `>= 4` known-weather orders and `>= 65%` exposure-normalized rainy rate share → **Rainy-day buyers** (`300` buyers, `1,357` rain orders, `0.4523 orders/rain day/buyer`).
- Buyers with `>= 65%` normalized sunny rate share → **Sunny-day buyers** (`300` buyers, `1,359` sunny orders, `0.4530 orders/sunny day/buyer`).
- Remaining buyers → **Neutral** (`300` buyers, `900` rain / `900` sunny orders).
- **Non-causal note:** Historical correlation does not prove weather causes sales lift.

## 8. Campaign Calculations & Constraints
Using `Decimal` rounded once per sale to integer paisa (`ROUND_HALF_UP`):
- `discount = round_paisa(P × d)`, `net_price = P − discount`, `unit_contribution = net_price − C − E`, `margin = unit_contribution / net_price`
- `unit_cost = discount + E`, `uncapped_reserve = N × unit_cost`
- `reachable = min(N, floor(budget / unit_cost))` (when `unit_cost > 0`; zero-cost avoids division by zero)
- Illustrative one-day lift (labeled assumption, not measured): `15%` for Offer A at `15%` off and `10%` for Offer B at `10%` off, scaled linearly with discount rate.

| Scenario | Offer | Discount | Net Price | Margin | Full Reserve (300) | Reachable | Capped Reserve | Status |
|---|---|---:|---:|---:|---:|---:|---:|---|
| Rain (`Rs 50,000`, `25%`) | A: Hot-Drink Combo | 15% | Rs 1,275 | `450/1,275` (35.29%) | Rs 67,500 | 222 | Rs 49,950 | Feasible (capped) |
| Rain (`Rs 50,000`, `25%`) | B: Chai Bundle + Add-on | 10% | Rs 1,350 | `495/1,350` (36.67%) | Rs 54,000 | 277 | Rs 49,860 | **Winner** (capped) |
| Revised (`Rs 30,000`, `8%`) | A: Revised 8% | 8% | Rs 1,380 | 40.22% | Rs 36,000 | 250 | Rs 30,000 | Feasible (capped) |
| Revised (`Rs 30,000`, `8%`) | B: Revised 5% | 5% | Rs 1,425 | 40.00% | Rs 31,500 | 285 | Rs 29,925 | **Winner** (capped) |
| Revised (`Rs 30,000`, `8%`) | Originals (`15%`, `10%`) | 15% / 10% | — | — | — | — | — | **Rejected** (`DISCOUNT_EXCEEDS_CAP`) |

## 9. Human-in-the-Loop Approval & Replanning
- Every change increments the server `revision`, invalidates pending recommendations, and marks prior active receipts `historical`.
- `POST /api/approve` recomputes constraints server-side, blocks stale/cross-session/infeasible/duplicate clicks (`HTTP 409`), and records one in-app receipt (`external_sends: 0`).
- Rejecting a proposal preserves the active weather, records the reason, applies updated limits, evaluates the rejected originals under the new limits, and generates compliant alternatives (or an honest `no_feasible_plan` blocker state).

---

## 10. Installation & Local Development (Windows PowerShell)

```powershell
# Install dependencies (for local live Gemini testing, optional offline)
python -m pip install -r requirements.txt

# Run full offline automated test suite
python -m pytest -q

# Start local Flask server (0.0.0.0:8080)
python -m app.server

# Start on a custom port
$env:PORT = "8097"; python -m app.server
```

Local URL: `http://127.0.0.1:8080` · Health check: `http://127.0.0.1:8080/healthz`

---

## 11. Cloud Run Deployment (Google Cloud Shell)
Use [CLOUD_DEPLOYMENT.md](CLOUD_DEPLOYMENT.md), [deploy.sh](deploy.sh), and `Weather_Triggered_Cloud_Deploy.zip`:

```sh
gcloud config set project YOUR_PROJECT_ID
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com aiplatform.googleapis.com
gcloud run deploy weather-campaign-agent --source . --region asia-south1 --allow-unauthenticated --min-instances 0 --max-instances 1 --set-env-vars GOOGLE_GENAI_USE_ENTERPRISE=1,GOOGLE_CLOUD_PROJECT=YOUR_PROJECT_ID,GOOGLE_CLOUD_LOCATION=global
```

---

## 12. Actual Test Results, Failures & Fixes

### Automated pytest suite
- `python -m pytest -q` → **`33 passed`** (exit code `0`), covering data validation, joins, unequal exposure, fixture mutation, `bran.md` arithmetic, boundaries, zero budget, impossible margin, fake Gemini tool loop, hallucinated IDs, timeout fallback, retry, session isolation, stale/duplicate approval blocking, forecast re-change invalidation, cross-origin check, and `PORT=8097` startup.

### Genuine defects discovered & fixed during live UI & Cloud Run verification
1. **`app/static/app.js:248` (`renderDiff` crash):** Called `el("div", { class: "diff-grid" })` instead of `mk("div", { class: "diff-grid" })`, throwing `TypeError: Cannot read properties of null (reading 'appendChild')` on forecast change, rejection, and zero-budget updates. Fixed and re-verified with 0 console errors.
2. **`app/static/styles.css` (390px mobile overflow):** `.badge { white-space: nowrap }` caused the long fallback pill to overflow `390×844` viewports. Fixed with `.pill-row .badge` wrapping (`horizontalScrolled: false`).
3. **Vertex AI model availability on `gdp-event-t25jlj`:** `gemini-2.5-flash` returned `404 NOT_FOUND` in `locations/global`. Probed available models and switched to verified `gemini-3-flash-preview` (`app/agent.py`, `deploy.sh`, `.env.example`, and Cloud Run env var).
4. **Gemini 3 `thought_signature` & parallel `tool_calls`:** `gemini-3-flash-preview` requires preserving `thought_signature` when echoing model function calls and matching counts for parallel tool calls in one turn. Updated `app/agent.py` to preserve `raw_content` and handle `tool_calls`/`tool_results`, redeployed (`weather-campaign-agent-00004-xgg`), and verified real **`Gemini Live`** responses across all steps.

### Known Limitations
- **Manual screenshots & video:** Automated browser MCP was unavailable in this deployment session, so Khadija should capture OS-clock screenshots of the live URL and Cloud Console (`1-credits/`, `2-build/`, `3-deploy/`, `4-app/`) and record the 150s demo video.
- **Cloud Run `/healthz`:** Google Cloud Run's frontend reserves `/healthz` (returns 404 externally); the app root (`/`, HTTP 200) and `/api/state` (HTTP 200) are healthy.
- **Session persistence:** Bounded in-memory session store resets on server restart (single Gunicorn worker, `--max-instances 1`).
- **Simulated assumptions:** Lift rates are illustrative assumptions only, not measured causal impact.

---

## 13. Open-Source Acknowledgements
- `Flask 3.1.3` · `gunicorn 23.0.0` · `google-genai 1.20.0` · `pytest 9.1.1`
- Synthetic demo fixtures in `data/` (no external weather APIs, no Bogo Liv scraping, no real customer messaging).

## 14. Git Commands (Run Only When Ready to Publish)
```sh
git init
git add .
git commit -m "Weather-Triggered AIOps Campaign Agent (GDG BuildSprint 2026)"
git branch -M main
git remote add origin https://github.com/<USERNAME>/weather-triggered-campaign-agent.git
git push -u origin main
```

## 15. Links
- **Verified Live Application URL:** `https://weather-campaign-agent-497443113484.asia-south1.run.app` (Project: `gdp-event-voroc6`, Revision: `weather-campaign-agent-00001-l5s`, Region: `asia-south1`, Model: `gemini-3-flash-preview` via Vertex AI ADC — verified **`Gemini Live`** on Rain, Sunny, Reject/Revise & Promo Copy; old project `gdp-event-t25jlj` preserved as historical record)
- **Demo Video Link:** https://drive.google.com/file/d/1GHxcciIEhJ7OzDwF5UrHuE6DP27pzAJt/view?usp=drivesdk (see [DEMO_SCRIPT.md](DEMO_SCRIPT.md))
