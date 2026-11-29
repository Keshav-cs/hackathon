"use client";

import React, { Suspense } from "react";
import { useSearchParams } from "next/navigation";
import {
  AlertCircle,
  Check,
  Clock,
  Copy,
  ExternalLink,
  Headset,
  KeyRound,
  Phone,
  Sparkles,
} from "lucide-react";
import { buildGatewayHttpUrl, gatewayIsLocked } from "@/lib/eventSource";
import { saveCustomerToken } from "@/lib/roomToken";

interface DemoStartResponse {
  room: string;
  agent_token: string;
  customer_token: string;
  expires_in: number;
}

function formatCountdown(secondsLeft: number): string {
  const clamped = Math.max(0, Math.floor(secondsLeft));
  const m = Math.floor(clamped / 60);
  const s = clamped % 60;
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

/** The link as shown on screen: the token is hidden (Copy and Open still use the full link). */
function hideToken(url: string): string {
  return url.replace(/#token=.*$/, "#token=••••••");
}

function StartLauncherView() {
  const searchParams = useSearchParams();
  const initialGateway =
    buildGatewayHttpUrl(searchParams.get("gateway")) ??
    buildGatewayHttpUrl(null) ??
    "";

  const [gatewayInput, setGatewayInput] = React.useState(initialGateway);
  // Pre-filled for the demo when NEXT_PUBLIC_DEMO_PASSCODE is set at build time (it then ships in the browser bundle).
  const [passcode, setPasscode] = React.useState(process.env.NEXT_PUBLIC_DEMO_PASSCODE ?? "");
  const [loading, setLoading] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [session, setSession] = React.useState<{
    data: DemoStartResponse;
    gatewayUrl: string;
    expiresAtMs: number;
  } | null>(null);
  const [copiedKey, setCopiedKey] = React.useState<"agent" | "customer" | null>(null);
  const [nowMs, setNowMs] = React.useState(() => Date.now());

  React.useEffect(() => {
    if (!session) return;
    setNowMs(Date.now());
    const id = window.setInterval(() => setNowMs(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, [session]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);

    const gatewayUrl = buildGatewayHttpUrl(gatewayInput);
    if (!gatewayUrl) {
      setError("Gateway URL is required (set NEXT_PUBLIC_GATEWAY_URL or enter it below).");
      return;
    }
    if (!passcode.trim()) {
      setError("Enter the demo passcode.");
      return;
    }

    setLoading(true);
    try {
      const res = await fetch(`${gatewayUrl}/api/demo/start`, {
        method: "POST",
        headers: { "X-Demo-Passcode": passcode.trim() },
      });
      if (!res.ok) {
        if (res.status === 401) {
          setError("Invalid passcode.");
        } else if (res.status === 404) {
          setError("Demo launcher is disabled on this gateway (RTA_DEMO_PASSCODE unset).");
        } else if (res.status === 429) {
          setError("Rate limit reached (10/min). Wait a moment and try again.");
        } else {
          let detail = `HTTP ${res.status}`;
          try {
            const body = (await res.json()) as { detail?: string };
            if (body?.detail) detail = body.detail;
          } catch {
            // ignore non-JSON body
          }
          setError(`Failed to start demo room: ${detail}`);
        }
        return;
      }

      const data = (await res.json()) as DemoStartResponse;
      saveCustomerToken(data.room, data.customer_token);   // lets the agent screen offer a "share with the customer" link
      const ttlMs = (data.expires_in || 900) * 1000;
      setSession({
        data,
        gatewayUrl,
        expiresAtMs: Date.now() + ttlMs,
      });
      setCopiedKey(null);
    } catch (err) {
      setError(
        err instanceof Error
          ? `Could not reach gateway: ${err.message}`
          : "Could not reach gateway."
      );
    } finally {
      setLoading(false);
    }
  };

  const origin = typeof window !== "undefined" ? window.location.origin : "";
  // Tokens go in the fragment (#token=), which browsers never send to a server; the pages strip it on load.
  const gatewayQuery =
    session && !gatewayIsLocked() ? `&gateway=${encodeURIComponent(session.gatewayUrl)}` : "";
  const agentPath = session
    ? `/agent?room=${encodeURIComponent(session.data.room)}${gatewayQuery}#token=${encodeURIComponent(session.data.agent_token)}`
    : "";
  const customerPath = session
    ? `/customer?room=${encodeURIComponent(session.data.room)}${gatewayQuery}#token=${encodeURIComponent(session.data.customer_token)}`
    : "";
  const agentUrl = origin ? `${origin}${agentPath}` : agentPath;
  const customerUrl = origin ? `${origin}${customerPath}` : customerPath;

  const remainingSec = session ? Math.max(0, Math.ceil((session.expiresAtMs - nowMs) / 1000)) : 0;
  const expiryMinutes = session ? Math.round((session.data.expires_in || 900) / 60) : 15;
  const expiryClock = session
    ? new Date(session.expiresAtMs).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })
    : "";

  const handleCopy = async (key: "agent" | "customer", url: string) => {
    try {
      await navigator.clipboard.writeText(url);
      setCopiedKey(key);
      window.setTimeout(() => {
        setCopiedKey((curr) => (curr === key ? null : curr));
      }, 2000);
    } catch {
      setError("Could not copy to clipboard — copy the link manually.");
    }
  };

  return (
    <main className="customer-shell">
      <section className="customer-card" style={{ maxWidth: 560, textAlign: "left", alignItems: "stretch" }}>
        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <Sparkles size={20} style={{ color: "var(--accent)" }} aria-hidden="true" />
          <h1 style={{ margin: 0, fontSize: 19, fontWeight: 800 }}>Wiser Demo Launcher</h1>
        </div>
        <p style={{ margin: 0, color: "var(--text-secondary)", fontSize: 13 }}>
          Enter the presenter passcode to mint a fresh call room with short-lived (15-minute) agent and customer links.
        </p>

        <form onSubmit={handleSubmit} style={{ display: "flex", flexDirection: "column", gap: 12 }}>
          {!initialGateway && !gatewayIsLocked() && (
            <label style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 12 }}>
              <span style={{ color: "var(--text-secondary)", fontWeight: 600 }}>Gateway URL</span>
              <input
                type="url"
                value={gatewayInput}
                onChange={(e) => setGatewayInput(e.target.value)}
                placeholder="https://rta-gateway-....run.app"
                required
                style={{
                  padding: "8px 10px",
                  borderRadius: 8,
                  border: "1px solid var(--border-default)",
                  background: "var(--bg-input)",
                  color: "var(--text-primary)",
                  fontSize: 13,
                }}
                data-testid="start-gateway-input"
              />
            </label>
          )}

          <label style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: 12 }}>
            <span style={{ color: "var(--text-secondary)", fontWeight: 600 }}>Demo Passcode</span>
            <input
              type="password"
              value={passcode}
              onChange={(e) => setPasscode(e.target.value)}
              placeholder="Enter presenter passcode"
              autoComplete="off"
              required
              style={{
                padding: "9px 10px",
                borderRadius: 8,
                border: "1px solid var(--border-default)",
                background: "var(--bg-input)",
                color: "var(--text-primary)",
                fontSize: 13,
              }}
              data-testid="start-passcode-input"
            />
          </label>

          <button
            type="submit"
            className="primary-btn"
            disabled={loading}
            data-testid="start-submit-btn"
          >
            <KeyRound size={15} aria-hidden="true" />
            <span>{loading ? "Creating room…" : session ? "Create New Room" : "Start Demo Room"}</span>
          </button>
        </form>

        {error && (
          <div
            role="alert"
            style={{
              padding: "8px 10px",
              borderRadius: 8,
              border: "1px solid var(--danger-border)",
              background: "var(--danger-bg)",
              color: "var(--danger-text)",
              fontSize: 12,
              display: "flex",
              alignItems: "center",
              gap: 6,
            }}
            data-testid="start-error"
          >
            <AlertCircle size={15} aria-hidden="true" style={{ flexShrink: 0 }} />
            <span>{error}</span>
          </div>
        )}

        {session && (
          <div
            style={{
              display: "flex",
              flexDirection: "column",
              gap: 12,
              paddingTop: 12,
              borderTop: "1px solid var(--border-subtle)",
            }}
            data-testid="start-links-panel"
          >
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                flexWrap: "wrap",
                gap: 8,
                fontSize: 12,
              }}
            >
              <span style={{ fontWeight: 700, color: "var(--text-primary)" }}>
                Room: <code>{session.data.room}</code>
              </span>
              <span
                className={`status-pill ${remainingSec > 0 ? "status-pill--connected" : "status-pill--ended"}`}
                data-testid="start-expiry"
              >
                <Clock size={12} aria-hidden="true" />
                <span>
                  {remainingSec > 0
                    ? `Expires in ${expiryMinutes} min (${formatCountdown(remainingSec)} left · ${expiryClock})`
                    : "Tokens expired (15-minute limit reached)"}
                </span>
              </span>
            </div>

            <div
              style={{
                display: "flex",
                flexDirection: "column",
                gap: 6,
                padding: 10,
                borderRadius: 8,
                background: "var(--bg-surface)",
                border: "1px solid var(--border-subtle)",
              }}
            >
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
                <span style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 13, fontWeight: 700 }}>
                  <Headset size={14} aria-hidden="true" />
                  <span>Agent Screen</span>
                </span>
                <div style={{ display: "inline-flex", gap: 6 }}>
                  <button
                    type="button"
                    className="dialer-btn"
                    onClick={() => handleCopy("agent", agentUrl)}
                    data-testid="copy-agent-link"
                  >
                    {copiedKey === "agent" ? <Check size={13} aria-hidden="true" /> : <Copy size={13} aria-hidden="true" />}
                    <span>{copiedKey === "agent" ? "Copied" : "Copy"}</span>
                  </button>
                  <a
                    href={agentPath}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="dialer-btn dialer-btn-accent"
                    style={{ textDecoration: "none" }}
                    data-testid="open-agent-link"
                  >
                    <ExternalLink size={13} aria-hidden="true" />
                    <span>Open</span>
                  </a>
                </div>
              </div>
              <code
                style={{
                  fontSize: "var(--fs-xs)",
                  color: "var(--text-muted)",
                  wordBreak: "break-all",
                }}
              >
                {hideToken(agentUrl)}
              </code>
            </div>

            <div
              style={{
                display: "flex",
                flexDirection: "column",
                gap: 6,
                padding: 10,
                borderRadius: 8,
                background: "var(--bg-surface)",
                border: "1px solid var(--border-subtle)",
              }}
            >
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
                <span style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 13, fontWeight: 700 }}>
                  <Phone size={14} aria-hidden="true" />
                  <span>Customer Phone Page</span>
                </span>
                <div style={{ display: "inline-flex", gap: 6 }}>
                  <button
                    type="button"
                    className="dialer-btn"
                    onClick={() => handleCopy("customer", customerUrl)}
                    data-testid="copy-customer-link"
                  >
                    {copiedKey === "customer" ? <Check size={13} aria-hidden="true" /> : <Copy size={13} aria-hidden="true" />}
                    <span>{copiedKey === "customer" ? "Copied" : "Copy"}</span>
                  </button>
                  <a
                    href={customerPath}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="dialer-btn"
                    style={{ textDecoration: "none" }}
                    data-testid="open-customer-link"
                  >
                    <ExternalLink size={13} aria-hidden="true" />
                    <span>Open</span>
                  </a>
                </div>
              </div>
              <code
                style={{
                  fontSize: "var(--fs-xs)",
                  color: "var(--text-muted)",
                  wordBreak: "break-all",
                }}
              >
                {hideToken(customerUrl)}
              </code>
            </div>
          </div>
        )}
      </section>
    </main>
  );
}

export default function StartPage() {
  return (
    <Suspense
      fallback={
        <div className="customer-shell">
          <span>Loading Demo Launcher…</span>
        </div>
      }
    >
      <StartLauncherView />
    </Suspense>
  );
}
