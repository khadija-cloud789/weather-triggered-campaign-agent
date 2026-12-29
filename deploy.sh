#!/usr/bin/env bash
set -euo pipefail

# Cloud Run deployment helper for Weather-Triggered AIOps Campaign Agent
# Usage: ./deploy.sh YOUR_PROJECT_ID

PROJECT_ID="${1:-${GOOGLE_CLOUD_PROJECT:-}}"
if [[ -z "${PROJECT_ID}" || "${PROJECT_ID}" == "YOUR_PROJECT_ID" ]]; then
  echo "Usage: ./deploy.sh <YOUR_CREDITED_GCP_PROJECT_ID>"
  exit 1
fi

REGION="asia-south1"
SERVICE="weather-campaign-agent"
GEMINI_MODEL="${GEMINI_MODEL:-gemini-3-flash-preview}"

echo "Setting active project to: ${PROJECT_ID}"
gcloud config set project "${PROJECT_ID}"

echo "Enabling required Google Cloud APIs..."
gcloud services enable \
  run.googleapis.com \
  cloudbuild.googleapis.com \
  artifactregistry.googleapis.com \
  aiplatform.googleapis.com

echo "Deploying ${SERVICE} to Cloud Run (${REGION})..."
gcloud run deploy "${SERVICE}" \
  --source . \
  --region "${REGION}" \
  --platform managed \
  --allow-unauthenticated \
  --min-instances 0 \
  --max-instances 1 \
  --set-env-vars "GOOGLE_GENAI_USE_ENTERPRISE=1,GOOGLE_CLOUD_PROJECT=${PROJECT_ID},GOOGLE_CLOUD_LOCATION=global,GEMINI_MODEL=${GEMINI_MODEL}"

echo "Deployment complete. Service URL:"
gcloud run services describe "${SERVICE}" --region "${REGION}" --format='value(status.url)'
