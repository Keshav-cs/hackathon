-- Ops monitoring views over the same log-sink table as bq_views.sql. Additive: nothing here replaces an existing view.
-- Source of truth is one `llm_call` log line per model call attempt (see gateway/llm.py), plus a few existing events.
-- All of these include replay calls on purpose: a replay makes real model calls, so it counts for health, latency and cost.
-- Run via deploy/setup_analytics.sh (it adds the columns first, so the views can be created before any data arrives).

-- Prices are maintained here, not in code or env. Fill it from Google's pricing page; unpriced models show NULL cost.
CREATE TABLE IF NOT EXISTS rta_analytics.model_prices (
  model STRING, usd_per_m_input FLOAT64, usd_per_m_cached FLOAT64, usd_per_m_output FLOAT64, usd_inr FLOAT64
);

CREATE OR REPLACE VIEW rta_analytics.v_ops_llm_calls AS
SELECT timestamp, severity,
       jsonPayload.service AS service, jsonPayload.revision AS revision, jsonPayload.purpose AS purpose,
       jsonPayload.call_id AS call_id, jsonPayload.engine AS engine, jsonPayload.model AS model,
       jsonPayload.backend AS backend, jsonPayload.location AS location,
       jsonPayload.llm_status AS llm_status, CAST(jsonPayload.http_code AS INT64) AS http_code,
       jsonPayload.api_status AS api_status, jsonPayload.error_class AS error_class, jsonPayload.error_msg AS error_msg,
       jsonPayload.finish_reason AS finish_reason, jsonPayload.latency_ms AS latency_ms,
       jsonPayload.max_output_tokens AS max_output_tokens, jsonPayload.prompt_tokens AS prompt_tokens,
       jsonPayload.cached_tokens AS cached_tokens, jsonPayload.output_tokens AS output_tokens,
       jsonPayload.thoughts_tokens AS thoughts_tokens
FROM rta_analytics.run_googleapis_com_stdout
WHERE jsonPayload.message = 'llm_call';

-- API health and latency in 5-minute buckets, per model and purpose (the "is anything failing right now" view).
CREATE OR REPLACE VIEW rta_analytics.v_ops_health_5m AS
SELECT TIMESTAMP_BUCKET(timestamp, INTERVAL 5 MINUTE) AS bucket, service, model, purpose,
       COUNT(*) AS calls,
       COUNTIF(llm_status = 'ok') AS ok,
       COUNTIF(llm_status != 'ok') AS failed,
       COUNTIF(http_code = 429) AS rate_limited,
       COUNTIF(llm_status = 'cancelled') AS deadline_cancelled,
       COUNTIF(llm_status = 'invalid_output') AS invalid_output,
       ROUND(100 * SAFE_DIVIDE(COUNTIF(llm_status = 'ok'), COUNT(*)), 1) AS success_pct,
       CAST(APPROX_QUANTILES(latency_ms, 100)[OFFSET(50)] AS INT64) AS p50_ms,
       CAST(APPROX_QUANTILES(latency_ms, 100)[OFFSET(95)] AS INT64) AS p95_ms,
       CAST(APPROX_QUANTILES(latency_ms, 100)[OFFSET(99)] AS INT64) AS p99_ms
FROM rta_analytics.v_ops_llm_calls
GROUP BY bucket, service, model, purpose;

-- One row per model per day: reliability, speed, truncation (finish_reason MAX_TOKENS) and tokens.
CREATE OR REPLACE VIEW rta_analytics.v_ops_model_scorecard AS
SELECT DATE(timestamp) AS day, service, model,
       COUNT(*) AS calls,
       ROUND(100 * SAFE_DIVIDE(COUNTIF(llm_status = 'ok'), COUNT(*)), 1) AS success_pct,
       COUNTIF(http_code = 429) AS rate_limited,
       COUNTIF(llm_status = 'cancelled') AS deadline_cancelled,
       COUNTIF(llm_status = 'invalid_output') AS invalid_output,
       COUNTIF(llm_status = 'error' AND IFNULL(http_code, 0) != 429) AS other_errors,
       COUNTIF(finish_reason = 'MAX_TOKENS') AS truncated,
       CAST(APPROX_QUANTILES(latency_ms, 100)[OFFSET(50)] AS INT64) AS p50_ms,
       CAST(APPROX_QUANTILES(latency_ms, 100)[OFFSET(95)] AS INT64) AS p95_ms,
       SUM(prompt_tokens) AS prompt_tokens, SUM(cached_tokens) AS cached_tokens,
       ROUND(100 * SAFE_DIVIDE(SUM(cached_tokens), SUM(prompt_tokens)), 1) AS cached_pct,
       SUM(output_tokens + thoughts_tokens) AS output_tokens
FROM rta_analytics.v_ops_llm_calls
GROUP BY day, service, model;

