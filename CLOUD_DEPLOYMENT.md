# Cloud Run Deployment Guide (Google Cloud Shell)

Participant: **Khadija** · Project: **Weather-Triggered AIOps Campaign Agent** (`weather-campaign-agent`)  
Region: `asia-south1` · Runtime: Gunicorn (1 worker, 4 threads) · Scaling: `--min-instances 0 --max-instances 1`  
**Active Production Project:** `gdp-event-voroc6` (`497443113484`) · **Billing:** `014CB1-BDE758-A17373` (`GDP Event Credit`)  
**Verified Live Public URL:** `https://weather-campaign-agent-497443113484.asia-south1.run.app` (`weather-campaign-agent-00001-l5s`, `gemini-3-flash-preview`)

> [!IMPORTANT]
> Use **only** the organizer-provided $5 credit billing account (`GDP Credit` or `Google Cloud Platform Trial Billing Account`) in an **Incognito** browser window. Never add a personal card or prepay. If a payment screen appears, stop and ask event support.

---

## Step 1 — Verify Credits & Project in Google Cloud Console
1. Open an **Incognito** browser window and claim your organizer credit link using your personal Gmail.
2. Confirm the billing account shows **Active** and link your Google Cloud project (`YOUR_PROJECT_ID`).
3. Capture full-screen screenshots with OS date & time visible into `E:\BuildSprint_Khadija_Category2\1-credits\`:
   - `01-credit-active.png`
   - `02-project-billing-linked.png`

---

## Step 2 — Upload & Extract in Google Cloud Shell
1. In Google Cloud Console (with your credited project selected), click **Activate Cloud Shell** (top-right terminal icon `>_`).
2. Click the three-dots menu (`⋮`) in Cloud Shell → **Upload** → select `Weather_Triggered_Cloud_Deploy.zip`.
3. Extract and enter the directory:
   ```bash
   mkdir -p ~/weather-campaign-agent
   unzip -o ~/Weather_Triggered_Cloud_Deploy.zip -d ~/weather-campaign-agent
   cd ~/weather-campaign-agent
   ls -la
   ```

---

## Step 3 — Verify Billing & Enable APIs
Replace `YOUR_PROJECT_ID` with your actual credited Google Cloud Project ID:

```bash
gcloud config set project YOUR_PROJECT_ID
gcloud beta billing projects describe YOUR_PROJECT_ID
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com aiplatform.googleapis.com
```

Confirm the Cloud Run runtime service account has Vertex AI access (least privilege `roles/aiplatform.user`):
```bash
PROJECT_NUMBER=$(gcloud projects describe YOUR_PROJECT_ID --format='value(projectNumber)')
gcloud projects add-iam-policy-binding YOUR_PROJECT_ID \
  --member="serviceAccount:${PROJECT_NUMBER}-compute@developer.gserviceaccount.com" \
  --role="roles/aiplatform.user"
```

---

## Step 4 — Deploy to Cloud Run
```bash
gcloud run deploy weather-campaign-agent --source . --region asia-south1 --allow-unauthenticated --min-instances 0 --max-instances 1 --set-env-vars GOOGLE_GENAI_USE_ENTERPRISE=1,GOOGLE_CLOUD_PROJECT=YOUR_PROJECT_ID,GOOGLE_CLOUD_LOCATION=global
```

Retrieve the deployed public URL:
```bash
gcloud run services describe weather-campaign-agent --region asia-south1 --format='value(status.url)'
```

---

## Step 5 — Verify Live Gemini & Health Endpoint
1. Open `<PUBLIC_URL>/healthz` in Incognito → verify `"status": "ok"`, `"gemini_configured": true`, `"gemini_sdk_installed": true`.
2. Open `<PUBLIC_URL>` in Incognito and run:
   - **Analyze** (Rain) → verify badge changes to **`Gemini Live`**.
   - **Forecast changed** (Sunny) → verify Sunny-day buyers & cold-drink menu.
   - **Reject & revise** (`8%` cap, `Rs 30,000`) → verify both originals rejected & revised options shown.
   - **Approve simulation** (twice) → verify 1 receipt, `0 external sends`, duplicate blocked.
3. In Google Cloud Console → **Vertex AI / Agent Platform API** metrics page, confirm real requests appear, and capture `3-deploy/` + `4-app/` screenshots.

---

## Step 6 — Credit Switch Before Expiry (29 Dec 2026, 10:00 PM PKT)
1. Claim the final organizer credit link in Incognito.
2. Switch the **same** project (`YOUR_PROJECT_ID`) to the new organizer billing account (do not create a new project so your Cloud Run URL stays unchanged).
3. Recheck `<PUBLIC_URL>` and capture updated credit/billing proof.
