// Types, fetch and formatting for the /logs ops page. The numbers come from BigQuery through GET /api/ops/summary on the gateway.

export type OpsWindow = "1h" | "24h" | "7d";
export const OPS_WINDOWS: OpsWindow[] = ["1h", "24h", "7d"];
/** The engine's target from docs/contracts.md section 6: final transcript to turn result. */
export const ENGINE_TARGET_MS = 1500;

export interface OpsTiles {
  calls: number;
  ok: number;
  failed: number;
  rate_limited: number;
  deadline_cancelled: number;
  invalid_output: number;
  truncated: number;
  p50_ms: number | null;
  p95_ms: number | null;
  p99_ms: number | null;
  prompt_tokens: number | null;
  cached_tokens: number | null;
  output_tokens: number | null;
}

export interface OpsModelRow {
  service: string | null;
  model: string;
  purpose: string;
  calls: number;
  success_pct: number | null;
  rate_limited: number;
  deadline_cancelled: number;
  invalid_output: number;
  other_errors: number;
  truncated: number;
  p50_ms: number | null;
  p95_ms: number | null;
}

export interface OpsSeriesPoint {
  bucket: string;
  calls: number;
  failed: number;
  p95_ms: number | null;
}

export interface OpsFailure {
  timestamp: string;
  service: string | null;
  purpose: string | null;
  model: string | null;
  call_id: string | null;
  llm_status: string;
  http_code: number | null;
  api_status: string | null;
  error_class: string | null;
  error_msg: string | null;
  latency_ms: number | null;
}

export interface OpsCostRow {
  model: string;
  calls: number;
  prompt_tokens: number | null;
  cached_tokens: number | null;
  output_tokens: number | null;
  est_cost_inr: number | null;
  priced: boolean | null;
}

export interface OpsGuardrailRow {
  event: string;
  detail: string | null;
  n: number;
}

export interface OpsSummary {
  ready: boolean;
  window: OpsWindow;
  generated_at: string;
  lag_note: string;
  dataset: string;
  reason?: string;
  detail?: string;
  sample?: boolean;
  tiles?: OpsTiles;
  models?: OpsModelRow[];
  series?: OpsSeriesPoint[];
  failures?: OpsFailure[];
  cost?: OpsCostRow[];
  guardrails?: OpsGuardrailRow[];
  stt?: { opens: number | null; errors: number | null; idle_timeouts: number | null; other_errors: number | null; rotations: number | null };
  handoff?: { saves: number | null; sent_to_qa: number | null; failed: number | null; not_configured: number | null; post_failures: number | null };
  turns?: { turns: number | null; total_p50_ms: number | null; total_p95_ms: number | null; engine_p95_ms: number | null; stt_p95_ms: number | null; queue_p95_ms: number | null };
  qa?: { scored: number | null; avg_score: number | null; fatal_fails: number | null; avg_scoring_sec: number | null };
  qa_stages?: { stage: string; done: number | null; failed: number | null; avg_sec: number | null }[];
  qa_received?: { received: number | null };
  errors?: Record<string, string>;
}

export class OpsHttpError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export async function fetchOpsSummary(
  gatewayUrl: string,
  passcode: string,
  window: OpsWindow,
  signal?: AbortSignal,
): Promise<OpsSummary> {
  const res = await fetch(`${gatewayUrl}/api/ops/summary?window=${window}`, {
    headers: { "X-Demo-Passcode": passcode },
    cache: "no-store",
    signal,
  });
  if (!res.ok) {
    const messages: Record<number, string> = {
      401: "That passcode was not accepted.",
      404: "Ops monitoring is not enabled on this gateway.",
      429: "Too many requests. Wait a moment.",
    };
    throw new OpsHttpError(res.status, messages[res.status] ?? `The gateway answered ${res.status}.`);
  }
  return (await res.json()) as OpsSummary;
}

// ---------------------------------------------------------------- formatting
export const fmtNum = (n: number | null | undefined): string => (n == null ? "–" : Math.round(n).toLocaleString("en-IN"));
export const fmtMs = (n: number | null | undefined): string =>
  n == null ? "–" : n >= 1000 ? `${(n / 1000).toFixed(n >= 10000 ? 0 : 1)} s` : `${Math.round(n)} ms`;
export const fmtInr = (n: number | null | undefined): string => (n == null ? "–" : `₹${n < 1 ? n.toFixed(3) : n.toFixed(2)}`);

export function successPct(t: Pick<OpsTiles, "calls" | "ok">): number | null {
  return t.calls > 0 ? Math.round((1000 * t.ok) / t.calls) / 10 : null;
}

export type Health = "good" | "warn" | "bad" | "idle";
/** Colour is always paired with the word, never used alone. */
export function health(successPercent: number | null, calls: number): Health {
  if (successPercent == null || calls === 0) return "idle";
  if (successPercent >= 99) return "good";
  if (successPercent >= 95) return "warn";
  return "bad";
}

export function ago(iso: string, nowMs: number): string {
  const s = Math.max(0, Math.round((nowMs - Date.parse(iso)) / 1000));
  return s < 90 ? `${s}s ago` : `${Math.round(s / 60)} min ago`;
}

