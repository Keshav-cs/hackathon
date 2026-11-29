"use client";

import React from "react";
import {
  AlertOctagon,
  AudioLines,
  BookOpen,
  Check,
  ChevronLeft,
  Copy,
  Eye,
  GripVertical,
  HelpCircle,
  Lock,
  MessageSquareWarning,
  Mic,
  PanelRight,
  Pencil,
  Minus,
  Search,
  Settings,
  ShieldAlert,
  Square,
  ThumbsDown,
  ThumbsUp,
  User,
  Wrench,
  X,
} from "lucide-react";
import { ActivePrompt, PromptHistoryItem } from "@/lib/callReducer";
import { WiserMark } from "../brand";
import { useVoiceAsk } from "@/lib/voiceAsk";
import {
  CHECKLIST_META,
  EvAskAnswer,
  Lead,
  PromptActionType,
  StageId,
  STAGES,
  Tick,
} from "@/lib/contracts";
import {
  bodyLines,
  chipState,
  checksDone,
  FloaterLang,
  FloaterSize,
  stageIndex,
  stageShort,
  strings,
  stripSayNow,
} from "@/lib/floater";

type S = ReturnType<typeof strings>;

/** The alert's "Say: …" line, without the label and starting with a capital. */
function sayText(line: string): string {
  const s = line.replace(/^say:\s*/i, "");
  return s.charAt(0).toUpperCase() + s.slice(1);
}

/* ------------------------------------------------------------------ Window bar */

