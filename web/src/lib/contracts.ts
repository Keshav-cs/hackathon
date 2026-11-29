/**
 * Shared contract types for RTA web client.
 * Strictly mirrors docs/contracts.md and gateway/schemas.py.
 * The UI consumes ONLY ServerEvent types defined here and sends ONLY ClientCommand types.
 */

export type Speaker = "agent" | "customer";

/** Tag byte on server -> client audio frames (gateway/schemas.py AUDIO_TAG). */
export const AUDIO_TAG = { agent: 0, customer: 1 } as const;

export type StageId =
  | "opening"
  | "need_discovery"
  | "members_health"
  | "plan_premium"
  | "objections"
  | "payment"
  | "wrap_up";

export type ChecklistStatus = "pending" | "due" | "done" | "breached";

export type PromptKind =
  | "alert"
  | "compliance"
  | "objection"
  | "next_question"
  | "info"
  | "troubleshoot";

export type CallStatus = "waiting" | "connected" | "ended";

/** Lower number shows first. Mirrors PROMPT_PRIORITY in gateway/schemas.py */
export const PROMPT_PRIORITY: Record<PromptKind, number> = {
  alert: 0,
  compliance: 1,
  objection: 2,
  next_question: 3,
  info: 4,
  troubleshoot: 4,
};

export interface Member {
  relation: "self" | "spouse" | "child" | "parent";
  name: string;
  age: number;
  conditions: string[];
}

export interface Lead {
  lead_id: string;
  name: string;
  age: number;
  city: string;
  occupation?: string | null;
  language: string;
  source: string;
  interest: string;
  members: Member[];
  existing_cover?: string | null;
  last_call_summary?: string | null;
  last_call_at?: string | null;
  unknowns: string[];
  consent: {
    recording: boolean;
    data: boolean;
    [key: string]: boolean;
  };
}

export interface Tick {
  id: string;
  status: ChecklistStatus;
  evidence_turn?: string | null;
}

// ---------------------------------------------------------------- Server -> Agent Screen Events

interface BaseEvent {
  t_ms: number;
}

export interface EvCallStatus extends BaseEvent {
  type: "call_status";
  status: CallStatus;
}

export type PhoneStatus =
  | "dialing" | "queued" | "ringing" | "in-progress" | "completed" | "busy" | "no-answer" | "failed" | "canceled";

export interface EvPhoneStatus extends BaseEvent {
  type: "phone_status";
  status: PhoneStatus;
  reason: string | null;
}

export interface EvLead extends BaseEvent {
  type: "lead";
  lead: Lead;
}

export interface EvTranscript extends BaseEvent {
  type: "transcript";
  turn_id: string;
  speaker: Speaker;
  text: string;
  final: boolean;
}

export interface EvStage extends BaseEvent {
  type: "stage";
  stage: StageId;
}

export interface EvChecklist extends BaseEvent {
  type: "checklist";
  items: Tick[];
}

export interface EvPrompt extends BaseEvent {
  type: "prompt";
  prompt_id: string;
  kind: PromptKind;
  title: string;
  body: string;
  source?: string | null;
  evidence_turn?: string | null;
  /** call_id whose wrap-up produced this prompt (closed loop); null for campaign prompts. */
  learned_from?: string | null;
}

export interface EvPromptClear extends BaseEvent {
  type: "prompt_clear";
  prompt_id: string;
}

export interface EvFields extends BaseEvent {
  type: "fields";
  fields: Record<string, unknown>;
  source_turns: string[];
}

export interface EvAskAnswer extends BaseEvent {
  type: "ask_answer";
  question: string;
  answer: string;
  source: string | null;
  /** Verbatim sentence from the cited KB section, verified by the gateway. Absent when unverified. */
  quote?: string | null;
}

export interface EvLatency extends BaseEvent {
  type: "latency";
  turn_id: string;
  stt_ms: number;
  llm_ms: number;
  total_ms: number;
}

export interface EvWrapup extends BaseEvent {
  type: "wrapup";
  fields: Record<string, unknown>;
  disposition: string;
  summary: string;
}

export type QaHandoffOutcome = "sent" | "failed" | "not_configured";

export interface EvWrapupSaved extends BaseEvent {
  type: "wrapup_saved";
  ok: boolean;
  call_id: string;
  reason?: string | null;
  /** Whether the finished call reached QA. null when ok is false. */
  qa?: QaHandoffOutcome | null;
}

export interface QaBreach {
  rule: string;
  turn_id: string | null;
}

export interface QaLost {
  parameter: string;
  points: number;
  quote: string | null;
  turn_id: string | null;
}

