"""Shared contract types for RTA. docs/contracts.md is the prose version; this file is the source of truth.

Every lane imports from here. Change it only through the tech lead, then tell the other lanes.
"""
from __future__ import annotations

from typing import Annotated, Any, AsyncIterator, Literal, Protocol, Union

from pydantic import BaseModel, Field, StringConstraints

Speaker = Literal["agent", "customer"]
# Server -> client binary audio frames are 1 tag byte + 16 kHz mono int16 PCM (docs/contracts.md section 2).
AUDIO_TAG: dict[str, int] = {"agent": 0, "customer": 1}
StageId = Literal[
    "opening", "need_discovery", "members_health", "plan_premium", "objections", "payment", "wrap_up"
]
ChecklistStatus = Literal["pending", "due", "done", "breached"]
PromptKind = Literal["alert", "compliance", "objection", "next_question", "info", "troubleshoot"]

# Priority used by the agent screen: lower number shows first.
PROMPT_PRIORITY: dict[str, int] = {
    "alert": 0, "compliance": 1, "objection": 2, "next_question": 3, "info": 4, "troubleshoot": 4,
}


# ---------------------------------------------------------------- campaign (campaign/*.yaml)

class Stage(BaseModel):
    id: StageId
    label: str


class ChecklistItem(BaseModel):
    id: str = Field(pattern=r"^C\d+$")
    label: str
    due_stage: StageId
    kind: Literal["must_say", "must_not_say"] = "must_say"
    keywords: list[str] = Field(min_length=1, description="Hinglish (Roman), Hindi (Devanagari) and English variants")


class Objection(BaseModel):
    id: str
    label: str
    triggers: list[str] = Field(min_length=1)
    response: str


class KbSection(BaseModel):
    id: str
    title: str
    text: str


class Troubleshoot(BaseModel):
    id: str
    title: str
    triggers: list[str] = Field(min_length=1)
    steps: list[str] = Field(min_length=1)


class WrapupField(BaseModel):
    id: str
    label: str
    type: Literal["text", "number", "bool", "choice"] = "text"
    choices: list[str] | None = None


class Campaign(BaseModel):
    id: str
    name: str
    insurer: str
    product: str
    language_hint: str = "hi-IN"
    custom_vocabulary: list[str] = []
    stages: list[Stage] = Field(min_length=1)
    checklist: list[ChecklistItem] = Field(min_length=1)
    objections: list[Objection] = []
    kb: list[KbSection] = []
    troubleshooting: list[Troubleshoot] = []
    wrapup_fields: list[WrapupField] = []
    dispositions: list[str] = Field(min_length=1)


# ---------------------------------------------------------------- lead (pre-call context)

class Member(BaseModel):
    relation: Literal["self", "spouse", "child", "parent"]
    name: str
    age: int
    conditions: list[str] = []


class Lead(BaseModel):
    lead_id: str
    name: str
    age: int
    city: str
    occupation: str | None = None
    language: str
    source: str
    interest: str
    members: list[Member] = []          # usually empty before the call: who to cover is asked on the call
    existing_cover: str | None = None
    last_call_summary: str | None = None
    last_call_at: str | None = None
    unknowns: list[str] = []
    consent: dict[str, bool] = {"recording": False, "data": False}


# ---------------------------------------------------------------- transcript + turn engine

class Turn(BaseModel):
    turn_id: str = Field(pattern=r"^T\d+$")
    speaker: Speaker
    text: str
    start_ms: int
    end_ms: int


class Tick(BaseModel):
    id: str
    status: ChecklistStatus
    evidence_turn: str | None = None


class ObjectionHit(BaseModel):
    id: str
    response: str


class Alert(BaseModel):
    id: str
    text: str


class TurnResult(BaseModel):
    """What turn_engine.process_turn returns for one final turn (Gemini structured output + rules merged)."""
    stage: StageId
    ticks: list[Tick] = []
    objection: ObjectionHit | None = None
    next_question: str | None = None
    info_ids: list[str] = []
    troubleshoot_id: str | None = None
    alert: Alert | None = None
    fields: dict[str, Any] = {}
    sentiment: Literal["positive", "neutral", "negative"] | None = None


