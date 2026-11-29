"use client";

import React from "react";
import { useSearchParams } from "next/navigation";
import { Activity, AlertTriangle, CheckCircle2, Database, KeyRound, RefreshCw, ShieldCheck, XOctagon } from "lucide-react";
import { buildGatewayHttpUrl, gatewayIsLocked } from "@/lib/eventSource";
import {
  ENGINE_TARGET_MS,
  Health,
  OPS_WINDOWS,
  OpsHttpError,
  OpsSeriesPoint,
  OpsSummary,
  OpsWindow,
  ago,
  fetchOpsSummary,
  fmtInr,
  fmtMs,
  fmtNum,
  health,
  sampleSummary,
  successPct,
} from "@/lib/ops";

const REFRESH_MS = 30_000;
const KEY = "rta-ops-passcode";
const HEALTH_LABEL: Record<Health, string> = { good: "Healthy", warn: "Degraded", bad: "Failing", idle: "No calls" };

const readPasscode = (): string => {
  try {
    return window.sessionStorage.getItem(KEY) ?? "";
  } catch {
    return "";
  }
};
const savePasscode = (v: string) => {
  try {
    if (v) window.sessionStorage.setItem(KEY, v);
    else window.sessionStorage.removeItem(KEY);
  } catch {
    /* private mode: the passcode simply isn't remembered */
  }
};

const COLOR: Record<Health, string> = { good: "var(--success)", warn: "var(--warning)", bad: "var(--danger)", idle: "var(--text-muted)" };

function Pill({ level, children }: { level: Health; children: React.ReactNode }) {
  return (
    <span className="ops-pill" style={{ color: COLOR[level], borderColor: COLOR[level] }}>
      {level === "good" ? <CheckCircle2 size={11} aria-hidden="true" /> : level === "idle" ? null : level === "warn" ? <AlertTriangle size={11} aria-hidden="true" /> : <XOctagon size={11} aria-hidden="true" />}
      {children}
    </span>
  );
}

function Tile({ label, value, sub, level }: { label: string; value: string; sub?: string; level?: Health }) {
  return (
    <div className="ops-tile" role="group" aria-label={label}>
      <div className="ops-tile-label">{label}</div>
      <div className="ops-tile-value" style={level ? { color: COLOR[level] } : undefined}>{value}</div>
      {sub && <div className="ops-tile-sub">{sub}</div>}
    </div>
  );
}

