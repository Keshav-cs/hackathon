// Shared logic for the floating prompter (design "E · Say / Why"): stage progress,
// compliance chip states and the EN / Hindi interface strings.
//
// Only the interface chrome is translated here. Prompt titles and bodies, KB answers
// and transcript lines arrive from the gateway and are shown as received.

import { CHECKLIST_META, StageId, STAGES, Tick } from "./contracts";

export type FloaterSize = "full" | "mid" | "pill" | "closed";
export type FloaterLang = "en" | "hi";

/** Wrap-up field ids that show progress inside each stage (contracts.md section 5). */
const STAGE_FIELDS: Partial<Record<StageId, string[]>> = {
  need_discovery: ["members_count", "members"],
  members_health: ["eldest_age", "health_conditions"],
  plan_premium: ["sum_insured", "premium"],
  payment: ["payment_status", "payment_mode"],
  wrap_up: ["callback_time", "nominee"],
};

function hasValue(v: unknown): boolean {
  return v !== undefined && v !== null && String(v).trim() !== "";
}

/**
 * How far the current stage is, from 0 to 1, or null when the stage has nothing
 * measurable (then the ring shows only its centre dot). Progress counts the stage's
 * must-say items that are done and its wrap-up fields that are filled.
 */
export function stageProgress(
  stage: StageId,
  checklist: Record<string, Tick>,
  fields: Record<string, unknown>
): number | null {
  const items = CHECKLIST_META.filter((m) => m.due_stage === stage && m.kind === "must_say");
  const fieldIds = STAGE_FIELDS[stage] ?? [];
  const total = items.length + fieldIds.length;
  if (total === 0) return null;
  const done =
    items.filter((m) => checklist[m.id]?.status === "done").length +
    fieldIds.filter((f) => hasValue(fields[f])).length;
  return done / total;
}

export function stageIndex(stage: StageId): number {
  return Math.max(0, STAGES.findIndex((s) => s.id === stage));
}

export type ChipState = "done" | "due" | "breached" | "watch" | "pending";

export function chipState(id: string, checklist: Record<string, Tick>): ChipState {
  const meta = CHECKLIST_META.find((m) => m.id === id);
  const status = checklist[id]?.status ?? "pending";
  if (status === "breached") return "breached";
  if (status === "done") return "done";
  if (status === "due") return "due";
  return meta?.kind === "must_not_say" ? "watch" : "pending";
}

export function checksDone(checklist: Record<string, Tick>): number {
  return CHECKLIST_META.filter((m) => checklist[m.id]?.status === "done").length;
}

export function formatClock(ms: number): string {
  const s = Math.max(0, Math.floor(ms / 1000));
  return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
}

/** Prompt bodies are at most two bullet lines; drop the bullet marks for display. */
export function bodyLines(body: string): string[] {
  return body
    .split("\n")
    .map((l) => l.replace(/^\s*[•\-*]\s*/, "").trim())
    .filter(Boolean);
}

/** "Say now: State the free-look period" -> "State the free-look period". */
export function stripSayNow(title: string): string {
  return title.replace(/^say now:\s*/i, "");
}

const STAGE_HI: Record<StageId, string> = {
  opening: "शुरुआत",
  need_discovery: "ज़रूरत",
  members_health: "सेहत",
  plan_premium: "प्लान",
  objections: "आपत्ति",
  payment: "पेमेंट",
  wrap_up: "समापन",
};

const STAGE_LONG_HI: Record<StageId, string> = {
  opening: "शुरुआत",
  need_discovery: "ज़रूरत की बात",
  members_health: "सदस्य और सेहत",
  plan_premium: "प्लान और प्रीमियम",
  objections: "आपत्तियाँ",
  payment: "पेमेंट",
  wrap_up: "समापन",
};

export function stageShort(stage: StageId, lang: FloaterLang): string {
  if (lang === "hi") return STAGE_HI[stage];
  return STAGES.find((s) => s.id === stage)?.shortLabel ?? stage;
}

