"use client";

import React from "react";
import { Check, Moon, Send, Sun } from "lucide-react";
import { CallStatus, Lead, WRAPUP_FIELD_SPECS, WrapupFieldSpec } from "@/lib/contracts";
import { NautAIMark } from "./brand";

interface MockCrmFormProps {
  lead: Lead | null;
  fields: Record<string, unknown>;
  callStatus: CallStatus;
  /** Agent edits, by field id. An edit wins over the auto-filled value; "" means the agent emptied it. */
  corrections: Record<string, string>;
  /** Set an edit, or null to go back to the auto-filled value. */
  onCorrect: (id: string, value: string | null) => void;
  theme: "light" | "dark";
  onThemeChange: (t: "light" | "dark") => void;
}

/** The application's fields, grouped by the call stage that fills them. */
const GROUPS: { title: string; ids: string[] }[] = [
  { title: "Who is covered", ids: ["members_count", "members"] },
  { title: "Health", ids: ["eldest_age", "health_conditions"] },
  { title: "Plan", ids: ["sum_insured", "premium"] },
  { title: "Payment and follow-up", ids: ["payment_status", "payment_mode", "callback_time", "nominee"] },
];

/** Lead unknowns that a filled field answers (matched on words in the unknown). */
const UNKNOWN_FIELDS: [RegExp, string][] = [
  [/who/i, "members"],
  [/age|health/i, "health_conditions"],
  [/sum|budget/i, "sum_insured"],
  [/payment/i, "payment_mode"],
  [/nominee/i, "nominee"],
];

/** Suraksha Family Shield Floater, illustrative 4-member premiums (campaign KB, fictional insurer). */
const PREMIUM_BY_SI: Record<number, number> = { 500000: 16400, 1000000: 24800, 1500000: 31200, 2500000: 39600 };

type Tab = "application" | "quotation";
type Channel = "whatsapp" | "email" | "sms";
const CHANNEL_LABEL: Record<Channel, string> = { whatsapp: "WhatsApp", email: "Email", sms: "SMS" };

function asText(v: unknown): string {
  return v === undefined || v === null ? "" : String(v);
}

function rupees(n: number): string {
  return `Rs ${n.toLocaleString("en-IN")}`;
}

function lakh(n: number): string {
  return `Rs ${(n / 100000).toLocaleString("en-IN")} lakh`;
}

function initials(name: string): string {
  return name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]?.toUpperCase() ?? "").join("");
}

/**
 * Naut AI CRM: the host CRM the agent works in. Full screen: the customer on the left; on the
 * right, the policy application as a plain form and the quotation to send. Auto-filled values
 * arrive in the form like any other value; reviewing them is RTA's job, not the CRM's.
 */
