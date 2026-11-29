#!/usr/bin/env bash
# Stream the six analytics log lines of rta-gateway to BigQuery through a Cloud Logging sink (no runtime code path).
# Idempotent: safe to run again, for example after the first calls so the views can find every column.
set -euo pipefail

PROJECT_ID="${PROJECT_ID:-$(gcloud config get-value project 2>/dev/null || true)}"
if [[ -z "${PROJECT_ID}" ]]; then
  echo "Error: PROJECT_ID is not set and no default gcloud project is configured." >&2
  exit 1
fi
REGION="${REGION:-asia-south1}"
GATEWAY_SERVICE="${GATEWAY_SERVICE:-rta-gateway}"
QA_SERVICE="${QA_SERVICE:-qa-backend}"   # QA writes the same llm_call event plus stage_done, stage_failed, rta_score_accepted, qa_score_done
DATASET="${DATASET:-rta_analytics}"
SINK="${SINK:-rta-analytics}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

FILTER="resource.type=\"cloud_run_revision\" AND (resource.labels.service_name=\"${GATEWAY_SERVICE}\" OR resource.labels.service_name=\"${QA_SERVICE}\") AND jsonPayload.message=(\"prompt_shown\" OR \"command\" OR \"checklist_change\" OR \"ask_answered\" OR \"turn_latency\" OR \"llm_usage\" OR \"llm_call\" OR \"stt_session_open\" OR \"stt_session_error\" OR \"stt_session_rotate\" OR \"stt_go_away\" OR \"split_agent_dropped\" OR \"split_tick_rejected\" OR \"kb_agent_error\" OR \"kb_agent_quote_unverified\" OR \"objection_agent_ungrounded\" OR \"ask_quote_unverified\" OR \"ask_error\" OR \"wrapup_saved\" OR \"wrapup_model_error\" OR \"kb_gaps_error\" OR \"handoff_post_failed\" OR \"turn_model_timeout\" OR \"turn_model_output_invalid\" OR \"turn_model_error\" OR \"turn_failed\" OR \"llm_warmup_failed\" OR \"stage_done\" OR \"stage_failed\" OR \"rta_score_accepted\" OR \"qa_score_done\")"

gcloud services enable logging.googleapis.com bigquery.googleapis.com --project "${PROJECT_ID}"

echo "Dataset ${PROJECT_ID}:${DATASET} in ${REGION}..."
if ! bq --project_id="${PROJECT_ID}" show --format=none "${DATASET}" 2>/dev/null; then
  bq --project_id="${PROJECT_ID}" mk --location="${REGION}" --dataset "${PROJECT_ID}:${DATASET}"
fi

DEST="bigquery.googleapis.com/projects/${PROJECT_ID}/datasets/${DATASET}"
echo "Sink ${SINK}..."
if gcloud logging sinks describe "${SINK}" --project "${PROJECT_ID}" >/dev/null 2>&1; then
  gcloud logging sinks update "${SINK}" "${DEST}" --log-filter="${FILTER}" --use-partitioned-tables --project "${PROJECT_ID}"
else
  gcloud logging sinks create "${SINK}" "${DEST}" --log-filter="${FILTER}" --use-partitioned-tables --project "${PROJECT_ID}"
fi

# Grant the sink's writer identity write access on this dataset only (not the project).
WRITER="$(gcloud logging sinks describe "${SINK}" --project "${PROJECT_ID}" --format='value(writerIdentity)')"
TMP="$(mktemp)"
trap 'rm -f "${TMP}"' EXIT
bq --project_id="${PROJECT_ID}" show --format=prettyjson "${PROJECT_ID}:${DATASET}" > "${TMP}"
"${PYTHON:-python3}" - "${TMP}" "${WRITER#serviceAccount:}" <<'PY'
import json, sys
path, member = sys.argv[1], sys.argv[2]
d = json.load(open(path))
access = d.setdefault("access", [])
if not any(a.get("userByEmail") == member for a in access):
    access.append({"role": "WRITER", "userByEmail": member})
json.dump(d, open(path, "w"))
PY
bq --project_id="${PROJECT_ID}" update --source "${TMP}" "${PROJECT_ID}:${DATASET}" >/dev/null
echo "Granted ${WRITER} dataEditor (WRITER) on ${DATASET} only."

echo "Ops columns (adds missing jsonPayload fields to the sink table; never changes or removes a column)..."
TABLE="${PROJECT_ID}:${DATASET}.run_googleapis_com_stdout"
if bq --project_id="${PROJECT_ID}" show --format=none "${TABLE}" 2>/dev/null; then
  SCHEMA="$(mktemp)"
  bq --project_id="${PROJECT_ID}" show --schema --format=prettyjson "${TABLE}" > "${SCHEMA}"
  "${PYTHON:-python3}" - "${SCHEMA}" <<'PY'
import json, sys
path = sys.argv[1]
schema = json.load(open(path))
payload = next(f for f in schema if f["name"] == "jsonPayload")
have = {f["name"] for f in payload["fields"]}
add = {  # name: type. Numbers arrive from the log sink as FLOAT.
    "service": "STRING", "revision": "STRING", "purpose": "STRING", "engine": "STRING", "backend": "STRING",
    "location": "STRING", "llm_status": "STRING", "finish_reason": "STRING", "error_class": "STRING",
    "error_msg": "STRING", "api_status": "STRING", "error": "STRING", "reason": "STRING", "agent": "STRING",
    "item": "STRING", "channel": "STRING", "role": "STRING", "room": "STRING", "qa": "STRING",
    "http_code": "FLOAT", "max_output_tokens": "FLOAT", "cost_inr": "FLOAT", "reconnects": "FLOAT",
    "age_s": "FLOAT", "deadline_s": "FLOAT",
    # QA backend events
    "job_id": "STRING", "stem": "STRING", "call_result": "STRING", "fatal_trigger": "STRING", "elapsed_sec": "FLOAT",
    "cost_usd": "FLOAT", "will_retry": "BOOLEAN", "attempt": "FLOAT", "qa_score": "FLOAT", "param_count": "FLOAT", "turns": "FLOAT",
}
new = [{"name": n, "type": t, "mode": "NULLABLE"} for n, t in add.items() if n not in have]
payload["fields"].extend(new)
json.dump(schema, open(path, "w"))
print(f"  adding {len(new)} column(s): {', '.join(f['name'] for f in new) or 'none, already present'}")
PY
  bq --project_id="${PROJECT_ID}" update "${TABLE}" "${SCHEMA}" >/dev/null
  rm -f "${SCHEMA}"
else
  echo "  table not created yet (it appears with the first log line); run this script again after two calls." >&2
fi
echo "Views..."
if bq --project_id="${PROJECT_ID}" query --use_legacy_sql=false --location="${REGION}" < "${HERE}/bq_views.sql"; then
  echo "Done. Try: bq query --use_legacy_sql=false 'SELECT * FROM ${DATASET}.v_prompt_use_rate'"
else
  echo "Views not created yet: the sink table or a column does not exist until the first log line arrives." >&2
  echo "Run two calls against ${GATEWAY_SERVICE}, wait about a minute, then run this script again." >&2
fi
echo "Ops views..."
if bq --project_id="${PROJECT_ID}" query --use_legacy_sql=false --location="${REGION}" < "${HERE}/bq_ops_views.sql"; then
  echo "Done. Try: bq query --use_legacy_sql=false 'SELECT * FROM ${DATASET}.v_ops_health_5m ORDER BY bucket DESC LIMIT 20'"
else
  echo "Ops views not created yet: the sink table does not exist until the first log line arrives. Run this script again after two calls." >&2
fi
