# Demo Video Script — Weather-Triggered AIOps Campaign Agent

- **Speaker:** Khadija · **Category:** Category 2 — AI Agents for Merchant Growth  
- **Target Duration:** 150 seconds (2 minutes 30 seconds)  
- **Requirement:** Record at the **actual public Google Cloud Run URL** in an Incognito browser window with the URL bar visible.

---

## Shot-by-Shot Script (English)

### 00:00–00:15 · Introduction & Title
- **Screen action:** Show the live Cloud Run URL in the Incognito address bar (`Gemini Live` / initial dashboard, `Rain · 14°C`, `2026-12-29`, limits `Rs 50,000`, `25%`, `20%`).
- **Speak:**  
  "Assalam-o-Alaikum, I'm Khadija, and this is my GDG Peshawar BuildSprint 2026 entry for Category 2: the Weather-Triggered AIOps Campaign Agent, built with Google Antigravity, Gemini on Vertex AI, and Google Cloud Run."

### 00:15–00:30 · The Merchant's Problem
- **Screen action:** Hover/point to the forecast pill (`Rain · 14°C`) and the active policy limits strip (`Rs 50,000` budget, `25%` max discount, `20%` min margin).
- **Speak:**  
  "Tomorrow's rain could fill this Peshawar café, but the owner only has Rs 50,000 in promo budget and must protect a 20% minimum margin. If the weather or terms change, a static campaign wastes money on the wrong audience and menu."

### 00:30–00:50 · Live AI Analysis & Linked Datasets
- **Screen action:** Click **Analyze**. Point to the **`Gemini Live`** badge, then scroll briefly to **Agent tool receipts** (`get_forecast`, `get_limits`, `analyze_segments`, `evaluate_offers`).
- **Speak:**  
  "When I click Analyze, our server-side Gemini agent on Vertex AI plans and calls four read-only tools—joining 900 synthetic customers, 5,400 sales records, and 20 historical weather days while keeping tomorrow's forecast separate."

### 00:50–01:10 · Customer Segmentation & Two Costed Campaigns
- **Screen action:** Show the three groups (`Rainy-day buyers` Top match at `0.4523`), click **Inspect source orders** briefly then press Escape, and compare Option A (`Hot-Drink Combo`, `15%`, capped `222/300`, `Rs 49,950`) vs Option B (`Chai Bundle + Add-on`, `10%`, capped `277/300`, `Rs 49,860`, margin `36.67%`). Expand **Show the math** briefly.
- **Speak:**  
  "Rainy-day buyers rank highest per observed rain day, with traceable order IDs. Both 15% and 10% offers would exceed Rs 50,000 on all 300 buyers, so the Decimal engine caps enforceable coupons to 222 and 277—and transparently warns if illustrative lift falls below the no-offer baseline."

### 01:10–01:30 · Weather Change: Rain → Sunny
- **Screen action:** Click **Forecast changed**. Point to `Rev 2`, `Sunny · 26°C`, the **What changed (before vs after)** diff panel, `Sunny-day buyers` becoming Top match, and the menu switching to `Iced Coffee Combo` & `Lemonade Bundle + Add-on`.
- **Speak:**  
  "Now the forecast shifts to Sunny at 26°C for the same date. The agent immediately invalidates the old plan, highlights every changed value side-by-side, switches the target to Sunny-day buyers, and updates the menu to iced coffee and lemonade."

### 01:30–01:50 · Merchant Rejection (8% Cap & Rs 30,000 Budget)
- **Screen action:** Click **Reject & revise**, click **Apply Step 3 preset: 8% cap & Rs 30,000**, and submit. Point to **Rejected originals evaluated under current limits** (`DISCOUNT_EXCEEDS_CAP` on both 15% and 10%).
- **Speak:**  
  "Suppose the owner rejects this and tightens limits to an 8% max discount and Rs 30,000 budget. Notice both original 15% and 10% offers are marked rejected and non-compliant—they are never relabeled as valid."

### 01:50–02:10 · Revised Decisions & Human Approval
- **Screen action:** Point to the revised cards (`8%` reaching `250` for `Rs 30,000`, and `5%` reaching `285` for `Rs 29,925`). Click **Approve simulation** once, show receipt (`0 external sends`), then click a second time to show the duplicate-block guard.
- **Speak:**  
  "The agent replans compliant 8% and 5% alternatives. Nothing launches automatically—when I approve once, it issues one in-app simulation receipt with zero external sends, and a second click is blocked as a duplicate."

### 02:10–02:20 · Google Cloud Deployment Proof
- **Screen action:** Switch tab to Google Cloud Console showing the Cloud Run service (`weather-campaign-agent`, `asia-south1`, public URL) and the Vertex AI / Agent Platform API requests chart, plus `README.md` test results (`33 passed`).
- **Speak:**  
  "Here is the live Cloud Run service in `asia-south1`, real Vertex AI API requests recorded on the project, and our 33 passing automated tests."

### 02:20–02:30 · Business Impact & Conclusion
- **Screen action:** Return to the live dashboard showing the approved receipt and clean summary.
- **Speak:**  
  "By combining grounded Gemini tool-calling with deterministic paisa math and strict human approval, merchants get fast, auditable campaign decisions without risking budget or margin. Thank you!"

---

## Roman Urdu Rehearsal Guide (Practice ke liye)

- **00:00–00:15:** Apna naam (Khadija), GDG BuildSprint Category 2, aur public Cloud Run URL dikha kar intro dein.
- **00:15–00:30:** Café owner ka masla batayein: Rs 50,000 budget aur 20% margin bachate hue kal ki barish ke liye offer chunna hai.
- **00:30–00:50:** **Analyze** dabayein, **`Gemini Live`** badge aur 4 tool receipts (`get_forecast`, `get_limits`, `analyze_segments`, `evaluate_offers`) dikhayein.
- **00:50–01:10:** 3 buyer groups (`Rainy-day buyers` Top match), drill-down modal, aur dono offers ki reach/reserve/margin comparison dikhayein.
- **01:10–01:30:** **Forecast changed** dabayein → Sunny 26°C, before/after diff panel, `Sunny-day buyers`, aur Iced Coffee / Lemonade menu dikhayein.
- **01:30–01:50:** **Reject & revise** par click kar ke `8%` aur `Rs 30,000` preset apply karein; dono rejected originals (`DISCOUNT_EXCEEDS_CAP`) dikhayein.
- **01:50–02:10:** Revised `8%` (250) aur `5%` (285) offers dikha kar **Approve simulation** ek dafa karein (1 receipt, 0 sends), phir dobara click kar ke duplicate guard dikhayein.
- **02:10–02:30:** Cloud Run + Vertex AI API requests + `33 passed` pytest evidence dikha kar khatam karein.
