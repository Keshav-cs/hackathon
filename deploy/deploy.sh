#!/usr/bin/env bash
# Deploy rta-gateway and rta-web to Cloud Run (asia-south1).
# Secrets are mounted from Secret Manager by name; never place secret values in this file.
set -euo pipefail

PROJECT_ID="${PROJECT_ID:-$(gcloud config get-value project 2>/dev/null || true)}"
if [[ -z "${PROJECT_ID}" ]]; then
  echo "Error: PROJECT_ID is not set and no default gcloud project is configured." >&2
  exit 1
fi

REGION="${REGION:-asia-south1}"
AR_REPO="${AR_REPO:-rta}"
IMAGE_TAG="${IMAGE_TAG:-latest}"

GATEWAY_SERVICE="${GATEWAY_SERVICE:-rta-gateway}"
WEB_SERVICE="${WEB_SERVICE:-rta-web}"

# Dedicated service account per Cloud Run service (least privilege)
GATEWAY_SA="${GATEWAY_SA:-rta-gateway@${PROJECT_ID}.iam.gserviceaccount.com}"
WEB_SA="${WEB_SA:-rta-web@${PROJECT_ID}.iam.gserviceaccount.com}"

# Secret Manager secret names (values stay in Secret Manager)
GEMINI_API_KEY_SECRET="${GEMINI_API_KEY_SECRET:-gemini-api-key}"
JWT_SECRET_NAME="${JWT_SECRET_NAME:-rta-jwt-secret}"
QA_RTA_TOKEN_SECRET="${QA_RTA_TOKEN_SECRET:-}"
RTA_DEMO_PASSCODE_SECRET="${RTA_DEMO_PASSCODE_SECRET:-}"
# Phone call (Twilio). Optional: set TWILIO_AUTH_TOKEN_SECRET (Secret Manager name) plus the vars below to turn it on.
TWILIO_AUTH_TOKEN_SECRET="${TWILIO_AUTH_TOKEN_SECRET:-}"
TWILIO_ACCOUNT_SID="${TWILIO_ACCOUNT_SID:-}"
TWILIO_FROM_NUMBER="${TWILIO_FROM_NUMBER:-}"
RTA_PUBLIC_WS_URL="${RTA_PUBLIC_WS_URL:-}"      # wss:// URL of this gateway, which Twilio connects to
RTA_PHONE_ALLOWLIST="${RTA_PHONE_ALLOWLIST:-}"  # comma-separated 10-digit numbers; set it on any public demo
# Demo agent sign-in (pre-filled on the login screen). Both set = /api/demo/login is on; unset = 404.
RTA_DEMO_AGENT_ID="${RTA_DEMO_AGENT_ID:-}"
RTA_DEMO_AGENT_PASSWORD_SECRET="${RTA_DEMO_AGENT_PASSWORD_SECRET:-}"

# Runtime configuration
GOOGLE_GENAI_USE_VERTEXAI="${GOOGLE_GENAI_USE_VERTEXAI:-true}"
GCP_LOCATION="${GCP_LOCATION:-asia-south1}"
# Probe result (scripts/probe_models.py): the TURN model is served in asia-south1; the STT and ASK models are not.
STT_LOCATION="${STT_LOCATION:-global}"
ASK_LOCATION="${ASK_LOCATION:-global}"
# Turn model location. Probe on 21 Nov 2026 (`scripts/probe_models.py --repeat 10 --roles TURN`, 10 calls each, from a laptop):
#   asia-south1 p50 1793 ms, p95 15759 ms; global p50 1054 ms, p95 3725 ms. Global wins. Empty means GCP_LOCATION.
TURN_LOCATION="${TURN_LOCATION:-global}"
# Seconds to wait for the turn model before showing rules-only prompts. The rules result is emitted first, so a longer
# deadline lets model additions arrive late instead of being dropped (it was 2.5 s; 46% of turns timed out on Cloud Run).
TURN_DEADLINE_S="${TURN_DEADLINE_S:-4.0}"
GCS_BUCKET="${GCS_BUCKET:-}"
PUBSUB_TOPIC="${PUBSUB_TOPIC:-call-finished}"
QA_URL="${QA_URL:-}"
CAMPAIGN_FILE="${CAMPAIGN_FILE:-campaign/suraksha_health.yaml}"
STT_MODEL="${STT_MODEL:-gemini-3.5-transcribe-live}"
TURN_MODEL="${TURN_MODEL:-gemini-3.5-flash-lite}"
ASK_MODEL="${ASK_MODEL:-gemini-3.8-flash}"
WEB_ORIGINS="${WEB_ORIGINS:-}"
RTA_MAX_ROOMS="${RTA_MAX_ROOMS:-15}"
# Turn engine: "split" runs the router + specialist agents (gateway/agents/); "monolith" is the single-prompt engine.
TURN_ENGINE="${TURN_ENGINE:-split}"
# Optional agents on the split path: 1 on, 0 off (overrides `enabled` in gateway/agents/agents.yaml).
KB_AGENT="${KB_AGENT:-1}"
OBJECTION_AGENT="${OBJECTION_AGENT:-1}"
# KB (Ask) agent model. One flash-lite call measured ~1.2 s per answer vs ~2.8 s p50 on ASK_MODEL with two rounds.
KB_MODEL="${KB_MODEL:-${TURN_MODEL}}"

