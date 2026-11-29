"use client";

import React from "react";
import { ChevronDown, ChevronUp, Headset, MessageSquare, User } from "lucide-react";
import { TranscriptTurn } from "@/lib/callReducer";
import { CallStatus } from "@/lib/contracts";

interface TranscriptStripProps {
  turns: TranscriptTurn[];
  callStatus?: CallStatus;
}

export function TranscriptStrip({ turns, callStatus }: TranscriptStripProps) {
  const [open, setOpen] = React.useState(false);   // closed by default; opens on click
  const listRef = React.useRef<HTMLDivElement>(null);
  const followRef = React.useRef(true); // stick to the newest line unless the agent scrolled up to read

  const onScroll = () => {
    const el = listRef.current;
    if (el) followRef.current = el.scrollHeight - el.scrollTop - el.clientHeight < 24;
  };

  const lastText = turns.length ? turns[turns.length - 1].text : "";
  React.useEffect(() => {
    const el = listRef.current;
    if (el && followRef.current) el.scrollTop = el.scrollHeight;
  }, [turns.length, lastText, open]);

  // Auto-collapse post-call so wrap-up review and feedback get more room on 768px screens.
  React.useEffect(() => {
    if (callStatus === "ended") {
      setOpen(false);
    } else if (callStatus === "waiting") {
      setOpen(true);
    }
  }, [callStatus]);

  return (
    <section className="transcript-section" aria-label="Live Transcript" data-testid="transcript-strip">
      <button
        type="button"
        className="transcript-toggle"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        data-testid="transcript-toggle"
      >
        <span style={{ display: "inline-flex", alignItems: "center", gap: 5 }}>
          <MessageSquare size={12} aria-hidden="true" />
          <span>Transcript ({turns.length})</span>
        </span>
        {open ? (
          <ChevronDown size={14} aria-hidden="true" />
        ) : (
          <ChevronUp size={14} aria-hidden="true" />
        )}
      </button>

      {open && (
        <div
          className="transcript-turns"
          ref={listRef}
          onScroll={onScroll}
          tabIndex={0}
          role="log"
          aria-label="Call transcript"
          data-testid="transcript-turns"
        >
          {turns.length === 0 ? (
            <div style={{ fontSize: "var(--fs-xs)", color: "var(--text-muted)" }}>
              No speech transcribed yet…
            </div>
          ) : (
            turns.map((turn) => (
              <div
                className="transcript-row"
                key={turn.turn_id}
                data-testid={`transcript-turn-${turn.turn_id}`}
              >
                <span className={`speaker-pill speaker-pill--${turn.speaker}`}>
                  {turn.speaker === "agent" ? (
                    <Headset size={10} aria-hidden="true" />
                  ) : (
                    <User size={10} aria-hidden="true" />
                  )}
                  <span>{turn.speaker === "agent" ? "Agent" : "Cust"}</span>
                </span>
                <span className={turn.final ? "transcript-text" : "transcript-partial"}>
                  {turn.text}
                  {!turn.final && " …"}
                </span>
              </div>
            ))
          )}
        </div>
      )}
    </section>
  );
}
