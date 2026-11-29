import { CallUiState, PromptHistoryItem } from "./callReducer";
import { CHECKLIST_META, WRAPUP_FIELD_SPECS } from "./contracts";

/** Typing one wrap-up field by hand, from memory of the call. A stated estimate, not a measurement. */
export const SECONDS_PER_TYPED_FIELD = 20;

export interface CallImpact {
  promptsShown: number;
  /** Followed: the agent pressed Used, or the call itself shows they did it (see promptOutcome). */
  promptsFollowed: number;
  promptsNotFollowed: number;
  promptsUsed: number;
  promptsDismissed: number;
  mustSayDone: number;
  mustSayTotal: number;
  breachesCaught: number;
  fieldsAutoFilled: number;
  fieldsTotal: number;
  secondsSaved: number;
}

function hasValue(v: unknown): boolean {
  return v !== undefined && v !== null && v !== "";
}

const FILLER = new Set(["that", "this", "with", "have", "your", "from", "will", "ask", "say", "about", "after", "before", "each", "them", "they", "then", "kya", "hai", "hain", "aur", "nahi", "toh", "bhi"]);
const NEXT_AGENT_TURNS = 4;
const MIN_SHARED_WORDS = 2;

/** Words that carry meaning: numbers, and words of 4+ letters cut to 5 so "condition" matches "conditions". */
function keyWords(text: string): Set<string> {
  const out = new Set<string>();
  for (const w of text.toLowerCase().replace(/[^\p{L}\p{N}\s]/gu, " ").split(/\s+/)) {
    if (!w || FILLER.has(w)) continue;
    if (/^\d+$/.test(w) || w.length >= 4) out.add(w.slice(0, 5));
  }
  return out;
}

/**
 * Did the agent follow a prompt? Pressing Used or Skip is the agent's own word. Without a press, the call decides:
 * a must-say prompt is followed when its checklist item got ticked, and any other prompt when the agent's next few
 * lines share at least two key words with it. Plain word overlap, so it is a fair estimate, not proof.
 */
export function promptOutcome(item: PromptHistoryItem, state: CallUiState): "followed" | "dismissed" | "not_followed" {
  if (item.action === "use") return "followed";
  if (item.action === "dismiss" || item.action === "wrong") return "dismissed";
  const p = item.prompt;
  const checklistId = /^checklist:(C\d+)$/.exec(p.source ?? "")?.[1];
  if (p.kind === "compliance" && checklistId) return state.checklist[checklistId]?.status === "done" ? "followed" : "not_followed";
  const promptWords = keyWords(`${p.title} ${p.body}`);
  const latest = new Map<string, string>();
  for (const turn of state.transcript) {
    if (turn.speaker === "agent" && turn.t_ms >= p.t_ms) latest.set(turn.turn_id, turn.text);
  }
  const agentLines = [...latest.values()].slice(0, NEXT_AGENT_TURNS);
  for (const line of agentLines) {
    const shared = [...keyWords(line)].filter((w) => promptWords.has(w)).length;
    if (shared >= MIN_SHARED_WORDS) return "followed";
  }
  return "not_followed";
}

/** What Wiser did on this call, from the events the agent screen already holds. */
export function computeImpact(state: CallUiState): CallImpact {
  const history = state.promptHistory;
  const mustSay = CHECKLIST_META.filter((c) => c.kind === "must_say");
  // A field counts as auto-filled when it came from the call (live extraction or the wrap-up model),
  // not when the agent typed it into the form.
  const autoValues: Record<string, unknown> = { ...(state.wrapup?.fields ?? {}) };
  for (const [id, sources] of Object.entries(state.fieldSources)) {
    if (!sources.includes("Wrap-up") && hasValue(state.fields[id])) autoValues[id] = state.fields[id];
  }
  const fieldsAutoFilled = WRAPUP_FIELD_SPECS.filter((f) => hasValue(autoValues[f.id])).length;
  const outcomes = history.map((h) => promptOutcome(h, state));
  return {
    promptsShown: history.length,
    promptsFollowed: outcomes.filter((o) => o === "followed").length,
    promptsNotFollowed: outcomes.filter((o) => o === "not_followed").length,
    promptsUsed: history.filter((h) => h.action === "use").length,
    promptsDismissed: outcomes.filter((o) => o === "dismissed").length,
    mustSayDone: mustSay.filter((c) => state.checklist[c.id]?.status === "done").length,
    mustSayTotal: mustSay.length,
    breachesCaught: Object.values(state.checklist).filter((t) => t.status === "breached").length,
    fieldsAutoFilled,
    fieldsTotal: WRAPUP_FIELD_SPECS.length,
    secondsSaved: fieldsAutoFilled * SECONDS_PER_TYPED_FIELD,
  };
}
