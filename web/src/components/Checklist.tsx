"use client";

import React from "react";
import { AlertCircle, CheckCircle2, Circle, XOctagon } from "lucide-react";
import { CHECKLIST_META, ChecklistStatus, Tick } from "@/lib/contracts";

interface ChecklistProps {
  checklist: Record<string, Tick>;
}

const STATUS_DISPLAY: Record<
  ChecklistStatus,
  {
    text: string;
    Icon: React.ComponentType<{ size?: number; "aria-hidden"?: boolean }>;
  }
> = {
  pending: { text: "Pending", Icon: Circle },
  due: { text: "Due", Icon: AlertCircle },
  done: { text: "Done", Icon: CheckCircle2 },
  breached: { text: "Breached", Icon: XOctagon },
};

export function Checklist({ checklist }: ChecklistProps) {
  const doneCount = CHECKLIST_META.filter((m) => checklist[m.id]?.status === "done").length;
  const dueCount = CHECKLIST_META.filter((m) => checklist[m.id]?.status === "due").length;
  const breachedCount = CHECKLIST_META.filter((m) => checklist[m.id]?.status === "breached").length;

  return (
    <section className="checklist-box" aria-label="Compliance Checklist C1 to C7" data-testid="checklist">
      <div className="section-heading">
        <span>Compliance C1–C7</span>
        <span className="checklist-summary">
          <span>
            {doneCount}/{CHECKLIST_META.length} done
          </span>
          {dueCount > 0 && (
            <span className="checklist-badge checklist-badge--due">
              <AlertCircle size={10} aria-hidden="true" />
              <span>{dueCount} due</span>
            </span>
          )}
          {breachedCount > 0 && (
            <span className="checklist-badge checklist-badge--breached">
              <XOctagon size={10} aria-hidden="true" />
              <span>{breachedCount} breached</span>
            </span>
          )}
        </span>
      </div>

      <ul className="checklist-list">
        {CHECKLIST_META.map((meta) => {
          const tick = checklist[meta.id] ?? {
            id: meta.id,
            status: "pending" as ChecklistStatus,
            evidence_turn: null,
          };
          const { text, Icon } = STATUS_DISPLAY[tick.status];

          return (
            <li
              key={meta.id}
              className={`checklist-item checklist-item--${tick.status}`}
              data-testid={`checklist-item-${meta.id}`}
              data-status={tick.status}
            >
              <div className="checklist-left">
                <span className="checklist-id">{meta.id}</span>
                <span className="checklist-text">
                  {meta.label}
                  {meta.kind === "must_not_say" ? " (prohibited)" : ""}
                </span>
              </div>

              <span
                className={`checklist-badge checklist-badge--${tick.status}`}
                title={
                  tick.evidence_turn
                    ? `${text} (evidence: ${tick.evidence_turn})`
                    : `${text}`
                }
              >
                <Icon size={11} aria-hidden={true} />
                <span>{text}</span>
                {tick.evidence_turn && (tick.status === "done" || tick.status === "breached") && (
                  <span>·{tick.evidence_turn}</span>
                )}
              </span>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
