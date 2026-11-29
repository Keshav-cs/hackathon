"use client";

import React from "react";
import { GripHorizontal, Maximize2, Sparkles } from "lucide-react";
import { ActivePrompt, PromptHistoryItem } from "@/lib/callReducer";
import { CallStatus, PromptActionType, STAGES, StageId, Tick } from "@/lib/contracts";
import { SinglePromptCard } from "./PromptCards";
import { BreachBanner } from "./BreachBanner";

interface FloatingPromptCardProps {
  topPrompt: ActivePrompt | null;
  activeAlert: ActivePrompt | null;
  checklist: Record<string, Tick>;
  promptHistory: PromptHistoryItem[];
  callStatus: CallStatus;
  stage: StageId;
  onAction: (promptId: string, action: PromptActionType) => void;
  onDock: () => void;
}

export function FloatingPromptCard({
  topPrompt,
  activeAlert,
  checklist,
  promptHistory,
  callStatus,
  stage,
  onAction,
  onDock,
}: FloatingPromptCardProps) {
  const [pos, setPos] = React.useState<{ x: number; y: number }>({ x: 990, y: 68 });
  const dragRef = React.useRef<{
    pointerId: number;
    startX: number;
    startY: number;
    origX: number;
    origY: number;
  } | null>(null);
  const cardRef = React.useRef<HTMLDivElement | null>(null);

  // Clamp initial position inside current viewport (e.g., 1366x768)
  React.useEffect(() => {
    // Start bottom-right (16px from the edges) so the card clears the CRM header.
    setPos({
      x: window.innerWidth - (cardRef.current?.offsetWidth ?? 344) - 16,
      y: window.innerHeight - (cardRef.current?.offsetHeight ?? 200) - 16,
    });
    const clampToViewport = () => {
      const vw = window.innerWidth;
      const vh = window.innerHeight;
      const width = cardRef.current?.offsetWidth ?? 344;
      const height = cardRef.current?.offsetHeight ?? 200;
      setPos((prev) => ({
        x: Math.max(12, Math.min(prev.x, vw - width - 12)),
        y: Math.max(56, Math.min(prev.y, vh - height - 12)),
      }));
    };
    clampToViewport();
    window.addEventListener("resize", clampToViewport);
    return () => window.removeEventListener("resize", clampToViewport);
  }, []);

  const handlePointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    // Do not start drag if user clicked the Dock button
    if ((e.target as HTMLElement).closest("button")) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    dragRef.current = {
      pointerId: e.pointerId,
      startX: e.clientX,
      startY: e.clientY,
      origX: pos.x,
      origY: pos.y,
    };
  };

  const handlePointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    const drag = dragRef.current;
    if (!drag || drag.pointerId !== e.pointerId) return;
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const width = cardRef.current?.offsetWidth ?? 344;
    const height = cardRef.current?.offsetHeight ?? 200;
    const nextX = Math.max(12, Math.min(drag.origX + (e.clientX - drag.startX), vw - width - 12));
    const nextY = Math.max(56, Math.min(drag.origY + (e.clientY - drag.startY), vh - height - 12));
    setPos({ x: nextX, y: nextY });
  };

  const handlePointerUp = (e: React.PointerEvent<HTMLDivElement>) => {
    if (dragRef.current && dragRef.current.pointerId === e.pointerId) {
      dragRef.current = null;
      if (e.currentTarget.hasPointerCapture(e.pointerId)) {
        e.currentTarget.releasePointerCapture(e.pointerId);
      }
    }
  };

  const handleKeyMove = (e: React.KeyboardEvent<HTMLDivElement>) => {
    const step = 24;
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const width = cardRef.current?.offsetWidth ?? 344;
    const height = cardRef.current?.offsetHeight ?? 200;
    if (e.key === "ArrowLeft") {
      e.preventDefault();
      setPos((p) => ({ ...p, x: Math.max(12, p.x - step) }));
    } else if (e.key === "ArrowRight") {
      e.preventDefault();
      setPos((p) => ({ ...p, x: Math.min(vw - width - 12, p.x + step) }));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setPos((p) => ({ ...p, y: Math.max(56, p.y - step) }));
    } else if (e.key === "ArrowDown") {
      e.preventDefault();
      setPos((p) => ({ ...p, y: Math.min(vh - height - 12, p.y + step) }));
    }
  };

  const stageLabel = STAGES.find((s) => s.id === stage)?.label ?? stage;

  return (
    <aside
      ref={cardRef}
      className="floating-card"
      style={{ left: `${pos.x}px`, top: `${pos.y}px` }}
      aria-label="Floating Compact RTA Prompter Card"
      data-testid="floating-prompt-card"
    >
      <div
        className="floating-handle"
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={handlePointerUp}
        onPointerCancel={handlePointerUp}
        onKeyDown={handleKeyMove}
        tabIndex={0}
        role="group"
        aria-label="Drag handle for floating prompt card. Use mouse drag or arrow keys to move."
        data-testid="floating-drag-handle"
      >
        <div style={{ display: "flex", alignItems: "center", gap: 6, minWidth: 0 }}>
          <GripHorizontal size={15} aria-hidden="true" style={{ color: "var(--text-muted)" }} />
          <span style={{ fontWeight: 800, fontSize: "var(--fs-xs)" }}>RTA Compact</span>
          <span className="chip">{stageLabel}</span>
        </div>

        <button
          type="button"
          className="icon-btn"
          onClick={onDock}
          aria-label="Dock prompter panel to right"
          data-testid="mode-dock-btn"
        >
          <Maximize2 size={12} aria-hidden="true" />
          <span>Dock</span>
        </button>
      </div>

      <div className="floating-body">
        {callStatus === "ended" ? (
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            <div className="prompt-empty">
              <span>Call ended — dock the panel to complete Wrap-up &amp; Prompt Feedback.</span>
            </div>
            <button type="button" className="primary-btn" onClick={onDock}>
              <Maximize2 size={14} aria-hidden="true" />
              <span>Open Wrap-up Review</span>
            </button>
          </div>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            <BreachBanner
              checklist={checklist}
              activeAlert={activeAlert}
              promptHistory={promptHistory}
              callEnded={false}
              compact
            />
            {topPrompt ? (
              <SinglePromptCard prompt={topPrompt} isTopTarget={true} onAction={onAction} />
            ) : (
              <div className="prompt-empty" data-testid="floating-empty">
                <Sparkles size={13} aria-hidden="true" />
                <span>No active prompt · Top prompt will appear here</span>
              </div>
            )}
          </div>
        )}
      </div>
    </aside>
  );
}
