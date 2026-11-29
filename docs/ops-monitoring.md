# Ops monitoring on BigQuery

Every model call the gateway (and QA) makes is logged as one structured line. A Cloud Logging sink copies those lines into BigQuery, SQL views summarise them, and the `/logs` page reads the views. Nothing in the live call path reads from BigQuery.

```
rta-gateway  ──┐  one `llm_call` line per model call (ok or failed), plus speech, hand-off and guardrail events
qa-backend   ──┘  same `llm_call` line, plus stage_done / stage_failed / rta_score_accepted / qa_score_done
       │ Cloud Logging sink `rta-analytics`  (about a minute of lag)
       ▼
BigQuery  rta_analytics.run_googleapis_com_stdout  →  views  v_ops_*, v_qa_scores
       ▼
gateway  GET /api/ops/summary  (passcode, rate limit, 30 s cache, fixed read-only queries)  →  web  /logs
```

## What is captured

One `llm_call` event per attempt. Metadata only: no prompt, transcript or answer text.

| Field | Meaning |
|---|---|
| `service`, `revision` | Which service and which Cloud Run revision |
| `purpose`, `call_id`, `engine` | The agent or job (router, fields, compliance, stage, objection, kb, ask, wrapup, QA stages), the call it belongs to, split or single-prompt |
| `model`, `backend`, `location` | What was called, and through Vertex or the API key |
| `llm_status` | `ok`, `error`, `invalid_output`, or `cancelled` (the caller's deadline cut it off) |
| `http_code`, `api_status`, `error_class`, `error_msg` | Why it failed (429, 503, ...). The message is short and never a prompt. |
| `latency_ms`, `max_output_tokens`, `finish_reason` | Speed, and `MAX_TOKENS` means the answer was cut off |
| `prompt_tokens`, `cached_tokens`, `output_tokens`, `thoughts_tokens` | Size, and cache hits |

Also copied: speech-to-text session events, the hand-off outcome (`wrapup_saved`), and the guardrail events (`split_tick_rejected`, `split_agent_dropped`, the unverified-quote events, turn timeouts).

## Views (`deploy/bq_ops_views.sql`)

`v_ops_llm_calls` (base), `v_ops_health_5m`, `v_ops_model_scorecard`, `v_ops_cost`, `v_ops_failures_recent`, `v_ops_turn_latency`, `v_ops_stt_health`, `v_ops_guardrails`, `v_ops_handoff`, `v_ops_call_scorecard`, `v_qa_scores`, `v_ops_qa_pipeline`, `v_ops_qa_received`.
They include replay calls on purpose (a replay makes real model calls). The older product views in `bq_views.sql` still exclude them.

## Setup

1. Deploy the gateway (so `llm_call` and `/api/ops/summary` exist) and QA from the branch with the QA events.
2. Give the gateway's service account `roles/bigquery.jobUser` on the project and `roles/bigquery.dataViewer` on the `rta_analytics` dataset.
3. Run `deploy/setup_analytics.sh`. It widens the sink to `qa-backend`, **adds missing columns to the table** (never changes or removes one), and creates the views.
4. Open `/logs` and enter the demo passcode.

**Prices:** cost comes from the BigQuery table `rta_analytics.model_prices` (`model, usd_per_m_input, usd_per_m_cached, usd_per_m_output, usd_inr`). A model with no row shows "not priced yet", never a guess.

## Rules that keep the sink working

The sink turns each log field name into one column with one type. A name used as text in one event and as a number in another makes BigQuery drop the row silently. So:
- every field an event logs must have a column declared in the `add = {...}` block of `deploy/setup_analytics.sh`;
- `handoff_posted` stays out of the sink, because it logs an integer `status` while `checklist_change` logs a text `status`.

`tests/test_ops_sink.py` checks both.

## Settings

`OPS_DATASET` (default `rta_analytics`), `OPS_BQ_LOCATION` (default `asia-south1`), `OPS_ENABLED=0` to switch the endpoint off. The endpoint also returns 404 when no `RTA_DEMO_PASSCODE` is set.

## Known limits

- The page shows "Waiting for data" until the views exist and the first `llm_call` has been logged.
- `/logs?sample=1` shows clearly labelled sample numbers for layout and offline demos.
- QA's scores live on QA's temporary disk too, but the `qa_score_done` events in BigQuery keep a durable record.