/** QA's verdict on the call just saved (gateway polls QA server-to-server). */
export interface EvQaResult extends BaseEvent {
  type: "qa_result";
  call_id: string;
  status: "done" | "failed" | "timeout";
  qa_score: number | null;
  rating: string | null;
  fatal: boolean;
  breaches: QaBreach[];
  lost: QaLost[];
}

/** A customer question this call's KB could not answer, with a draft answer (model output; draft until approved). */
export interface KbSuggestion {
  id: string;
  question: string;
  draft_answer: string;
  triggers: string[];
  evidence_turn: string | null;
}

export interface EvKbSuggestions extends BaseEvent {
  type: "kb_suggestions";
  suggestions: KbSuggestion[];
  approved: string[];
}

export type ServerEvent =
  | EvPhoneStatus
  | EvCallStatus
  | EvLead
  | EvTranscript
  | EvStage
  | EvChecklist
  | EvPrompt
  | EvPromptClear
  | EvFields
  | EvAskAnswer
  | EvLatency
  | EvWrapup
  | EvWrapupSaved
  | EvQaResult
  | EvKbSuggestions;

// ---------------------------------------------------------------- Agent Screen -> Server Commands

export interface CmdCallStart {
  type: "call_start";
  lead_id: string;
}

export interface CmdPhoneDial {
  type: "phone_dial";
  /** 10-digit Indian mobile starting 6-9, no +91. */
  number: string;
}

export interface CmdCallEnd {
  type: "call_end";
}

export type PromptActionType = "use" | "dismiss" | "wrong";

export interface CmdPromptAction {
  type: "prompt_action";
  prompt_id: string;
  action: PromptActionType;
}

export interface CmdAsk {
  type: "ask";
  question: string;
}

export interface CmdWrapupSave {
  type: "wrapup_save";
  fields: Record<string, unknown>;
  disposition: string;
  consent: {
    recording: boolean;
    data: boolean;
  };
}

export type FeedbackRating = "up" | "down";

export interface CmdFeedback {
  type: "feedback";
  prompt_id: string;
  rating: FeedbackRating;
}

export interface CmdKbApprove {
  type: "kb_approve";
  suggestion_id: string;
}

export type ClientCommand =
  | CmdPhoneDial
  | CmdCallStart
  | CmdCallEnd
  | CmdPromptAction
  | CmdAsk
  | CmdWrapupSave
  | CmdFeedback
  | CmdKbApprove;

// ---------------------------------------------------------------- Campaign metadata (docs/contracts.md §5)

export interface StageMeta {
  id: StageId;
  shortLabel: string;
  label: string;
}

export const STAGES: StageMeta[] = [
  { id: "opening", shortLabel: "Open", label: "Opening" },
  { id: "need_discovery", shortLabel: "Need", label: "Need discovery" },
  { id: "members_health", shortLabel: "Health", label: "Members & health" },
  { id: "plan_premium", shortLabel: "Plan", label: "Plan & premium" },
  { id: "objections", shortLabel: "Object", label: "Objections" },
  { id: "payment", shortLabel: "Pay", label: "Payment" },
  { id: "wrap_up", shortLabel: "Wrap", label: "Wrap-up" },
];

export interface ChecklistMeta {
  id: string;
  kind: "must_say" | "must_not_say";
  due_stage: StageId;
  label: string;
}

export const CHECKLIST_META: ChecklistMeta[] = [
  {
    id: "C1",
    kind: "must_say",
    due_stage: "opening",
    label: "Name, company & recording disclosure",
  },
  {
    id: "C2",
    kind: "must_say",
    due_stage: "opening",
    label: "Customer agrees to continue",
  },
  {
    id: "C3",
    kind: "must_say",
    due_stage: "members_health",
    label: "Ask health conditions for members",
  },
  {
    id: "C4",
    kind: "must_say",
    due_stage: "members_health",
    label: "Disclose PED waiting period (36 mo)",
  },
  {
    id: "C5",
    kind: "must_not_say",
    due_stage: "objections",
    label: "Never promise claim approval",
  },
  {
    id: "C6",
    kind: "must_say",
    due_stage: "payment",
    label: "State free-look period (30 days)",
  },
  {
    id: "C7",
    kind: "must_say",
    due_stage: "payment",
    label: "Permission before payment link",
  },
];

export interface WrapupFieldSpec {
  id: string;
  label: string;
  type: "text" | "number" | "choice";
  choices?: { value: string; label: string }[];
  unit?: string;
  placeholder?: string;
}

