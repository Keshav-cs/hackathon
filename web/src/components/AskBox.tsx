"use client";

import React from "react";
import { BookOpen, Search, Send, ThumbsDown, ThumbsUp } from "lucide-react";
import { EvAskAnswer, FeedbackRating } from "@/lib/contracts";

interface AskBoxProps {
  latestAnswer: EvAskAnswer | null;
  pendingQuestion: string | null;
  isFakeMode: boolean;
  onAsk: (question: string) => void;
  onRateAnswer?: (rating: FeedbackRating) => void;
}

export function AskBox({
  latestAnswer,
  pendingQuestion,
  isFakeMode,
  onAsk,
  onRateAnswer,
}: AskBoxProps) {
  const [query, setQuery] = React.useState("");

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = query.trim();
    if (!trimmed) return;
    onAsk(trimmed);
    setQuery("");
  };

  return (
    <section className="ask-section" aria-label="Ask Knowledge Base" data-testid="ask-box">
      {latestAnswer && (
        <div className="ask-answer-card" role="status" aria-live="polite" data-testid="ask-answer">
          <div className="ask-answer-head">
            <span className="ask-q">Q: {latestAnswer.question}</span>
            <div className="ask-answer-actions">
              <span
                className={`ask-source-badge ${
                  latestAnswer.source ? "" : "ask-source-badge--none"
                }`}
                data-testid="ask-source"
              >
                <BookOpen size={10} aria-hidden="true" />
                <span>{latestAnswer.source ? `Source: ${latestAnswer.source}` : "Not in KB"}</span>
              </span>
              {onRateAnswer && (
                <>
                  <button
                    type="button"
                    className="ask-dismiss-btn"
                    onClick={() => onRateAnswer("up")}
                    aria-label="KB answer was helpful"
                    title="Helpful"
                    data-testid="ask-helpful"
                  >
                    <ThumbsUp size={11} aria-hidden="true" />
                  </button>
                  <button
                    type="button"
                    className="ask-dismiss-btn"
                    onClick={() => onRateAnswer("down")}
                    aria-label="KB answer was not helpful"
                    title="Not helpful"
                    data-testid="ask-not-helpful"
                  >
                    <ThumbsDown size={11} aria-hidden="true" />
                  </button>
                </>
              )}
            </div>
          </div>
          <div style={{ color: "var(--text-primary)", lineHeight: 1.35, whiteSpace: "pre-line" }}>
            {latestAnswer.answer}
          </div>
          {latestAnswer.source && latestAnswer.quote && (
            <blockquote className="ask-quote" data-testid="ask-quote">
              &ldquo;{latestAnswer.quote}&rdquo;
              <cite className="ask-quote-cite"> — KB: {latestAnswer.source}</cite>
            </blockquote>
          )}
        </div>
      )}

      {pendingQuestion && (
        <div
          style={{ fontSize: "var(--fs-xs)", color: "var(--text-muted)" }}
          role="status"
          data-testid="ask-pending"
        >
          Asked &ldquo;{pendingQuestion}&rdquo; —{" "}
          {isFakeMode ? "command sent (awaiting event stream)" : "waiting for KB answer…"}
        </div>
      )}

      <form className="ask-form" onSubmit={handleSubmit}>
        <label htmlFor="rta-ask-input" className="sr-only" style={{ position: "absolute", width: 1, height: 1, overflow: "hidden", clip: "rect(0 0 0 0)" }}>
          Ask campaign knowledge base
        </label>
        <input
          id="rta-ask-input"
          type="text"
          className="ask-input"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Ask KB (e.g. free look kitne din?)…"
          data-testid="ask-input"
        />
        <button
          type="submit"
          className="ask-submit"
          disabled={!query.trim()}
          data-testid="ask-submit"
        >
          <Search size={12} aria-hidden="true" />
          <span>Ask</span>
          <Send size={10} aria-hidden="true" />
        </button>
      </form>
    </section>
  );
}