-- Estimated cost from the prices table. NULL when a model has no price row (never a guess).
CREATE OR REPLACE VIEW rta_analytics.v_ops_cost AS
SELECT DATE(c.timestamp) AS day, c.service, c.model, c.purpose, COUNT(*) AS calls,
       SUM(c.prompt_tokens) AS prompt_tokens, SUM(c.cached_tokens) AS cached_tokens,
       SUM(c.output_tokens + c.thoughts_tokens) AS output_tokens,
       ROUND(SUM((GREATEST(c.prompt_tokens - c.cached_tokens, 0) * p.usd_per_m_input + c.cached_tokens * p.usd_per_m_cached
                  + (c.output_tokens + c.thoughts_tokens) * p.usd_per_m_output) / 1000000 * p.usd_inr), 4) AS est_cost_inr,
       LOGICAL_AND(p.model IS NOT NULL) AS priced
FROM rta_analytics.v_ops_llm_calls c LEFT JOIN rta_analytics.model_prices p ON p.model = c.model
WHERE c.llm_status = 'ok'
GROUP BY day, service, model, purpose;

CREATE OR REPLACE VIEW rta_analytics.v_ops_failures_recent AS
SELECT timestamp, service, purpose, model, call_id, llm_status, http_code, api_status, error_class, error_msg,
       CAST(latency_ms AS INT64) AS latency_ms
FROM rta_analytics.v_ops_llm_calls
WHERE llm_status != 'ok' AND timestamp >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 7 DAY)
ORDER BY timestamp DESC
LIMIT 500;

-- Turn latency by hour (stt, engine, queue). Includes replay calls, unlike v_turn_latency.
CREATE OR REPLACE VIEW rta_analytics.v_ops_turn_latency AS
SELECT TIMESTAMP_TRUNC(timestamp, HOUR) AS hour, COUNT(*) AS turns,
       CAST(APPROX_QUANTILES(jsonPayload.total_ms, 100)[OFFSET(50)] AS INT64) AS total_p50_ms,
       CAST(APPROX_QUANTILES(jsonPayload.total_ms, 100)[OFFSET(95)] AS INT64) AS total_p95_ms,
       CAST(APPROX_QUANTILES(jsonPayload.llm_ms, 100)[OFFSET(95)] AS INT64) AS engine_p95_ms,
       CAST(APPROX_QUANTILES(jsonPayload.stt_ms, 100)[OFFSET(95)] AS INT64) AS stt_p95_ms,
       CAST(APPROX_QUANTILES(jsonPayload.queue_ms, 100)[OFFSET(95)] AS INT64) AS queue_p95_ms
FROM rta_analytics.run_googleapis_com_stdout
WHERE jsonPayload.message = 'turn_latency'
GROUP BY hour;

-- Speech-to-text session health. Code 1008 "session idle timeout" is a silent room, not an outage.
CREATE OR REPLACE VIEW rta_analytics.v_ops_stt_health AS
SELECT TIMESTAMP_TRUNC(timestamp, HOUR) AS hour,
       COUNTIF(jsonPayload.message = 'stt_session_open') AS opens,
       COUNTIF(jsonPayload.message = 'stt_session_error') AS errors,
       COUNTIF(jsonPayload.message = 'stt_session_error' AND jsonPayload.error LIKE '%1008%') AS idle_timeouts,
       COUNTIF(jsonPayload.message = 'stt_session_error' AND NOT IFNULL(jsonPayload.error LIKE '%1008%', FALSE)) AS other_errors,
       COUNTIF(jsonPayload.message = 'stt_session_rotate') AS rotations,
       COUNTIF(jsonPayload.message = 'stt_go_away') AS go_aways
FROM rta_analytics.run_googleapis_com_stdout
WHERE jsonPayload.message IN ('stt_session_open', 'stt_session_error', 'stt_session_rotate', 'stt_go_away')
GROUP BY hour;

-- Where the verification layers caught or contained a model problem.
CREATE OR REPLACE VIEW rta_analytics.v_ops_guardrails AS
SELECT DATE(timestamp) AS day, jsonPayload.message AS event, COALESCE(jsonPayload.agent, jsonPayload.reason, jsonPayload.source) AS detail,
       COUNT(*) AS n
FROM rta_analytics.run_googleapis_com_stdout
WHERE jsonPayload.message IN ('split_agent_dropped', 'split_tick_rejected', 'kb_agent_quote_unverified', 'ask_quote_unverified',
                              'objection_agent_ungrounded', 'turn_model_timeout', 'turn_model_output_invalid', 'turn_model_error', 'turn_failed')
GROUP BY day, event, detail;

