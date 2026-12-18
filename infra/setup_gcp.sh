#!/usr/bin/env bash
# ==============================================================================
# MedSnap Voice — Google Cloud Provisioning & Deployment Script
# Run inside Google Cloud Shell (uses your Trial credit for GenAI App Builder)
# ==============================================================================
set -euo pipefail

PROJECT_ID="${GCP_PROJECT_ID:-$(gcloud config get-value project)}"
REGION="${GCP_REGION:-asia-south1}"
DISCOVERY_LOC="${DISCOVERY_LOCATION:-global}"
BUCKET_NAME="${GCS_BUCKET_NAME:-${PROJECT_ID}-medsnap-docs}"
DATASTORE_ID="${DISCOVERY_DATASTORE_ID:-medsnap-medical-store}"
ENGINE_ID="${DISCOVERY_ENGINE_ID:-medsnap-search-engine}"
SERVICE_NAME="medsnap-voice"

if [[ -z "${PROJECT_ID}" || "${PROJECT_ID}" == "(unset)" ]]; then
  echo "ERROR: Set GCP_PROJECT_ID or run 'gcloud config set project YOUR_PROJECT_ID' first."
  exit 1
fi

echo "==> Using Project: ${PROJECT_ID} | Region: ${REGION} | Discovery Location: ${DISCOVERY_LOC}"

echo "==> 1. Enabling required Google Cloud APIs..."
gcloud services enable \
  discoveryengine.googleapis.com \
  dialogflow.googleapis.com \
  storage.googleapis.com \
  run.googleapis.com \
  cloudbuild.googleapis.com \
  firestore.googleapis.com \
  --project="${PROJECT_ID}"

echo "==> 2. Creating Cloud Storage bucket for uploaded prescriptions & lab reports..."
if ! gcloud storage buckets describe "gs://${BUCKET_NAME}" --project="${PROJECT_ID}" >/dev/null 2>&1; then
  gcloud storage buckets create "gs://${BUCKET_NAME}" \
    --project="${PROJECT_ID}" \
    --location="${REGION}" \
    --uniform-bucket-level-access
else
  echo "    Bucket gs://${BUCKET_NAME} already exists."
fi

ACCESS_TOKEN="$(gcloud auth print-access-token)"
DE_BASE="https://discoveryengine.googleapis.com/v1/projects/${PROJECT_ID}/locations/${DISCOVERY_LOC}/collections/default_collection"

echo "==> 3. Creating Discovery Engine Data Store (${DATASTORE_ID}) with Layout Parser..."
curl -sS -X POST "${DE_BASE}/dataStores?dataStoreId=${DATASTORE_ID}" \
  -H "Authorization: Bearer ${ACCESS_TOKEN}" \
  -H "Content-Type: application/json" \
  -H "X-Goog-User-Project: ${PROJECT_ID}" \
  -d '{
    "displayName": "MedSnap Patient Reports & Prescriptions",
    "industryVertical": "GENERIC",
    "solutionTypes": ["SOLUTION_TYPE_SEARCH"],
    "contentConfig": "CONTENT_REQUIRED",
    "documentProcessingConfig": {
      "defaultParsingConfig": {
        "layoutParsingConfig": {
          "enableLlmLayoutParsing": true,
          "enableTableAnnotation": true,
          "enableImageAnnotation": true
        }
      },
      "chunkingConfig": {
        "layoutBasedChunkingConfig": {
          "chunkSize": 500,
          "includeAncestorHeadings": true
        }
      }
    }
  }' | python3 -m json.tool || true

echo "==> 4. Creating Discovery Engine Enterprise Search App (${ENGINE_ID})..."
curl -sS -X POST "${DE_BASE}/engines?engineId=${ENGINE_ID}" \
  -H "Authorization: Bearer ${ACCESS_TOKEN}" \
  -H "Content-Type: application/json" \
  -H "X-Goog-User-Project: ${PROJECT_ID}" \
  -d "{
    \"displayName\": \"MedSnap Voice Search Engine\",
    \"solutionType\": \"SOLUTION_TYPE_SEARCH\",
    \"industryVertical\": \"GENERIC\",
    \"dataStoreIds\": [\"${DATASTORE_ID}\"],
    \"searchEngineConfig\": {
      \"searchTier\": \"SEARCH_TIER_ENTERPRISE\",
      \"searchAddOns\": [\"SEARCH_ADD_ON_LLM\"]
    }
  }" | python3 -m json.tool || true

echo "==> 5. Creating Multilingual Conversational Agent (Dialogflow CX)..."
DF_BASE="https://dialogflow.googleapis.com/v3/projects/${PROJECT_ID}/locations/${DISCOVERY_LOC}"
AGENT_JSON=$(curl -sS -X POST "${DF_BASE}/agents" \
  -H "Authorization: Bearer ${ACCESS_TOKEN}" \
  -H "Content-Type: application/json" \
  -H "X-Goog-User-Project: ${PROJECT_ID}" \
  -d '{
    "displayName": "MedSnap Voice Agent",
    "defaultLanguageCode": "en",
    "supportedLanguageCodes": ["hi", "ta", "mr", "bn"],
    "timeZone": "Asia/Kolkata",
    "enableStackdriverLogging": true
  }')
echo "${AGENT_JSON}" | python3 -m json.tool || true
AGENT_ID=$(echo "${AGENT_JSON}" | python3 -c "import sys,json; d=json.load(sys.stdin); print(d.get('name','').split('/')[-1])" 2>/dev/null || true)

echo "==> 6. Deploying MedSnap Voice to Cloud Run..."
gcloud run deploy "${SERVICE_NAME}" \
  --source=. \
  --project="${PROJECT_ID}" \
  --region="${REGION}" \
  --allow-unauthenticated \
  --set-env-vars="APP_MODE=gcp,GCP_PROJECT_ID=${PROJECT_ID},GCP_REGION=${REGION},DISCOVERY_LOCATION=${DISCOVERY_LOC},DISCOVERY_DATASTORE_ID=${DATASTORE_ID},DISCOVERY_ENGINE_ID=${ENGINE_ID},GCS_BUCKET_NAME=${BUCKET_NAME},DIALOGFLOW_LOCATION=${DISCOVERY_LOC},DIALOGFLOW_AGENT_ID=${AGENT_ID:-YOUR_AGENT_ID},GROUNDING_THRESHOLD=0.75"

echo ""
echo "=============================================================================="
echo "Deployment complete!"
echo "Next steps:"
echo "  1. Check Billing -> Reports -> Group by SKU after 50 test queries to verify"
echo "     'Trial credit for GenAI App Builder' offsets Discovery Engine & Dialogflow."
echo "  2. If AGENT_ID was blank above, copy your Agent ID from:"
echo "     https://conversational-agents.cloud.google.com/projects/${PROJECT_ID}"
echo "     and update DIALOGFLOW_AGENT_ID on Cloud Run."
echo "=============================================================================="
