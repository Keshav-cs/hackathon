"""Ops monitoring summary for the /logs page: the numbers behind it come from the BigQuery ops views.

Read-only and fixed: the page picks a window from a short list, and every query below is a constant. Results are cached for
CACHE_S seconds so a busy dashboard cannot turn into a stream of BigQuery jobs. Aggregates only: no transcript text is stored
in these tables, and none is returned here.
"""
from __future__ import annotations

import asyncio
import os
import re
import time
from collections import deque
from datetime import datetime, timezone
from typing import Any

from gateway.bq import BigQueryError, BigQueryRest
from gateway.config import get_settings
from gateway.obs import log

CACHE_S = 30.0
# window -> (hours, series bucket). The bucket is part of the SQL text because BigQuery cannot parameterise an INTERVAL unit.
WINDOWS: dict[str, tuple[int, str]] = {"1h": (1, "5 MINUTE"), "24h": (24, "1 HOUR"), "7d": (168, "6 HOUR")}
LAG_NOTE = "Logs reach BigQuery through a log sink, usually within a minute or two."

_DS_OK = re.compile(r"^[A-Za-z0-9_]+$")
_W = "timestamp >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL @hours HOUR)"
_P50, _P95, _P99 = (f"CAST(APPROX_QUANTILES(latency_ms, 100)[OFFSET({n})] AS INT64)" for n in (50, 95, 99))


def dataset() -> str:
    ds = os.environ.get("OPS_DATASET", "rta_analytics")
    if not _DS_OK.match(ds):
        raise ValueError("OPS_DATASET must be letters, digits and underscores")
    return ds


def queries(window: str) -> dict[str, str]:
    """The fixed queries for one window. Nothing from a request is interpolated except the window's own bucket literal."""
    ds, bucket = dataset(), WINDOWS[window][1]
    cost = (f"(GREATEST(c.prompt_tokens - c.cached_tokens, 0) * p.usd_per_m_input + c.cached_tokens * p.usd_per_m_cached"
            f" + (c.output_tokens + c.thoughts_tokens) * p.usd_per_m_output) / 1000000 * p.usd_inr")
    return {
        "tiles": f"""SELECT COUNT(*) AS calls, COUNTIF(llm_status = 'ok') AS ok, COUNTIF(llm_status != 'ok') AS failed,
            COUNTIF(http_code = 429) AS rate_limited, COUNTIF(llm_status = 'cancelled') AS deadline_cancelled,
            COUNTIF(llm_status = 'invalid_output') AS invalid_output, COUNTIF(finish_reason = 'MAX_TOKENS') AS truncated,
            {_P50} AS p50_ms, {_P95} AS p95_ms, {_P99} AS p99_ms, SUM(prompt_tokens) AS prompt_tokens,
            SUM(cached_tokens) AS cached_tokens, SUM(output_tokens + thoughts_tokens) AS output_tokens
            FROM {ds}.v_ops_llm_calls WHERE {_W}""",
        "models": f"""SELECT service, model, purpose, COUNT(*) AS calls,
            ROUND(100 * SAFE_DIVIDE(COUNTIF(llm_status = 'ok'), COUNT(*)), 1) AS success_pct,
            COUNTIF(http_code = 429) AS rate_limited, COUNTIF(llm_status = 'cancelled') AS deadline_cancelled,
            COUNTIF(llm_status = 'invalid_output') AS invalid_output,
            COUNTIF(llm_status = 'error' AND IFNULL(http_code, 0) != 429) AS other_errors,
            COUNTIF(finish_reason = 'MAX_TOKENS') AS truncated, {_P50} AS p50_ms, {_P95} AS p95_ms
            FROM {ds}.v_ops_llm_calls WHERE {_W} GROUP BY service, model, purpose ORDER BY calls DESC LIMIT 40""",
        "series": f"""SELECT TIMESTAMP_BUCKET(timestamp, INTERVAL {bucket}) AS bucket, COUNT(*) AS calls,
            COUNTIF(llm_status != 'ok') AS failed, {_P95} AS p95_ms
            FROM {ds}.v_ops_llm_calls WHERE {_W} GROUP BY bucket ORDER BY bucket""",
        "failures": f"""SELECT timestamp, service, purpose, model, call_id, llm_status, http_code, api_status, error_class,
            error_msg, latency_ms FROM {ds}.v_ops_failures_recent WHERE {_W} ORDER BY timestamp DESC LIMIT 15""",
        "cost": f"""SELECT c.model AS model, COUNT(*) AS calls, SUM(c.prompt_tokens) AS prompt_tokens,
            SUM(c.cached_tokens) AS cached_tokens, SUM(c.output_tokens + c.thoughts_tokens) AS output_tokens,
            ROUND(SUM({cost}), 4) AS est_cost_inr, LOGICAL_AND(p.model IS NOT NULL) AS priced
            FROM {ds}.v_ops_llm_calls c LEFT JOIN {ds}.model_prices p ON p.model = c.model
            WHERE c.llm_status = 'ok' AND c.{_W} GROUP BY c.model ORDER BY calls DESC""",
        "stt": f"""SELECT SUM(opens) AS opens, SUM(errors) AS errors, SUM(idle_timeouts) AS idle_timeouts,
            SUM(other_errors) AS other_errors, SUM(rotations) AS rotations
            FROM {ds}.v_ops_stt_health WHERE hour >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL @hours HOUR)""",
        "guardrails": f"""SELECT event, detail, SUM(n) AS n FROM {ds}.v_ops_guardrails
            WHERE day >= DATE(TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL @hours HOUR))
            GROUP BY event, detail ORDER BY n DESC LIMIT 12""",
        "handoff": f"""SELECT SUM(saves) AS saves, SUM(sent_to_qa) AS sent_to_qa, SUM(failed) AS failed,
            SUM(not_configured) AS not_configured, SUM(post_failures) AS post_failures FROM {ds}.v_ops_handoff
            WHERE day >= DATE(TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL @hours HOUR))""",
        "qa": f"""SELECT COUNT(*) AS scored, ROUND(AVG(qa_score), 1) AS avg_score,
            COUNTIF(call_result != 'pass') AS fatal_fails, ROUND(AVG(scoring_sec), 1) AS avg_scoring_sec
            FROM {ds}.v_qa_scores WHERE {_W}""",
        "qa_stages": f"""SELECT stage, SUM(done) AS done, SUM(failed) AS failed, ROUND(AVG(avg_sec), 1) AS avg_sec
            FROM {ds}.v_ops_qa_pipeline WHERE day >= DATE(TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL @hours HOUR))
            GROUP BY stage ORDER BY stage""",
        "qa_received": f"""SELECT SUM(received) AS received FROM {ds}.v_ops_qa_received
            WHERE day >= DATE(TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL @hours HOUR))""",
        "turns": f"""SELECT COUNT(*) AS turns,
            CAST(APPROX_QUANTILES(jsonPayload.total_ms, 100)[OFFSET(50)] AS INT64) AS total_p50_ms,
            CAST(APPROX_QUANTILES(jsonPayload.total_ms, 100)[OFFSET(95)] AS INT64) AS total_p95_ms,
            CAST(APPROX_QUANTILES(jsonPayload.llm_ms, 100)[OFFSET(95)] AS INT64) AS engine_p95_ms,
            CAST(APPROX_QUANTILES(jsonPayload.stt_ms, 100)[OFFSET(95)] AS INT64) AS stt_p95_ms,
            CAST(APPROX_QUANTILES(jsonPayload.queue_ms, 100)[OFFSET(95)] AS INT64) AS queue_p95_ms
            FROM {ds}.run_googleapis_com_stdout WHERE jsonPayload.message = 'turn_latency' AND {_W}""",
    }


