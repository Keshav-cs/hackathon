#!/usr/bin/env bash
# Run the web app locally with the same settings the prod image is built with (deploy/web.env).
# Optional .env.web.local (gitignored) at the repo root: NEXT_PUBLIC_DEMO_AGENT_PASSWORD=... to pre-fill the password.
# The mock call plays in the browser and needs no gateway. Login and live calls use NEXT_PUBLIC_GATEWAY_URL.
set -euo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/_web_common.sh"
warn_if_behind_main
[[ -f "$ROOT/.env.web.local" ]] && { set -a; . "$ROOT/.env.web.local"; set +a; }
echo "web: gateway=$NEXT_PUBLIC_GATEWAY_URL qa=$NEXT_PUBLIC_QA_URL agent=$NEXT_PUBLIC_DEMO_AGENT_ID branch=$(git -C "$ROOT" branch --show-current) commit=$(git -C "$ROOT" rev-parse --short HEAD)"
cd "$ROOT/web"
[[ -d node_modules ]] || npm ci
exec npm run dev
