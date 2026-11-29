"use client";

import React from "react";
import { AlertCircle, ChevronDown, ChevronUp, User } from "lucide-react";
import { CallStatus, Lead } from "@/lib/contracts";

interface LeadCardProps {
  lead: Lead | null;
  callStatus: CallStatus;
}

export function LeadCard({ lead, callStatus }: LeadCardProps) {
  const [expanded, setExpanded] = React.useState(true);

  // Show full lead card pre-call; collapse cleanly once connected to maximize live prompt space.
  React.useEffect(() => {
    if (callStatus === "waiting") {
      setExpanded(true);
    } else if (callStatus === "connected") {
      setExpanded(false);
    }
  }, [callStatus]);

  if (!lead) {
    return (
      <section className="lead-card" aria-label="Pre-call Lead Card">
        <div className="lead-card-header" style={{ cursor: "default" }}>
          <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <User size={14} aria-hidden="true" />
            <span className="lead-sub">Waiting for lead context…</span>
          </div>
        </div>
      </section>
    );
  }

  return (
    <section className="lead-card" aria-label="Pre-call Lead Card" data-testid="lead-card">
      <button
        type="button"
        className="lead-card-header"
        onClick={() => setExpanded((e) => !e)}
        aria-expanded={expanded}
        data-testid="lead-card-toggle"
      >
        <div style={{ minWidth: 0 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <User size={14} aria-hidden="true" />
            <span className="lead-name">{lead.name}</span>
            <span className="chip">{lead.lead_id}</span>
          </div>
          <div className="lead-sub">
            {lead.age}y · {lead.city} · {lead.interest}
          </div>
        </div>
        {expanded ? (
          <ChevronUp size={15} aria-hidden="true" />
        ) : (
          <ChevronDown size={15} aria-hidden="true" />
        )}
      </button>

      {expanded && (
        <div className="lead-body">
          <div className="lead-meta-row">
            {lead.occupation && (
              <span>
                <strong>Occupation:</strong> {lead.occupation}
              </span>
            )}
            <span>
              <strong>Lang:</strong> {lead.language}
            </span>
            <span>
              <strong>Source:</strong> {lead.source}
            </span>
            {lead.existing_cover && (
              <span>
                <strong>Existing:</strong> {lead.existing_cover}
              </span>
            )}
          </div>

          {lead.members.length > 0 && (
            <div className="lead-members-list">
              <div className="section-heading">Members ({lead.members.length})</div>
              {lead.members.map((m, idx) => (
                <div className="lead-member-row" key={`${m.name}-${idx}`}>
                  <span>
                    <strong>{m.name}</strong> ({m.relation}, {m.age}y)
                  </span>
                  {m.conditions.length > 0 ? (
                    <span className="lead-member-cond">{m.conditions.join(", ")}</span>
                  ) : (
                    <span className="lead-sub">No noted conditions</span>
                  )}
                </div>
              ))}
            </div>
          )}

          {lead.last_call_summary && (
            <div className="lead-summary-box">
              <strong>Last contact:</strong> {lead.last_call_summary}
            </div>
          )}

          {lead.unknowns.length > 0 && (
            <div>
              <div className="section-heading" style={{ marginBottom: 4 }}>
                Unknowns to confirm
              </div>
              <div className="chip-row">
                {lead.unknowns.map((u) => (
                  <span className="chip chip--warn" key={u}>
                    <AlertCircle size={11} aria-hidden="true" />
                    <span>{u}</span>
                  </span>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
