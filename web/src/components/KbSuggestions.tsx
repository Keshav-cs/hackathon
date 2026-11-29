"use client";

import React from "react";
import { BookPlus, Check } from "lucide-react";
import type { KbSuggestion } from "@/lib/contracts";

/**
 * Wrap-up: questions this call's knowledge base couldn't answer, each with a draft answer from Gemini.
 * Nothing is used until the agent approves it; an approved answer shows as a live prompt on the next call
 * when the customer says one of its trigger phrases.
 */
export function KbSuggestions({
  suggestions,
  approved,
  onApprove,
}: {
  suggestions: KbSuggestion[];
  approved: string[];
  onApprove: (id: string) => void;
}) {
  if (suggestions.length === 0) return null;
  return (
    <section className="postcall-card" data-testid="kb-suggestions" aria-labelledby="kb-sugg-title">
      <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
        <BookPlus size={18} aria-hidden="true" />
        <h2 id="kb-sugg-title" className="postcall-title">Improve the KB from this call</h2>
      </div>
      <p style={{ margin: 0, fontSize: "var(--fs-xs)", color: "var(--text-secondary)" }}>
        Questions the knowledge base couldn&apos;t answer. Approve a draft and it shows as a live prompt on the next
        call when the customer asks the same thing.
      </p>
      <ul style={{ listStyle: "none", margin: 0, padding: 0, display: "flex", flexDirection: "column", gap: 8 }}>
        {suggestions.map((s) => {
          const isApproved = approved.includes(s.id);
          return (
            <li
              key={s.id}
              data-testid={`kb-suggestion-${s.id}`}
              style={{
                padding: "8px 10px",
                borderRadius: 8,
                background: "var(--bg-surface)",
                border: `1px solid ${isApproved ? "var(--success)" : "var(--border-subtle)"}`,
                display: "flex",
                flexDirection: "column",
                gap: 4,
              }}
            >
              <strong style={{ fontSize: "var(--fs-sm)" }}>{s.question}</strong>
              <span style={{ fontSize: "var(--fs-xs)", color: "var(--text-primary)" }}>{s.draft_answer}</span>
              <span style={{ fontSize: "var(--fs-xs)", color: "var(--text-muted)" }}>
                Fires on: <span lang="hi-Latn">{s.triggers.join(", ")}</span>
                {s.evidence_turn ? ` · asked at ${s.evidence_turn}` : ""}
              </span>
              {isApproved ? (
                <span role="status" style={{ display: "inline-flex", alignItems: "center", gap: 4, fontSize: "var(--fs-xs)", color: "var(--success)", fontWeight: 600 }}>
                  <Check size={14} aria-hidden="true" /> Approved, live on the next call
                </span>
              ) : (
                <button
                  type="button"
                  className="dialer-btn"
                  style={{ width: "fit-content" }}
                  onClick={() => onApprove(s.id)}
                  aria-label={`Approve draft answer for: ${s.question}`}
                >
                  <Check size={14} aria-hidden="true" /> Approve
                </button>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