export function MockCrmForm(props: MockCrmFormProps) {
  const { lead, fields, corrections, onCorrect } = props;
  const [notes, setNotes] = React.useState("");
  const [tab, setTab] = React.useState<Tab>("application");
  const [channel, setChannel] = React.useState<Channel>("whatsapp");
  const [sent, setSent] = React.useState<{ channel: Channel; at: string } | null>(null);

  React.useEffect(() => {
    setNotes("");
    setSent(null);
  }, [lead?.lead_id]);

  const value = (id: string) => (corrections[id] !== undefined ? corrections[id] : asText(fields[id]));
  const setValue = (id: string, v: string) => onCorrect(id, v === asText(fields[id]) ? null : v);

  const unknowns = (lead?.unknowns ?? []).map((u) => {
    const hit = UNKNOWN_FIELDS.find(([re]) => re.test(u));
    return { text: u, answered: hit ? Boolean(value(hit[1])) : false };
  });

  // Quotation figures: the form's own values first, the KB premium table as a fallback.
  const si = Number(value("sum_insured")) || 0;
  const premium = Number(value("premium")) || PREMIUM_BY_SI[si] || 0;
  const members = value("members");
  const membersCount = value("members_count");
  const health = value("health_conditions");
  const quoteReady = si > 0 && premium > 0;

  const renderField = (spec: WrapupFieldSpec) => {
    const id = `crm-${spec.id}`;
    const label = `${spec.label}${spec.unit ? ` (${spec.unit})` : ""}`;
    const wide = spec.id === "members" || spec.id === "health_conditions";
    return (
      <div className={`ncrm-field${wide ? " ncrm-field--wide" : ""}`} key={spec.id}>
        <label htmlFor={id}>{label}</label>
        {spec.type === "choice" && spec.choices ? (
          <select id={id} value={value(spec.id)} onChange={(e) => setValue(spec.id, e.target.value)} data-testid={`crm-input-${spec.id}`}>
            {spec.choices.map((c) => (
              <option key={c.value} value={c.value}>{c.label}</option>
            ))}
          </select>
        ) : (
          <input
            id={id}
            type={spec.type === "number" ? "number" : "text"}
            inputMode={spec.type === "number" ? "numeric" : undefined}
            value={value(spec.id)}
            placeholder={spec.placeholder}
            onChange={(e) => setValue(spec.id, e.target.value)}
            data-testid={`crm-input-${spec.id}`}
          />
        )}
      </div>
    );
  };
  const specs = Object.fromEntries(WRAPUP_FIELD_SPECS.map((s) => [s.id, s]));

  return (
    <main className="crm-pane ncrm" aria-label="Naut AI CRM">
      <header className="ncrm-head">
        <span className="ncrm-brand">
          <NautAIMark size={28} className="ncrm-mark" />
          Naut AI CRM
        </span>
        <nav aria-label="Breadcrumb" className="ncrm-crumb">
          Leads <span aria-hidden="true">/</span> <strong>{lead ? `${lead.name} · ${lead.lead_id}` : "No lead"}</strong>
        </nav>
        <span className={`ncrm-chip${props.callStatus === "connected" ? " ncrm-chip--live" : ""}`}>
          {props.callStatus === "connected" && <span className="ncrm-dot" aria-hidden="true" />}
          {props.callStatus === "connected" ? "On call" : props.callStatus === "ended" ? "Call ended" : "Ready"}
        </span>
        <span className="ncrm-grow" />
        <span className="ncrm-muted">CRM theme</span>
        <div className="ncrm-seg" role="radiogroup" aria-label="CRM theme">
          <button type="button" role="radio" aria-checked={props.theme === "light"} onClick={() => props.onThemeChange("light")} data-testid="crm-theme-light">
            <Sun size={13} aria-hidden="true" />Light
          </button>
          <button type="button" role="radio" aria-checked={props.theme === "dark"} onClick={() => props.onThemeChange("dark")} data-testid="crm-theme-dark">
            <Moon size={13} aria-hidden="true" />Dark
          </button>
        </div>
      </header>

      <div className="ncrm-body">
        <section className="ncrm-card ncrm-cust" aria-labelledby="ncrm-cust-h">
          {lead ? (
            <>
              <div className="ncrm-cust-top">
                <span className="ncrm-avatar" aria-hidden="true">{initials(lead.name)}</span>
                <span className="ncrm-cust-name">
                  <h1 id="ncrm-cust-h">{lead.name}</h1>
                  <span>{lead.age} · {lead.city} · {lead.lead_id}</span>
                </span>
              </div>

              <h2 className="ncrm-sub">Already given by the customer</h2>
              <dl className="ncrm-dl">
                <div><dt>Lead source</dt><dd>{lead.source}</dd></div>
                <div><dt>Interest</dt><dd>{lead.interest}</dd></div>
                <div><dt>Language</dt><dd>{lead.language}</dd></div>
              </dl>

              <h2 className="ncrm-sub">Consent on this call</h2>
              <dl className="ncrm-dl">
                <div><dt>Recording</dt><dd className={lead.consent?.recording ? "ncrm-ok" : "ncrm-warn"}>{lead.consent?.recording ? "Given" : "Not yet given"}</dd></div>
                <div><dt>Data use</dt><dd className={lead.consent?.data ? "ncrm-ok" : "ncrm-warn"}>{lead.consent?.data ? "Given" : "Not yet given"}</dd></div>
              </dl>

              {unknowns.length > 0 && (
                <>
                  <h2 className="ncrm-sub">Still to ask</h2>
                  <ul className="ncrm-unknowns">
                    {unknowns.map((u) => (
                      <li key={u.text} className={u.answered ? "ncrm-done" : undefined}>
                        {u.text}
                        {u.answered && <span className="ncrm-sr"> (answered)</span>}
                      </li>
                    ))}
                  </ul>
                </>
              )}
            </>
          ) : (
            <p className="ncrm-muted ncrm-pad" id="ncrm-cust-h">Waiting for the lead from the dialer…</p>
          )}

          <h2 className="ncrm-sub">Notes</h2>
          <textarea
            className="ncrm-notes"
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            placeholder="Type notes. H / N pause while you type."
            aria-label="CRM notes"
          />
        </section>

        <section className="ncrm-card ncrm-main" aria-label="Policy">
          <div className="ncrm-tabbar" role="tablist" aria-label="Policy">
            <button type="button" role="tab" id="ncrm-tab-app" aria-selected={tab === "application"} aria-controls="ncrm-panel-app" onClick={() => setTab("application")} data-testid="crm-tab-application">
              Policy application
            </button>
            <button type="button" role="tab" id="ncrm-tab-quote" aria-selected={tab === "quotation"} aria-controls="ncrm-panel-quote" onClick={() => setTab("quotation")} data-testid="crm-tab-quotation">
              Quotation
            </button>
          </div>

          {tab === "application" ? (
            <div className="ncrm-panel" id="ncrm-panel-app" role="tabpanel" aria-labelledby="ncrm-tab-app">
              {GROUPS.map((g) => (
                <fieldset className="ncrm-group" key={g.title}>
                  <legend>{g.title}</legend>
                  <div className="ncrm-grid">{g.ids.map((id) => specs[id] && renderField(specs[id]))}</div>
                </fieldset>
              ))}
            </div>
          ) : (
            <div className="ncrm-panel ncrm-quote" id="ncrm-panel-quote" role="tabpanel" aria-labelledby="ncrm-tab-quote" data-testid="crm-quotation">
              <div className="ncrm-quote-head">
                <div>
                  <span className="ncrm-muted">Suraksha Health · Quotation for {lead?.name ?? "the customer"}</span>
                  <h2>Family Shield Floater</h2>
                </div>
                <div className="ncrm-quote-price">
                  {quoteReady ? (
                    <>
                      <strong>{rupees(premium)}</strong>
                      <span>per year · {lakh(si)} cover</span>
                    </>
                  ) : (
                    <span className="ncrm-muted">Fill sum insured to price the quote</span>
                  )}
                </div>
              </div>

              <dl className="ncrm-dl ncrm-dl--quote">
                <div><dt>Covered</dt><dd>{members || "Not filled yet"}{membersCount ? ` (${membersCount} members)` : ""}</dd></div>
                <div><dt>Declared conditions</dt><dd>{health || "None declared yet"}</dd></div>
                <div><dt>Premium</dt><dd>Paid yearly by UPI, card or net banking</dd></div>
              </dl>

              <h3 className="ncrm-quote-sub">Key terms and conditions</h3>
              <ol className="ncrm-terms">
                <li><strong>Waiting periods.</strong> 30 days for any illness (accidents covered from day 1), 24 months for listed procedures such as cataract or hernia, and 36 months for pre-existing diseases{health ? ", including the conditions declared above" : ""}.</li>
                <li><strong>Room rent.</strong> A single private AC room up to 1% of the sum insured a day{si ? ` (${rupees(si / 100)} a day)` : ""}, ICU up to 2%. A costlier room reduces related charges in the same ratio. No room cap on the Rs 25 lakh plan.</li>
                <li><strong>Restore benefit.</strong> If claims use up the cover, it refills once a policy year for a different illness or member, at no extra premium.</li>
                <li><strong>Cashless.</strong> At 8,500+ network hospitals. Planned admissions need pre-authorisation 48 hours ahead; emergencies within 24 hours.</li>
                <li><strong>Free-look.</strong> 30 days from receiving the policy to cancel for a refund, less risk premium for days covered, stamp duty and medical tests, if no claim was made.</li>
                <li><strong>Tax.</strong> Premium qualifies under Section 80D (old regime): up to Rs 25,000 for the family, plus up to Rs 50,000 for parents aged 60 and above.</li>
                <li><strong>Claims.</strong> Settled under the policy terms, waiting periods and exclusions. Approval is never guaranteed in advance.</li>
                <li><strong>Declaration.</strong> All existing conditions and medicines must be declared; not declaring them can void a claim.</li>
              </ol>

              <div className="ncrm-send">
                <div className="ncrm-seg" role="radiogroup" aria-label="Send by">
                  {(Object.keys(CHANNEL_LABEL) as Channel[]).map((c) => (
                    <button key={c} type="button" role="radio" aria-checked={channel === c} onClick={() => setChannel(c)}>
                      {CHANNEL_LABEL[c]}
                    </button>
                  ))}
                </div>
                <button
                  type="button"
                  className="ncrm-btn ncrm-btn--pr"
                  disabled={!lead || !quoteReady}
                  onClick={() => setSent({ channel, at: new Date().toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" }) })}
                  data-testid="crm-send-quote"
                >
                  <Send size={14} aria-hidden="true" />
                  {sent ? "Send again" : "Send to customer"}
                </button>
                <span className="ncrm-send-note" role="status" aria-live="polite">
                  {sent ? (
                    <><Check size={14} aria-hidden="true" /> Sent by {CHANNEL_LABEL[sent.channel]} at {sent.at} (demo: nothing leaves this screen)</>
                  ) : (
                    "Illustrative figures from the campaign. Demo: nothing is actually sent."
                  )}
                </span>
              </div>
            </div>
          )}
        </section>
      </div>
    </main>
  );
}
