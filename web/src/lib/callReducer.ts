import {
  CHECKLIST_META,
  CallStatus,
  EvAskAnswer,
  EvLatency,
  EvPrompt,
  EvWrapup,
  FeedbackRating,
  Lead,
  PROMPT_PRIORITY,
  PromptActionType,
  EvQaResult,
  KbSuggestion,
  QaHandoffOutcome,
  ServerEvent,
  Speaker,
  StageId,
  Tick,
  PhoneStatus,
} from "./contracts";

export interface TranscriptTurn {
  turn_id: string;
  speaker: Speaker;
  text: string;
  final: boolean;
  t_ms: number;
}

export interface ActivePrompt extends EvPrompt {
  seq: number;
}

export interface PromptHistoryItem {
  prompt: EvPrompt;
  action?: PromptActionType;
  cleared?: boolean;
  rating?: FeedbackRating;
}

export type PostCallPhase = "wrapup" | "feedback" | "done";

export interface CallUiState {
  callStatus: CallStatus;
  lead: Lead | null;
  stage: StageId;
  stageReached: boolean;
  checklist: Record<string, Tick>;
  activePrompts: ActivePrompt[];
  promptHistory: PromptHistoryItem[];
  promptSeq: number;
  transcript: TranscriptTurn[];
  fields: Record<string, unknown>;
  fieldSources: Record<string, string[]>;
  latestAskAnswer: EvAskAnswer | null;
  pendingAskQuestion: string | null;
  latency: EvLatency | null;
  wrapup: EvWrapup | null;
  postCallPhase: PostCallPhase;
  wrapupSaving: boolean;
  wrapupSaved: boolean;
  /** call_id and QA handoff outcome from the last ok wrapup_saved event. */
  savedCallId: string | null;
  qaOutcome: QaHandoffOutcome | null;
  /** QA's verdict on the saved call, once the gateway's poll finishes. */
  qaResult: EvQaResult | null;
  /** KB gaps found in this call at wrap-up, and the ids the agent approved. */
  kbSuggestions: KbSuggestion[];
  kbApproved: string[];
  /** Outbound phone call progress (null until the agent dials). */
  phone: { status: PhoneStatus; reason: string | null } | null;
  wrapupSaveError: string | null;
  lastEventMs: number;
}

function initialChecklist(): Record<string, Tick> {
  const map: Record<string, Tick> = {};
  for (const item of CHECKLIST_META) {
    map[item.id] = { id: item.id, status: "pending", evidence_turn: null };
  }
  return map;
}

export function createInitialCallState(): CallUiState {
  return {
    callStatus: "waiting",
    lead: null,
    stage: "opening",
    stageReached: false,
    checklist: initialChecklist(),
    activePrompts: [],
    promptHistory: [],
    promptSeq: 0,
    transcript: [],
    fields: {},
    fieldSources: {},
    latestAskAnswer: null,
    pendingAskQuestion: null,
    latency: null,
    wrapup: null,
    postCallPhase: "wrapup",
    wrapupSaving: false,
    wrapupSaved: false,
    savedCallId: null,
    qaOutcome: null,
    qaResult: null,
    kbSuggestions: [],
    kbApproved: [],
    phone: null,
    wrapupSaveError: null,
    lastEventMs: 0,
  };
}

export type LocalUiAction =
  | { type: "server_event"; event: ServerEvent }
  | { type: "local_prompt_action"; prompt_id: string; action: PromptActionType }
  | { type: "local_ask_sent"; question: string }
  | { type: "local_dismiss_ask_answer" }
  | { type: "local_wrapup_save_pending"; fields?: Record<string, unknown> }
  | { type: "local_wrapup_saved"; fields?: Record<string, unknown> }
  | { type: "local_feedback_rated"; prompt_id: string; rating: FeedbackRating }
  | { type: "local_set_post_call_phase"; phase: PostCallPhase }
  | { type: "reset" };