export function WindowBar(props: {
  clock: string;
  lang: FloaterLang;
  size: FloaterSize;
  docked: boolean;
  settingsOpen: boolean;
  onSettings: () => void;
  onSize: (s: FloaterSize) => void;
  dragHandlers: React.HTMLAttributes<HTMLDivElement>;
  /** Label for the full-size button: plain full size, or full size docked at the right. */
  fullLabel?: string;
  /** Full docks at the right: the button shows a docked-panel icon instead of a plain square. */
  fullDocks?: boolean;
}) {
  const t = strings(props.lang);
  const sizeBtn = (s: FloaterSize, label: string, Icon: typeof Minus, testid: string) => (
    <button
      type="button"
      className="fl-ctl"
      aria-label={label}
      title={label}
      aria-pressed={props.size === s}
      onClick={() => props.onSize(s)}
      data-testid={testid}
    >
      <Icon size={14} aria-hidden="true" />
    </button>
  );
  return (
    <div className="fl-bar" {...props.dragHandlers}>
      {props.settingsOpen ? (
        <div className="fl-bar-drag" data-testid="floating-drag-handle">
          <button
            type="button"
            className="fl-ctl"
            aria-label={t.backToCall}
            title={t.backToCall}
            onClick={props.onSettings}
            data-testid="settings-back"
          >
            <ChevronLeft size={16} aria-hidden="true" />
          </button>
          <span className="fl-brand">{t.settings}</span>
          <span className="fl-clock">
            <span className="fl-dot" aria-hidden="true" />
            {props.clock}
          </span>
        </div>
      ) : (
        <div className="fl-bar-drag" data-testid="floating-drag-handle">
          <GripVertical size={14} aria-hidden="true" className="fl-grip" />
          <span className="fl-brand"><WiserMark size={20} className="fl-brand-mark" />Wiser</span>
          <span className="fl-clock">
            <span className="fl-dot" aria-hidden="true" />
            {props.clock}
          </span>
        </div>
      )}
      <span className="fl-grow" />
      <button
        type="button"
        className="fl-ctl fl-ctl--solid"
        aria-label={props.settingsOpen ? t.backToCall : t.settings}
        title={props.settingsOpen ? t.backToCall : `${t.settings} (,)`}
        aria-pressed={props.settingsOpen}
        onClick={props.onSettings}
        data-testid="settings-btn"
      >
        <Settings size={15} aria-hidden="true" />
      </button>
      <div className="fl-ctls" role="group" aria-label={t.windowSize}>
        {!props.settingsOpen && (
          <>
            {sizeBtn("pill", t.sizePill, Minus, "size-pill")}
            {sizeBtn("mid", t.sizeMid, Copy, "size-mid")}
            {sizeBtn("full", props.fullLabel ?? t.sizeFull, props.fullDocks ? PanelRight : Square, "size-full")}
          </>
        )}
        <span className="fl-ctl-sep" aria-hidden="true" />
        <button type="button" className="fl-ctl" aria-label={t.close} title={t.close} onClick={() => props.onSize("closed")} data-testid="size-close">
          <X size={14} aria-hidden="true" />
        </button>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ Stage rings */

const C = 2 * Math.PI * 10;

export function Ring(props: { state: "done" | "current" | "breach" | "next"; fill: number | null; size?: number }) {
  const size = props.size ?? 26;
  const dash = `${((props.fill ?? 0) * C).toFixed(1)} ${C.toFixed(2)}`;
  return (
    <svg width={size} height={size} viewBox="0 0 26 26" aria-hidden="true" className={`fl-ring fl-ring--${props.state}`}>
      <circle cx="13" cy="13" r="10" className="fl-ring-track" />
      {(props.state === "current" || props.state === "breach") && props.fill !== null && (
        <circle cx="13" cy="13" r="10" className="fl-ring-arc" strokeDasharray={dash} transform="rotate(-90 13 13)" />
      )}
      {props.state === "done" && <path d="M9 13.2l2.6 2.6 5-5.2" className="fl-ring-mark" />}
      {props.state === "current" && <circle cx="13" cy="13" r="3.5" className="fl-ring-dot" />}
      {props.state === "breach" && (
        <>
          <path d="M13 8.5v5" className="fl-ring-mark" />
          <circle cx="13" cy="17" r="1.4" className="fl-ring-dot" />
        </>
      )}
    </svg>
  );
}

export function StageRings(props: {
  stage: StageId;
  reached: boolean;
  fill: number | null;
  breach: boolean;
  lang: FloaterLang;
  /** The wrap-up is saved: every stage, Wrap included, shows done. */
  complete?: boolean;
}) {
  const t = strings(props.lang);
  const cur = props.complete ? STAGES.length : props.reached ? stageIndex(props.stage) : -1;
  const pct = props.fill === null ? "" : `, ${Math.round(props.fill * 100)}%`;
  const label = props.complete
    ? t.stageOf(STAGES.length)
    : props.reached
    ? `${stageShort(props.stage, props.lang)}, ${t.stageOf(cur + 1)}${pct}`
    : t.waiting;
  return (
    <ol className="fl-rings" aria-label={label} data-testid="stage-rings">
      {STAGES.map((s, i) => {
        const state = i < cur ? "done" : i === cur ? (props.breach ? "breach" : "current") : "next";
        return (
          <li key={s.id} className={`fl-ring-item fl-ring-item--${state}`} aria-current={i === cur ? "step" : undefined}>
            <Ring state={state} fill={i === cur ? props.fill : null} />
            <span>{stageShort(s.id, props.lang)}</span>
          </li>
        );
      })}
    </ol>
  );
}

/* ------------------------------------------------------------------ Compliance chips */

export function ComplianceChips(props: { checklist: Record<string, Tick>; lang: FloaterLang }) {
  const t = strings(props.lang);
  const done = checksDone(props.checklist);
  return (
    <div className="fl-chips" aria-label={`${t.checks(done)}`} data-testid="compliance-chips">
      <span className="fl-chips-label">{t.checks(done)}</span>
      {CHECKLIST_META.map((m) => {
        const st = chipState(m.id, props.checklist);
        const Icon = st === "done" ? Check : st === "breached" ? X : st === "watch" ? Eye : st === "due" ? AlertOctagon : null;
        return (
          <span key={m.id} className={`fl-chip fl-chip--${st}`} title={`${m.id}: ${m.label}`} data-testid={`chip-${m.id}`}>
            {Icon && <Icon size={11} strokeWidth={3} aria-hidden="true" />}
            {m.id}
          </span>
        );
      })}
    </div>
  );
}

/* ------------------------------------------------------------------ Compliance list (Full) */

export function ComplianceList(props: { checklist: Record<string, Tick>; corrected?: Record<string, string>; lang: FloaterLang }) {
  const t = strings(props.lang);
  const states = CHECKLIST_META.map((m) => chipState(m.id, props.checklist));
  const count = (st: string) => states.filter((x) => x === st).length;
  const later = count("pending") + count("due");
  return (
    <section className="fl-checks" aria-label={t.complianceChecks} data-testid="compliance-list">
      <div className="fl-checks-head">
        <span className="fl-section">{t.complianceChecks}</span>
        <span className="fl-section-meta">{t.checkSummary(count("done"), count("watch"), later, count("breached"))}</span>
      </div>
      <ol className="fl-checks-list">
        {CHECKLIST_META.map((m, i) => {
          const st = states[i];
          const tick = props.checklist[m.id];
          const label = t.checkLabels[m.id] ?? m.label;
          return (
            <li key={m.id} className={`fl-check fl-check--${st}`} data-testid={`check-${m.id}`}>
              <span className="fl-check-icon" aria-label={t.checkState[st]} role="img">
                {st === "done" && <Check size={11} strokeWidth={3} aria-hidden="true" />}
                {st === "breached" && <span aria-hidden="true">!</span>}
                {st === "due" && <span aria-hidden="true">!</span>}
                {st === "watch" && <span className="fl-check-dot" aria-hidden="true" />}
              </span>
              <span className="fl-check-id">{m.id}</span>
              <span className="fl-check-label">
                {label}
                {st === "watch" && <span className="fl-check-note"> · {t.neverSay}</span>}
                {st === "breached" && (
                  <span className="fl-check-note">
                    {" "}· {t.broken}
                    {tick?.evidence_turn ? ` · ${tick.evidence_turn}` : ""}
                    {props.corrected?.[m.id] ? ` · ${t.correctedAt(props.corrected[m.id])}` : ""}
                  </span>
                )}
                {st === "due" && <span className="fl-check-note"> · {t.dueNow}</span>}
              </span>
            </li>
          );
        })}
      </ol>
    </section>
  );
}

/* ------------------------------------------------------------------ Settings page */

function Seg<T extends string>(props: {
  label: string;
  value: T;
  options: { value: T; text: string; lang?: string; preview?: number }[];
  onChange: (v: T) => void;
  testid: string;
}) {
  return (
    <div className="fl-set-seg" role="radiogroup" aria-label={props.label} data-testid={props.testid}>
      {props.options.map((o) => (
        <button
          key={o.value}
          type="button"
          role="radio"
          aria-checked={props.value === o.value}
          lang={o.lang}
          onClick={() => props.onChange(o.value)}
          data-testid={`${props.testid}-${o.value}`}
        >
          {o.preview && (
            <span className="fl-set-aa" style={{ fontSize: o.preview }} aria-hidden="true">
              Aa
            </span>
          )}
          {o.text}
        </button>
      ))}
    </div>
  );
}

function Toggle(props: { label: string; checked: boolean; locked?: boolean; onChange?: (v: boolean) => void; testid: string }) {
  return (
    <button
      type="button"
      role="switch"
      aria-label={props.label}
      aria-checked={props.checked}
      aria-disabled={props.locked || undefined}
      className={`fl-switch${props.locked ? " fl-switch--locked" : ""}`}
      onClick={() => !props.locked && props.onChange?.(!props.checked)}
      data-testid={props.testid}
    >
      {props.locked && <Lock size={12} aria-hidden="true" />}
      <span className="fl-switch-track">
        <span className="fl-switch-knob" />
      </span>
    </button>
  );
}

export interface FloaterSettings {
  lang: FloaterLang;
  textSize: "S" | "M" | "L";
  theme: "light" | "dark";
  openSize: "full" | "mid" | "pill";
  /** What the full-size button does: a floating window, or a column docked at the right. */
  fullMode: "float" | "dock";
  /** Open at Mid by itself on a breach or a due must-say. Off: the size only changes when the agent changes it. */
  autoOpen: boolean;
  soundOnBreach: boolean;
  showLearned: boolean;
}

export function SettingsPage(props: {
  value: FloaterSettings;
  onChange: <K extends keyof FloaterSettings>(key: K, v: FloaterSettings[K]) => void;
  kb: { name: string; sections: string[] };
}) {
  const v = props.value;
  const t = strings(v.lang);
  const set = props.onChange;
  return (
    <div className="fl-settings" data-testid="settings-page">
      <div className="fl-set-note">
        <span className="fl-dot fl-dot--accent" aria-hidden="true" />
        {t.settingsListening}
      </div>
      <div className="fl-set-scroll">
        <section className="fl-set-group" aria-labelledby="fl-set-window">
          <h3 id="fl-set-window" className="fl-section">{t.windowGroup}</h3>
          <div className="fl-set-card">
            <div className="fl-set-row">
              <span className="fl-set-text">
                <span className="fl-set-label">{t.position}</span>
                <span className="fl-set-sub">{t.positionNote}</span>
              </span>
              <Seg label={t.position} value={v.fullMode} testid="set-position" onChange={(x) => set("fullMode", x)}
                options={[{ value: "float", text: t.floater }, { value: "dock", text: t.dockRight }]} />
            </div>
            <div className="fl-set-row">
              <span className="fl-set-label">{t.opensAt}</span>
              <Seg label={t.opensAt} value={v.openSize} testid="set-open" onChange={(x) => set("openSize", x)}
                options={[{ value: "full", text: t.full }, { value: "mid", text: t.mid }, { value: "pill", text: t.pill }]} />
            </div>
            <div className="fl-set-row">
              <span className="fl-set-text">
                <span className="fl-set-label">{t.autoOpen}</span>
                <span className="fl-set-sub">{t.autoOpenNote}</span>
              </span>
              <Toggle label={t.autoOpen} checked={v.autoOpen} onChange={(x) => set("autoOpen", x)} testid="set-auto-open" />
            </div>
          </div>
        </section>

        <section className="fl-set-group" aria-labelledby="fl-set-display">
          <h3 id="fl-set-display" className="fl-section">{t.display}</h3>
          <div className="fl-set-card">
            <div className="fl-set-row">
              <span className="fl-set-label">{t.language}</span>
              <Seg label={t.language} value={v.lang} testid="set-lang" onChange={(x) => set("lang", x)}
                options={[{ value: "en", text: "English" }, { value: "hi", text: "हिंदी", lang: "hi" }]} />
            </div>
            <div className="fl-set-row">
              <span className="fl-set-label">{t.textSize}</span>
              <Seg label={t.textSize} value={v.textSize} testid="text-size" onChange={(x) => set("textSize", x)}
                options={[{ value: "S", text: v.lang === "hi" ? "छोटा" : "Small", preview: 11 }, { value: "M", text: v.lang === "hi" ? "मध्यम" : "Medium", preview: 13 }, { value: "L", text: v.lang === "hi" ? "बड़ा" : "Large", preview: 15 }]} />
            </div>
            <div className="fl-set-row">
              <span className="fl-set-label">{t.theme}</span>
              <Seg label={t.theme} value={v.theme} testid="set-theme" onChange={(x) => set("theme", x)}
                options={[{ value: "light", text: t.light }, { value: "dark", text: t.dark }]} />
            </div>
          </div>
        </section>


        <section className="fl-set-group" aria-labelledby="fl-set-prompts">
          <h3 id="fl-set-prompts" className="fl-section">{t.promptsGroup}</h3>
          <div className="fl-set-card">
            <div className="fl-set-row">
              <span className="fl-set-text">
                <span className="fl-set-label">{t.soundBreach}</span>
                <span className="fl-set-sub">{t.soundNote}</span>
              </span>
              <Toggle label={t.soundBreach} checked={v.soundOnBreach} onChange={(x) => set("soundOnBreach", x)} testid="set-sound" />
            </div>
            <div className="fl-set-row">
              <span className="fl-set-text">
                <span className="fl-set-label">{t.showLearned}</span>
                <span className="fl-set-sub">{t.showLearnedNote}</span>
              </span>
              <Toggle label={t.showLearned} checked={v.showLearned} onChange={(x) => set("showLearned", x)} testid="set-learned" />
            </div>
          </div>
        </section>

        <section className="fl-set-group" aria-labelledby="fl-set-kb">
          <h3 id="fl-set-kb" className="fl-section">{t.kb}</h3>
          <div className="fl-set-card fl-set-card--pad">
            <div className="fl-set-kb" data-testid="set-kb">
              <BookOpen size={15} aria-hidden="true" />
              <span lang="en">{props.kb.name}</span>
            </div>
            <ul className="fl-set-kb-sections" aria-label={t.kb}>
              {props.kb.sections.map((sec) => (
                <li key={sec} lang="en">{sec}</li>
              ))}
            </ul>
            <span className="fl-set-sub">{t.kbNote(props.kb.sections.length)}</span>
          </div>
        </section>
      </div>
      <div className="fl-foot">
        <span>{t.keysLine}</span>
        <span>{t.savedDevice}</span>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ Lead line */

export function LeadLine(props: { lead: Lead | null }) {
  if (!props.lead) return null;
  const l = props.lead;
  return (
    <div className="fl-lead" data-testid="lead-line">
      <User size={15} aria-hidden="true" />
      <span className="fl-lead-name">{l.name}</span>
      <span className="fl-lead-meta">
        {l.age} · {l.city} · {l.language} · {l.lead_id}
      </span>
    </div>
  );
}

/* ------------------------------------------------------------------ E prompt card */

const KIND_ICON: Record<string, typeof MessageSquareWarning> = {
  objection: MessageSquareWarning,
  compliance: ShieldAlert,
  next_question: HelpCircle,
  info: BookOpen,
  troubleshoot: Wrench,
  alert: AlertOctagon,
};

function checklistIdOf(prompt: ActivePrompt): string | null {
  const m = /^checklist:(C\d+)$/.exec(prompt.source ?? "");
  return m ? m[1] : null;
}

export function PromptCardE(props: {
  prompt: ActivePrompt;
  lang: FloaterLang;
  compact?: boolean;
  showLearned?: boolean;
  onAction: (id: string, action: PromptActionType) => void;
}) {
  const p = props.prompt;
  const t = strings(props.lang);
  const Icon = KIND_ICON[p.kind] ?? HelpCircle;
  const lines = bodyLines(p.body);

  if (p.kind === "compliance") {
    const id = checklistIdOf(p) ?? "";
    const text = stripSayNow(p.title);
    return (
      <article className="fl-card fl-card--due" aria-label={`${t.sayNow}: ${text}`} data-testid="prompt-card" data-prompt-id={p.prompt_id} data-prompt-kind={p.kind}>
        <div className="fl-due">
          <div className="fl-row-between">
            <span className="fl-label fl-label--due">
              {t.sayNow}
              {p.evidence_turn ? ` · ${p.evidence_turn}` : ""}
            </span>
            {id && (
              <span className="fl-pill-chip fl-pill-chip--due">
                <ShieldAlert size={13} aria-hidden="true" />
                {t.mustSay(id)}
              </span>
            )}
          </div>
          <p className="fl-due-text">{text}</p>
          {lines.length > 0 && lines.join(" ") !== text && <p className="fl-due-sub">{lines.join(" ")}</p>}
        </div>
        <div className="fl-actions">
          <span className="fl-hint">{t.ticksItself}</span>
          <button type="button" className="fl-btn fl-btn--ghost" onClick={() => props.onAction(p.prompt_id, "dismiss")} data-testid={`prompt-not-helpful-${p.prompt_id}`}>
            {t.skip}
            <kbd>N</kbd>
          </button>
        </div>
      </article>
    );
  }

  return (
    <article className={`fl-card fl-card--${p.kind}`} aria-label={p.title} data-testid="prompt-card" data-prompt-id={p.prompt_id} data-prompt-kind={p.kind}>
      <div className={`fl-head fl-head--${p.kind}`}>
        <h3>
          <Icon size={15} aria-hidden="true" />
          {p.title}
        </h3>
        {p.evidence_turn && <span className="fl-turn">{p.evidence_turn}</span>}
      </div>
      {p.learned_from && props.showLearned !== false && (
        <span className="fl-learned" data-testid="learned-badge">
          {t.learned(p.learned_from)}
        </span>
      )}
      <div className="fl-say">
        <span className="fl-label">{t.say}</span>
        {lines.map((line, i) => (
          <p key={i} className="fl-say-text">
            {line}
          </p>
        ))}
      </div>
      <div className="fl-actions">
        <button type="button" className="fl-btn fl-btn--primary" onClick={() => props.onAction(p.prompt_id, "use")} data-testid={`prompt-helpful-${p.prompt_id}`}>
          <Check size={14} strokeWidth={2.6} aria-hidden="true" />
          {t.used}
          <kbd>H</kbd>
        </button>
        <button type="button" className="fl-btn fl-btn--ghost" onClick={() => props.onAction(p.prompt_id, "dismiss")} data-testid={`prompt-not-helpful-${p.prompt_id}`}>
          {t.skip}
          <kbd>N</kbd>
        </button>
      </div>
    </article>
  );
}

/* ------------------------------------------------------------------ Queue row (Next / Then / Asked) */

export function QueueRow(props: { label: string; text: string; kind: string }) {
  const Icon = props.kind === "asked" ? Search : KIND_ICON[props.kind] ?? HelpCircle;
  return (
    <div className="fl-queue" data-testid="queue-row">
      <span className={`fl-queue-icon fl-queue-icon--${props.kind}`}>
        <Icon size={12} aria-hidden="true" />
      </span>
      <span className="fl-queue-label">{props.label}</span>
      <span className="fl-queue-text">{props.text}</span>
    </div>
  );
}

/* ------------------------------------------------------------------ Fill receipts (AF1) */

export interface FillReceipt {
  key: string;
  fieldId: string;
  label: string;
  /** The value as shown now (the agent's correction if there is one). */
  value: string;
  /** The value the AI filled, for comparing a correction. */
  aiValue: string;
  turn: string;
  words: string;
  inputType: "number" | "text" | "choice";
  choices?: { value: string; label: string }[];
}

/**
 * The latest two auto-fills, each with Fix. Keeping is automatic: a receipt leaves after a
 * moment; Fix opens the value in place and holds the receipt until it is saved or cancelled.
 */
export function FillReceipts(props: {
  receipts: FillReceipt[];
  editingKey: string | null;
  lang: FloaterLang;
  onFix: (key: string) => void;
  onSave: (r: FillReceipt, value: string) => void;
  onCancel: () => void;
  /** Section title; defaults to "Just filled". */
  title?: string;
  /** Timed receipts show a draining bar of this length; it pauses while pointed at or focused. */
  durationMs?: number;
  onPauseChange?: (paused: boolean) => void;
  testid?: string;
}) {
  const t = strings(props.lang);
  const [draft, setDraft] = React.useState("");
  const editing = props.receipts.find((r) => r.key === props.editingKey) ?? null;
  React.useEffect(() => {
    if (editing) setDraft(editing.value);
    // Only when a new receipt starts editing.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [editing?.key]);
  if (props.receipts.length === 0) return null;
  const timed = Boolean(props.durationMs);
  const onKey = (e: React.KeyboardEvent, r: FillReceipt) => {
    if (e.key === "Enter") {
      e.preventDefault();
      props.onSave(r, draft.trim());
    } else if (e.key === "Escape") {
      e.preventDefault();
      props.onCancel();
    }
  };
  return (
    <section
      className={`fl-fills${timed ? " fl-fills--timed" : " fl-fills--list"}`}
      aria-label={props.title ?? t.justFilled}
      aria-live={timed ? "polite" : undefined}
      data-testid={props.testid ?? "fill-receipts"}
      onMouseEnter={() => props.onPauseChange?.(true)}
      onMouseLeave={() => props.onPauseChange?.(false)}
      onFocus={() => props.onPauseChange?.(true)}
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget as Node | null)) props.onPauseChange?.(false);
      }}
    >
      <span className="fl-section">{props.title ?? t.justFilled}</span>
      <div className="fl-fills-card">
        {props.receipts.map((r) =>
          r.key === props.editingKey ? (
            <div key={r.key} className="fl-fill fl-fill--edit" data-testid="fill-receipt">
              <label className="fl-fill-label" htmlFor={`fl-fix-${r.key}`}>{r.label} · {r.turn}</label>
              {r.inputType === "choice" && r.choices ? (
                <select id={`fl-fix-${r.key}`} className="fl-fill-input" value={draft} onChange={(e) => setDraft(e.target.value)} onKeyDown={(e) => onKey(e, r)} autoFocus>
                  {r.choices.map((c) => (
                    <option key={c.value} value={c.value}>{c.label}</option>
                  ))}
                </select>
              ) : (
                <input
                  id={`fl-fix-${r.key}`}
                  className="fl-fill-input"
                  type={r.inputType === "number" ? "number" : "text"}
                  value={draft}
                  onChange={(e) => setDraft(e.target.value)}
                  onKeyDown={(e) => onKey(e, r)}
                  autoFocus
                  data-testid="fill-input"
                />
              )}
              {r.words && <q className="fl-fill-words">{r.words}</q>}
              <div className="fl-fill-acts">
                <button type="button" className="fl-btn fl-btn--primary" onClick={() => props.onSave(r, draft.trim())} data-testid="fill-save">{t.save}</button>
                <button type="button" className="fl-btn" onClick={props.onCancel}>{t.cancel}</button>
              </div>
            </div>
          ) : (
            <div key={r.key} className="fl-fill" data-testid={timed ? "fill-receipt" : "fill-row"}>
              <span className="fl-fill-label">{r.label}{r.turn ? ` · ${r.turn}` : ""}</span>
              <button type="button" className="fl-fill-fix" onClick={() => props.onFix(r.key)} aria-label={t.fixField(r.label)} data-testid="fill-fix">
                <Pencil size={12} aria-hidden="true" />
                {t.fix}
              </button>
              <span className="fl-fill-value">{r.value || "–"}</span>
              {r.words && <q className="fl-fill-words">{r.words}</q>}
              {timed && <span className="fl-fill-timer" style={{ animationDuration: `${props.durationMs}ms` }} aria-hidden="true" />}
            </div>
          )
        )}
      </div>
    </section>
  );
}

/* ------------------------------------------------------------------ Breach card (pinned, no dismiss) */

export function BreachCard(props: {
  checklist: Record<string, Tick>;
  activeAlert: ActivePrompt | null;
  promptHistory: PromptHistoryItem[];
  callEnded: boolean;
  lang: FloaterLang;
  /** One pinned strip instead of the full block, so live prompts stay usable after the alert expires. */
  compact?: boolean;
}) {
  const t = strings(props.lang);
  const breached = CHECKLIST_META.filter((m) => props.checklist[m.id]?.status === "breached");
  if (breached.length === 0 && !props.activeAlert) return null;

  if (props.compact && breached.length > 0) {
    const m = breached[0];
    const source = `checklist:${m.id}`;
    let guidance = "";
    for (let i = props.promptHistory.length - 1; i >= 0; i--) {
      const p = props.promptHistory[i].prompt;
      if (p.kind === "alert" && p.source === source) {
        guidance = p.body;
        break;
      }
    }
    const sayLine = bodyLines(guidance).find((l) => /^say:/i.test(l));
    return (
      <section className="fl-breach fl-breach--compact" role="alert" aria-label={t.breachPinned} data-testid="breach-banner">
        <span className="fl-pill-chip fl-pill-chip--breach">
          <AlertOctagon size={13} aria-hidden="true" />
          {breached.map((b) => b.id).join(", ")}
        </span>
        <p className="fl-breach-strip">
          {sayLine ? (
            <>
              <strong>{t.sayInstead}:</strong> “{sayText(sayLine)}”
            </>
          ) : (
            m.label
          )}
          <span className="fl-breach-strip-note"> {props.callEnded ? t.flaggedQa : t.breachNote}</span>
        </p>
      </section>
    );
  }

  const guidanceFor = (id: string): string | null => {
    const source = `checklist:${id}`;
    if (props.activeAlert?.source === source) return props.activeAlert.body;
    for (let i = props.promptHistory.length - 1; i >= 0; i--) {
      const p = props.promptHistory[i].prompt;
      if (p.kind === "alert" && p.source === source) return p.body;
    }
    return null;
  };
  const covered = props.activeAlert && breached.some((m) => props.activeAlert?.source === `checklist:${m.id}`);
  const standalone = props.activeAlert && !covered ? props.activeAlert : null;

  return (
    <section className="fl-breach" role="alert" aria-label={t.breachPinned} data-testid="breach-banner">
      {breached.map((m) => {
        const turn = props.checklist[m.id]?.evidence_turn;
        const lines = bodyLines(guidanceFor(m.id) ?? "");
        const sayLine = lines.find((l) => /^say:/i.test(l));
        const other = lines.filter((l) => l !== sayLine);
        return (
          <div key={m.id} className="fl-breach-item">
            <div className="fl-row-between">
              <span className="fl-label fl-label--breach">
                {t.sayInstead}
                {turn ? ` · ${turn}` : ""}
              </span>
              <span className="fl-pill-chip fl-pill-chip--breach">
                <AlertOctagon size={13} aria-hidden="true" />
                {t.breached(m.id)}
              </span>
            </div>
            {sayLine ? (
              <p className="fl-breach-text" data-testid="alert-banner">
                “{sayText(sayLine)}”
              </p>
            ) : (
              <p className="fl-breach-text">{m.label}</p>
            )}
            <p className="fl-breach-note">
              {other.length > 0 ? `${other.join(" ")} ` : ""}
              {props.callEnded ? t.flaggedQa : t.breachNote}
            </p>
          </div>
        );
      })}
      {standalone && (
        <div className="fl-breach-item" data-prompt-id={standalone.prompt_id}>
          <span className="fl-label fl-label--breach">{standalone.title}</span>
          <p className="fl-breach-text" data-testid="alert-banner">
            {bodyLines(standalone.body).join(" ")}
          </p>
        </div>
      )}
    </section>
  );
}

/* ------------------------------------------------------------------ KB answer */

export function AnswerCard(props: {
  answer: EvAskAnswer | null;
  pending: string | null;
  lang: FloaterLang;
  onRate: (r: "up" | "down") => void;
}) {
  const t = strings(props.lang);
  if (!props.answer && !props.pending) return null;
  if (!props.answer) {
    return (
      <article className="fl-card" data-testid="ask-answer">
        <div className="fl-say">
          <span className="fl-label">{t.answer}</span>
          <p className="fl-hint">{t.lookingUp}</p>
        </div>
        <QueueRow label={t.asked} text={props.pending ?? ""} kind="asked" />
      </article>
    );
  }
  const a = props.answer;
  return (
    <article className="fl-card" aria-label={t.answer} data-testid="ask-answer">
      <div className="fl-say">
        <div className="fl-row-between">
          <span className="fl-label">{t.answer}</span>
          <span className="fl-kb-chip" data-testid="ask-source">
            {a.source ? `KB · ${a.source}` : t.notInKb}
          </span>
        </div>
        <p className="fl-say-text">{a.answer}</p>
        {a.quote && <p className="fl-quote">“{a.quote}”</p>}
        <div className="fl-rate">
          <button type="button" className="fl-icon-btn" aria-label={t.rateUp} title={t.rateUp} onClick={() => props.onRate("up")}>
            <ThumbsUp size={13} aria-hidden="true" />
          </button>
          <button type="button" className="fl-icon-btn" aria-label={t.rateDown} title={t.rateDown} onClick={() => props.onRate("down")}>
            <ThumbsDown size={13} aria-hidden="true" />
          </button>
        </div>
      </div>
      <QueueRow label={t.asked} text={a.question} kind="asked" />
    </article>
  );
}

/* ------------------------------------------------------------------ Listening / waiting line */

export function ListeningLine(props: { text: string }) {
  return (
    <div className="fl-listening" data-testid="prompts-empty">
      <AudioLines size={16} aria-hidden="true" />
      <span>{props.text}</span>
    </div>
  );
}

/* ------------------------------------------------------------------ Ask input */

export const AskInput = React.forwardRef<
  HTMLInputElement,
  {
    lang: FloaterLang;
    disabled?: boolean;
    onAsk: (q: string) => void;
    /** Voice ask is listening: the caller mutes the call mic meanwhile, so the customer never hears the question. */
    onVoiceListening?: (on: boolean) => void;
  }
>(function AskInput(props, ref) {
  const t = strings(props.lang);
  const [q, setQ] = React.useState("");
  const voice = useVoiceAsk({ lang: props.lang, onQuestion: props.onAsk, onListeningChange: props.onVoiceListening });
  const micLabel = voice.listening ? t.voiceAskStop : t.voiceAsk;
  return (
    <>
      <form
        className={`fl-ask${voice.listening ? " fl-ask--listening" : ""}`}
        onSubmit={(e) => {
          e.preventDefault();
          const v = q.trim();
          if (!v) return;
          props.onAsk(v);
          setQ("");
        }}
      >
        <Search size={15} aria-hidden="true" />
        <input
          ref={ref}
          value={voice.listening ? voice.partial : q}
          onChange={(e) => setQ(e.target.value)}
          placeholder={voice.listening ? t.voiceListening : t.ask}
          aria-label={t.ask}
          disabled={props.disabled}
          readOnly={voice.listening}
          data-testid="ask-input"
        />
        {voice.supported && (
          <button
            type="button"
            className="fl-ask-mic"
            onClick={voice.toggle}
            disabled={props.disabled}
            aria-pressed={voice.listening}
            aria-label={micLabel}
            title={micLabel}
            data-testid="ask-mic"
          >
            {voice.listening ? <Square size={13} aria-hidden="true" /> : <Mic size={15} aria-hidden="true" />}
          </button>
        )}
        <kbd aria-hidden="true">/</kbd>
      </form>
      {voice.error && (
        <p className="fl-ask-error" role="alert" data-testid="ask-mic-error">
          {voice.error}
        </p>
      )}
    </>
  );
});

/* ------------------------------------------------------------------ Pill and edge tab */

export function PillBar(props: {
  clock: string;
  stageText: string;
  fill: number | null;
  chip: { text: string; tone: "objection" | "due" | "breach" | "kb" | "quiet" };
  breach: boolean;
  lang: FloaterLang;
  onSize: (s: FloaterSize) => void;
  dragHandlers: React.HTMLAttributes<HTMLDivElement>;
}) {
  const t = strings(props.lang);
  return (
    <div className={`fl-pill${props.breach ? " fl-pill--breach" : ""}`} role="toolbar" aria-label={`${t.region}: ${props.chip.text}`} data-testid="floater-pill" {...props.dragHandlers}>
      <div className="fl-pill-drag">
        <GripVertical size={14} aria-hidden="true" className="fl-grip" />
        <WiserMark size={18} className="fl-brand-mark" />
        {!props.breach && <span className="fl-pill-stage">{props.clock}</span>}
      </div>
      <span className={`fl-pill-chip fl-pill-chip--${props.chip.tone}`} title={props.chip.text}>{props.chip.text}</span>
      {props.breach ? (
        <button type="button" className="fl-ctl fl-ctl--open" aria-label={t.openMid} title={t.openMid} onClick={() => props.onSize("mid")}>
          <Copy size={14} aria-hidden="true" />
        </button>
      ) : (
        <>
          <button type="button" className="fl-ctl fl-ctl--solid" aria-label={t.sizeMid} title={t.sizeMid} onClick={() => props.onSize("mid")} data-testid="size-mid">
            <Copy size={14} aria-hidden="true" />
          </button>
          <button type="button" className="fl-ctl fl-ctl--solid" aria-label={t.sizeFull} title={t.sizeFull} onClick={() => props.onSize("full")} data-testid="size-full">
            <Square size={14} aria-hidden="true" />
          </button>
          <button type="button" className="fl-ctl" aria-label={t.close} title={t.close} onClick={() => props.onSize("closed")} data-testid="size-close">
            <X size={14} aria-hidden="true" />
          </button>
        </>
      )}
    </div>
  );
}

export function EdgeTab(props: { count: number; lang: FloaterLang; onOpen: () => void }) {
  const t = strings(props.lang);
  return (
    <button type="button" className="fl-edge" aria-label={t.reopen(props.count)} title={t.closedHint} onClick={props.onOpen} data-testid="floater-edge-tab">
      <span className="fl-dot" aria-hidden="true" />
      <WiserMark size={20} className="fl-brand-mark" />
      <span className="fl-edge-text">Wiser</span>
      {props.count > 0 && <span className="fl-edge-count">{props.count}</span>}
    </button>
  );
}

export type { S as FloaterStrings };
