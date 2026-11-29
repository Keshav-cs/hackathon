-- Analytics views over the Cloud Logging sink table rta_analytics.run_googleapis_com_stdout.
-- Run with: bq query --use_legacy_sql=false --project_id=$PROJECT_ID --location=asia-south1 < deploy/bq_views.sql
-- The sink creates columns the first time a log line carries that field, so a view that reads a field
-- (for example cached_tokens) can only be created after that line has been logged once. deploy/setup_analytics.sh
-- says so when that happens; run it again after the first calls.

-- Base view: only the six analytics events, one column per log field.
-- Replayed demo calls (replay = true) are excluded. To chart replayed calls, delete the replay line below.
CREATE OR REPLACE VIEW rta_analytics.v_log AS
SELECT timestamp, severity, jsonPayload.*
FROM rta_analytics.run_googleapis_com_stdout
WHERE jsonPayload.message IN ('prompt_shown', 'command', 'checklist_change', 'ask_answered', 'turn_latency', 'llm_usage')
  AND IFNULL(jsonPayload.replay, FALSE) = FALSE;

-- Prompts by kind: shown, used, dismissed, wrong, and the used share.
CREATE OR REPLACE VIEW rta_analytics.v_prompt_use_rate AS
WITH shown AS (
  SELECT kind, COUNT(*) AS shown FROM rta_analytics.v_log WHERE message = 'prompt_shown' GROUP BY kind
), acts AS (
  SELECT prompt_kind AS kind,
         COUNTIF(action = 'use') AS used,
         COUNTIF(action = 'dismiss') AS dismissed,
         COUNTIF(action = 'wrong') AS wrong
  FROM rta_analytics.v_log
  WHERE message = 'command' AND type = 'prompt_action'
  GROUP BY kind
)
SELECT s.kind, s.shown,
       IFNULL(a.used, 0) AS used, IFNULL(a.dismissed, 0) AS dismissed, IFNULL(a.wrong, 0) AS wrong,
       ROUND(100 * SAFE_DIVIDE(IFNULL(a.used, 0), s.shown), 1) AS used_pct
FROM shown s LEFT JOIN acts a USING (kind)
ORDER BY s.shown DESC;

-- Compliance breaches per 100 calls, by day.
CREATE OR REPLACE VIEW rta_analytics.v_breaches_per_100_calls AS
SELECT DATE(timestamp) AS day,
       COUNT(DISTINCT call_id) AS calls,
       COUNTIF(message = 'checklist_change' AND status = 'breached') AS breaches,
       ROUND(100 * SAFE_DIVIDE(COUNTIF(message = 'checklist_change' AND status = 'breached'),
                               COUNT(DISTINCT call_id)), 1) AS breaches_per_100_calls
FROM rta_analytics.v_log
WHERE call_id IS NOT NULL
GROUP BY day
ORDER BY day;

-- End-to-end turn latency (speech end to prompt), p50 and p95 by day.
CREATE OR REPLACE VIEW rta_analytics.v_turn_latency AS
SELECT DATE(timestamp) AS day,
       COUNT(*) AS turns,
       APPROX_QUANTILES(total_ms, 100)[OFFSET(50)] AS p50_ms,
       APPROX_QUANTILES(total_ms, 100)[OFFSET(95)] AS p95_ms
FROM rta_analytics.v_log
WHERE message = 'turn_latency'
GROUP BY day
ORDER BY day;

-- Share of prompt tokens served from the context cache, by day and model.
CREATE OR REPLACE VIEW rta_analytics.v_cache_savings AS
SELECT DATE(timestamp) AS day, model,
       SUM(prompt_tokens) AS prompt_tokens,
       SUM(cached_tokens) AS cached_tokens,
       ROUND(100 * SAFE_DIVIDE(SUM(cached_tokens), SUM(prompt_tokens)), 1) AS cached_pct,
       ROUND(SUM(cost_inr), 2) AS cost_inr
FROM rta_analytics.v_log
WHERE message = 'llm_usage'
GROUP BY day, model
ORDER BY day, model;
