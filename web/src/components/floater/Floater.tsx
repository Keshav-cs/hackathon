"use client";

import React from "react";
import { CheckCircle2 } from "lucide-react";
import { ActivePrompt, CallUiState } from "@/lib/callReducer";
import { FeedbackRating, PromptActionType, WRAPUP_FIELD_SPECS, WrapupFieldSpec } from "@/lib/contracts";
import {
  FloaterLang,
  FloaterSize,
  formatClock,
  KB_INFO,
  stageLong,
  correctedBreaches,
  stageProgress,
  strings,
} from "@/lib/floater";
import { TranscriptStrip } from "../TranscriptStrip";
import { WrapupReview } from "../WrapupReview";
import { PromptFeedback } from "../PromptFeedback";
import { ImpactPanel } from "../ImpactPanel";
import { QaHandoffCard } from "../QaHandoffCard";
import { KbSuggestions } from "../KbSuggestions";
import {
  AnswerCard,
  AskInput,
  BreachCard,
  ComplianceList,
  EdgeTab,
  FillReceipt,
  FillReceipts,
  FloaterSettings,
  LeadLine,
  ListeningLine,
  PillBar,
  PromptCardE,
  QueueRow,
  SettingsPage,
  StageRings,
  WindowBar,
} from "./parts";

export type TextSize = "S" | "M" | "L";
export type ThemeMode = "dark" | "light";

interface FloaterProps {
  state: CallUiState;
  /** The AI's own field values (before agent corrections), to spot new fills. */
  aiFields: Record<string, unknown>;
  /** Agent corrections by field id ("" = emptied); set one, or null to go back to the AI value. */
  corrections: Record<string, string>;
  onCorrect: (id: string, value: string | null) => void;
  visiblePrompts: ActivePrompt[];
  elapsedMs: number;
  theme: ThemeMode;
  textSize: TextSize;
  isFakeMode: boolean;
  /** Docked: the full prompter sits beside the CRM as a fixed column instead of floating. */
  docked: boolean;
  onDockChange: (docked: boolean) => void;
  onThemeChange: (mode: ThemeMode) => void;
  onTextSizeChange: (s: TextSize) => void;
  onPromptAction: (promptId: string, action: PromptActionType) => void;
  onAsk: (question: string) => void;
  /** Voice ask is listening (the agent screen mutes the call mic meanwhile). */
  onVoiceAskListening?: (on: boolean) => void;
  onRateAskAnswer: (rating: FeedbackRating) => void;
  onSaveWrapup: (payload: {
    fields: Record<string, unknown>;
    disposition: string;
    consent: { recording: boolean; data: boolean };
  }) => void;
  onRatePrompt: (promptId: string, rating: FeedbackRating) => void;
  onFinishFeedback: () => void;
  onReviewAgain: () => void;
  onApproveKb: (suggestionId: string) => void;
}

const EDGE = 12;
/** A fill receipt stays this long (paused while pointed at), or until two newer fills push it out. */
const RECEIPT_MS = 8000;
const MAX_RECEIPTS = 2;

function fieldText(spec: WrapupFieldSpec, raw: string): string {
  if (!raw) return "";
  if (spec.type === "choice") return spec.choices?.find((c) => c.value === raw)?.label ?? raw;
  if (spec.type === "number" && spec.unit?.startsWith("Rs")) {
    const n = Number(raw);
    return Number.isFinite(n) ? `Rs ${n.toLocaleString("en-IN")}` : raw;
  }
  return raw;
}
const TOP_MIN = 60; // below the CRM header, so its controls stay reachable

/**
 * The floating prompter (design "E · Say / Why"): Full, Mid, Pill and Closed sizes,
 * draggable, anchored to the top-right. A breach or a due must-say reopens it at Mid,
 * so closing or shrinking it never hides compliance (PRODUCT.md, Operating Context).
 */
/** RTA keeps its own theme, separate from the CRM's: the wrapper scopes the --fl-* tokens. */
export function Floater(props: FloaterProps) {
  return (
    <div data-theme={props.theme} style={{ display: "contents" }}>
      <FloaterInner {...props} />
    </div>
  );
}