_client: BigQueryRest | None = None
_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_locks: dict[str, asyncio.Lock] = {}


def get_client() -> BigQueryRest:
    global _client
    if _client is None:
        s = get_settings()
        _client = BigQueryRest(s.gcp_project, os.environ.get("OPS_BQ_LOCATION", "asia-south1"))
    return _client


async def _panel(name: str, sql: str, hours: int, client: BigQueryRest) -> tuple[str, Any, str | None]:
    try:
        return name, await client.query(sql, {"hours": hours}), None
    except BigQueryError as e:
        return name, None, f"{e.kind}: {e}"[:200]


_now = time.monotonic     # tests replace this to move time


async def summary(window: str, *, client: BigQueryRest | None = None) -> dict[str, Any]:
    """All panels for one window, cached for CACHE_S seconds. Raises KeyError for an unknown window."""
    hours = WINDOWS[window][0]
    hit = _cache.get(window)
    if hit and _now() - hit[0] < CACHE_S:
        return hit[1]
    async with _locks.setdefault(window, asyncio.Lock()):
        hit = _cache.get(window)                 # another request may have refreshed it while this one waited
        if hit and _now() - hit[0] < CACHE_S:
            return hit[1]
        results = await asyncio.gather(*(_panel(n, sql, hours, client or get_client()) for n, sql in queries(window).items()))
        by = {n: (rows, err) for n, rows, err in results}
        out: dict[str, Any] = {"window": window, "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                               "lag_note": LAG_NOTE, "dataset": dataset(), "errors": {}}
        tiles_rows, tiles_err = by["tiles"]
        if tiles_err is not None:
            kind = tiles_err.split(":", 1)[0]
            out.update(ready=False, reason=("The BigQuery ops views are not set up yet. Run deploy/setup_analytics.sh after the "
                                            "first call." if kind == "not_found" else "BigQuery could not be queried right now."),
                       detail=tiles_err)
            log("ops_summary_unavailable", "WARNING", window=window, reason=tiles_err[:160])
        else:
            out["ready"] = True
            out["tiles"] = (tiles_rows or [{}])[0]
            for name in ("models", "series", "failures", "cost", "guardrails", "qa_stages"):
                out[name] = by[name][0] or []
            for name in ("stt", "handoff", "turns", "qa", "qa_received"):
                out[name] = (by[name][0] or [{}])[0]
            out["errors"] = {n: err for n, (_, err) in by.items() if err and n != "tiles"}
        _cache[window] = (_now(), out)
        return out


class RateLimiter:
    """At most `limit` requests per `window_s` seconds per key (the caller's IP)."""

    def __init__(self, limit: int = 20, window_s: float = 60.0):
        self.limit, self.window_s, self.hits = limit, window_s, {}

    def allow(self, key: str, now: float | None = None) -> bool:
        t = _now() if now is None else now
        q = self.hits.setdefault(key, deque())
        while q and q[0] <= t - self.window_s:
            q.popleft()
        if len(q) >= self.limit:
            return False
        q.append(t)
        return True


limiter = RateLimiter()
