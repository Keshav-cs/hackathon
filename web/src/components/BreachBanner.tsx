"use client";

import React from "react";
import { AlertOctagon } from "lucide-react";
import { ActivePrompt, PromptHistoryItem } from "@/lib/callReducer";
import { CHECKLIST_META, Tick } from "@/lib/contracts";

interface BreachBannerProps {
  checklist: Record<string, Tick>;
  /** The live alert prompt, if the gateway has one active. */
  activeAlert: ActivePrompt | null;
  /** Every prompt seen this call, so the "what to say" lines outlive the alert's expiry. */
  promptHistory: PromptHistoryItem[];
  callEnded: boolean;
  compact?: boolean;
}

/**
 * The one breach block. It merges the live alert prompt and the breached checklist
 * items. It has no dismiss or rating action: a breach stays in view, pinned above the
 * scrolling content, for the rest of the call (PRODUCT.md, Operating Context).
 */
export function BreachBanner({
  checklist,
  activeAlert,
  promptHistory,
  callEnded,
  compact = false,
}: BreachBannerProps) {
  const breached = CHECKLIST_META.filter((m) => checklist[m.id]?.status === "breached");
  if (breached.length === 0 && !activeAlert) return null;

  // The alert's instructions, kept after the gateway clears the prompt.
  const guidanceFor = (id: string): string | null => {
    const source = `checklist:${id}`;
    if (activeAlert?.source === source) return activeAlert.body;
    for (let i = promptHistory.length - 1; i >= 0; i--) {
      const p = promptHistory[i].prompt;
      if (p.kind === "alert" && p.source === source) return p.body;
    }
    return null;
  };

  const coveredByBreach = activeAlert && breached.some((m) => activeAlert.source === `checklist:${m.id}`);
  const standaloneAlert = activeAlert && !coveredByBreach ? activeAlert : null;

  return (
    <section
      className={`alert-banner breach-alert${compact ? " breach-alert--compact" : ""}`}
      role="alert"
      aria-label="Compliance alert"
      data-testid="breach-banner"
    >
      <div className="prompt-top-row">
        <span className="kind-badge kind-badge--alert">
          <AlertOctagon size={12} aria-hidden={true} />
          <span>Alert</span>
        </span>
        {callEnded && <span className="prompt-meta breach-alert-meta">Flagged for QA review</span>}
      </div>

      {breached.map((m) => {
        const turn = checklist[m.id]?.evidence_turn;
        const guidance = guidanceFor(m.id);
        return (
          <div key={m.id} className="breach-alert-item">
            <h3 className="prompt-title">
              {m.id} breached{turn ? ` at ${turn}` : ""}: {m.label}
            </h3>
            {guidance && !compact && (
              <p className="prompt-body" data-testid="alert-banner">
                {guidance}
              </p>
            )}
          </div>
        );
      })}

      {standaloneAlert && (
        <div className="breach-alert-item" data-prompt-id={standaloneAlert.prompt_id}>
          <h3 className="prompt-title">{standaloneAlert.title}</h3>
          <p className="prompt-body" data-testid="alert-banner">
            {standaloneAlert.body}
          </p>
        </div>
      )}

      {!callEnded && breached.length > 0 && (
        <p className="breach-banner-note">Correct this with the customer before the call ends.</p>
      )}
    </section>
  );
}