# Auth / admin-route controls:
# - By default, both Cloud Run services require IAM auth (--no-allow-unauthenticated)
#   and admin/debug/token-minting routes (/debug, /api/demo/rooms, /api/rooms/*/text-turn)
#   are disabled (RTA_ALLOW_DEMO_MINT=0).
# - Set ALLOW_PUBLIC_INGRESS=1 only when browsers/customer phones must reach the services
#   directly without Cloud Run IAM; admin/debug routes remain strictly disabled (404) and
#   room WebSocket/API routes require short-lived HS256 JWTs signed with RTA_JWT_SECRET.
ALLOW_PUBLIC_INGRESS="${ALLOW_PUBLIC_INGRESS:-0}"
RTA_ALLOW_DEMO_MINT="${RTA_ALLOW_DEMO_MINT:-0}"

if [[ "${ALLOW_PUBLIC_INGRESS}" == "1" && "${RTA_ALLOW_DEMO_MINT}" == "1" ]]; then
  echo "Error: refusing to deploy with both ALLOW_PUBLIC_INGRESS=1 and RTA_ALLOW_DEMO_MINT=1 (no unauthenticated access to admin/debug routes)." >&2
  exit 1
fi

if [[ "${ALLOW_PUBLIC_INGRESS}" == "1" ]]; then
  AUTH_FLAG="--allow-unauthenticated"
else
  AUTH_FLAG="--no-allow-unauthenticated"
fi

IMAGE_PREFIX="${REGION}-docker.pkg.dev/${PROJECT_ID}/${AR_REPO}"
GATEWAY_IMAGE="${IMAGE_PREFIX}/${GATEWAY_SERVICE}:${IMAGE_TAG}"
WEB_IMAGE="${IMAGE_PREFIX}/${WEB_SERVICE}:${IMAGE_TAG}"

GATEWAY_SECRETS="RTA_JWT_SECRET=${JWT_SECRET_NAME}:latest"
if [[ "${GOOGLE_GENAI_USE_VERTEXAI}" != "true" && "${GOOGLE_GENAI_USE_VERTEXAI}" != "1" ]]; then
  GATEWAY_SECRETS="${GATEWAY_SECRETS},GEMINI_API_KEY=${GEMINI_API_KEY_SECRET}:latest"
fi
if [[ -n "${QA_RTA_TOKEN_SECRET}" ]]; then
  GATEWAY_SECRETS="${GATEWAY_SECRETS},QA_RTA_TOKEN=${QA_RTA_TOKEN_SECRET}:latest"
fi
if [[ -n "${RTA_DEMO_PASSCODE_SECRET}" ]]; then
  GATEWAY_SECRETS="${GATEWAY_SECRETS},RTA_DEMO_PASSCODE=${RTA_DEMO_PASSCODE_SECRET}:latest"
fi
if [[ -n "${TWILIO_AUTH_TOKEN_SECRET}" ]]; then
  GATEWAY_SECRETS="${GATEWAY_SECRETS},TWILIO_AUTH_TOKEN=${TWILIO_AUTH_TOKEN_SECRET}:latest"
fi
if [[ -n "${RTA_DEMO_AGENT_PASSWORD_SECRET}" ]]; then
  GATEWAY_SECRETS="${GATEWAY_SECRETS},RTA_DEMO_AGENT_PASSWORD=${RTA_DEMO_AGENT_PASSWORD_SECRET}:latest"
fi

