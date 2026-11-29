"use client";

import React, { useState } from "react";
import { AlertOctagon, CheckCircle2, Copy, ExternalLink, Loader2, XCircle } from "lucide-react";
import type { EvQaResult, QaHandoffOutcome } from "@/lib/contracts";

/** Link to the scored call in QA. QA uses the RTA call_id as the call's stem. Empty when no QA URL is baked in. */
export function qaCallUrl(base: string | undefined, callId: string): string | null {
  const root = (base ?? "").trim().replace(/\/+$/, "");
  return root ? `${root}/calls-new?stem=${encodeURIComponent(callId)}` : null;
}

const muted: React.CSSProperties = { margin: 0, fontSize: "var(--fs-xs)", color: "var(--text-secondary)" };

/**
 * After Save: did the call reach QA, and what did QA say. The gateway polls QA server-to-server and sends
 * qa_result, so this card goes Scoring… -> score, fatal breaches and the points lost, with a link to the call.
 */
export function QaHandoffCard({
  callId,
  qa,
  result,
  mock = false,
}: {
  callId: string | null;
  qa: QaHandoffOutcome | null;
  result?: EvQaResult | null;
  /** Mock call: the score is a sample and nothing was sent to QA; the link opens the QA product's calls page. */
  mock?: boolean;
}) {
  const [copied, setCopied] = useState(false);
  if (!callId) return null;

  if (qa === "failed") {
    return (
      <section className="postcall-card" data-testid="qa-handoff-failed" role="status">
        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <XCircle size={18} style={{ color: "var(--danger)" }} aria-hidden="true" />
          <h2 className="postcall-title">Not sent to QA</h2>
        </div>
        <p style={muted}>
          The call was saved, but QA did not accept it. Call ID: <code>{callId}</code>
        </p>
      </section>
    );
  }
  if (qa !== "sent") return null;

  const qaBase = (process.env.NEXT_PUBLIC_QA_URL ?? "").trim().replace(/\/+$/, "");
  const url = mock ? (qaBase ? `${qaBase}/calls-new` : null) : qaCallUrl(process.env.NEXT_PUBLIC_QA_URL, callId);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(callId);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      /* clipboard can be blocked; the id is visible on the card anyway */
    }
  };
  const done = result?.status === "done" ? result : null;

  return (
    <section className="postcall-card" data-testid="qa-handoff-sent" aria-live="polite">
      <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
        <CheckCircle2 size={18} style={{ color: "var(--success)" }} aria-hidden="true" />
        <h2 className="postcall-title">
          {done ? (mock ? "QA score (sample)" : "QA scored this call") : mock ? "QA handoff (mock)" : "Sent to QA ✓"}
        </h2>
        {done && done.qa_score !== null && (
          <span
            data-testid="qa-score"
            style={{ marginLeft: "auto", fontSize: "1.25em", fontWeight: 700, fontVariantNumeric: "tabular-nums" }}
          >
            {Math.round(done.qa_score)}
            <span style={{ fontSize: "0.6em", color: "var(--text-muted)" }}> / 100{done.rating ? ` · ${done.rating}` : ""}</span>
          </span>
        )}
      </div>

      {!result && (
        <p style={{ ...muted, display: "flex", alignItems: "center", gap: 6 }} data-testid="qa-scoring">
          <Loader2 size={14} className="spin" aria-hidden="true" /> Scoring…{mock ? "" : " usually about 40 s."}
        </p>
      )}

      {result && result.status !== "done" && (
        <p style={muted} data-testid="qa-slow">
          {result.status === "failed" ? "QA could not score this call." : "QA hasn't finished yet."} Open it in QA to check.
        </p>
      )}

      {done && done.breaches.length > 0 && (
        <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
          {done.breaches.map((b) => (
            <span
              key={`${b.rule}-${b.turn_id}`}
              className="qa-fatal-chip"
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: 4,
                padding: "2px 8px",
                borderRadius: 999,
                background: "var(--danger-bg)",
                border: "1px solid var(--danger-border)",
                color: "var(--danger)",
                fontSize: "var(--fs-xs)",
                fontWeight: 600,
              }}
            >
              <AlertOctagon size={12} aria-hidden="true" /> Fatal: {b.rule}
              {b.turn_id ? ` (${b.turn_id})` : ""}
            </span>
          ))}
        </div>
      )}

      {done && done.lost.length > 0 && (
        <div>
          <p style={{ ...muted, fontWeight: 600, marginBottom: 4 }}>Where points were lost</p>
          <ul style={{ margin: 0, paddingLeft: 18, display: "flex", flexDirection: "column", gap: 4 }}>
            {done.lost.map((l) => (
              <li key={l.parameter} style={{ fontSize: "var(--fs-xs)" }}>
                <strong>{l.parameter}</strong> <span style={{ color: "var(--text-muted)" }}>−{l.points}</span>
                {l.quote && (
                  <blockquote className="ask-quote" lang="hi-Latn">
                    &ldquo;{l.quote}&rdquo;{l.turn_id ? <cite className="ask-quote-cite"> — {l.turn_id}</cite> : null}
                  </blockquote>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}

      {mock && (
        <p style={muted} data-testid="qa-mock-note">
          Mock call: this score is a sample and nothing was sent to QA. The link opens the QA product.
        </p>
      )}
      <p style={muted}>
        Call ID: <code>{callId}</code>
      </p>
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
        {url && (
          <a className="dialer-btn" href={url} target="_blank" rel="noopener noreferrer">
            <ExternalLink size={14} aria-hidden="true" /> Open in QA
          </a>
        )}
        <button type="button" className="dialer-btn" onClick={copy}>
          <Copy size={14} aria-hidden="true" /> {copied ? "Copied" : "Copy call ID"}
        </button>
      </div>
    </section>
  );
}
