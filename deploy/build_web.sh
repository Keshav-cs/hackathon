#!/usr/bin/env bash
# Build the rta-web image with the settings in deploy/web.env, tagged with the git commit, so what runs in prod is
# exactly what scripts/run_web_local.sh runs. Does not deploy: roll out with deploy/deploy.sh using the printed tag.
# The demo password is read from Secret Manager (DEMO_PASSWORD_SECRET) and passed only as a build arg.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/../scripts/_web_common.sh"
warn_if_behind_main
if [[ -n "$(git -C "$ROOT" status --porcelain --untracked-files=no)" ]]; then
  echo "Error: uncommitted changes. Commit first so the image tag matches the code." >&2; exit 1
fi
TAG="${IMAGE_TAG:-$(git -C "$ROOT" rev-parse --short HEAD)}"
PASSWORD="${NEXT_PUBLIC_DEMO_AGENT_PASSWORD:-$(gcloud secrets versions access latest --secret "$DEMO_PASSWORD_SECRET" --project "$PROJECT_ID")}"
echo "Building rta-web:$TAG (gateway=$NEXT_PUBLIC_GATEWAY_URL agent=$NEXT_PUBLIC_DEMO_AGENT_ID)"
cd "$ROOT"
gcloud builds submit --project "$PROJECT_ID" --config deploy/cloudbuild.yaml \
  --substitutions "_TAG=$TAG,_REGION=$REGION,_NEXT_PUBLIC_GATEWAY_URL=$NEXT_PUBLIC_GATEWAY_URL,_NEXT_PUBLIC_QA_URL=$NEXT_PUBLIC_QA_URL,_NEXT_PUBLIC_DEMO_AGENT_ID=$NEXT_PUBLIC_DEMO_AGENT_ID,_NEXT_PUBLIC_DEMO_AGENT_PASSWORD=$PASSWORD" .
echo "Built tag $TAG. Deploy it with: IMAGE_TAG=$TAG deploy/deploy.sh"