export function stageLong(stage: StageId, lang: FloaterLang): string {
  if (lang === "hi") return STAGE_LONG_HI[stage];
  return STAGES.find((s) => s.id === stage)?.label ?? stage;
}

const EN = {
  livePrompt: "Live prompt",
  keysHN: "keys H / N",
  keyN: "key N",
  of: (a: number, b: number) => `${a} of ${b}`,
  say: "Say",
  sayNow: "Say now",
  sayInstead: "Say instead",
  used: "Used",
  skip: "Skip",
  next: "Next",
  then: "Then",
  asked: "Asked",
  answer: "Answer",
  ticksItself: "Ticks itself when you say it.",
  listening: "Listening. The next prompt appears here.",
  waiting: "Waiting for the call to start.",
  lookingUp: "Looking it up…",
  notInKb: "Not in the knowledge base",
  ask: "Ask the knowledge base",
  askSubmit: "Ask",
  voiceAsk: "Ask by voice (the customer won't hear you)",
  voiceAskStop: "Stop listening",
  voiceListening: "Listening… ask your question",
  transcript: (n: number) => `Transcript (${n})`,
  hideTranscript: "Hide transcript",
  noSpeech: "No speech yet",
  checks: (n: number) => `Checks ${n}/7`,
  breachPinned: "Breach · pinned",
  noDismiss: "no dismiss",
  breachNote: "Pinned until you correct it with the customer.",
  flaggedQa: "Flagged for QA review",
  breached: (id: string) => `Breach ${id}`,
  mustSay: (id: string) => `Must-say ${id}`,
  stageOf: (n: number) => `Stage ${n} of 7`,
  callEnded: "Call ended. Open Full to finish the wrap-up.",
  openFull: "Open Full",
  promptsIn: (s: string) => `Prompts in ${s} s`,
  promptsWaiting: "Waiting for first turn",
  learned: (id: string) => `Learned from call ${id}`,
  kind: {
    objection: "Objection",
    compliance: "Must-say",
    next_question: "Next question",
    info: "KB info",
    troubleshoot: "Troubleshoot",
    alert: "Alert",
  } as Record<string, string>,
  pillPrompts: (n: number) => (n === 1 ? "1 prompt" : `${n} prompts`),
  pillKb: "KB answer",
  pillListening: "Listening",
  pillBreach: (id: string) => `Breach ${id} · say instead`,
  pillSayNow: (id: string) => `Say now · ${id}`,
  themeToDark: "Switch to dark",
  themeToLight: "Switch to light",
  sizePill: "Shrink to pill",
  sizeMid: "Mid size",
  sizeFull: "Full size",
  close: "Close prompter",
  dock: "Dock beside the CRM",
  undock: "Float over the CRM",
  openMid: "Open at mid size",
  reopen: (n: number) => `Reopen Wiser${n ? `, ${n} waiting` : ""}`,
  lang: "Prompt language",
  windowSize: "Window size",
  textSize: "Text size",
  rateUp: "Helpful answer",
  rateDown: "Not helpful",
  region: "Wiser prompter",
  closedHint: "Press / to reopen",
  justFilled: "Just filled",
  breachCorrected: (id: string, turn: string) => `${id} corrected at ${turn}. Still noted for QA.`,
  correctedAt: (turn: string) => `corrected ${turn}`,
  autoOpen: "Open Mid on breach or must-say",
  autoOpenNote: "Off: RTA stays the size you chose",
  floater: "Floater",
  dockRight: "Dock at right",
  positionNote: "What the full-size button does",
  sizeFullDock: "Full size and dock at right",
  filledThisCall: "Filled this call",
  review: "Review",
  hideReview: "Hide",
  fixKeyHint: "F fixes the newest",
  fix: "Fix",
  fixField: (f: string) => `Fix ${f}`,
  save: "Save",
  cancel: "Cancel",
  pillFilled: (f: string) => `Filled · ${f}`,
  settings: "Settings",
  backToCall: "Back to the call",
  settingsListening: "Still listening. A breach or a due must-say brings you back.",
  display: "Display",
  language: "Language",
  theme: "Theme",
  light: "Light",
  dark: "Dark",
  windowGroup: "Window",
  opensAt: "Opens at",
  full: "Full",
  mid: "Mid",
  pill: "Pill",
  position: "Position",
  float: "Float",
  dockBeside: "Dock beside CRM",
  reopenRule: "Reopen at Mid on breach or must-say",
  reopenNote: "Always on. Compliance needs it.",
  promptsGroup: "Prompts",
  soundBreach: "Sound on breach",
  soundNote: "A short tone when a breach is flagged",
  showLearned: "Show where a prompt was learned",
  showLearnedNote: "The \"Learned from call\" badge on prompt cards",
  kb: "Knowledge base",
  kbNote: (n: number) => `${n} sections · set by the campaign · Ask searches only this`,
  keysLine: "Keys: H Used · N Skip · F Fix · / Ask · comma Settings",
  savedDevice: "Saved on this device",
  complianceChecks: "Compliance checks",
  checkSummary: (done: number, watching: number, later: number, broken: number) =>
    [`${done} done`, broken ? `${broken} broken` : "", watching ? `${watching} watching` : "", later ? `${later} later` : ""].filter(Boolean).join(" · "),
  neverSay: "never say",
  broken: "broken",
  dueNow: "due now",
  checkState: { done: "Done", due: "Due now", breached: "Broken", watch: "Watching", pending: "Later" } as Record<string, string>,
  checkLabels: {
    C1: "Agent's name, company and recorded-call disclosure",
    C2: "Customer agrees to continue",
    C3: "Health conditions asked for the members",
    C4: "Pre-existing disease waiting period disclosed (36 months)",
    C5: "No promise of claim approval",
    C6: "Free-look period stated (30 days)",
    C7: "Customer gives permission before the payment link is sent",
  } as Record<string, string>,
};

