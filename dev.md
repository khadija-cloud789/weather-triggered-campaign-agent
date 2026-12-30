# Build sequence and submission runbook

Deadline Tuesday 29 December 2026, 11:59 PM Pakistan time. Reserve time for live proof and upload before the deadline. The Participant Guide governs deployment and submission where the idea notes differ.

## P0 · Prepare and capture

Open this folder directly. Capture the first prompt in Antigravity immediately. Inventory the repo and start progress.md. Check Python 3.11+, Git and gcloud. Keep the four mock files unchanged as the baseline. Prepare evidence outside the public repo. Use the credited setup below for cloud access.

## P1 · Prove data quality

Build loaders with types, unique IDs, foreign keys, positive amounts, dates and weather coverage checks. Test duplicate sales, missing customers, no observations and invalid policy. Verify 900 buyers, 5,400 sales, 20 history dates and three groups of 300. Test a changed fixture so cached answers cannot pass. Capture milestone one.

## P2 · Build the decision engine

Implement bran.md formulas as pure functions. Test both original offers, cap reach, exact boundary equality, extra cost, impossible margin, zero budget, rounding and tie handling. Keep the uncapped and capped results. Compare no-offer economics alongside the proposals.

## P3 · Connect Gemini and the event flow

Implement dev_rules.md tools, structured response validation and a test adapter. Test the full state machine with fake model responses including hallucinated IDs and timeouts. Wire server-side Gemini. Prepare an opt-in live smoke test. Preserve actual response mode and tool receipts.

## P4 · Make the merchant flow visible

Build the dashboard and revision history. Capture milestone two. Inspect at 390px and desktop widths, keyboard navigation and error recovery. Capture a genuine problem and fix as it happens. Avoid spending time on login, maps, real weather, messaging or unrelated dashboards.

## P5 · Run the custom challenge

| Step | Action | Required observation |
|---|---|---|
| 1 | Reset and analyze rain | Rainy buyers, two costed offers, evidence, no automatic launch |
| 2 | Replace forecast with sunny | Same date, updated temperature, sunny audience and menu, old approval blocked |
| 3 | Reject and set 8% plus Rs 30,000 | Both originals fail discount check, new feasible alternatives or documented blockers |
| 4 | Approve valid revision twice | One in-app receipt, zero external sends |
| 5 | Reset, set zero budget for paid offers | No eligible paid offer, approval blocked |
| 6 | Simulate model timeout then retry | Honest fallback mode, successful live mode only with evidence |

Run pytest and exercise the UI. Record expected versus observed, actual numbers, dates, failures, repairs and remaining limitations in README. Include architecture, linked inputs, math, attribution, local commands, cloud instructions and verified public URL. Package requirements.txt, Dockerfile and ignore files. Listen on 0.0.0.0 using PORT with local default 8080. Test a nondefault port.

## P6 · Credited cloud setup and deployment

Use the setup portion when ready for Antigravity cloud access. Each organizer link gives $5, expires 12 hours after sharing and lasts up to 12 hours after claim. Inactivity for an hour can end credits early. Use personal Gmail in Incognito, confirm Active, create a project linked to GDP Credit or Google Cloud Platform Trial Billing Account. No personal billing or card. Ask event support if prompted to prepay. Enable aiplatform.googleapis.com. In Antigravity choose Google Cloud project sign-in and Pay As You Go with that credited project ID. Use ADC locally if required.

After authorization, use these single-line commands in Cloud Shell, replacing YOUR_PROJECT_ID everywhere. Use the runtime service identity with the necessary Vertex permissions. The instance limit supports the in-memory demo design.

```sh
gcloud config set project YOUR_PROJECT_ID
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com aiplatform.googleapis.com
gcloud run deploy weather-campaign-agent --source . --region asia-south1 --allow-unauthenticated --max-instances 1 --set-env-vars GOOGLE_GENAI_USE_ENTERPRISE=1,GOOGLE_CLOUD_PROJECT=YOUR_PROJECT_ID,GOOGLE_CLOUD_LOCATION=global
```

Open the public URL in Incognito, repeat steps 1–4 and verify real app requests on the Agent Platform API page. Capture proof while active. Billing balance may lag. Switch billing on the same project before expiry. On 29 December watch the support group for the planned 10 PM PKT credit link, switch and recheck the URL. Keep the video and screenshots even if credits expire.

## P7 · Demo and submission

Scoring is agent quality 30, usefulness 25, working deployment 25, experience and demo 20. Record 2–3 minutes at the public Cloud Run URL.

- 0–20s. “Tomorrow’s rain could fill this café. How much can the owner safely offer?” Show URL and limits.
- 20–55s. Run Gemini, expand one source calculation, compare reach and margin.
- 55–85s. Change to sunshine and point to the replaced audience and menu.
- 85–115s. Refuse with 8% and Rs 30,000. Show both failures and revised math.
- 115–135s. Approve once and show the in-app receipt.
- 135–150s. Show live deployment evidence and README test results.

Take at least eight numbered full-screen screenshots with date and time visible. Capture every listed item even if this takes more than eight. Hide secrets. Main folder BuildSprint_KhadijaGhous_Category2 must contain:

- 1-credits — each Active credit and linked project
- 2-build — first prompt, two progress stages and a real issue fixed in Antigravity
- 3-deploy — Cloud Run service with project ID and URL, Agent Platform API requests
- 4-app — live URL and scenario results including changed forecast and revised approval

Compress this evidence folder as BuildSprint_KhadijaGhous_Category2.zip under 50 MB and reopen to check it. Keep it separate from the starter ZIP. Test public GitHub and video links in Incognito. Submit via [Participant Guide form](https://forms.gle/EBEnu8HrQ31TpGiS9) signed into Google. Include name, registered email, Category 2, title, two sentences from bran.md, Antigravity, project ID, app URL, public repo with README results, video link and screenshot ZIP. Save confirmation.
