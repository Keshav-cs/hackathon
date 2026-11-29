"use client";

import React from "react";
import Link from "next/link";
import { AlertCircle, CheckCircle2, FileText, Headset, Mic, PlayCircle, ShieldCheck, Sparkles } from "lucide-react";
import { buildGatewayHttpUrl } from "@/lib/eventSource";

/** What the gateway says it can do (GET /api/health; /healthz is reserved on Cloud Run). null fields = not known yet. */
interface Health {
  reachable: boolean | null;
  llm: boolean | null;
  demoLogin: boolean | null;
}

const UNKNOWN: Health = { reachable: null, llm: null, demoLogin: null };

async function fetchHealth(gatewayUrl: string, signal: AbortSignal): Promise<Health> {
  try {
    const res = await fetch(`${gatewayUrl}/api/health`, { signal, cache: "no-store" });
    if (!res.ok) return { reachable: false, llm: null, demoLogin: null };
    const h = (await res.json()) as { llm?: boolean; demo_login?: boolean };
    return { reachable: true, llm: Boolean(h.llm), demoLogin: Boolean(h.demo_login) };
  } catch {
    return { reachable: false, llm: null, demoLogin: null };
  }
}

/** The live call needs a reachable gateway, a Gemini key and the demo sign-in. Returns why not, or null if it can run. */
export function liveBlocker(h: Health, gatewayUrl: string | null): string | null {
  if (!gatewayUrl) return "Gateway URL not set (NEXT_PUBLIC_GATEWAY_URL).";
  if (h.reachable === null) return "Checking the gateway…";
  if (!h.reachable) return "Gateway not reachable. Start it with docker compose up.";
  if (!h.llm) return "Gemini key not set. Add GEMINI_API_KEY to .env and restart to make live calls.";
  if (!h.demoLogin) return "Demo sign-in not set on the gateway (RTA_DEMO_AGENT_ID / RTA_DEMO_AGENT_PASSWORD).";
  return null;
}

const STEPS = [
  {
    icon: Mic,
    title: "The customer just talks",
    text: "On a normal phone call or a browser link, in Hindi, English or both. No form, no typing, no app to install.",
  },
  {
    icon: Headset,
    title: "The agent hears what to say",
    text: "Wiser listens to both sides live. It shows the next question, the answer to each objection, and the disclosures the law needs, ticking them off as they are said.",
  },
  {
    icon: FileText,
    title: "The application fills itself",
    text: "Members, ages, health conditions, sum insured, nominee and payment mode are filled from the conversation. The agent checks and approves; every call is then scored for quality.",
  },
];

export function Home() {
  const gatewayUrl = React.useMemo(() => buildGatewayHttpUrl(null), []);
  const [health, setHealth] = React.useState<Health>(UNKNOWN);

  React.useEffect(() => {
    if (!gatewayUrl) return;
    const ctrl = new AbortController();
    fetchHealth(gatewayUrl, ctrl.signal).then(setHealth);
    return () => ctrl.abort();
  }, [gatewayUrl]);

  const blocker = liveBlocker(health, gatewayUrl);

  return (
    <main className="home-shell">
      <style>{CSS}</style>
      <header className="home-top">
        <span className="home-brand"><Sparkles size={18} aria-hidden="true" /> Wiser <small>by NautAI</small></span>
        <span className="home-theme">Theme: Healthcare access</span>
      </header>

      <section className="home-hero" aria-labelledby="home-title">
        <h1 id="home-title">Buy health insurance by talking, not by filling a form.</h1>
        <p>
          Most people in India who start an online health-insurance form never finish it: it is long, in English, and full of
          terms they don&apos;t know. Wiser turns that form into a conversation. The customer speaks in their own language,
          a tele-sales agent is guided live on what to say, and the application fills itself from the call.
        </p>

        <div className="home-actions">
          <Link href="/agent?fake=1" className="home-btn home-btn--primary" data-testid="home-play-demo">
            <PlayCircle size={18} aria-hidden="true" /> Play the recorded Hinglish call
          </Link>
          {blocker ? (
            <span className="home-btn home-btn--off" aria-disabled="true" data-testid="home-live-disabled">
              <Headset size={18} aria-hidden="true" /> Start a live call
            </span>
          ) : (
            <Link href="/login" className="home-btn" data-testid="home-live">
              <Headset size={18} aria-hidden="true" /> Start a live call
            </Link>
          )}
        </div>
        <p className="home-note">The recorded call runs the whole flow in your browser and needs no keys.</p>

        <div className={`home-status ${blocker ? "home-status--warn" : "home-status--ok"}`} role="status" data-testid="home-status">
          {blocker ? <AlertCircle size={15} aria-hidden="true" /> : <CheckCircle2 size={15} aria-hidden="true" />}
          <span>{blocker ?? "Live calls are ready: sign in, open the customer link on a second device, and talk."}</span>
        </div>
      </section>

      <section className="home-steps" aria-label="How it works">
        {STEPS.map(({ icon: Icon, title, text }, i) => (
          <article key={title} className="home-step">
            <span className="home-step-n">{i + 1}</span>
            <Icon size={20} aria-hidden="true" />
            <h2>{title}</h2>
            <p>{text}</p>
          </article>
        ))}
      </section>

      <section className="home-safe" aria-label="Safety">
        <ShieldCheck size={16} aria-hidden="true" />
        <p>
          The agent stays in charge: Wiser only suggests, and nothing is saved until the agent approves it and the customer
          has given consent on the call. Suraksha Health is a fictional insurer; all demo data is made up.
        </p>
      </section>

      <footer className="home-foot">
        <Link href="/login">Agent sign-in</Link>
        <Link href="/start">Presenter launcher</Link>
        <span>Built on Gemini · Wispr voice-first hackathon, Round 2</span>
      </footer>
    </main>
  );
}