class CallState(BaseModel):
    call_id: str
    lead: Lead
    stage: StageId = "opening"
    turns: list[Turn] = []
    checklist: dict[str, Tick] = {}
    fields: dict[str, Any] = {}


# Signature every implementation must keep (Lane A owns the body):
#   async def process_turn(state: CallState, turn: Turn, campaign: Campaign) -> TurnResult


# ---------------------------------------------------------------- audio source

class AudioChunk(BaseModel):
    channel: Speaker
    pcm: bytes  # 16-bit little-endian mono 16 kHz, 100 ms = 3200 bytes
    t_ms: int


class AudioSource(Protocol):
    """Live mic (WebSocket) and replay (WAV file) both implement this."""

    def chunks(self) -> AsyncIterator[AudioChunk]: ...
    async def close(self) -> None: ...


# ---------------------------------------------------------------- WebSocket events, server -> agent screen

class _Ev(BaseModel):
    t_ms: int = 0  # ms since call start


class EvCallStatus(_Ev):
    type: Literal["call_status"] = "call_status"
    status: Literal["waiting", "connected", "ended"]


class EvLead(_Ev):
    type: Literal["lead"] = "lead"
    lead: Lead


class EvTranscript(_Ev):
    type: Literal["transcript"] = "transcript"
    turn_id: str
    speaker: Speaker
    text: str
    final: bool


class EvStage(_Ev):
    type: Literal["stage"] = "stage"
    stage: StageId


class EvChecklist(_Ev):
    type: Literal["checklist"] = "checklist"
    items: list[Tick]


class EvPrompt(_Ev):
    type: Literal["prompt"] = "prompt"
    prompt_id: str
    kind: PromptKind
    title: str
    body: str
    source: str | None = None  # e.g. "kb:ped_waiting", "objection:employer_cover"
    evidence_turn: str | None = None
    learned_from: str | None = None  # call_id whose wrap-up produced this prompt (closed loop), else None


class EvPromptClear(_Ev):
    type: Literal["prompt_clear"] = "prompt_clear"
    prompt_id: str


class EvFields(_Ev):
    type: Literal["fields"] = "fields"
    fields: dict[str, Any]
    source_turns: list[str] = []


class EvAskAnswer(_Ev):
    type: Literal["ask_answer"] = "ask_answer"
    question: str
    answer: str
    source: str | None  # KB section id, or None when the answer is "not in KB"
    quote: str | None = None  # verbatim sentence from the cited section, verified server-side; None if absent/unverified


class EvLatency(_Ev):
    type: Literal["latency"] = "latency"
    turn_id: str
    stt_ms: int
    llm_ms: int
    total_ms: int


class EvWrapup(_Ev):
    type: Literal["wrapup"] = "wrapup"
    fields: dict[str, Any]
    disposition: str
    summary: str


class EvWrapupSaved(_Ev):
    type: Literal["wrapup_saved"] = "wrapup_saved"
    ok: bool
    call_id: str
    reason: str | None = None
    # Did the finished call reach QA? None when ok is false (nothing was saved).
    qa: Literal["sent", "not_configured", "failed"] | None = None


class QaBreach(BaseModel):
    rule: str = Field(max_length=200)
    turn_id: str | None = Field(default=None, max_length=12)


class QaLost(BaseModel):
    parameter: str = Field(max_length=200)
    points: float
    quote: str | None = Field(default=None, max_length=300)
    turn_id: str | None = Field(default=None, max_length=12)