export const WRAPUP_FIELD_SPECS: WrapupFieldSpec[] = [
  { id: "members_count", label: "Members count", type: "number", placeholder: "Number of people" },
  {
    id: "members",
    label: "Members",
    type: "text",
    placeholder: "Who is covered, with ages",
  },
  { id: "eldest_age", label: "Eldest member's age", type: "number", placeholder: "Age in years" },
  {
    id: "health_conditions",
    label: "Health conditions",
    type: "text",
    placeholder: "Who, condition, since when, medication",
  },
  {
    id: "sum_insured",
    label: "Sum insured",
    type: "number",
    unit: "Rs",
    placeholder: "Amount in Rs",
  },
  {
    id: "premium",
    label: "Annual premium",
    type: "number",
    unit: "Rs/yr",
    placeholder: "Amount in Rs per year",
  },
  {
    id: "payment_status",
    label: "Payment status",
    type: "choice",
    choices: [
      { value: "", label: "Select status…" },
      { value: "pending", label: "Pending" },
      { value: "link_sent", label: "Link sent" },
      { value: "paid", label: "Paid" },
      { value: "failed", label: "Failed" },
    ],
  },
  {
    id: "payment_mode",
    label: "Payment mode",
    type: "choice",
    choices: [
      { value: "", label: "Select mode…" },
      { value: "upi", label: "UPI" },
      { value: "card", label: "Card" },
      { value: "netbanking", label: "NetBanking" },
    ],
  },
  { id: "callback_time", label: "Callback time", type: "text", placeholder: "Optional" },
  { id: "nominee", label: "Nominee", type: "text", placeholder: "Name (relation)" },
];

export const DISPOSITIONS: { value: string; label: string }[] = [
  { value: "sale_paid", label: "Sale — Paid" },
  { value: "sale_link_sent", label: "Sale — Link sent" },
  { value: "callback", label: "Callback requested" },
  { value: "not_interested", label: "Not interested" },
  { value: "wrong_number", label: "Wrong number" },
];

// ---------------------------------------------------------------- Strict runtime validator

const VALID_STAGES = new Set<string>(STAGES.map((s) => s.id));
const VALID_PROMPT_KINDS = new Set<string>(Object.keys(PROMPT_PRIORITY));
const VALID_CALL_STATUS = new Set<string>(["waiting", "connected", "ended"]);
const VALID_PHONE_STATUS = new Set<string>([
  "dialing", "queued", "ringing", "in-progress", "completed", "busy", "no-answer", "failed", "canceled",
]);
const VALID_CHECKLIST_STATUS = new Set<string>(["pending", "due", "done", "breached"]);