# Use '@' as delimiter so comma-separated WEB_ORIGINS values are preserved safely
GATEWAY_ENV_VARS="^@^GCP_PROJECT=${PROJECT_ID}"
GATEWAY_ENV_VARS+="@GOOGLE_GENAI_USE_VERTEXAI=${GOOGLE_GENAI_USE_VERTEXAI}"
[[ -n "${RTA_DEMO_AGENT_ID}" ]] && GATEWAY_ENV_VARS+="@RTA_DEMO_AGENT_ID=${RTA_DEMO_AGENT_ID}"
GATEWAY_ENV_VARS+="@GCP_LOCATION=${GCP_LOCATION}"
GATEWAY_ENV_VARS+="@STT_LOCATION=${STT_LOCATION}"
GATEWAY_ENV_VARS+="@ASK_LOCATION=${ASK_LOCATION}"
GATEWAY_ENV_VARS+="@TURN_LOCATION=${TURN_LOCATION}"
GATEWAY_ENV_VARS+="@TURN_DEADLINE_S=${TURN_DEADLINE_S}"
GATEWAY_ENV_VARS+="@GCS_BUCKET=${GCS_BUCKET}"
GATEWAY_ENV_VARS+="@PUBSUB_TOPIC=${PUBSUB_TOPIC}"
GATEWAY_ENV_VARS+="@QA_URL=${QA_URL}"
GATEWAY_ENV_VARS+="@CAMPAIGN_FILE=${CAMPAIGN_FILE}"
GATEWAY_ENV_VARS+="@STT_MODEL=${STT_MODEL}"
GATEWAY_ENV_VARS+="@TURN_MODEL=${TURN_MODEL}"
GATEWAY_ENV_VARS+="@ASK_MODEL=${ASK_MODEL}"
GATEWAY_ENV_VARS+="@RTA_ALLOW_DEMO_MINT=${RTA_ALLOW_DEMO_MINT}"
GATEWAY_ENV_VARS+="@RTA_MAX_ROOMS=${RTA_MAX_ROOMS}"
GATEWAY_ENV_VARS+="@TURN_ENGINE=${TURN_ENGINE}"
GATEWAY_ENV_VARS+="@KB_AGENT=${KB_AGENT}"
GATEWAY_ENV_VARS+="@OBJECTION_AGENT=${OBJECTION_AGENT}"
GATEWAY_ENV_VARS+="@KB_MODEL=${KB_MODEL}"
if [[ -n "${TWILIO_ACCOUNT_SID}" ]]; then
  GATEWAY_ENV_VARS+="@TWILIO_ACCOUNT_SID=${TWILIO_ACCOUNT_SID}@TWILIO_FROM_NUMBER=${TWILIO_FROM_NUMBER}@RTA_PUBLIC_WS_URL=${RTA_PUBLIC_WS_URL}"
  [[ -n "${RTA_PHONE_ALLOWLIST}" ]] && GATEWAY_ENV_VARS+="@RTA_PHONE_ALLOWLIST=${RTA_PHONE_ALLOWLIST}"
fi
if [[ -n "${WEB_ORIGINS}" ]]; then
  GATEWAY_ENV_VARS+="@WEB_ORIGINS=${WEB_ORIGINS}"
fi

# Call rooms live in one process (agent and customer sockets must meet on the same instance), so the
# gateway runs as ONE instance until room state moves out of process (see docs/plans, S6).
# 2 GiB / 2 vCPU with CPU always on (audio and STT keep running between requests) carries about
# RTA_MAX_ROOMS=15 concurrent calls; each call holds two WebSockets, hence concurrency 40.
echo "Deploying ${GATEWAY_SERVICE} (${GATEWAY_IMAGE}) to ${REGION}..."
gcloud run deploy "${GATEWAY_SERVICE}" \
  --project "${PROJECT_ID}" \
  --region "${REGION}" \
  --image "${GATEWAY_IMAGE}" \
  --service-account "${GATEWAY_SA}" \
  --min-instances 1 \
  --max-instances 1 \
  --concurrency 40 \
  --memory 2Gi \
  --cpu 2 \
  --no-cpu-throttling \
  --timeout 3600 \
  --session-affinity \
  --set-secrets "${GATEWAY_SECRETS}" \
  --set-env-vars "${GATEWAY_ENV_VARS}" \
  "${AUTH_FLAG}"

GATEWAY_URL="$(gcloud run services describe "${GATEWAY_SERVICE}" \
  --project "${PROJECT_ID}" \
  --region "${REGION}" \
  --format='value(status.url)')"

echo "Deploying ${WEB_SERVICE} (${WEB_IMAGE}) to ${REGION}..."
gcloud run deploy "${WEB_SERVICE}" \
  --project "${PROJECT_ID}" \
  --region "${REGION}" \
  --image "${WEB_IMAGE}" \
  --service-account "${WEB_SA}" \
  --min-instances 1 \
  --max-instances 3 \
  --timeout 3600 \
  "${AUTH_FLAG}"

WEB_URL="$(gcloud run services describe "${WEB_SERVICE}" \
  --project "${PROJECT_ID}" \
  --region "${REGION}" \
  --format='value(status.url)')"

if [[ -z "${WEB_ORIGINS}" && -n "${WEB_URL}" ]]; then
  echo "Updating ${GATEWAY_SERVICE} WEB_ORIGINS=${WEB_URL}..."
  gcloud run services update "${GATEWAY_SERVICE}" \
    --project "${PROJECT_ID}" \
    --region "${REGION}" \
    --update-env-vars "^@^WEB_ORIGINS=${WEB_URL}"
fi

echo ""
echo "Deployment complete:"
echo "  ${GATEWAY_SERVICE}: ${GATEWAY_URL}"
echo "  ${WEB_SERVICE}:     ${WEB_URL}"
echo ""
echo "If you want NEXT_PUBLIC_GATEWAY_URL baked into ${WEB_SERVICE}, rebuild with:"
echo "  gcloud builds submit --config deploy/cloudbuild.yaml --substitutions=_TAG=${IMAGE_TAG},_NEXT_PUBLIC_GATEWAY_URL=${GATEWAY_URL} ."