class EvQaResult(_Ev):
    """QA's verdict on the call just saved, polled server-to-server after the handoff."""
    type: Literal["qa_result"] = "qa_result"
    call_id: str
    status: Literal["done", "failed", "timeout"]
    qa_score: float | None = None  # 0-100
    rating: str | None = Field(default=None, max_length=20)
    fatal: bool = False
    breaches: list[QaBreach] = Field(default_factory=list, max_length=5)
    lost: list[QaLost] = Field(default_factory=list, max_length=3)


class KbSuggestion(BaseModel):
    """A customer question this call's KB could not answer, with a draft answer. Model output: a draft until
    the agent approves it (CmdKbApprove); only then does it become a learned prompt for later calls."""
    id: str = Field(max_length=40)
    question: str = Field(max_length=200)
    draft_answer: str = Field(max_length=400)
    triggers: list[str] = Field(min_length=1, max_length=5)
    evidence_turn: str | None = Field(default=None, max_length=12)


class EvKbSuggestions(_Ev):
    type: Literal["kb_suggestions"] = "kb_suggestions"
    suggestions: list[KbSuggestion] = Field(default_factory=list, max_length=3)
    approved: list[str] = Field(default_factory=list)  # ids approved so far (repeated after each approval)


class EvPhoneStatus(_Ev):
    """Progress of the outbound phone call (agent only). `reason` never carries the number."""
    type: Literal["phone_status"] = "phone_status"
    status: Literal["dialing", "queued", "ringing", "in-progress", "completed", "busy", "no-answer", "failed", "canceled"]
    reason: str | None = None


ServerEvent = Annotated[
    Union[EvPhoneStatus, EvCallStatus, EvLead, EvTranscript, EvStage, EvChecklist, EvPrompt, EvPromptClear,
          EvFields, EvAskAnswer, EvLatency, EvWrapup, EvWrapupSaved, EvQaResult, EvKbSuggestions],
    Field(discriminator="type"),
]


# ---------------------------------------------------------------- WebSocket events, agent screen -> server

class CmdCallStart(BaseModel):
    type: Literal["call_start"] = "call_start"
    lead_id: str


class CmdCallEnd(BaseModel):
    type: Literal["call_end"] = "call_end"


class CmdPromptAction(BaseModel):
    type: Literal["prompt_action"] = "prompt_action"
    prompt_id: str
    action: Literal["use", "dismiss", "wrong"]


class CmdAsk(BaseModel):
    type: Literal["ask"] = "ask"
    question: str


class CmdWrapupSave(BaseModel):
    type: Literal["wrapup_save"] = "wrapup_save"
    fields: dict[str, Any]
    disposition: str
    consent: dict[str, bool]


class CmdFeedback(BaseModel):
    type: Literal["feedback"] = "feedback"
    prompt_id: str
    rating: Literal["up", "down"]


class CmdKbApprove(BaseModel):
    """Agent approves one KB suggestion from this call's wrap-up; it becomes a live prompt on later calls."""
    type: Literal["kb_approve"] = "kb_approve"
    suggestion_id: str = Field(max_length=40)


class CmdPhoneDial(BaseModel):
    """Ring an Indian mobile (10 digits, no +91; the gateway adds it) and join it to the room as the customer."""
    type: Literal["phone_dial"] = "phone_dial"
    number: Annotated[str, StringConstraints(pattern=r"^[6-9][0-9]{9}$")]


ClientCommand = Annotated[
    Union[CmdPhoneDial, CmdCallStart, CmdCallEnd, CmdPromptAction, CmdAsk, CmdWrapupSave, CmdFeedback, CmdKbApprove],
    Field(discriminator="type"),
]


# ---------------------------------------------------------------- handoff to QA Intelligence

class QaScoreRequest(BaseModel):
    """POST {QA_URL}/api/rta/score -> 202. Sent after wrap-up is saved."""
    call_id: str
    client_id: str = "suraksha_demo"
    agent_id: str
    lead_id: str
    started_at: str  # ISO 8601
    turns: list[Turn]
    audio_uri: str | None = None  # gs://... stereo WAV, left = agent, right = customer
    disposition: str
    wrapup_fields: dict[str, Any] = {}