// ---------------------------------------------------------------- sample data (layout and offline demos only)
/** Clearly flagged (`sample: true`) and only reachable with ?sample=1. Never mixed with real numbers. */
export function sampleSummary(window: OpsWindow): OpsSummary {
  const n = window === "1h" ? 12 : window === "24h" ? 24 : 28;
  const series: OpsSeriesPoint[] = Array.from({ length: n }, (_, i) => ({
    bucket: new Date(Date.now() - (n - i) * (window === "1h" ? 300_000 : window === "24h" ? 3_600_000 : 21_600_000)).toISOString(),
    calls: 20 + ((i * 7) % 23),
    failed: i % 9 === 4 ? 4 : i % 5 === 0 ? 1 : 0,
    p95_ms: 900 + ((i * 131) % 700),
  }));
  const calls = series.reduce((a, p) => a + p.calls, 0);
  const failed = series.reduce((a, p) => a + p.failed, 0);
  return {
    ready: true, sample: true, window, dataset: "rta_analytics", generated_at: new Date().toISOString(),
    lag_note: "SAMPLE DATA for layout only. Real numbers reach BigQuery through a log sink, usually within a minute or two.",
    tiles: { calls, ok: calls - failed, failed, rate_limited: Math.ceil(failed / 2), deadline_cancelled: Math.floor(failed / 3), invalid_output: 1,
      truncated: 2, p50_ms: 610, p95_ms: 1480, p99_ms: 2150, prompt_tokens: calls * 1400, cached_tokens: calls * 300, output_tokens: calls * 55 },
    models: [
      { service: "rta-gateway", model: "gemini-3.5-flash-lite", purpose: "router", calls: Math.round(calls * 0.45), success_pct: 96.8, rate_limited: 3, deadline_cancelled: 1, invalid_output: 0, other_errors: 0, truncated: 0, p50_ms: 590, p95_ms: 1210 },
      { service: "rta-gateway", model: "gemini-3.5-flash-lite", purpose: "fields", calls: Math.round(calls * 0.25), success_pct: 99.2, rate_limited: 0, deadline_cancelled: 0, invalid_output: 1, other_errors: 0, truncated: 2, p50_ms: 640, p95_ms: 1330 },
      { service: "rta-gateway", model: "gemini-3.8-flash", purpose: "ask", calls: Math.round(calls * 0.08), success_pct: 100, rate_limited: 0, deadline_cancelled: 0, invalid_output: 0, other_errors: 0, truncated: 0, p50_ms: 1350, p95_ms: 2100 },
      { service: "qa-backend", model: "gemini-3.8-flash", purpose: "score_a", calls: 6, success_pct: 100, rate_limited: 0, deadline_cancelled: 0, invalid_output: 0, other_errors: 0, truncated: 0, p50_ms: 9800, p95_ms: 14200 },
    ],
    series,
    failures: [
      { timestamp: new Date(Date.now() - 240_000).toISOString(), service: "rta-gateway", purpose: "router", model: "gemini-3.5-flash-lite", call_id: "sample-1", llm_status: "error", http_code: 429, api_status: "RESOURCE_EXHAUSTED", error_class: "ClientError", error_msg: "429 RESOURCE_EXHAUSTED", latency_ms: 190 },
      { timestamp: new Date(Date.now() - 900_000).toISOString(), service: "rta-gateway", purpose: "fields", model: "gemini-3.5-flash-lite", call_id: "sample-2", llm_status: "cancelled", http_code: null, api_status: null, error_class: null, error_msg: null, latency_ms: 4000 },
    ],
    cost: [
      { model: "gemini-3.5-flash-lite", calls: Math.round(calls * 0.7), prompt_tokens: calls * 900, cached_tokens: 0, output_tokens: calls * 40, est_cost_inr: null, priced: false },
      { model: "gemini-3.8-flash", calls: Math.round(calls * 0.08), prompt_tokens: calls * 300, cached_tokens: calls * 250, output_tokens: calls * 8, est_cost_inr: null, priced: false },
    ],
    guardrails: [
      { event: "split_tick_rejected", detail: "quote not found in the line", n: 4 },
      { event: "split_agent_dropped", detail: "fields", n: 1 },
      { event: "kb_agent_quote_unverified", detail: "ped_waiting", n: 1 },
    ],
    stt: { opens: 14, errors: 3, idle_timeouts: 3, other_errors: 0, rotations: 1 },
    handoff: { saves: 6, sent_to_qa: 5, failed: 1, not_configured: 0, post_failures: 1 },
    qa: { scored: 5, avg_score: 71.4, fatal_fails: 1, avg_scoring_sec: 41.2 },
    qa_stages: [
      { stage: "scoring", done: 5, failed: 0, avg_sec: 41.2 },
      { stage: "verify", done: 5, failed: 0, avg_sec: 6.3 },
      { stage: "enrich", done: 4, failed: 1, avg_sec: 4.1 },
    ],
    qa_received: { received: 5 },
    turns: { turns: Math.round(calls / 2.1), total_p50_ms: 2100, total_p95_ms: 2900, engine_p95_ms: 1480, stt_p95_ms: 1180, queue_p95_ms: 12 },
    errors: {},
  };
}
