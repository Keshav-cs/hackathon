"use client";

import React from "react";
import { Check, Copy, ExternalLink, Radio, X } from "lucide-react";
import { CallStatus } from "@/lib/contracts";

interface ShareCustomerLinkProps {
  open: boolean;
  onClose: () => void;
  /** The full customer link (token in the fragment), or null when this session has none. */
  link: string | null;
  callStatus: CallStatus;
}

/** The live simulation call, inside the dialer: send this link to the person playing the customer. The token is hidden on screen. */
export function ShareCustomerLink({ open, onClose, link, callStatus }: ShareCustomerLinkProps) {
  const [copied, setCopied] = React.useState(false);
  if (!open) return null;

  const shown = link ? link.replace(/#token=.*$/, "#token=••••••") : "";
  const copy = async () => {
    if (!link) return;
    try {
      await navigator.clipboard.writeText(link);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      window.prompt("Copy the customer link:", link);
    }
  };

  return (
    <section className="share-link" aria-label="Live simulation call: customer link" data-testid="share-link">
      <div className="share-head">
        <span className="share-title"><Radio size={14} aria-hidden="true" /> Customer line</span>
        <button type="button" className="share-x" onClick={onClose} aria-label="Hide the customer link"><X size={14} aria-hidden="true" /></button>
      </div>
      <p className="share-status" role="status" aria-live="polite" data-testid="share-status">
        {callStatus === "connected" ? "Customer connected. You are live." : callStatus === "ended" ? "The call has ended." : "Waiting for the customer to join…"}
      </p>
      {link ? (
        <>
          <p className="share-help">Send this link to the person playing the customer. They open it on another device. Use headphones on both sides.</p>
          <div className="share-row">
            <input readOnly value={shown} aria-label="Customer link" onFocus={(e) => e.currentTarget.select()} />
            <button type="button" className="dialer-btn dialer-btn-accent" onClick={copy} data-testid="share-copy">
              {copied ? <Check size={13} aria-hidden="true" /> : <Copy size={13} aria-hidden="true" />}
              <span>{copied ? "Copied" : "Copy"}</span>
            </button>
            <a className="dialer-btn" href={link} target="_blank" rel="noopener noreferrer" title="Open on this computer in a new tab">
              <ExternalLink size={13} aria-hidden="true" />
              <span>Open</span>
            </a>
          </div>
        </>
      ) : (
        <p className="share-help">This session has no customer link. Sign in through the Agent Login, or the demo launcher, to get one.</p>
      )}
    </section>
  );
}