-- Hand-off to QA: the outcome the agent saw on the wrap-up screen, plus POST failures.
CREATE OR REPLACE VIEW rta_analytics.v_ops_handoff AS
SELECT DATE(timestamp) AS day,
       COUNTIF(jsonPayload.message = 'wrapup_saved') AS saves,
       COUNTIF(jsonPayload.message = 'wrapup_saved' AND jsonPayload.qa = 'sent') AS sent_to_qa,
       COUNTIF(jsonPayload.message = 'wrapup_saved' AND jsonPayload.qa = 'failed') AS failed,
       COUNTIF(jsonPayload.message = 'wrapup_saved' AND jsonPayload.qa = 'not_configured') AS not_configured,
       COUNTIF(jsonPayload.message = 'handoff_post_failed') AS post_failures
FROM rta_analytics.run_googleapis_com_stdout
WHERE jsonPayload.message IN ('wrapup_saved', 'handoff_post_failed')
GROUP BY day;

-- QA scoring, from the QA backend's qa_score_done event. QA's call id (stem) is the same id RTA uses, so the two join.
CREATE OR REPLACE VIEW rta_analytics.v_qa_scores AS
SELECT timestamp, jsonPayload.call_id AS call_id, jsonPayload.job_id AS job_id, jsonPayload.qa_score AS qa_score,
       jsonPayload.call_result AS call_result, jsonPayload.fatal_trigger AS fatal_trigger,
       CAST(jsonPayload.param_count AS INT64) AS param_count, jsonPayload.elapsed_sec AS scoring_sec, jsonPayload.cost_usd AS cost_usd
FROM rta_analytics.run_googleapis_com_stdout
WHERE jsonPayload.message = 'qa_score_done';

-- QA pipeline health per stage per day (stage_done / stage_failed).
CREATE OR REPLACE VIEW rta_analytics.v_ops_qa_pipeline AS
SELECT DATE(timestamp) AS day, jsonPayload.stage AS stage,
       COUNTIF(jsonPayload.message = 'stage_done') AS done, COUNTIF(jsonPayload.message = 'stage_failed') AS failed,
       ROUND(AVG(IF(jsonPayload.message = 'stage_done', jsonPayload.elapsed_sec, NULL)), 1) AS avg_sec,
       ROUND(SUM(IF(jsonPayload.message = 'stage_done', jsonPayload.cost_usd, 0)), 4) AS cost_usd
FROM rta_analytics.run_googleapis_com_stdout
WHERE jsonPayload.service = 'qa-backend' AND jsonPayload.message IN ('stage_done', 'stage_failed')
GROUP BY day, stage;

-- Hand-offs QA accepted (the QA side of RTA's wrapup_saved).
CREATE OR REPLACE VIEW rta_analytics.v_ops_qa_received AS
SELECT DATE(timestamp) AS day, COUNT(*) AS received, SUM(jsonPayload.turns) AS turns
FROM rta_analytics.run_googleapis_com_stdout
WHERE jsonPayload.message = 'rta_score_accepted'
GROUP BY day;

-- One row per call: model usage and failures next to what the agent did with the prompts.
CREATE OR REPLACE VIEW rta_analytics.v_ops_call_scorecard AS
WITH llm AS (
  SELECT call_id, COUNT(*) AS llm_calls, COUNTIF(llm_status != 'ok') AS llm_failures,
         CAST(APPROX_QUANTILES(latency_ms, 100)[OFFSET(95)] AS INT64) AS llm_p95_ms,
         SUM(prompt_tokens) AS prompt_tokens, MIN(timestamp) AS first_seen
  FROM rta_analytics.v_ops_llm_calls WHERE call_id IS NOT NULL GROUP BY call_id
), prompts AS (
  SELECT jsonPayload.call_id AS call_id, COUNTIF(jsonPayload.message = 'prompt_shown') AS prompts_shown,
         COUNTIF(jsonPayload.message = 'command' AND jsonPayload.type = 'prompt_action' AND jsonPayload.action = 'use') AS prompts_used,
         COUNTIF(jsonPayload.message = 'checklist_change' AND jsonPayload.status = 'breached') AS breaches
  FROM rta_analytics.run_googleapis_com_stdout
  WHERE jsonPayload.message IN ('prompt_shown', 'command', 'checklist_change') AND jsonPayload.call_id IS NOT NULL
  GROUP BY call_id
)
SELECT l.call_id, l.first_seen, l.llm_calls, l.llm_failures, l.llm_p95_ms, l.prompt_tokens,
       IFNULL(p.prompts_shown, 0) AS prompts_shown, IFNULL(p.prompts_used, 0) AS prompts_used, IFNULL(p.breaches, 0) AS breaches,
       q.qa_score, q.call_result
FROM llm l LEFT JOIN prompts p USING (call_id)
LEFT JOIN (SELECT * FROM rta_analytics.v_qa_scores QUALIFY ROW_NUMBER() OVER (PARTITION BY call_id ORDER BY timestamp DESC) = 1) q
  ON q.call_id = l.call_id;