function FloaterInner(props: FloaterProps) {
  const { state, visiblePrompts, docked, onDockChange } = props;
  const [size, setSizeRaw] = React.useState<FloaterSize>("full");
  // Only the agent changes the size. Full means docked at the right (the default) or floating, per Settings.
  const [fullMode, setFullMode] = React.useState<"float" | "dock">("dock");
  const [autoOpen, setAutoOpen] = React.useState(false);
  const setSize = setSizeRaw;
  const wantDocked = size === "full" && fullMode === "dock";
  React.useEffect(() => {
    if (wantDocked !== docked) onDockChange(wantDocked);
  }, [wantDocked, docked, onDockChange]);
  const [lang, setLang] = React.useState<FloaterLang>("en");
  const [view, setView] = React.useState<"call" | "settings">("call");
  const [openSize, setOpenSize] = React.useState<"full" | "mid" | "pill">("full");
  const [soundOnBreach, setSoundOnBreach] = React.useState(false);
  const [showLearned, setShowLearned] = React.useState(true);
  const [pos, setPos] = React.useState({ right: 16, top: 64 });
  const [transcriptOpen, setTranscriptOpen] = React.useState(false);
  const askRef = React.useRef<HTMLInputElement | null>(null);
  const rootRef = React.useRef<HTMLElement | null>(null);

  // Remembered per agent on this device. Storage can be unavailable; defaults then apply.
  const loadedRef = React.useRef(false);
  React.useEffect(() => {
    try {
      const l = window.localStorage.getItem("rta-lang");
      if (l === "en" || l === "hi") setLang(l);
      const o = window.localStorage.getItem("rta-open-size-v2");
      if (o === "full" || o === "mid" || o === "pill") {
        setOpenSize(o);
        setSizeRaw(o);
      }
      setSoundOnBreach(window.localStorage.getItem("rta-sound-breach") === "1");
      const fm = window.localStorage.getItem("rta-full-mode-v2");
      if (fm === "dock" || fm === "float") setFullMode(fm);
      setAutoOpen(window.localStorage.getItem("rta-auto-open") === "1");
      setShowLearned(window.localStorage.getItem("rta-show-learned") !== "0");
    } catch {
      /* defaults */
    }
  }, []);
  React.useEffect(() => {
    // Skip the first run: it happens before the stored values above are applied.
    if (!loadedRef.current) {
      loadedRef.current = true;
      return;
    }
    try {
      window.localStorage.setItem("rta-lang", lang);
      window.localStorage.setItem("rta-open-size-v2", openSize);
      window.localStorage.setItem("rta-sound-breach", soundOnBreach ? "1" : "0");
      window.localStorage.setItem("rta-show-learned", showLearned ? "1" : "0");
      window.localStorage.setItem("rta-full-mode-v2", fullMode);
      window.localStorage.setItem("rta-auto-open", autoOpen ? "1" : "0");
    } catch {
      /* ignore */
    }
  }, [lang, openSize, soundOnBreach, showLearned, fullMode, autoOpen]);

  const settings: FloaterSettings = {
    lang,
    textSize: props.textSize,
    theme: props.theme,
    openSize,
    fullMode,
    autoOpen,
    soundOnBreach,
    showLearned,
  };
  const changeSetting = <K extends keyof FloaterSettings>(key: K, v: FloaterSettings[K]) => {
    switch (key) {
      case "lang": setLang(v as FloaterLang); break;
      case "textSize": props.onTextSizeChange(v as TextSize); break;
      case "theme": props.onThemeChange(v as ThemeMode); break;
      case "openSize": setOpenSize(v as "full" | "mid" | "pill"); break;
      case "fullMode": setFullMode(v as "float" | "dock"); break;
      case "autoOpen": setAutoOpen(Boolean(v)); break;
      case "soundOnBreach": setSoundOnBreach(Boolean(v)); break;
      case "showLearned": setShowLearned(Boolean(v)); break;
    }
  };

  const t = strings(lang);
  const ended = state.callStatus === "ended";
  // Past the wrap-up step (saved, or on to the review): the Wrap stage is done too.
  const wrapupSaved = ended && state.postCallPhase !== "wrapup";
  // A breach the agent has corrected on the call leaves the prompter (the checklist keeps it for QA).
  const breachTurnRef = React.useRef<Record<string, string>>({});
  for (const tick of Object.values(state.checklist)) {
    if (tick?.status === "breached" && tick.evidence_turn && !breachTurnRef.current[tick.id]) breachTurnRef.current[tick.id] = tick.evidence_turn;
    if (tick && tick.status !== "breached" && breachTurnRef.current[tick.id]) delete breachTurnRef.current[tick.id];
  }
  const corrected = React.useMemo(() => {
    // The alert prompt keeps the turn the breach happened at; prefer it, so a reload mid-call still knows.
    const fromAlerts: Record<string, string> = {};
    for (const h of state.promptHistory) {
      const id = h.prompt.kind === "alert" ? /^checklist:(C\d+)$/.exec(h.prompt.source ?? "")?.[1] : undefined;
      if (id && h.prompt.evidence_turn && !fromAlerts[id]) fromAlerts[id] = h.prompt.evidence_turn;
    }
    const turns: Record<string, string> = { ...breachTurnRef.current, ...fromAlerts };
    return correctedBreaches(state.checklist, state.transcript, turns);
  }, [state.checklist, state.transcript, state.promptHistory]);
  const liveChecklist = React.useMemo(() => {
    if (Object.keys(corrected).length === 0) return state.checklist;
    const next = { ...state.checklist };
    for (const id of Object.keys(corrected)) next[id] = { ...next[id], status: "done" };
    return next;
  }, [state.checklist, corrected]);
  const [justCorrected, setJustCorrected] = React.useState<{ id: string; turn: string } | null>(null);
  const seenCorrectedRef = React.useRef<Record<string, string>>({});
  React.useEffect(() => {
    const fresh = Object.entries(corrected).find(([id]) => !seenCorrectedRef.current[id]);
    seenCorrectedRef.current = corrected;
    if (fresh) setJustCorrected({ id: fresh[0], turn: fresh[1] });
  }, [corrected]);
  React.useEffect(() => {
    if (!justCorrected) return;
    const tm = window.setTimeout(() => setJustCorrected(null), 5000);
    return () => window.clearTimeout(tm);
  }, [justCorrected]);
  const rawAlert = ended ? null : visiblePrompts.find((p) => p.kind === "alert") ?? null;
  const alert = rawAlert && corrected[/C\d+/.exec(rawAlert.source ?? "")?.[0] ?? ""] ? null : rawAlert;
  const breachedIds = Object.values(liveChecklist)
    .filter((tick) => tick?.status === "breached")
    .map((tick) => tick.id);
  const hasBreach = breachedIds.length > 0 || Boolean(alert);
  const cards = visiblePrompts.filter((p) => p.kind !== "alert");
  const top = ended ? null : cards[0] ?? null;
  const second = ended ? null : cards[1] ?? null;
  const fill = state.stageReached ? stageProgress(state.stage, state.checklist, state.fields) : null;
  const clock = formatClock(props.elapsedMs);
  const dueCompliance = cards.find((p) => p.kind === "compliance") ?? null;

  /* ------------------------------------------------ Fill receipts (AF1): auto-kept, Fix to correct */
  type LiveReceipt = FillReceipt & { until: number };
  const [receipts, setReceipts] = React.useState<LiveReceipt[]>([]);
  const [fixKey, setFixKey] = React.useState<string | null>(null);
  const fixKeyRef = React.useRef<string | null>(null);
  fixKeyRef.current = fixKey;
  const prevAiRef = React.useRef<Record<string, string>>({});
  const pausedRef = React.useRef(false);
  // Fills that land while the agent is pointing at the receipts wait here, so nothing moves under the cursor.
  const pendingRef = React.useRef<LiveReceipt[]>([]);
  const pushReceipts = React.useCallback((added: LiveReceipt[]) => {
    setReceipts((rs) => {
      const all = [...rs.filter((r) => !added.some((a) => a.fieldId === r.fieldId) || r.key === fixKeyRef.current), ...added];
      // Latest two, but a receipt being fixed is never pushed out.
      const editing = all.find((r) => r.key === fixKeyRef.current);
      const rest = all.filter((r) => r !== editing).slice(-(editing ? MAX_RECEIPTS - 1 : MAX_RECEIPTS));
      return editing ? [editing, ...rest] : rest;
    });
  }, []);
  const transcriptRef = React.useRef(state.transcript);
  transcriptRef.current = state.transcript;
  React.useEffect(() => {
    const prev = prevAiRef.current;
    const next: Record<string, string> = {};
    const added: LiveReceipt[] = [];
    const now = Date.now();
    for (const spec of WRAPUP_FIELD_SPECS) {
      const raw = props.aiFields[spec.id];
      const v = raw === undefined || raw === null ? "" : String(raw);
      next[spec.id] = v;
      const src = state.fieldSources[spec.id] ?? [];
      if (!v || v === (prev[spec.id] ?? "") || src.length === 0) continue;
      const turn = src[src.length - 1];
      added.push({
        key: `${spec.id}:${v}:${now}`,
        fieldId: spec.id,
        label: spec.label,
        value: v,
        aiValue: v,
        turn,
        words: transcriptRef.current.find((tt) => tt.turn_id === turn)?.text ?? "",
        inputType: spec.type === "choice" ? "choice" : spec.type === "number" ? "number" : "text",
        choices: spec.choices,
        until: now + RECEIPT_MS,
      });
    }
    prevAiRef.current = next;
    if (Object.values(next).every((v) => !v)) {
      setReceipts([]);
      setFixKey(null);
      pendingRef.current = [];
      pausedRef.current = false;
      return;
    }
    if (added.length === 0) return;
    if (pausedRef.current) {
      pendingRef.current = [...pendingRef.current.filter((p) => !added.some((a) => a.fieldId === p.fieldId)), ...added];
      return;
    }
    pushReceipts(added);
  }, [props.aiFields, state.fieldSources, pushReceipts]);
  const setPaused = React.useCallback(
    (p: boolean) => {
      pausedRef.current = p;
      if (!p && pendingRef.current.length > 0) {
        const now = Date.now();
        const flush = pendingRef.current.map((r) => ({ ...r, until: now + RECEIPT_MS }));
        pendingRef.current = [];
        pushReceipts(flush);
      }
    },
    [pushReceipts]
  );
  // While the agent points at or tabs into the receipts, their clock stops.
  React.useEffect(() => {
    if (receipts.length === 0) return;
    let last = Date.now();
    const id = window.setInterval(() => {
      const now = Date.now();
      const dt = now - last;
      last = now;
      setReceipts((rs) => {
        if (pausedRef.current) return rs.map((r) => ({ ...r, until: r.until + dt }));
        const keep = rs.filter((r) => r.key === fixKeyRef.current || r.until > now);
        return keep.length === rs.length ? rs : keep;
      });
    }, 200);
    return () => window.clearInterval(id);
  }, [receipts.length]);
  const [reviewOpen, setReviewOpen] = React.useState(false);
  const shownReceipts: FillReceipt[] = receipts.map((r) => {
    const spec = WRAPUP_FIELD_SPECS.find((sp) => sp.id === r.fieldId)!;
    const current = props.corrections[r.fieldId] ?? r.aiValue;
    return { ...r, label: `${spec.label}`, value: r.key === fixKey ? current : fieldText(spec, current) };
  });
  const closeReceipt = (key: string) => {
    setFixKey(null);
    setReceipts((rs) => rs.filter((r) => r.key !== key));
    setPaused(false);
  };
  // Every field the AI filled this call, fixable at any time (receipts leaving is never "too late").
  const allFilled: FillReceipt[] = WRAPUP_FIELD_SPECS.flatMap((spec) => {
    const raw = props.aiFields[spec.id];
    const ai = raw === undefined || raw === null ? "" : String(raw);
    const src = state.fieldSources[spec.id] ?? [];
    if (!ai || src.length === 0) return [];
    const key = `all:${spec.id}`;
    const current = props.corrections[spec.id] ?? ai;
    return [{
      key,
      fieldId: spec.id,
      label: spec.label,
      value: key === fixKey ? current : fieldText(spec, current) + (props.corrections[spec.id] !== undefined ? " · fixed" : ""),
      aiValue: ai,
      turn: "",
      words: "",
      inputType: spec.type === "choice" ? "choice" : spec.type === "number" ? "number" : "text",
      choices: spec.choices,
    }];
  });
  const fixNewest = React.useCallback(() => {
    const newest = receipts[receipts.length - 1];
    if (!newest) return false;
    setFixKey(newest.key);
    setSizeRaw((sz) => (sz === "pill" || sz === "closed" ? "mid" : sz));
    return true;
  }, [receipts]);
  React.useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "f" && e.key !== "F") return;
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      const el = e.target as HTMLElement | null;
      if (el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT" || el.isContentEditable)) return;
      if (fixNewest()) e.preventDefault();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [fixNewest]);
  const receiptsView = (
    <>
      {shownReceipts.length > 0 && (
        <FillReceipts
          receipts={shownReceipts}
          editingKey={fixKey}
          lang={lang}
          durationMs={RECEIPT_MS}
          onPauseChange={(p) => setPaused(p || Boolean(fixKeyRef.current))}
          onFix={(key) => {
            setFixKey(key);
            setSizeRaw((sz) => (sz === "pill" || sz === "closed" ? "mid" : sz));
          }}
          onSave={(r, value) => {
            props.onCorrect(r.fieldId, value === r.aiValue ? null : value);
            closeReceipt(r.key);
          }}
          onCancel={() => fixKey && closeReceipt(fixKey)}
        />
      )}
      {allFilled.length > 0 && (
        <div className="fl-recall">
          <span>
            {t.filledThisCall} · <strong>{allFilled.length}</strong>
            <span className="fl-recall-hint"> · {t.fixKeyHint}</span>
          </span>
          <button type="button" className="fl-small-btn" aria-expanded={reviewOpen} onClick={() => setReviewOpen((o) => !o)} data-testid="fill-review">
            {reviewOpen ? t.hideReview : t.review}
          </button>
        </div>
      )}
      {reviewOpen && allFilled.length > 0 && (
        <FillReceipts
          receipts={allFilled}
          editingKey={fixKey}
          lang={lang}
          title={t.filledThisCall}
          testid="fill-review-list"
          onFix={(key) => setFixKey(key)}
          onSave={(r, value) => {
            props.onCorrect(r.fieldId, value === r.aiValue ? null : value);
            setFixKey(null);
          }}
          onCancel={() => setFixKey(null)}
        />
      )}
    </>
  );

  // Reopen at Mid when a breach or a due must-say arrives while the floater is a pill or closed.
  const seenRef = React.useRef({ breach: false, compliance: null as string | null });
  React.useEffect(() => {
    const newBreach = hasBreach && !seenRef.current.breach;
    const newCompliance = dueCompliance && dueCompliance.prompt_id !== seenRef.current.compliance;
    seenRef.current = { breach: hasBreach, compliance: dueCompliance?.prompt_id ?? null };
    if (newBreach || newCompliance) setView("call");
    if (newBreach && soundOnBreach) playBreachTone();
    if (autoOpen && (newBreach || newCompliance) && (size === "pill" || size === "closed")) setSizeRaw("mid");
  }, [hasBreach, dueCompliance, size, soundOnBreach, autoOpen]);

  // "/" opens the floater if needed and focuses Ask; "," opens or closes settings.
  React.useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.key !== "/" && e.key !== ",") || e.ctrlKey || e.metaKey || e.altKey) return;
      const el = e.target as HTMLElement | null;
      if (el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT" || el.isContentEditable)) return;
      e.preventDefault();
      setSizeRaw((s) => (s === "pill" || s === "closed" ? "mid" : s));
      if (e.key === ",") {
        setView((v) => (v === "settings" ? "call" : "settings"));
        return;
      }
      setView("call");
      window.setTimeout(() => askRef.current?.focus(), 0);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  // Drag by anywhere on the window bar (or the pill) that is not a control. Anchored to the right edge, so resizing keeps it in place.
  const dragRef = React.useRef<{ id: number; x: number; y: number; right: number; top: number } | null>(null);
  const clamp = React.useCallback((right: number, top: number) => {
    const w = rootRef.current?.offsetWidth ?? 440;
    const h = rootRef.current?.offsetHeight ?? 200;
    return {
      right: Math.max(EDGE, Math.min(right, window.innerWidth - w - EDGE)),
      top: Math.max(TOP_MIN, Math.min(top, window.innerHeight - h - EDGE)),
    };
  }, []);
  React.useEffect(() => {
    const onResize = () => setPos((p) => clamp(p.right, p.top));
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, [clamp]);
  React.useEffect(() => {
    setPos((p) => clamp(p.right, p.top));
  }, [size, clamp]);
  const dragHandlers: React.HTMLAttributes<HTMLDivElement> = {
    onPointerDown: (e) => {
      // The whole bar or pill drags; a press on a control (button, link, field) is a click, not a drag.
      if (docked || (e.target as HTMLElement).closest("button, a, input, select, textarea, label, [role='switch']")) return;
      e.currentTarget.setPointerCapture(e.pointerId);
      dragRef.current = { id: e.pointerId, x: e.clientX, y: e.clientY, right: pos.right, top: pos.top };
    },
    onPointerMove: (e) => {
      const d = dragRef.current;
      if (!d || d.id !== e.pointerId) return;
      setPos(clamp(d.right - (e.clientX - d.x), d.top + (e.clientY - d.y)));
    },
    onPointerUp: (e) => {
      if (dragRef.current?.id === e.pointerId) dragRef.current = null;
    },
    onPointerCancel: () => {
      dragRef.current = null;
    },
  };

  /* -------------------------------------------------------------- Closed */
  if (size === "closed" && !docked) {
    return <EdgeTab count={cards.length + (hasBreach ? 1 : 0)} lang={lang} onOpen={() => setSize("mid")} />;
  }

  /* -------------------------------------------------------------- Pill */
  if (size === "pill" && !docked) {
    const firstBreach = breachedIds[0] ?? "C5";
    const chip = hasBreach
      ? { text: t.pillBreach(firstBreach), tone: "breach" as const }
      : top?.kind === "compliance"
        ? { text: t.pillSayNow(/C\d+/.exec(top.source ?? "")?.[0] ?? ""), tone: "due" as const }
        : shownReceipts.length > 0
          ? { text: `${shownReceipts[shownReceipts.length - 1].label}: ${shownReceipts[shownReceipts.length - 1].value}`, tone: "kb" as const }
        : top
          ? { text: `${t.kind[top.kind] ?? top.kind} · ${t.pillPrompts(cards.length)}`, tone: top.kind === "objection" ? ("objection" as const) : ("kb" as const) }
          : state.latestAskAnswer
            ? { text: `${t.pillKb}${state.latestAskAnswer.source ? ` · ${state.latestAskAnswer.source}` : ""}`, tone: "kb" as const }
            : { text: t.pillListening, tone: "quiet" as const };
    return (
      <div ref={(el) => { rootRef.current = el; }} className="fl-root fl-root--pill" style={{ right: pos.right, top: pos.top }} data-testid="floating-prompt-card">
        <PillBar
          clock={clock}
          stageText={stageLong(state.stage, lang)}
          fill={fill}
          chip={chip}
          breach={hasBreach}
          lang={lang}
          onSize={setSize}
          dragHandlers={dragHandlers}
        />
      </div>
    );
  }

  /* -------------------------------------------------------------- Mid and Full */
  const full = docked || size === "full";
  const breachCompact = !alert; // full block while the gateway's alert is live, then a pinned strip

  const liveArea = ended ? null : (
    <div className="fl-live" data-testid="prompts-section">
      {justCorrected && !hasBreach && (
        <div className="fl-corrected" role="status" data-testid="breach-corrected">
          <CheckCircle2 size={15} aria-hidden="true" />
          {t.breachCorrected(justCorrected.id, justCorrected.turn)}
        </div>
      )}
      {hasBreach && (
        <div data-testid="pinned-alert-wrap">
          <BreachCard
            checklist={liveChecklist}
            activeAlert={alert}
            promptHistory={state.promptHistory}
            callEnded={ended}
            lang={lang}
            compact={breachCompact}
          />
        </div>
      )}
      {top ? (
        <>
          {full && (
            <div className="fl-row-between fl-live-head">
              <span className="fl-section">{t.livePrompt}</span>
              <span className="fl-section-meta">
                {t.of(1, Math.min(2, cards.length))} · {top.kind === "compliance" ? t.keyN : t.keysHN}
              </span>
            </div>
          )}
          {!(alert && !full) && (
            <PromptCardE prompt={top} lang={lang} showLearned={showLearned} onAction={props.onPromptAction} />
          )}
          {alert && !full && <QueueRow label={t.then} text={top.title} kind={top.kind} />}
          {second && !(alert && !full) && <QueueRow label={t.next} text={second.title} kind={second.kind} />}
        </>
      ) : (
        !alert && (
          <>
            {!state.latestAskAnswer && !state.pendingAskQuestion && (
              <ListeningLine text={state.callStatus === "waiting" ? t.waiting : t.listening} />
            )}
          </>
        )
      )}
      {receiptsView}
      {(full || !top) && !alert && (
        <AnswerCard answer={state.latestAskAnswer} pending={state.pendingAskQuestion} lang={lang} onRate={props.onRateAskAnswer} />
      )}
    </div>
  );

  const postCall = ended && (
    <div className="fl-postcall">
      {hasBreach && (
        <BreachCard checklist={state.checklist} activeAlert={null} promptHistory={state.promptHistory} callEnded lang={lang} compact />
      )}
      {state.postCallPhase === "wrapup" && (
        <WrapupReview
          wrapup={state.wrapup}
          liveFields={state.fields}
          lead={state.lead}
          saving={state.wrapupSaving}
          saveError={state.wrapupSaveError}
          onSaveWrapup={props.onSaveWrapup}
        />
      )}
      <KbSuggestions suggestions={state.kbSuggestions} approved={state.kbApproved} onApprove={props.onApproveKb} />
      {state.postCallPhase !== "wrapup" && (
        <QaHandoffCard callId={state.savedCallId} qa={state.qaOutcome} result={state.qaResult} mock={props.isFakeMode} />
      )}
      {state.postCallPhase !== "wrapup" && <ImpactPanel state={state} />}
      {state.postCallPhase === "feedback" && (
        <PromptFeedback promptHistory={state.promptHistory} onRatePrompt={props.onRatePrompt} onFinish={props.onFinishFeedback} />
      )}
      {state.postCallPhase === "done" && (
        <section className="postcall-card" data-testid="postcall-done">
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <CheckCircle2 size={18} style={{ color: "var(--success)" }} aria-hidden="true" />
            <h2 className="postcall-title">Call wrap-up and QA handoff complete</h2>
          </div>
          <button type="button" className="dialer-btn" onClick={props.onReviewAgain} style={{ width: "fit-content" }}>
            View prompt feedback
          </button>
        </section>
      )}
    </div>
  );

  const lastFinal = [...state.transcript].reverse().find((turn) => turn.final) ?? null;
  const latencyText = state.latency ? t.promptsIn((state.latency.total_ms / 1000).toFixed(1)) : t.promptsWaiting;

  return (
    <section
      ref={(el) => { rootRef.current = el; }}
      className={`fl-root fl-win ${docked ? "fl-win--full fl-win--docked" : `fl-win--${size}`}${hasBreach && !ended ? " fl-win--breach" : ""}`}
      style={docked ? undefined : { right: pos.right, top: pos.top }}
      aria-label={t.region}
      lang={lang}
      data-testid="floating-prompt-card"
    >
      <WindowBar
        clock={clock}
        lang={lang}
        size={docked ? "full" : size}
        docked={docked}
        settingsOpen={view === "settings"}
        onSettings={() => setView((v) => (v === "settings" ? "call" : "settings"))}
        onSize={(s) => {
          setView("call");
          setSize(s);
        }}
        dragHandlers={docked ? {} : dragHandlers}
        fullLabel={fullMode === "dock" ? t.sizeFullDock : undefined}
        fullDocks={fullMode === "dock"}
      />

      {view === "settings" ? (
        <SettingsPage value={settings} onChange={changeSetting} kb={KB_INFO} />
      ) : full ? (
        <>
          <div className="fl-stage">
            <StageRings stage={state.stage} reached={state.stageReached} fill={fill} breach={hasBreach && !ended} lang={lang} complete={wrapupSaved} />
          </div>
          <LeadLine lead={state.lead} />
          <div className="fl-body" data-testid="prompter-panel">
            {ended ? postCall : (
              <>
                {liveArea}
                <ComplianceList checklist={state.checklist} corrected={corrected} lang={lang} />
              </>
            )}
          </div>
          {transcriptOpen && (
            <div className="fl-transcript">
              <TranscriptStrip turns={state.transcript} callStatus={state.callStatus} />
            </div>
          )}
          <div className="fl-tline">
            {lastFinal ? (
              <>
                <span className={`fl-who fl-who--${lastFinal.speaker}`}>{lastFinal.speaker === "agent" ? (lang === "hi" ? "एजेंट" : "AGENT") : lang === "hi" ? "ग्राहक" : "CUST"}</span>
                <span className="fl-tline-text">{lastFinal.text}</span>
              </>
            ) : (
              <span className="fl-tline-text fl-muted">{t.noSpeech}</span>
            )}
            <button type="button" className="fl-small-btn" aria-expanded={transcriptOpen} onClick={() => setTranscriptOpen((o) => !o)} data-testid="transcript-toggle">
              {transcriptOpen ? t.hideTranscript : t.transcript(state.transcript.length)}
            </button>
          </div>
          <div className="fl-ask-wrap">
            <AskInput ref={askRef} lang={lang} onAsk={props.onAsk} onVoiceListening={props.onVoiceAskListening} disabled={ended} />
          </div>
          <div className="fl-foot">
            <span className="fl-foot-ok">{latencyText}</span>
            <span lang="en">KB · Suraksha Health</span>
          </div>
        </>
      ) : (
        <>
          <div className="fl-stage fl-stage--mid">
            <StageRings stage={state.stage} reached={state.stageReached} fill={fill} breach={hasBreach && !ended} lang={lang} complete={wrapupSaved} />
          </div>
          <div className="fl-body fl-body--mid">
            {ended ? (
              <div className="fl-ended">
                {hasBreach && (
                  <BreachCard checklist={state.checklist} activeAlert={null} promptHistory={state.promptHistory} callEnded lang={lang} compact />
                )}
                <p>{t.callEnded}</p>
                <button type="button" className="fl-btn fl-btn--primary" onClick={() => setSize("full")}>
                  {t.openFull}
                </button>
              </div>
            ) : (
              liveArea
            )}
          </div>
          <div className="fl-ask-wrap">
            <AskInput ref={askRef} lang={lang} onAsk={props.onAsk} onVoiceListening={props.onVoiceAskListening} disabled={ended} />
          </div>
        </>
      )}
    </section>
  );
}

/** A short, quiet two-note tone for a new breach. Only plays when the agent turned it on in Settings. */
function playBreachTone() {
  try {
    const Ctx = window.AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
    if (!Ctx) return;
    const ctx = new Ctx();
    const gain = ctx.createGain();
    gain.gain.setValueAtTime(0.0001, ctx.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.12, ctx.currentTime + 0.02);
    gain.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + 0.45);
    gain.connect(ctx.destination);
    [660, 520].forEach((f, i) => {
      const osc = ctx.createOscillator();
      osc.frequency.value = f;
      osc.connect(gain);
      osc.start(ctx.currentTime + i * 0.18);
      osc.stop(ctx.currentTime + i * 0.18 + 0.2);
    });
    window.setTimeout(() => void ctx.close(), 800);
  } catch {
    /* audio unavailable */
  }
}
