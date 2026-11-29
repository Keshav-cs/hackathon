"use client";

import React from "react";
import Link from "next/link";
import { AlertCircle, Headset, LogIn, Presentation, Sparkles } from "lucide-react";
import { buildGatewayHttpUrl, gatewayIsLocked } from "@/lib/eventSource";
import { saveCustomerToken } from "@/lib/roomToken";

// Pre-filled for the demo. The gateway checks them (RTA_DEMO_AGENT_ID / RTA_DEMO_AGENT_PASSWORD); they are not secrets, and
// the bundle carries them on purpose. Set NEXT_PUBLIC_DEMO_AGENT_ID / _PASSWORD at build time to match the gateway.
const PREFILL_ID = process.env.NEXT_PUBLIC_DEMO_AGENT_ID ?? "rahul.sharma";
const PREFILL_PASSWORD = process.env.NEXT_PUBLIC_DEMO_AGENT_PASSWORD ?? "";

interface LoginResponse {
  room: string;
  agent_token: string;
  customer_token: string;
  expires_in: number;
}

const MESSAGES: Record<number, string> = {
  401: "That agent ID or password was not accepted.",
  404: "Demo sign-in is not enabled on this gateway.",
  429: "Too many attempts. Wait a minute and try again.",
};

export function AgentLogin() {
  const [agentId, setAgentId] = React.useState(PREFILL_ID);
  const [password, setPassword] = React.useState(PREFILL_PASSWORD);
  const [gateway, setGateway] = React.useState(() => buildGatewayHttpUrl(null) ?? "");
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const locked = gatewayIsLocked() || Boolean(buildGatewayHttpUrl(null));

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    const url = buildGatewayHttpUrl(gateway);
    if (!url) return setError("Enter the gateway URL.");
    setBusy(true);
    try {
      const res = await fetch(`${url}/api/demo/login`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ agent_id: agentId.trim(), password }),
      });
      if (!res.ok) {
        setError(MESSAGES[res.status] ?? `Sign-in failed (${res.status}).`);
        return;
      }
      const data = (await res.json()) as LoginResponse;
      saveCustomerToken(data.room, data.customer_token);
      // Same hand-off as the demo launcher: the token travels in the fragment, which is never sent to a server and is
      // stripped from the address bar on load.
      const gatewayQuery = gatewayIsLocked() ? "" : `&gateway=${encodeURIComponent(url)}`;
      window.location.assign(`/agent?room=${encodeURIComponent(data.room)}${gatewayQuery}#token=${encodeURIComponent(data.agent_token)}`);
    } catch {
      setError("Could not reach the gateway.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="login-shell">
      <style>{CSS}</style>
      <section className="login-card" aria-labelledby="login-title">
        <div className="login-brand">
          <Sparkles size={22} aria-hidden="true" />
          <div>
            <h1 id="login-title">Wiser Real-Time Assist</h1>
            <p>Suraksha Health · Outbound Desk</p>
          </div>
        </div>

        <form onSubmit={submit} className="login-form">
          <h2><Headset size={15} aria-hidden="true" /> Agent sign-in</h2>
          {!locked && (
            <label>Gateway URL
              <input value={gateway} onChange={(e) => setGateway(e.target.value)} placeholder="http://localhost:8080" />
            </label>
          )}
          <label>Agent ID
            <input value={agentId} onChange={(e) => setAgentId(e.target.value)} autoComplete="username" data-testid="login-id" />
          </label>
          <label>Password
            <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" data-testid="login-password" />
          </label>
          <button type="submit" className="login-btn" disabled={busy} data-testid="login-submit">
            <LogIn size={16} aria-hidden="true" /> {busy ? "Signing in…" : "Sign in"}
          </button>
          {error && <p className="login-error" role="alert"><AlertCircle size={14} aria-hidden="true" /> {error}</p>}
          <p className="login-note">Demo environment: the agent ID and password are pre-filled. Signing in opens the agent screen.</p>
        </form>

        <nav className="login-links" aria-label="Presenter options">
          <span><Presentation size={12} aria-hidden="true" /> Presenter</span>
          <Link href="/start">Demo launcher</Link>
          <Link href="/agent?fake=1">Recorded demo</Link>
        </nav>
      </section>
    </main>
  );
}

const CSS = `
.login-shell{min-height:100vh;display:flex;align-items:center;justify-content:center;padding:24px;background:var(--bg-canvas);color:var(--text-primary)}
.login-card{width:100%;max-width:400px;background:var(--bg-panel);border:1px solid var(--border-subtle);border-radius:16px;padding:26px 24px;box-shadow:0 12px 32px rgba(15,23,42,.10)}
.login-brand{display:flex;gap:12px;align-items:center;color:var(--accent);margin-bottom:18px}
.login-brand h1{margin:0;font-size:20px;font-weight:800;color:var(--text-primary)}.login-brand p{margin:2px 0 0;font-size:13px;color:var(--text-secondary)}
.login-form{display:flex;flex-direction:column;gap:12px}.login-form h2{display:flex;gap:6px;align-items:center;margin:0 0 2px;font-size:14px;color:var(--text-secondary)}
.login-form label{display:flex;flex-direction:column;gap:4px;font-size:12px;font-weight:600;color:var(--text-secondary)}
.login-form input{border:1px solid var(--border-default);background:var(--bg-input);color:var(--text-primary);border-radius:8px;padding:10px 12px;font:inherit;font-size:14px}
.login-form input:focus-visible,.login-btn:focus-visible,.login-links a:focus-visible{outline:2px solid var(--focus-ring);outline-offset:2px}
.login-btn{display:flex;align-items:center;justify-content:center;gap:8px;border:0;border-radius:10px;background:var(--accent);color:var(--text-inverse);padding:11px 14px;font:inherit;font-weight:700;cursor:pointer}
.login-btn:disabled{opacity:.7;cursor:wait}
.login-error{display:flex;gap:6px;align-items:center;margin:0;color:var(--danger-text);background:var(--danger-bg);border:1px solid var(--danger-border);border-radius:8px;padding:8px 10px;font-size:13px}
.login-note{margin:0;font-size:12px;color:var(--text-muted)}
.login-links{display:flex;gap:14px;align-items:center;margin-top:18px;padding-top:12px;border-top:1px solid var(--border-subtle);font-size:12px;color:var(--text-muted)}
.login-links span{display:flex;gap:4px;align-items:center}.login-links a{color:var(--accent-text)}
`;