export function sortPromptsByPriority(prompts: ActivePrompt[]): ActivePrompt[] {
  return [...prompts].sort((a, b) => {
    const pa = PROMPT_PRIORITY[a.kind] ?? 99;
    const pb = PROMPT_PRIORITY[b.kind] ?? 99;
    if (pa !== pb) return pa - pb;
    return b.seq - a.seq;
  });
}

/**
 * Returns at most 2 visible prompts sorted strictly by priority:
 * alert (0) > compliance (1) > objection (2) > next_question (3) > info/troubleshoot (4).
 */
export function selectVisiblePrompts(state: CallUiState): ActivePrompt[] {
  return sortPromptsByPriority(state.activePrompts).slice(0, 2);
}

export function callReducer(state: CallUiState, action: LocalUiAction): CallUiState {
  switch (action.type) {
    case "reset":
      return createInitialCallState();

    case "local_prompt_action": {
      const nextActive = state.activePrompts.filter((p) => p.prompt_id !== action.prompt_id);
      const nextHistory = state.promptHistory.map((item) =>
        item.prompt.prompt_id === action.prompt_id ? { ...item, action: action.action } : item
      );
      return {
        ...state,
        activePrompts: nextActive,
        promptHistory: nextHistory,
      };
    }

    case "local_ask_sent":
      return {
        ...state,
        pendingAskQuestion: action.question,
      };

    case "local_dismiss_ask_answer":
      return {
        ...state,
        latestAskAnswer: null,
        pendingAskQuestion: null,
      };

    case "local_wrapup_save_pending": {
      const mergedFields = action.fields ? { ...state.fields, ...action.fields } : state.fields;
      const nextSources = { ...state.fieldSources };
      if (action.fields) {
        for (const [key, val] of Object.entries(action.fields)) {
          const hasValue = val !== undefined && val !== null && val !== "";
          if (hasValue && !nextSources[key]) {
            nextSources[key] = ["Wrap-up"];
          }
        }
      }
      return {
        ...state,
        fields: mergedFields,
        fieldSources: nextSources,
        wrapupSaving: true,
        wrapupSaveError: null,
      };
    }

    case "local_wrapup_saved": {
      const mergedFields = action.fields ? { ...state.fields, ...action.fields } : state.fields;
      const nextSources = { ...state.fieldSources };
      if (action.fields) {
        for (const [key, val] of Object.entries(action.fields)) {
          const hasValue = val !== undefined && val !== null && val !== "";
          if (hasValue && !nextSources[key]) {
            nextSources[key] = ["Wrap-up"];
          }
        }
      }
      return {
        ...state,
        fields: mergedFields,
        fieldSources: nextSources,
        wrapupSaving: false,
        wrapupSaved: true,
        wrapupSaveError: null,
        postCallPhase: "feedback",
      };
    }

    case "local_feedback_rated":
      return {
        ...state,
        promptHistory: state.promptHistory.map((item) =>
          item.prompt.prompt_id === action.prompt_id ? { ...item, rating: action.rating } : item
        ),
      };

    case "local_set_post_call_phase":
      return {
        ...state,
        postCallPhase: action.phase,
      };

    case "server_event": {
      const ev = action.event;
      const lastEventMs = Math.max(state.lastEventMs, ev.t_ms ?? 0);

      switch (ev.type) {
        case "call_status":
          return {
            ...state,
            callStatus: ev.status,
            lastEventMs,
          };

        case "phone_status":
          return { ...state, phone: { status: ev.status, reason: ev.reason }, lastEventMs };

        case "lead":
          return {
            ...state,
            lead: ev.lead,
            lastEventMs,
          };

        case "stage":
          return {
            ...state,
            stage: ev.stage,
            stageReached: true,
            lastEventMs,
          };

        case "checklist": {
          const nextChecklist = { ...state.checklist };
          for (const item of ev.items) {
            nextChecklist[item.id] = item;
          }
          return {
            ...state,
            checklist: nextChecklist,
            lastEventMs,
          };
        }

        case "transcript": {
          const idx = state.transcript.findIndex((t) => t.turn_id === ev.turn_id);
          const nextTurn: TranscriptTurn = {
            turn_id: ev.turn_id,
            speaker: ev.speaker,
            text: ev.text,
            final: ev.final,
            t_ms: ev.t_ms,
          };
          const nextTranscript =
            idx >= 0
              ? state.transcript.map((t, i) => (i === idx ? nextTurn : t))
              : [...state.transcript, nextTurn];
          return {
            ...state,
            transcript: nextTranscript,
            lastEventMs,
          };
        }

        case "prompt": {
          const seq = state.promptSeq + 1;
          // Contract: "A new prompt of the same kind replaces the old one."
          // Exception for distinct checklist compliance items (e.g., C6 and C7 due simultaneously
          // in payment stage, both later receiving prompt_clear): replace only if same source.
          const filtered = state.activePrompts.filter((existing) => {
            if (existing.prompt_id === ev.prompt_id) return false;
            if (existing.kind !== ev.kind) return true;
            if (
              ev.kind === "compliance" &&
              existing.source &&
              ev.source &&
              existing.source !== ev.source
            ) {
              return true;
            }
            return false;
          });
          const nextActive = sortPromptsByPriority([...filtered, { ...ev, seq }]);

          const existsInHistory = state.promptHistory.some(
            (h) => h.prompt.prompt_id === ev.prompt_id
          );
          const nextHistory = existsInHistory
            ? state.promptHistory.map((h) =>
                h.prompt.prompt_id === ev.prompt_id ? { ...h, prompt: ev } : h
              )
            : [...state.promptHistory, { prompt: ev }];

          return {
            ...state,
            activePrompts: nextActive,
            promptHistory: nextHistory,
            promptSeq: seq,
            lastEventMs,
          };
        }

        case "prompt_clear": {
          const nextActive = state.activePrompts.filter((p) => p.prompt_id !== ev.prompt_id);
          const nextHistory = state.promptHistory.map((h) =>
            h.prompt.prompt_id === ev.prompt_id ? { ...h, cleared: true } : h
          );
          return {
            ...state,
            activePrompts: nextActive,
            promptHistory: nextHistory,
            lastEventMs,
          };
        }

        case "fields": {
          const nextFields = { ...state.fields, ...ev.fields };
          const nextSources = { ...state.fieldSources };
          for (const key of Object.keys(ev.fields)) {
            if (ev.source_turns.length > 0) {
              nextSources[key] = ev.source_turns;
            }
          }
          return {
            ...state,
            fields: nextFields,
            fieldSources: nextSources,
            lastEventMs,
          };
        }

        case "ask_answer":
          return {
            ...state,
            latestAskAnswer: ev,
            pendingAskQuestion: null,
            lastEventMs,
          };

        case "latency":
          return {
            ...state,
            latency: ev,
            lastEventMs,
          };

        case "wrapup": {
          const nextSources = { ...state.fieldSources };
          for (const [key, val] of Object.entries(ev.fields)) {
            const hasValue = val !== undefined && val !== null && val !== "";
            if (hasValue && !nextSources[key]) {
              nextSources[key] = ["Wrap-up"];
            }
          }
          return {
            ...state,
            wrapup: ev,
            fields: { ...state.fields, ...ev.fields },
            fieldSources: nextSources,
            lastEventMs,
          };
        }

        case "qa_result":
          return { ...state, qaResult: ev, lastEventMs };

        case "kb_suggestions":
          return { ...state, kbSuggestions: ev.suggestions, kbApproved: ev.approved, lastEventMs };

        case "wrapup_saved": {
          if (ev.ok) {
            return {
              ...state,
              wrapupSaving: false,
              wrapupSaved: true,
              savedCallId: ev.call_id,
              qaOutcome: ev.qa ?? null,
              wrapupSaveError: null,
              postCallPhase: "feedback",
              lastEventMs,
            };
          }
          return {
            ...state,
            wrapupSaving: false,
            wrapupSaved: false,
            wrapupSaveError: ev.reason || "Wrap-up save was rejected by server.",
            postCallPhase: "wrapup",
            lastEventMs,
          };
        }

        default:
          return state;
      }
    }
  }
}