const CSS = `
.home-shell{min-height:100vh;max-width:1040px;margin:0 auto;padding:20px 16px 40px;background:var(--bg-canvas);color:var(--text-primary)}
.home-top{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:28px}
.home-brand{display:flex;gap:8px;align-items:center;font-weight:800;font-size:18px;color:var(--accent)}
.home-brand small{font-weight:600;font-size:12px;color:var(--text-muted)}
.home-theme{font-size:12px;font-weight:700;color:var(--accent-text);background:var(--accent-bg);border:1px solid var(--accent-border);border-radius:999px;padding:4px 10px}
.home-hero h1{font-size:clamp(28px,5vw,44px);line-height:1.1;margin:0 0 14px;font-weight:800;letter-spacing:-.02em;max-width:780px}
.home-hero>p{font-size:16px;line-height:1.55;color:var(--text-secondary);max-width:720px;margin:0 0 22px}
.home-actions{display:flex;gap:12px;flex-wrap:wrap}
.home-btn{display:inline-flex;align-items:center;gap:8px;border-radius:12px;padding:12px 18px;font-weight:700;font-size:15px;text-decoration:none;border:1px solid var(--border-default);color:var(--text-primary);background:var(--bg-panel)}
.home-btn--primary{background:var(--accent);border-color:var(--accent);color:var(--text-inverse)}
.home-btn--off{opacity:.55;cursor:not-allowed}
.home-btn:focus-visible,.home-foot a:focus-visible{outline:2px solid var(--focus-ring);outline-offset:2px}
.home-note{font-size:13px;color:var(--text-muted);margin:10px 0 14px}
.home-status{display:flex;gap:8px;align-items:flex-start;font-size:13px;border-radius:10px;padding:10px 12px;max-width:720px;border:1px solid}
.home-status--warn{color:var(--warning-text);background:var(--warning-bg);border-color:var(--warning-border)}
.home-status--ok{color:var(--success-text);background:var(--success-bg);border-color:var(--success-border)}
.home-steps{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:14px;margin:34px 0 18px}
.home-step{position:relative;background:var(--bg-panel);border:1px solid var(--border-subtle);border-radius:14px;padding:18px;color:var(--accent)}
.home-step h2{font-size:16px;margin:10px 0 6px;color:var(--text-primary)}
.home-step p{font-size:14px;line-height:1.5;margin:0;color:var(--text-secondary)}
.home-step-n{position:absolute;top:14px;right:16px;font-size:12px;font-weight:800;color:var(--text-muted)}
.home-safe{display:flex;gap:10px;align-items:flex-start;font-size:13px;line-height:1.5;color:var(--text-secondary);background:var(--bg-panel);border:1px solid var(--border-subtle);border-radius:12px;padding:12px 14px}
.home-safe p{margin:0}.home-safe svg{flex:none;margin-top:2px;color:var(--success)}
.home-foot{display:flex;gap:16px;flex-wrap:wrap;margin-top:26px;font-size:12px;color:var(--text-muted)}
.home-foot a{color:var(--accent-text)}
`;
