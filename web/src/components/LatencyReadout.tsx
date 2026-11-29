"use client";

import React from "react";
import { Activity, AlertTriangle, CheckCircle2 } from "lucide-react";
import { EvLatency } from "@/lib/contracts";

interface LatencyReadoutProps {
  latency: EvLatency | null;
  lastCommandLabel?: string | null;
}

export function LatencyReadout({ latency, lastCommandLabel }: LatencyReadoutProps) {
  if (!latency) {
    return (
      <div className="latency-bar" aria-label="Turn Latency" data-testid="latency-readout">
        <span className="latency-values">
          <Activity size={12} aria-hidden="true" />
          <span>Latency: waiting for first turn</span>
        </span>
        <span data-testid="last-command">
          {lastCommandLabel ? lastCommandLabel : "Target <1500ms"}
        </span>
      </div>
    );
  }

  const isOk = latency.total_ms <= 1500;

  return (
    <div className="latency-bar" aria-label="Turn Latency" data-testid="latency-readout">
      <span className="latency-values">
        <Activity size={12} aria-hidden="true" />
        <span>
          <strong>{latency.total_ms}ms</strong> (STT {latency.stt_ms} · LLM {latency.llm_ms}) ·{" "}
          {latency.turn_id}
        </span>
      </span>
      <span
        className={`latency-status ${isOk ? "latency-status--ok" : "latency-status--slow"}`}
        title={lastCommandLabel ?? undefined}
        data-testid="last-command"
      >
        {isOk ? (
          <>
            <CheckCircle2 size={11} aria-hidden="true" />
            <span>{lastCommandLabel ? `OK · ${lastCommandLabel}` : "OK"}</span>
          </>
        ) : (
          <>
            <AlertTriangle size={11} aria-hidden="true" />
            <span>{lastCommandLabel ? `Slow · ${lastCommandLabel}` : "Slow"}</span>
          </>
        )}
      </span>
    </div>
  );
}
