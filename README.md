# Wiser: Real-Time Assist

A live prompter for insurance tele-sales agents, built on Gemini and Google Cloud.

During a call, Wiser listens to the agent and the customer on separate channels. It shows the call stage, a must-say compliance checklist that ticks itself, objection responses, the next question to ask, and knowledge-base answers with their source. It also fills the wrap-up form from the conversation. When the agent saves the wrap-up, the call is handed to QA Intelligence for scoring.

```
browser mic (agent) ─┐                         ┌─ Gemini Transcribe Live (per channel)
                     ├─ WebSocket ─ rta-gateway ┼─ Gemini Flash-Lite turn engine (structured output) ─> agent screen
browser mic (cust.) ─┘   Cloud Run             ├─ Gemini Flash ask / wrap-up (KB in the prompt)
                                               └─ call end ─> Cloud Storage ─> Pub/Sub ─> QA Intelligence (Gemini scoring)
```

- Contracts: [docs/contracts.md](docs/contracts.md)
- Demo data: [fixtures/](fixtures/). Everything is fictional; "Suraksha Health" is not a real insurer.

## Develop

```bash
pip install -e . pytest pytest-asyncio
python -m pytest -q
python scripts/make_fake_events.py   # regenerate the fake event stream for the UI
```

## Deploy

Both services deploy to Cloud Run in `asia-south1` with `min-instances=1`, `timeout=3600` and a dedicated service account per service. `rta-gateway` runs as a single instance (2 vCPU, 2 GiB, CPU always on, at most `RTA_MAX_ROOMS=15` live calls), because a call's agent and customer sockets must meet in the same process; `rta-web` scales to 3.

### 1. One-time GCP setup

```bash
export PROJECT_ID="your-gcp-project"
export REGION="asia-south1"

# Artifact Registry repository
gcloud artifacts repositories create rta \
  --repository-format=docker \
  --location="${REGION}" \
  --project="${PROJECT_ID}"

# Dedicated service accounts (least privilege)
gcloud iam service-accounts create rta-gateway --project="${PROJECT_ID}"
gcloud iam service-accounts create rta-web --project="${PROJECT_ID}"

# Secrets in Secret Manager (pass values via stdin; never commit secrets)
gcloud secrets create gemini-api-key --replication-policy=automatic --project="${PROJECT_ID}"
gcloud secrets create rta-jwt-secret --replication-policy=automatic --project="${PROJECT_ID}"
# Add secret versions:
#   printf '%s' "$GEMINI_API_KEY" | gcloud secrets versions add gemini-api-key --data-file=- --project="$PROJECT_ID"
#   openssl rand -base64 32 | tr -d '\n' | gcloud secrets versions add rta-jwt-secret --data-file=- --project="$PROJECT_ID"

# Grant rta-gateway access to its secrets (rta-web receives no secrets)
for secret in gemini-api-key rta-jwt-secret; do
  gcloud secrets add-iam-policy-binding "${secret}" \
    --project="${PROJECT_ID}" \
    --member="serviceAccount:rta-gateway@${PROJECT_ID}.iam.gserviceaccount.com" \
    --role="roles/secretmanager.secretAccessor"
done
```

If using Cloud Storage + Pub/Sub handoff to QA Intelligence, also grant `rta-gateway@${PROJECT_ID}.iam.gserviceaccount.com` `roles/storage.objectCreator` on `gs://$GCS_BUCKET` and `roles/pubsub.publisher` on topic `call-finished`.

### 2. Build images to Artifact Registry

```bash
export IMAGE_TAG="$(git rev-parse --short HEAD)"
gcloud builds submit \
  --project="${PROJECT_ID}" \
  --config=deploy/cloudbuild.yaml \
  --substitutions="_REGION=${REGION},_AR_REPO=rta,_TAG=${IMAGE_TAG}" \
  .
```

### 3. Deploy to Cloud Run

```bash
PROJECT_ID="${PROJECT_ID}" \
IMAGE_TAG="${IMAGE_TAG}" \
GCS_BUCKET="your-calls-bucket" \
QA_URL="https://qa-service-url.run.app" \
  ./deploy/deploy.sh
```

- **Auth and admin routes:** `deploy/deploy.sh` deploys both services with `--no-allow-unauthenticated` (Cloud Run IAM required) and `RTA_ALLOW_DEMO_MINT=0`, which disables `/debug`, `/api/demo/rooms`, and `/api/rooms/*/text-turn` (HTTP 404). Access private deployments via IAP or `gcloud run services proxy`. If browsers or customer phones must connect directly, set `ALLOW_PUBLIC_INGRESS=1`; the script still enforces `RTA_ALLOW_DEMO_MINT=0` (refusing to combine public ingress with admin/debug routes) and all room WebSocket/API endpoints require short-lived HS256 JWTs signed with `RTA_JWT_SECRET`.
- **Baking the QA URL into `rta-web` (optional):** set `_NEXT_PUBLIC_QA_URL=https://<qa-frontend>.run.app` on the build to show the "Sent to QA ✓ / Open in QA" card after Save (it links to `/calls-new?stem=<call_id>`). Empty means no card.
- **Baking the gateway URL into `rta-web` (required):** production builds use only the build-time `NEXT_PUBLIC_GATEWAY_URL`; a `?gateway=` query is ignored outside `next dev`, so a crafted link can't redirect the passcode, tokens or mic audio. Cloud Run URLs are deterministic, so compute it before the build: `_NEXT_PUBLIC_GATEWAY_URL=https://rta-gateway-$(gcloud projects describe $PROJECT_ID --format='value(projectNumber)').${REGION}.run.app`.

## Same settings in test and prod (web)
`deploy/web.env` holds the web app's non-secret build settings (gateway URL, QA URL, demo agent id). Both scripts read it:
- `scripts/run_web_local.sh` runs the web app locally. Put `NEXT_PUBLIC_DEMO_AGENT_PASSWORD=...` in a gitignored `.env.web.local` to pre-fill the password.
- `deploy/build_web.sh` builds the prod image, tagged with the git commit, with the password read from Secret Manager. Roll it out with `IMAGE_TAG=<tag> deploy/deploy.sh`.
Both warn when the branch is behind `origin/main`. Change a value in `deploy/web.env` once and test and prod follow.
