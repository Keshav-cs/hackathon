"use client";

import React from "react";
import { BarChart3 } from "lucide-react";
import { CallUiState } from "@/lib/callReducer";
import { SECONDS_PER_TYPED_FIELD, computeImpact } from "@/lib/impact";

function Tile({ label, value, detail, tone }: { label: string; value: string; detail?: string; tone?: "good" | "alert" }) {
  const color = tone === "alert" ? "var(--danger)" : tone === "good" ? "var(--success)" : "var(--text-primary)";
  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        gap: 2,
        padding: "8px 10px",
        borderRadius: 8,
        background: "var(--bg-surface)",
        border: "1px solid var(--border-subtle)",
        minWidth: 0,
      }}
    >
      <span style={{ fontSize: "var(--fs-xs)", color: "var(--text-secondary)" }}>{label}</span>
      <span style={{ fontSize: "1.25em", fontWeight: 700, color, fontVariantNumeric: "tabular-nums" }}>{value}</span>
      {detail && <span style={{ fontSize: "var(--fs-xs)", color: "var(--text-muted)" }}>{detail}</span>}
    </div>
  );
}

/** End-of-call summary of what RTA did: the product metric, shown to the agent (and to judges). */
export function ImpactPanel({ state }: { state: CallUiState }) {
  const m = computeImpact(state);
  const pct = m.mustSayTotal ? Math.round((m.mustSayDone / m.mustSayTotal) * 100) : 0;
  return (
    <section className="postcall-card" data-testid="impact-panel" aria-labelledby="impact-title">
      <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
        <BarChart3 size={18} aria-hidden="true" />
        <h2 id="impact-title" className="postcall-title">What Wiser did on this call</h2>
      </div>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(130px, 1fr))", gap: 8 }}>
        <Tile
          label="Prompts followed"
          value={`${m.promptsFollowed} / ${m.promptsShown}`}
          detail={[m.promptsNotFollowed ? `${m.promptsNotFollowed} not followed` : "", m.promptsDismissed ? `${m.promptsDismissed} dismissed` : ""].filter(Boolean).join(" · ") || "all followed"}
          tone={m.promptsShown > 0 && m.promptsFollowed === m.promptsShown ? "good" : undefined}
        />
        <Tile
          label="Must-say lines covered"
          value={`${pct}%`}
          detail={`${m.mustSayDone} of ${m.mustSayTotal}`}
          tone={pct === 100 ? "good" : undefined}
        />
        <Tile
          label="Compliance breaches caught live"
          value={String(m.breachesCaught)}
          tone={m.breachesCaught ? "alert" : "good"}
        />
        <Tile
          label="Wrap-up fields auto-filled"
          value={`${m.fieldsAutoFilled} / ${m.fieldsTotal}`}
          detail={`≈${m.secondsSaved} s of typing saved (est. ${SECONDS_PER_TYPED_FIELD} s/field)`}
        />
      </div>
      <p style={{ margin: "8px 0 0", fontSize: "var(--fs-xs)", color: "var(--text-muted)" }} data-testid="impact-note">
        Followed means you pressed Used, or the call shows you did it: the must-say line was ticked, or you said the same key words
        within your next few lines.
      </p>
    </section>
  );
}