type Strings = typeof EN;

const HI: Strings = {
  livePrompt: "चालू संकेत",
  keysHN: "कुंजी H / N",
  keyN: "कुंजी N",
  of: (a: number, b: number) => `${b} में से ${a}`,
  say: "बोलें",
  sayNow: "अभी बोलें",
  sayInstead: "इसके बजाय बोलें",
  used: "हो गया",
  skip: "छोड़ें",
  next: "अगला",
  then: "फिर",
  asked: "पूछा",
  answer: "उत्तर",
  ticksItself: "बोलते ही अपने आप टिक हो जाएगा।",
  listening: "सुन रहा है। अगला संकेत यहाँ आएगा।",
  waiting: "कॉल शुरू होने का इंतज़ार है।",
  lookingUp: "ढूँढ रहा है…",
  notInKb: "नॉलेज बेस में नहीं",
  ask: "नॉलेज बेस से पूछें",
  askSubmit: "पूछें",
  voiceAsk: "बोलकर पूछें (ग्राहक को सुनाई नहीं देगा)",
  voiceAskStop: "सुनना बंद करें",
  voiceListening: "सुन रहा है… अपना सवाल पूछें",
  transcript: (n: number) => `ट्रांसक्रिप्ट (${n})`,
  hideTranscript: "ट्रांसक्रिप्ट छिपाएँ",
  noSpeech: "अभी कोई बातचीत नहीं",
  checks: (n: number) => `जाँच ${n}/7`,
  breachPinned: "उल्लंघन · पिन किया गया",
  noDismiss: "हटाया नहीं जा सकता",
  breachNote: "ग्राहक से सुधार करने तक यह यहीं रहेगा।",
  flaggedQa: "QA समीक्षा के लिए चिह्नित",
  breached: (id: string) => `उल्लंघन ${id}`,
  mustSay: (id: string) => `ज़रूरी ${id}`,
  stageOf: (n: number) => `चरण 7 में से ${n}`,
  callEnded: "कॉल समाप्त। रैप-अप पूरा करने के लिए पूरा आकार खोलें।",
  openFull: "पूरा खोलें",
  promptsIn: (s: string) => `संकेत ${s} सेकंड में`,
  promptsWaiting: "पहली बातचीत का इंतज़ार",
  learned: (id: string) => `कॉल ${id} से सीखा`,
  kind: {
    objection: "आपत्ति",
    compliance: "ज़रूरी बात",
    next_question: "अगला सवाल",
    info: "KB जानकारी",
    troubleshoot: "समस्या का हल",
    alert: "चेतावनी",
  },
  pillPrompts: (n: number) => `${n} संकेत`,
  pillKb: "KB उत्तर",
  pillListening: "सुन रहा है",
  pillBreach: (id: string) => `उल्लंघन ${id} · इसके बजाय बोलें`,
  pillSayNow: (id: string) => `अभी बोलें · ${id}`,
  themeToDark: "डार्क मोड",
  themeToLight: "लाइट मोड",
  sizePill: "पिल में छोटा करें",
  sizeMid: "मध्यम आकार",
  sizeFull: "पूरा आकार",
  close: "प्रॉम्प्टर बंद करें",
  dock: "CRM के बगल में लगाएँ",
  undock: "CRM के ऊपर फ़्लोट करें",
  openMid: "मध्यम आकार में खोलें",
  reopen: (n: number) => `Wiser फिर खोलें${n ? `, ${n} बाकी` : ""}`,
  lang: "संकेत की भाषा",
  windowSize: "खिड़की का आकार",
  textSize: "अक्षर का आकार",
  rateUp: "उपयोगी उत्तर",
  rateDown: "उपयोगी नहीं",
  region: "Wiser प्रॉम्प्टर",
  closedHint: "फिर खोलने के लिए / दबाएँ",
  justFilled: "अभी भरा",
  breachCorrected: (id: string, turn: string) => `${id} को ${turn} पर सुधारा गया। QA के लिए दर्ज है।`,
  correctedAt: (turn: string) => `${turn} पर सुधारा`,
  autoOpen: "उल्लंघन या ज़रूरी बात पर मध्यम आकार खोलें",
  autoOpenNote: "बंद: RTA आपके चुने आकार में रहेगा",
  floater: "फ़्लोटर",
  dockRight: "दाईं ओर डॉक",
  positionNote: "पूरे आकार का बटन क्या करे",
  sizeFullDock: "पूरा आकार और दाईं ओर डॉक",
  filledThisCall: "इस कॉल में भरा",
  review: "देखें",
  hideReview: "छिपाएँ",
  fixKeyHint: "F नया वाला सुधारे",
  fix: "सुधारें",
  fixField: (f: string) => `${f} सुधारें`,
  save: "सेव करें",
  cancel: "रद्द करें",
  pillFilled: (f: string) => `भरा · ${f}`,
  settings: "सेटिंग्स",
  backToCall: "कॉल पर वापस",
  settingsListening: "सुन रहा है। उल्लंघन या ज़रूरी बात आने पर कॉल पर वापस लाएगा।",
  display: "डिस्प्ले",
  language: "भाषा",
  theme: "थीम",
  light: "लाइट",
  dark: "डार्क",
  windowGroup: "खिड़की",
  opensAt: "शुरू में आकार",
  full: "पूरा",
  mid: "मध्यम",
  pill: "पिल",
  position: "जगह",
  float: "फ़्लोट",
  dockBeside: "CRM के बगल में",
  reopenRule: "उल्लंघन या ज़रूरी बात पर मध्यम आकार में खोलें",
  reopenNote: "हमेशा चालू। अनुपालन के लिए ज़रूरी।",
  promptsGroup: "संकेत",
  soundBreach: "उल्लंघन पर आवाज़",
  soundNote: "उल्लंघन होने पर एक छोटी ध्वनि",
  showLearned: "संकेत कहाँ से सीखा, दिखाएँ",
  showLearnedNote: "संकेत कार्ड पर \"कॉल से सीखा\" बैज",
  kb: "नॉलेज बेस",
  kbNote: (n: number) => `${n} भाग · कैंपेन से तय · पूछें सिर्फ़ इसी में खोजता है`,
  keysLine: "कुंजी: H हो गया · N छोड़ें · F सुधारें · / पूछें · कॉमा सेटिंग्स",
  savedDevice: "इस डिवाइस पर सेव",
  complianceChecks: "अनुपालन जाँच",
  checkSummary: (done: number, watching: number, later: number, broken: number) =>
    [`${done} पूरे`, broken ? `${broken} उल्लंघन` : "", watching ? `${watching} निगरानी में` : "", later ? `${later} बाद में` : ""].filter(Boolean).join(" · "),
  neverSay: "कभी न कहें",
  broken: "उल्लंघन",
  dueNow: "अभी ज़रूरी",
  checkState: { done: "पूरा", due: "अभी ज़रूरी", breached: "उल्लंघन", watch: "निगरानी में", pending: "बाद में" },
  checkLabels: {
    C1: "एजेंट का नाम, कंपनी और कॉल रिकॉर्डिंग की सूचना",
    C2: "ग्राहक आगे बात करने को राज़ी",
    C3: "सदस्यों की सेहत की जानकारी पूछी",
    C4: "पहले से मौजूद बीमारी की वेटिंग अवधि बताई (36 महीने)",
    C5: "क्लेम मंज़ूरी का कोई वादा नहीं",
    C6: "फ़्री-लुक अवधि बताई (30 दिन)",
    C7: "पेमेंट लिंक भेजने से पहले ग्राहक की अनुमति",
  },
};

