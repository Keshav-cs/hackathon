"use client";

import React from "react";
import { Check, Circle, Radio } from "lucide-react";
import { STAGES, StageId } from "@/lib/contracts";

interface StageBarProps {
  currentStage: StageId;
  stageReached: boolean;
}

export function StageBar({ currentStage, stageReached }: StageBarProps) {
  const currentIdx = STAGES.findIndex((s) => s.id === currentStage);
  const currentMeta = STAGES[currentIdx] ?? STAGES[0];

  return (
    <nav className="stage-bar" aria-label="Call Stage Progress" data-testid="stage-bar">
      <div className="stage-bar-top">
        <span className="stage-current-label" data-testid="stage-current-label">
          <Radio size={12} aria-hidden="true" />
          <span>{stageReached ? currentMeta.label : "Pre-call · Opening"}</span>
        </span>
        <span className="stage-step-count">
          Stage {currentIdx + 1} / {STAGES.length}
        </span>
      </div>

      <ol className="stage-track">
        {STAGES.map((stage, idx) => {
          const isDone = stageReached && idx < currentIdx;
          const isCurrent = stageReached && idx === currentIdx;

          return (
            <li
              key={stage.id}
              className={`stage-step ${
                isCurrent ? "stage-step--current" : isDone ? "stage-step--done" : ""
              }`}
              aria-current={isCurrent ? "step" : undefined}
              title={`${idx + 1}. ${stage.label}${isDone ? " (completed)" : isCurrent ? " (current)" : ""}`}
              data-stage-id={stage.id}
              data-stage-state={isCurrent ? "current" : isDone ? "done" : "upcoming"}
            >
              {isDone ? (
                <Check size={10} aria-hidden="true" />
              ) : isCurrent ? (
                <Radio size={10} aria-hidden="true" />
              ) : (
                <Circle size={9} aria-hidden="true" />
              )}
              <span className="stage-step-name">{stage.shortLabel}</span>
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
