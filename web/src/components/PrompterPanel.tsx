"use client";

import React from "react";
import {
  CheckCircle2,
  Minimize2,
  Moon,
  Sparkles,
  Sun,
} from "lucide-react";
import { ActivePrompt, CallUiState } from "@/lib/callReducer";
import { FeedbackRating, PromptActionType } from "@/lib/contracts";
import { LeadCard } from "./LeadCard";
import { StageBar } from "./StageBar";
import { PromptCards } from "./PromptCards";
import { Checklist } from "./Checklist";
import { TranscriptStrip } from "./TranscriptStrip";
import { AskBox } from "./AskBox";
import { LatencyReadout } from "./LatencyReadout";
import { WrapupReview } from "./WrapupReview";
import { PromptFeedback } from "./PromptFeedback";
import { ImpactPanel } from "./ImpactPanel";
import { QaHandoffCard } from "./QaHandoffCard";
import { KbSuggestions } from "./KbSuggestions";
import { BreachBanner } from "./BreachBanner";

export type TextSize = "S" | "M" | "L";
export type ThemeMode = "dark" | "light";

interface PrompterPanelProps {
  state: CallUiState;
  visiblePrompts: ActivePrompt[];
  textSize: TextSize;
  theme: ThemeMode;
  isFakeMode: boolean;
  lastCommandLabel: string | null;
  onTextSizeChange: (size: TextSize) => void;
  onThemeToggle: () => void;
  onSwitchToFloating: () => void;
  onPromptAction: (promptId: string, action: PromptActionType) => void;
  onAsk: (question: string) => void;
  onRateAskAnswer: (rating: FeedbackRating) => void;
  onSaveWrapup: (payload: {
    fields: Record<string, unknown>;
    disposition: string;
    consent: { recording: boolean; data: boolean };
  }) => void;
  onRatePrompt: (promptId: string, rating: FeedbackRating) => void;
  onFinishFeedback: () => void;
  onReviewAgain: () => void;
  onApproveKb: (suggestionId: string) => void;
}

export function PrompterPanel({
  state,
  visiblePrompts,
  textSize,
  theme,
  isFakeMode,
  lastCommandLabel,
  onTextSizeChange,
  onThemeToggle,
  onSwitchToFloating,
  onPromptAction,
  onAsk,
  onRateAskAnswer,
  onSaveWrapup,
  onRatePrompt,
  onFinishFeedback,
  onReviewAgain,
  onApproveKb,
}: PrompterPanelProps) {
  const hiddenCount = Math.max(0, state.activePrompts.length - visiblePrompts.length);
  const pinnedAlert =
    state.callStatus !== "ended"
      ? (visiblePrompts.find((p) => p.kind === "alert") ?? null)
      : null;
  const hasBreach = Object.values(state.checklist).some((t) => t?.status === "breached");
  const cardPrompts = pinnedAlert
    ? visiblePrompts.filter((p) => p.prompt_id !== pinnedAlert.prompt_id)
    : visiblePrompts;

  return (
    <aside
      className="prompter-panel"
      aria-label="RTA Live Prompter Panel"
      data-testid="prompter-panel"
    >
      <div className="prompter-header">
        <div className="prompter-title-row">
          <Sparkles size={15} aria-hidden="true" style={{ color: "var(--accent)", flexShrink: 0 }} />
          <h2 className="prompter-title">RTA Assist</h2>
        </div>

        <div className="prompter-controls">
          <div className="size-segmented" role="group" aria-label="Text size">
            {(["S", "M", "L"] as TextSize[]).map((sz) => (
              <button
                key={sz}
                type="button"
                className="size-btn"
                aria-pressed={textSize === sz}
                onClick={() => onTextSizeChange(sz)}
                data-testid={`text-size-${sz}`}
              >
                {sz}
              </button>
            ))}
          </div>

          <button
            type="button"
            className="icon-btn"
            onClick={onThemeToggle}
            aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}
            title={`Theme: ${theme}`}
            data-testid="theme-toggle"
          >
            {theme === "dark" ? (
              <Sun size={13} aria-hidden="true" />
            ) : (
              <Moon size={13} aria-hidden="true" />
            )}
          </button>

          <button
            type="button"
            className="icon-btn"
            onClick={onSwitchToFloating}
            aria-label="Switch to floating compact card"
            title="Switch to floating draggable compact card"
            data-testid="mode-float-btn"
          >
            <Minimize2 size={13} aria-hidden="true" />
            <span>Float</span>
          </button>
        </div>
      </div>

      <StageBar currentStage={state.stage} stageReached={state.stageReached} />

      {(pinnedAlert || hasBreach) && (
        <div className="pinned-alert-wrap" data-testid="pinned-alert-wrap">
          <BreachBanner
            checklist={state.checklist}
            activeAlert={pinnedAlert}
            promptHistory={state.promptHistory}
            callEnded={state.callStatus === "ended"}
          />
        </div>
      )}

      <div className="prompter-core">
        {state.callStatus === "ended" ? (
          <>
            {state.postCallPhase === "wrapup" && (
              <WrapupReview
                wrapup={state.wrapup}
                liveFields={state.fields}
                lead={state.lead}
                saving={state.wrapupSaving}
                saveError={state.wrapupSaveError}
                onSaveWrapup={onSaveWrapup}
              />
            )}

            <KbSuggestions suggestions={state.kbSuggestions} approved={state.kbApproved} onApprove={onApproveKb} />

            {state.postCallPhase !== "wrapup" && (
              <QaHandoffCard callId={state.savedCallId} qa={state.qaOutcome} result={state.qaResult} mock={isFakeMode} />
            )}

            {state.postCallPhase !== "wrapup" && <ImpactPanel state={state} />}

            {state.postCallPhase === "feedback" && (
              <PromptFeedback
                promptHistory={state.promptHistory}
                onRatePrompt={onRatePrompt}
                onFinish={onFinishFeedback}
              />
            )}

            {state.postCallPhase === "done" && (
              <section className="postcall-card" data-testid="postcall-done">
                <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  <CheckCircle2 size={18} style={{ color: "var(--success)" }} aria-hidden="true" />
                  <h2 className="postcall-title">Call Wrap-up &amp; QA Handoff Complete</h2>
                </div>
                <p style={{ margin: 0, fontSize: "var(--fs-xs)", color: "var(--text-secondary)" }}>
                  Wrap-up fields, consents, and prompt ratings have been submitted. Ready for the
                  next call.
                </p>
                <button
                  type="button"
                  className="dialer-btn"
                  onClick={onReviewAgain}
                  style={{ width: "fit-content" }}
                >
                  View Prompt Feedback
                </button>
              </section>
            )}

            <Checklist checklist={state.checklist} />
          </>
        ) : (
          <>
            <LeadCard lead={state.lead} callStatus={state.callStatus} />
            <PromptCards
              visiblePrompts={cardPrompts}
              hiddenCount={hiddenCount}
              totalVisibleCount={visiblePrompts.length}
              hasPinnedAlert={Boolean(pinnedAlert)}
              onAction={onPromptAction}
            />
            <Checklist checklist={state.checklist} />
          </>
        )}
      </div>

      <div className="prompter-footer">
        <TranscriptStrip turns={state.transcript} callStatus={state.callStatus} />
        <AskBox
          latestAnswer={state.latestAskAnswer}
          pendingQuestion={state.pendingAskQuestion}
          isFakeMode={isFakeMode}
          onAsk={onAsk}
          onRateAnswer={onRateAskAnswer}
        />
        <LatencyReadout latency={state.latency} lastCommandLabel={lastCommandLabel} />
      </div>
    </aside>
  );
}
