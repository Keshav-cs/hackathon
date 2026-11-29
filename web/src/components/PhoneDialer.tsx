"use client";

import React from "react";
import { Phone, PhoneOff, X } from "lucide-react";
import { CallStatus, PhoneStatus } from "@/lib/contracts";

interface PhoneDialerProps {
  open: boolean;
  onClose: () => void;
  /** Dial a 10-digit Indian mobile (no +91). */
  onCall: (number: string) => void;
  onEnd: () => void;
  phone: { status: PhoneStatus; reason: string | null } | null;
  callStatus: CallStatus;
}

const NUMBER_RE = /^[6-9][0-9]{9}$/;
export const PHONE_ACTIVE: PhoneStatus[] = ["dialing", "queued", "ringing", "in-progress"];

function statusText(phone: PhoneDialerProps["phone"], callStatus: CallStatus): string {
  if (callStatus === "ended") return "The call has ended.";
  if (callStatus === "connected") return "Connected. You are live.";
  if (!phone) return "Enter the customer's mobile number.";
  switch (phone.status) {
    case "dialing":
    case "queued":
      return "Calling…";
    case "ringing":
      return "Ringing…";
    case "in-progress":
      return "Answered. Connecting audio…";
    case "busy":
      return "Busy. Try again.";
    case "no-answer":
      return "No answer.";
    case "canceled":
      return "Call cancelled.";
    case "completed":
      return "Call finished.";
    default:
      return phone.reason ? `Call failed: ${phone.reason}` : "Call failed.";
  }
}

/** Phone call: Twilio rings the customer; the agent talks through this browser, as in a meet call. */
export function PhoneDialer({ open, onClose, onCall, onEnd, phone, callStatus }: PhoneDialerProps) {
  const [number, setNumber] = React.useState("");
  if (!open) return null;

  const active = callStatus === "connected" || (phone !== null && PHONE_ACTIVE.includes(phone.status));
  const valid = NUMBER_RE.test(number);
  const problem = phone !== null && ["failed", "busy", "no-answer"].includes(phone.status);

  return (
    <section className="share-link" role="dialog" aria-label="Phone call" data-testid="phone-dialer">
      <div className="share-head">
        <span className="share-title">
          <Phone size={14} aria-hidden="true" /> Phone call
        </span>
        <button type="button" className="share-x" onClick={onClose} aria-label="Close">
          <X size={14} aria-hidden="true" />
        </button>
      </div>
      <p
        className="share-status"
        role="status"
        aria-live="polite"
        data-testid="phone-status"
        style={problem ? { color: "var(--danger)" } : undefined}
      >
        {statusText(phone, callStatus)}
      </p>
      <form
        className="share-row"
        onSubmit={(e) => {
          e.preventDefault();
          if (valid && !active && callStatus !== "ended") onCall(number);
        }}
      >
        <span aria-hidden="true" style={{ fontSize: "var(--fs-sm)", color: "var(--text-muted)", fontWeight: 600 }}>
          +91
        </span>
        <input
          type="tel"
          inputMode="numeric"
          autoComplete="off"
          maxLength={10}
          pattern="[6-9][0-9]{9}"
          placeholder="10-digit mobile"
          aria-label="Customer mobile number, 10 digits, without +91"
          value={number}
          disabled={active}
          onChange={(e) => setNumber(e.target.value.replace(/\D/g, "").slice(0, 10))}
          data-testid="phone-number"
        />
        {active ? (
          <button type="button" className="dialer-btn dialer-btn-danger" onClick={onEnd} data-testid="phone-end">
            <PhoneOff size={13} aria-hidden="true" />
            <span>End</span>
          </button>
        ) : (
          <button
            type="submit"
            className="dialer-btn dialer-btn-accent"
            disabled={!valid || callStatus === "ended"}
            data-testid="phone-call"
          >
            <Phone size={13} aria-hidden="true" />
            <span>Call</span>
          </button>
        )}
      </form>
      {number.length > 0 && !valid && !active && (
        <p className="share-help">An Indian mobile has 10 digits and starts with 6, 7, 8 or 9.</p>
      )}
      <p className="share-help">Use headphones so the customer doesn&apos;t hear themselves.</p>
    </section>
  );
}