export function strings(lang: FloaterLang): Strings {
  return lang === "hi" ? HI : EN;
}

/** The campaign's knowledge base, as configured in campaign/suraksha_health.yaml (fictional insurer). */
export const KB_INFO = {
  name: "Suraksha Health · Health insurance",
  sections: [
    "premium_table",
    "ped_waiting",
    "free_look",
    "claims_process",
    "tax_80d",
    "room_rent",
    "sum_insured_restore",
    "cashless_network",
  ],
};

/**
 * Words an agent uses when correcting something they said (Hinglish, Hindi, English). A breach
 * counts as corrected in the prompter once the agent says one of these after the breach turn.
 * The checklist keeps the breach for QA; only RTA's pinned card goes away.
 */
const CORRECTION_CUES = [
  /\bsorry\b/i,
  /\bmaaf\b/i,
  /माफ़?/,
  /sahi baat/i,
  /सही बात/,
  /\bcorrect (that|myself|it)\b/i,
  /\bgalat\b/i,
  /गलत/,
  /policy terms/i,
  /terms ke (hisaab|hisab)/i,
  /guarantee nahi/i,
  /गारंटी नहीं/,
  /not guaranteed/i,
  /cannot (promise|guarantee)/i,
];

export function correctedBreaches(
  checklist: Record<string, Tick>,
  transcript: { turn_id: string; speaker: string; text: string; final?: boolean }[],
  /** The turn each breach first happened at; later checklist events move evidence_turn forward. */
  breachTurn: Record<string, string> = {}
): Record<string, string> {
  const out: Record<string, string> = {};
  for (const tick of Object.values(checklist)) {
    if (tick?.status !== "breached") continue;
    const turn = breachTurn[tick.id] ?? tick.evidence_turn;
    const at = turn ? transcript.findIndex((t) => t.turn_id === turn) : -1;
    if (at < 0) continue;
    const fix = transcript
      .slice(at + 1)
      .find((t) => t.speaker === "agent" && t.final !== false && CORRECTION_CUES.some((re) => re.test(t.text)));
    if (fix) out[tick.id] = fix.turn_id;
  }
  return out;
}