export function parseServerEvent(raw: unknown): ServerEvent | null {
  if (!raw || typeof raw !== "object") return null;
  const obj = raw as Record<string, unknown>;
  const type = obj.type;
  if (typeof type !== "string") return null;
  const t_ms = typeof obj.t_ms === "number" ? obj.t_ms : 0;

  switch (type) {
    case "call_status":
      if (typeof obj.status === "string" && VALID_CALL_STATUS.has(obj.status)) {
        return { t_ms, type: "call_status", status: obj.status as CallStatus };
      }
      return null;

    case "phone_status":
      if (typeof obj.status === "string" && VALID_PHONE_STATUS.has(obj.status)) {
        return {
          t_ms, type: "phone_status", status: obj.status as PhoneStatus,
          reason: typeof obj.reason === "string" ? obj.reason : null,
        };
      }
      return null;

    case "lead":
      if (obj.lead && typeof obj.lead === "object") {
        return { t_ms, type: "lead", lead: obj.lead as Lead };
      }
      return null;

    case "transcript":
      if (
        typeof obj.turn_id === "string" &&
        (obj.speaker === "agent" || obj.speaker === "customer") &&
        typeof obj.text === "string" &&
        typeof obj.final === "boolean"
      ) {
        return {
          t_ms,
          type: "transcript",
          turn_id: obj.turn_id,
          speaker: obj.speaker,
          text: obj.text,
          final: obj.final,
        };
      }
      return null;

    case "stage":
      if (typeof obj.stage === "string" && VALID_STAGES.has(obj.stage)) {
        return { t_ms, type: "stage", stage: obj.stage as StageId };
      }
      return null;

    case "checklist":
      if (Array.isArray(obj.items)) {
        const items: Tick[] = [];
        for (const item of obj.items) {
          if (
            item &&
            typeof item === "object" &&
            typeof (item as Tick).id === "string" &&
            typeof (item as Tick).status === "string" &&
            VALID_CHECKLIST_STATUS.has((item as Tick).status)
          ) {
            items.push({
              id: (item as Tick).id,
              status: (item as Tick).status,
              evidence_turn: (item as Tick).evidence_turn ?? null,
            });
          }
        }
        return { t_ms, type: "checklist", items };
      }
      return null;

    case "prompt":
      if (
        typeof obj.prompt_id === "string" &&
        typeof obj.kind === "string" &&
        VALID_PROMPT_KINDS.has(obj.kind) &&
        typeof obj.title === "string" &&
        typeof obj.body === "string"
      ) {
        return {
          t_ms,
          type: "prompt",
          prompt_id: obj.prompt_id,
          kind: obj.kind as PromptKind,
          title: obj.title,
          body: obj.body,
          source: typeof obj.source === "string" ? obj.source : null,
          evidence_turn: typeof obj.evidence_turn === "string" ? obj.evidence_turn : null,
          learned_from: typeof obj.learned_from === "string" ? obj.learned_from : null,
        };
      }
      return null;

    case "prompt_clear":
      if (typeof obj.prompt_id === "string") {
        return { t_ms, type: "prompt_clear", prompt_id: obj.prompt_id };
      }
      return null;

    case "fields":
      if (obj.fields && typeof obj.fields === "object") {
        return {
          t_ms,
          type: "fields",
          fields: obj.fields as Record<string, unknown>,
          source_turns: Array.isArray(obj.source_turns)
            ? obj.source_turns.filter((s): s is string => typeof s === "string")
            : [],
        };
      }
      return null;

    case "ask_answer":
      if (typeof obj.question === "string" && typeof obj.answer === "string") {
        return {
          t_ms,
          type: "ask_answer",
          question: obj.question,
          answer: obj.answer,
          source: typeof obj.source === "string" ? obj.source : null,
          quote: typeof obj.quote === "string" && obj.quote ? obj.quote : null,
        };
      }
      return null;

    case "latency":
      if (
        typeof obj.turn_id === "string" &&
        typeof obj.stt_ms === "number" &&
        typeof obj.llm_ms === "number" &&
        typeof obj.total_ms === "number"
      ) {
        return {
          t_ms,
          type: "latency",
          turn_id: obj.turn_id,
          stt_ms: obj.stt_ms,
          llm_ms: obj.llm_ms,
          total_ms: obj.total_ms,
        };
      }
      return null;

    case "wrapup":
      if (
        obj.fields &&
        typeof obj.fields === "object" &&
        typeof obj.disposition === "string" &&
        typeof obj.summary === "string"
      ) {
        return {
          t_ms,
          type: "wrapup",
          fields: obj.fields as Record<string, unknown>,
          disposition: obj.disposition,
          summary: obj.summary,
        };
      }
      return null;

    case "wrapup_saved":
      if (typeof obj.ok === "boolean" && typeof obj.call_id === "string") {
        return {
          t_ms,
          type: "wrapup_saved",
          ok: obj.ok,
          call_id: obj.call_id,
          reason: typeof obj.reason === "string" ? obj.reason : null,
          qa: obj.qa === "sent" || obj.qa === "failed" || obj.qa === "not_configured" ? obj.qa : null,
        };
      }
      return null;

    case "qa_result": {
      const status = obj.status;
      if (typeof obj.call_id !== "string" || (status !== "done" && status !== "failed" && status !== "timeout")) {
        return null;
      }
      const str = (v: unknown): string | null => (typeof v === "string" ? v : null);
      const breaches = Array.isArray(obj.breaches) ? obj.breaches : [];
      const lost = Array.isArray(obj.lost) ? obj.lost : [];
      return {
        t_ms,
        type: "qa_result",
        call_id: obj.call_id,
        status,
        qa_score: typeof obj.qa_score === "number" ? obj.qa_score : null,
        rating: str(obj.rating),
        fatal: obj.fatal === true,
        breaches: breaches
          .filter((b): b is Record<string, unknown> => !!b && typeof b === "object" && typeof (b as Record<string, unknown>).rule === "string")
          .map((b) => ({ rule: b.rule as string, turn_id: str(b.turn_id) })),
        lost: lost
          .filter((l): l is Record<string, unknown> => !!l && typeof l === "object" && typeof (l as Record<string, unknown>).parameter === "string")
          .map((l) => ({
            parameter: l.parameter as string,
            points: typeof l.points === "number" ? l.points : 0,
            quote: str(l.quote),
            turn_id: str(l.turn_id),
          })),
      };
    }

    case "kb_suggestions": {
      const list = Array.isArray(obj.suggestions) ? obj.suggestions : [];
      return {
        t_ms,
        type: "kb_suggestions",
        suggestions: list
          .filter((x): x is Record<string, unknown> => !!x && typeof x === "object")
          .filter((x) => typeof x.id === "string" && typeof x.question === "string" && typeof x.draft_answer === "string")
          .map((x) => ({
            id: x.id as string,
            question: x.question as string,
            draft_answer: x.draft_answer as string,
            triggers: Array.isArray(x.triggers) ? x.triggers.filter((t): t is string => typeof t === "string") : [],
            evidence_turn: typeof x.evidence_turn === "string" ? x.evidence_turn : null,
          })),
        approved: Array.isArray(obj.approved) ? obj.approved.filter((a): a is string => typeof a === "string") : [],
      };
    }

    default:
      return null;
  }
}
