"use client";

import React from "react";
import {
  AlertOctagon,
  BookOpen,
  HelpCircle,
  MessageSquareWarning,
  ShieldAlert,
  Sparkles,
  ThumbsDown,
  ThumbsUp,
  Wrench,
} from "lucide-react";
import { ActivePrompt } from "@/lib/callReducer";
import { PromptActionType, PromptKind } from "@/lib/contracts";

export interface PromptKindDisplay {
  label: string;
  Icon: React.ComponentType<{ size?: number; "aria-hidden"?: boolean }>;
}

export const KIND_DISPLAY: Record<PromptKind, PromptKindDisplay> = {
  alert: { label: "Alert", Icon: AlertOctagon },
  compliance: { label: "Compliance", Icon: ShieldAlert },
  objection: { label: "Objection", Icon: MessageSquareWarning },
  next_question: { label: "Next Question", Icon: HelpCircle },
  info: { label: "KB Info", Icon: BookOpen },
  troubleshoot: { label: "Troubleshoot", Icon: Wrench },
};

interface SinglePromptCardProps {
  prompt: ActivePrompt;
  isTopTarget: boolean;
  onAction: (promptId: string, action: PromptActionType) => void;
}

export function SinglePromptCard({ prompt, isTopTarget, onAction }: SinglePromptCardProps) {
  const { label, Icon } = KIND_DISPLAY[prompt.kind];
  const isAlert = prompt.kind === "alert";

  return (
    <article
      className={isAlert ? "alert-banner" : `prompt-card prompt-card--${prompt.kind}`}
      role={isAlert ? "alert" : "region"}
      aria-label={`${label}: ${prompt.title}`}
      data-testid={isAlert ? "alert-banner" : "prompt-card"}
      data-prompt-id={prompt.prompt_id}
      data-prompt-kind={prompt.kind}
    >
      <div className="prompt-top-row">
        <span className={`kind-badge kind-badge--${prompt.kind}`}>
          <Icon size={12} aria-hidden={true} />
          <span>{label}</span>
        </span>
        <span className="prompt-meta">
          {[prompt.source, prompt.evidence_turn].filter(Boolean).join(" · ")}
        </span>
      </div>
      {prompt.learned_from && (
        <span className="learned-badge" data-testid="learned-badge" title="Approved at an earlier call's wrap-up">
          Learned from call {prompt.learned_from}
        </span>
      )}

      <h3 className="prompt-title">{prompt.title}</h3>
      <p className="prompt-body">{prompt.body}</p>

      {!isAlert && (
      <div className="prompt-actions">
        <button
          type="button"
          className="action-btn action-btn--use"
          onClick={() => onAction(prompt.prompt_id, "use")}
          title={isTopTarget ? "Helpful (Key: H)" : "Helpful"}
          data-testid={`prompt-helpful-${prompt.prompt_id}`}
        >
          {isTopTarget && <kbd className="kbd">H</kbd>}
          <ThumbsUp size={12} aria-hidden="true" />
          <span>Helpful</span>
        </button>

        <button
          type="button"
          className="action-btn action-btn--wrong"
          onClick={() => onAction(prompt.prompt_id, "wrong")}
          title={isTopTarget ? "Not helpful (Key: N)" : "Not helpful"}
          data-testid={`prompt-not-helpful-${prompt.prompt_id}`}
        >
          {isTopTarget && <kbd className="kbd">N</kbd>}
          <ThumbsDown size={12} aria-hidden="true" />
          <span>Not helpful</span>
        </button>
      </div>
      )}
    </article>
  );
}

interface PromptCardsProps {
  visiblePrompts: ActivePrompt[];
  hiddenCount: number;
  totalVisibleCount?: number;
  hasPinnedAlert?: boolean;
  onAction: (promptId: string, action: PromptActionType) => void;
}

export function PromptCards({
  visiblePrompts,
  hiddenCount,
  totalVisibleCount,
  hasPinnedAlert = false,
  onAction,
}: PromptCardsProps) {
  const shownCount = totalVisibleCount ?? visiblePrompts.length;

  return (
    <section aria-label="Live Prompts" data-testid="prompts-section">
      <div className="section-heading" style={{ marginBottom: 5 }}>
        <span>Live Prompts ({shownCount}/2)</span>
        <span>
          {hiddenCount > 0 ? `+${hiddenCount} queued · ` : ""}Keys: H / N
        </span>
      </div>

      <div className="prompts-stack">
        {visiblePrompts.length === 0 ? (
          hasPinnedAlert ? null : (
            <div className="prompt-empty" data-testid="prompts-empty">
              <Sparkles size={13} aria-hidden="true" />
              <span>Listening for compliance triggers, objections, or next questions…</span>
            </div>
          )
        ) : (
          visiblePrompts.map((prompt, idx) => (
            <SinglePromptCard
              key={prompt.prompt_id}
              prompt={prompt}
              isTopTarget={idx === 0}
              onAction={onAction}
            />
          ))
        )}
      </div>
    </section>
  );
}