/** Calls as bars with failures stacked in red, and p95 latency as a line against the engine target. */
function SeriesChart({ points }: { points: OpsSeriesPoint[] }) {
  if (points.length === 0) return <div className="ops-empty">No calls in this window yet.</div>;
  const W = 600, H = 150, pad = 26;
  const maxCalls = Math.max(1, ...points.map((p) => p.calls));
  const maxMs = Math.max(ENGINE_TARGET_MS * 1.2, ...points.map((p) => p.p95_ms ?? 0));
  const bw = (W - pad * 2) / points.length;
  const y = (v: number, max: number) => H - pad - ((H - pad * 2) * v) / max;
  const line = points.map((p, i) => (p.p95_ms == null ? null : `${pad + i * bw + bw / 2},${y(p.p95_ms, maxMs)}`)).filter(Boolean).join(" ");
  return (
    <svg viewBox={`0 0 ${W} ${H}`} role="img" className="ops-chart"
      aria-label={`Calls per interval, with failures in red, and p95 latency against the ${ENGINE_TARGET_MS} millisecond target`}>
      <line x1={pad} x2={W - pad} y1={y(ENGINE_TARGET_MS, maxMs)} y2={y(ENGINE_TARGET_MS, maxMs)} stroke="var(--warning)" strokeDasharray="4 3" />
      <text x={W - pad} y={y(ENGINE_TARGET_MS, maxMs) - 3} textAnchor="end" fontSize="9" fill="var(--warning)">target {fmtMs(ENGINE_TARGET_MS)}</text>
      {points.map((p, i) => {
        const x = pad + i * bw + bw * 0.12;
        const okH = ((H - pad * 2) * (p.calls - p.failed)) / maxCalls;
        const bad = ((H - pad * 2) * p.failed) / maxCalls;
        return (
          <g key={p.bucket}>
            <title>{`${new Date(p.bucket).toLocaleString()}: ${p.calls} calls, ${p.failed} failed, p95 ${fmtMs(p.p95_ms)}`}</title>
            <rect x={x} y={H - pad - okH} width={bw * 0.76} height={okH} fill="var(--accent)" opacity="0.55" />
            <rect x={x} y={H - pad - okH - bad} width={bw * 0.76} height={bad} fill="var(--danger)" />
          </g>
        );
      })}
      {line && <polyline points={line} fill="none" stroke="var(--info)" strokeWidth="2" />}
      <text x={pad} y={H - 8} fontSize="9" fill="var(--text-muted)">{new Date(points[0].bucket).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" })}</text>
      <text x={W - pad} y={H - 8} textAnchor="end" fontSize="9" fill="var(--text-muted)">now</text>
    </svg>
  );
}

export function OpsDashboard() {
  const params = useSearchParams();
  const sample = params.get("sample") === "1";
  const initialGateway = buildGatewayHttpUrl(params.get("gateway")) ?? buildGatewayHttpUrl(null) ?? "";
  const [gateway, setGateway] = React.useState(initialGateway);
  const [passcode, setPasscode] = React.useState("");
  const [authed, setAuthed] = React.useState(false);
  const [win, setWin] = React.useState<OpsWindow>("1h");
  const [auto, setAuto] = React.useState(true);
  const [data, setData] = React.useState<OpsSummary | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState(false);
  const [now, setNow] = React.useState(() => Date.now());

  const load = React.useCallback(
    async (pc: string, w: OpsWindow, signal?: AbortSignal) => {
      if (sample) {
        setData(sampleSummary(w));
        setError(null);
        return;
      }
      const url = buildGatewayHttpUrl(gateway);
      if (!url) {
        setError("Enter the gateway URL.");
        return;
      }
      setBusy(true);
      try {
        setData(await fetchOpsSummary(url, pc, w, signal));
        setError(null);
        setAuthed(true);
      } catch (e) {
        if ((e as Error).name === "AbortError") return;
        if (e instanceof OpsHttpError && e.status === 401) {
          savePasscode("");
          setAuthed(false);
        }
        setError(e instanceof OpsHttpError ? e.message : "Could not reach the gateway.");
      } finally {
        setBusy(false);
      }
    },
    [gateway, sample],
  );

  React.useEffect(() => {
    if (sample) {
      setAuthed(true);
      void load("", win);
      return;
    }
    const saved = readPasscode();
    if (saved) {
      setPasscode(saved);
      void load(saved, win);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sample]);

  React.useEffect(() => {
    if (!authed) return;
    const ctl = new AbortController();
    void load(passcode || readPasscode(), win, ctl.signal);
    return () => ctl.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [win, authed]);

  React.useEffect(() => {
    const id = window.setInterval(() => {
      setNow(Date.now());
      if (auto && authed && document.visibilityState === "visible" && !sample) void load(passcode || readPasscode(), win);
    }, REFRESH_MS / 6);
    return () => window.clearInterval(id);
  }, [auto, authed, win, load, passcode, sample]);

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!passcode.trim()) return setError("Enter the passcode.");
    savePasscode(passcode.trim());
    void load(passcode.trim(), win);
  };

  const t = data?.tiles;
  const sp = t ? successPct(t) : null;
  const level = t ? health(sp, t.calls) : "idle";

  return (
    <main className="ops-shell">
      <style>{CSS}</style>
      <header className="ops-head">
        <div>
          <h1><Activity size={20} aria-hidden="true" /> Ops monitoring</h1>
          <p className="ops-sub"><Database size={12} aria-hidden="true" /> Every model call, from the logs, in BigQuery{data?.dataset ? ` (${data.dataset})` : ""}. Aggregates only: no transcripts.</p>
        </div>
        {authed && (
          <div className="ops-controls">
            <div role="group" aria-label="Time window" className="ops-seg">
              {OPS_WINDOWS.map((w) => (
                <button key={w} type="button" aria-pressed={win === w} onClick={() => setWin(w)}>{w}</button>
              ))}
            </div>
            <label className="ops-check"><input type="checkbox" checked={auto} onChange={(e) => setAuto(e.target.checked)} /> auto-refresh</label>
            <button type="button" className="ops-btn" onClick={() => void load(passcode || readPasscode(), win)} disabled={busy}>
              <RefreshCw size={13} aria-hidden="true" className={busy ? "ops-spin" : ""} /> Refresh
            </button>
          </div>
        )}
      </header>

      {sample && <div className="ops-banner" role="note"><strong>SAMPLE DATA.</strong> Shown for layout and offline demos only. Remove <code>?sample=1</code> for real numbers from BigQuery.</div>}

      {!authed && !sample && (
        <form className="ops-gate" onSubmit={submit}>
          <h2><KeyRound size={16} aria-hidden="true" /> Presenter passcode</h2>
          {!initialGateway && !gatewayIsLocked() && (
            <label>Gateway URL<input value={gateway} onChange={(e) => setGateway(e.target.value)} placeholder="http://localhost:8080" /></label>
          )}
          <label>Passcode<input type="password" value={passcode} onChange={(e) => setPasscode(e.target.value)} autoComplete="current-password" data-testid="ops-passcode" /></label>
          <button type="submit" className="ops-btn ops-primary" disabled={busy}>{busy ? "Checking…" : "Open dashboard"}</button>
          {error && <p className="ops-error" role="alert">{error}</p>}
        </form>
      )}

      {authed && error && <p className="ops-error" role="alert">{error}</p>}

      {authed && data && !data.ready && (
        <div className="ops-card" role="status">
          <h2>Waiting for data</h2>
          <p>{data.reason}</p>
          {data.detail && <p className="ops-muted">{data.detail}</p>}
        </div>
      )}

      {authed && data?.ready && t && (
        <>
          <p className="ops-fresh" aria-live="polite">
            Updated {ago(data.generated_at, now)} · {data.lag_note}
          </p>

          <section aria-label="Key numbers" className="ops-tiles">
            <Tile label="Model calls" value={fmtNum(t.calls)} sub={`${fmtNum(t.ok)} ok · ${fmtNum(t.failed)} failed`} />
            <Tile label="Success rate" value={sp == null ? "–" : `${sp}%`} level={level} sub={HEALTH_LABEL[level]} />
            <Tile label="Rate limited (429)" value={fmtNum(t.rate_limited)} level={t.rate_limited > 0 ? "warn" : "good"} sub="quota or throttling" />
            <Tile label="Deadline cancels" value={fmtNum(t.deadline_cancelled)} level={t.deadline_cancelled > 0 ? "warn" : "good"} sub="fell back to rules or script" />
            <Tile label="p95 latency" value={fmtMs(t.p95_ms)} level={t.p95_ms != null && t.p95_ms > ENGINE_TARGET_MS ? "warn" : "good"} sub={`p50 ${fmtMs(t.p50_ms)} · p99 ${fmtMs(t.p99_ms)}`} />
            <Tile label="Cut off (max tokens)" value={fmtNum(t.truncated)} level={t.truncated > 0 ? "warn" : "good"} sub="answers that hit the limit" />
          </section>

          <div className="ops-grid">
            <section className="ops-card ops-wide" aria-labelledby="ops-series">
              <h2 id="ops-series">Calls, failures and p95 latency over time</h2>
              <SeriesChart points={data.series ?? []} />
              <p className="ops-legend"><i style={{ background: "var(--accent)" }} /> ok <i style={{ background: "var(--danger)" }} /> failed <i style={{ background: "var(--info)" }} /> p95 latency</p>
            </section>

            <section className="ops-card ops-wide" aria-labelledby="ops-models">
              <h2 id="ops-models">Which models and agents are healthy</h2>
              <div className="ops-scroll">
                <table>
                  <thead><tr><th>Service</th><th>Model</th><th>Agent / job</th><th>Calls</th><th>Health</th><th>429</th><th>Cancelled</th><th>Bad output</th><th>Other errors</th><th>Cut off</th><th>p50</th><th>p95</th></tr></thead>
                  <tbody>
                    {(data.models ?? []).map((m) => {
                      const lv = health(m.success_pct, m.calls);
                      return (
                        <tr key={`${m.service}-${m.model}-${m.purpose}`}>
                          <td>{m.service === "qa-backend" ? "QA" : "RTA"}</td><td>{m.model}</td><td>{m.purpose}</td><td>{fmtNum(m.calls)}</td>
                          <td><Pill level={lv}>{m.success_pct == null ? "–" : `${m.success_pct}%`} {HEALTH_LABEL[lv]}</Pill></td>
                          <td>{fmtNum(m.rate_limited)}</td><td>{fmtNum(m.deadline_cancelled)}</td><td>{fmtNum(m.invalid_output)}</td>
                          <td>{fmtNum(m.other_errors)}</td><td>{fmtNum(m.truncated)}</td><td>{fmtMs(m.p50_ms)}</td><td>{fmtMs(m.p95_ms)}</td>
                        </tr>
                      );
                    })}
                    {(data.models ?? []).length === 0 && <tr><td colSpan={12} className="ops-empty">No model calls in this window.</td></tr>}
                  </tbody>
                </table>
              </div>
            </section>

            <section className="ops-card ops-wide" aria-labelledby="ops-fail">
              <h2 id="ops-fail">Recent failures</h2>
              {(data.failures ?? []).length === 0 ? (
                <p className="ops-empty"><ShieldCheck size={14} aria-hidden="true" /> No failed calls in this window.</p>
              ) : (
                <div className="ops-scroll">
                  <table>
                    <thead><tr><th>When</th><th>Agent / job</th><th>Model</th><th>What happened</th><th>Code</th><th>Time taken</th></tr></thead>
                    <tbody>
                      {(data.failures ?? []).map((f, i) => (
                        <tr key={`${f.timestamp}-${i}`}>
                          <td>{new Date(f.timestamp).toLocaleTimeString()}</td><td>{f.purpose ?? "–"}</td><td>{f.model ?? "–"}</td>
                          <td>{f.llm_status === "cancelled" ? "cancelled at the deadline" : f.llm_status === "invalid_output" ? "answer was not valid JSON" : (f.api_status ?? f.error_class ?? "error")}</td>
                          <td>{f.http_code ?? "–"}</td><td>{fmtMs(f.latency_ms)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>

            <section className="ops-card" aria-labelledby="ops-turns">
              <h2 id="ops-turns">How fast a line is answered</h2>
              <dl className="ops-kv">
                <dt>Lines</dt><dd>{fmtNum(data.turns?.turns)}</dd>
                <dt>Speech to prompt, p50</dt><dd>{fmtMs(data.turns?.total_p50_ms)}</dd>
                <dt>Speech to prompt, p95</dt><dd>{fmtMs(data.turns?.total_p95_ms)}</dd>
                <dt>Speech to text, p95</dt><dd>{fmtMs(data.turns?.stt_p95_ms)}</dd>
                <dt>Engine, p95</dt><dd>{fmtMs(data.turns?.engine_p95_ms)}</dd>
                <dt>Queue wait, p95</dt><dd>{fmtMs(data.turns?.queue_p95_ms)}</dd>
              </dl>
            </section>

            <section className="ops-card" aria-labelledby="ops-stt">
              <h2 id="ops-stt">Speech-to-text sessions</h2>
              <dl className="ops-kv">
                <dt>Opened</dt><dd>{fmtNum(data.stt?.opens)}</dd>
                <dt>Idle timeouts (silent room)</dt><dd>{fmtNum(data.stt?.idle_timeouts)}</dd>
                <dt>Real errors</dt><dd style={{ color: (data.stt?.other_errors ?? 0) > 0 ? "var(--danger)" : undefined }}>{fmtNum(data.stt?.other_errors)}</dd>
                <dt>Rotations (10-minute limit)</dt><dd>{fmtNum(data.stt?.rotations)}</dd>
              </dl>
            </section>

            <section className="ops-card" aria-labelledby="ops-guard">
              <h2 id="ops-guard">Model mistakes the checks caught</h2>
              {(data.guardrails ?? []).length === 0 ? <p className="ops-empty">Nothing caught in this window.</p> : (
                <ul className="ops-list">
                  {(data.guardrails ?? []).map((g) => (
                    <li key={`${g.event}-${g.detail}`}><span>{g.event.replace(/_/g, " ")}{g.detail ? ` · ${g.detail}` : ""}</span><b>{fmtNum(g.n)}</b></li>
                  ))}
                </ul>
              )}
            </section>

            <section className="ops-card" aria-labelledby="ops-qa">
              <h2 id="ops-qa">QA scoring (from the hand-off)</h2>
              <dl className="ops-kv">
                <dt>Calls received by QA</dt><dd>{fmtNum(data.qa_received?.received)}</dd>
                <dt>Calls scored</dt><dd>{fmtNum(data.qa?.scored)}</dd>
                <dt>Average QA score</dt><dd>{data.qa?.avg_score == null ? "–" : data.qa.avg_score}</dd>
                <dt>Fatal fails</dt><dd style={{ color: (data.qa?.fatal_fails ?? 0) > 0 ? "var(--danger)" : undefined }}>{fmtNum(data.qa?.fatal_fails)}</dd>
                <dt>Average scoring time</dt><dd>{data.qa?.avg_scoring_sec == null ? "–" : `${data.qa.avg_scoring_sec} s`}</dd>
              </dl>
              {(data.qa_stages ?? []).length > 0 && (
                <ul className="ops-list" aria-label="QA pipeline stages" style={{ marginTop: 10 }}>
                  {(data.qa_stages ?? []).map((s) => (
                    <li key={s.stage}><span>{s.stage} · avg {s.avg_sec ?? "–"} s</span><b style={{ color: (s.failed ?? 0) > 0 ? "var(--danger)" : undefined }}>{fmtNum(s.done)} ok{(s.failed ?? 0) > 0 ? ` · ${fmtNum(s.failed)} failed` : ""}</b></li>
                  ))}
                </ul>
              )}
            </section>

            <section className="ops-card" aria-labelledby="ops-hand">
              <h2 id="ops-hand">Hand-off to QA</h2>
              <dl className="ops-kv">
                <dt>Calls saved</dt><dd>{fmtNum(data.handoff?.saves)}</dd>
                <dt>Reached QA</dt><dd>{fmtNum(data.handoff?.sent_to_qa)}</dd>
                <dt>Failed</dt><dd style={{ color: (data.handoff?.failed ?? 0) > 0 ? "var(--danger)" : undefined }}>{fmtNum(data.handoff?.failed)}</dd>
                <dt>QA not configured</dt><dd>{fmtNum(data.handoff?.not_configured)}</dd>
              </dl>
            </section>

            <section className="ops-card ops-wide" aria-labelledby="ops-cost">
              <h2 id="ops-cost">Tokens and estimated cost</h2>
              <div className="ops-scroll">
                <table>
                  <thead><tr><th>Model</th><th>Calls</th><th>Prompt tokens</th><th>Cached</th><th>Output tokens</th><th>Estimated cost</th></tr></thead>
                  <tbody>
                    {(data.cost ?? []).map((c) => (
                      <tr key={c.model}>
                        <td>{c.model}</td><td>{fmtNum(c.calls)}</td><td>{fmtNum(c.prompt_tokens)}</td><td>{fmtNum(c.cached_tokens)}</td>
                        <td>{fmtNum(c.output_tokens)}</td><td>{c.priced ? fmtInr(c.est_cost_inr) : "not priced yet"}</td>
                      </tr>
                    ))}
                    {(data.cost ?? []).length === 0 && <tr><td colSpan={6} className="ops-empty">No successful calls in this window.</td></tr>}
                  </tbody>
                </table>
              </div>
              <p className="ops-muted">Costs use the prices in the BigQuery table <code>model_prices</code>; a model with no price row is shown as “not priced yet”, never guessed.</p>
            </section>
          </div>

          {data.errors && Object.keys(data.errors).length > 0 && (
            <p className="ops-muted" role="status">Some panels could not load: {Object.keys(data.errors).join(", ")}.</p>
          )}
          <p className="ops-muted">How this works: the gateway writes one structured log line per model call → a Cloud Logging sink copies it to BigQuery → SQL views summarise it → this page reads the views.</p>
        </>
      )}
    </main>
  );
}

const CSS = `
.ops-shell{max-width:1200px;margin:0 auto;padding:20px 16px 48px;color:var(--text-primary);font-size:14px}
.ops-head{display:flex;flex-wrap:wrap;gap:12px;justify-content:space-between;align-items:flex-start;margin-bottom:12px}
.ops-head h1{display:flex;align-items:center;gap:8px;font-size:22px;margin:0}
.ops-sub{display:flex;align-items:center;gap:6px;color:var(--text-secondary);margin:4px 0 0;font-size:13px}
.ops-controls{display:flex;flex-wrap:wrap;gap:10px;align-items:center}
.ops-seg{display:inline-flex}.ops-seg button{border:1px solid var(--border-default);background:var(--bg-surface);color:var(--text-primary);padding:6px 12px;cursor:pointer;font:inherit}
.ops-seg button:first-child{border-radius:8px 0 0 8px}.ops-seg button:last-child{border-radius:0 8px 8px 0}
.ops-seg button[aria-pressed="true"]{background:var(--accent-bg);border-color:var(--accent-border);color:var(--accent-text);font-weight:600}
.ops-check{display:flex;gap:6px;align-items:center;color:var(--text-secondary)}
.ops-btn{display:inline-flex;gap:6px;align-items:center;border:1px solid var(--border-default);background:var(--bg-surface);color:var(--text-primary);border-radius:8px;padding:6px 12px;cursor:pointer;font:inherit}
.ops-primary{background:var(--accent);color:var(--text-inverse);border-color:var(--accent);font-weight:600}
.ops-btn:focus-visible,.ops-seg button:focus-visible,.ops-gate input:focus-visible{outline:2px solid var(--focus-ring);outline-offset:2px}
.ops-spin{animation:ops-spin 1s linear infinite}@keyframes ops-spin{to{transform:rotate(360deg)}}
@media (prefers-reduced-motion:reduce){.ops-spin{animation:none}}
.ops-banner{background:var(--warning-bg);border:1px solid var(--warning-border);color:var(--warning-text);border-radius:8px;padding:8px 12px;margin:8px 0}
.ops-gate{max-width:380px;display:flex;flex-direction:column;gap:12px;background:var(--bg-panel);border:1px solid var(--border-subtle);border-radius:12px;padding:18px}
.ops-gate h2{display:flex;gap:6px;align-items:center;margin:0;font-size:16px}.ops-gate label{display:flex;flex-direction:column;gap:4px;color:var(--text-secondary)}
.ops-gate input{border:1px solid var(--border-default);background:var(--bg-input);color:var(--text-primary);border-radius:8px;padding:8px;font:inherit}
.ops-error{color:var(--danger-text);background:var(--danger-bg);border:1px solid var(--danger-border);border-radius:8px;padding:8px 12px}
.ops-fresh{color:var(--text-muted);font-size:12px;margin:6px 0 12px}
.ops-tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px;margin-bottom:14px}
.ops-tile{background:var(--bg-panel);border:1px solid var(--border-subtle);border-radius:12px;padding:12px 14px}
.ops-tile-label{color:var(--text-muted);font-size:12px;text-transform:uppercase;letter-spacing:.04em}.ops-tile-value{font-size:28px;font-weight:700;line-height:1.2;margin-top:2px}.ops-tile-sub{color:var(--text-secondary);font-size:12px;margin-top:2px}
.ops-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:12px}.ops-wide{grid-column:1/-1}
.ops-card{background:var(--bg-panel);border:1px solid var(--border-subtle);border-radius:12px;padding:14px 16px}
.ops-card h2{font-size:14px;margin:0 0 10px;color:var(--text-secondary);text-transform:uppercase;letter-spacing:.04em}
.ops-scroll{overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:13px}th,td{text-align:left;padding:6px 8px;border-bottom:1px solid var(--border-subtle);white-space:nowrap}
th{color:var(--text-muted);font-weight:600;font-size:12px}
.ops-pill{display:inline-flex;gap:4px;align-items:center;border:1px solid;border-radius:999px;padding:1px 8px;font-size:12px;font-weight:600}
.ops-chart{width:100%;height:auto}.ops-legend{display:flex;gap:14px;align-items:center;color:var(--text-muted);font-size:12px;margin:6px 0 0}.ops-legend i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:4px}
.ops-kv{display:grid;grid-template-columns:1fr auto;gap:6px 14px;margin:0}.ops-kv dt{color:var(--text-secondary)}.ops-kv dd{margin:0;font-weight:600;text-align:right}
.ops-list{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:6px}.ops-list li{display:flex;justify-content:space-between;gap:10px}
.ops-empty{display:flex;gap:6px;align-items:center;color:var(--text-muted)}.ops-muted{color:var(--text-muted);font-size:12px}
code{background:var(--bg-surface);border-radius:4px;padding:0 4px}
@media (max-width:640px){.ops-tile-value{font-size:24px}}
`;
