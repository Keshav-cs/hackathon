"use client";

import React from "react";
import { CheckCircle2, ThumbsDown, ThumbsUp } from "lucide-react";
import { PromptHistoryItem } from "@/lib/callReducer";
import { FeedbackRating } from "@/lib/contracts";
import { KIND_DISPLAY } from "./PromptCards";

interface PromptFeedbackProps {
  promptHistory: PromptHistoryItem[];
  onRatePrompt: (promptId: string, rating: FeedbackRating) => void;
  onFinish: () => void;
}

export function PromptFeedback({
  promptHistory,
  onRatePrompt,
  onFinish,
}: PromptFeedbackProps) {
  const ratedCount = promptHistory.filter((item) => Boolean(item.rating)).length;

  return (
    <section
      className="postcall-card"
      aria-label="Prompt Feedback"
      data-testid="prompt-feedback"
    >
      <div className="postcall-header">
        <h2 className="postcall-title">Prompt Feedback</h2>
        <span className="chip">
          Step 2 / 2 · {ratedCount}/{promptHistory.length} rated
        </span>
      </div>

      <p style={{ margin: 0, fontSize: "var(--fs-xs)", color: "var(--text-secondary)" }}>
        Wrap-up saved. Rate each prompt shown on this call to improve live suggestions:
      </p>

      {promptHistory.length === 0 ? (
        <div className="prompt-empty">No prompts were shown during this call.</div>
      ) : (
        <div className="feedback-list">
          {promptHistory.map(({ prompt, action, rating }) => {
            const { label, Icon } = KIND_DISPLAY[prompt.kind];
            return (
              <div
                className="feedback-row"
                key={prompt.prompt_id}
                data-testid={`feedback-item-${prompt.prompt_id}`}
              >
                <div className="prompt-top-row">
                  <span className={`kind-badge kind-badge--${prompt.kind}`}>
                    <Icon size={11} aria-hidden={true} />
                    <span>{label}</span>
                  </span>
                  <span className="prompt-meta">
                    {action ? `In-call: ${action}` : "Shown"}
                    {prompt.evidence_turn ? ` · ${prompt.evidence_turn}` : ""}
                  </span>
                </div>

                <div style={{ fontWeight: 700, fontSize: "var(--fs-xs)" }}>{prompt.title}</div>
                <div style={{ fontSize: "var(--fs-xs)", color: "var(--text-secondary)" }}>
                  {prompt.body}
                </div>

                <div className="feedback-thumbs">
                  <button
                    type="button"
                    className="thumb-btn thumb-btn--up"
                    aria-pressed={rating === "up"}
                    onClick={() => onRatePrompt(prompt.prompt_id, "up")}
                    data-testid={`feedback-up-${prompt.prompt_id}`}
                  >
                    <ThumbsUp size={13} aria-hidden="true" />
                    <span>Helpful</span>
                  </button>
                  <button
                    type="button"
                    className="thumb-btn thumb-btn--down"
                    aria-pressed={rating === "down"}
                    onClick={() => onRatePrompt(prompt.prompt_id, "down")}
                    data-testid={`feedback-down-${prompt.prompt_id}`}
                  >
                    <ThumbsDown size={13} aria-hidden="true" />
                    <span>Not helpful</span>
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      )}

      <button
        type="button"
        className="primary-btn"
        onClick={onFinish}
        data-testid="feedback-finish-btn"
      >
        <CheckCircle2 size={15} aria-hidden="true" />
        <span>Finish Post-Call Review</span>
      </button>
    </section>
  );
}
