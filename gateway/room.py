"""A call room: two sockets (agent, customer), one STT session per channel, the turn engine and the event stream."""
from __future__ import annotations

import asyncio
import contextlib
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Literal

from pydantic import TypeAdapter, ValidationError

from gateway import llm, phone
from gateway.ask import AskService
from gateway.campaign import load_lead
from gateway.config import Settings
from gateway.obs import log
from gateway.outbox import Outbox
from gateway.prompts import PromptBoard, apply_result, checklist_items
from gateway.qa_poll import poll_qa
from gateway.kb_gaps import find_kb_gaps
from gateway.learned import LEARNED, LearnedStore
from gateway.schemas import (
    AUDIO_TAG, AudioSource, CallState, Campaign, ClientCommand, CmdAsk, CmdCallEnd, CmdCallStart, CmdFeedback, CmdPromptAction,
    CmdKbApprove, CmdPhoneDial, CmdWrapupSave, EvAskAnswer, EvKbSuggestions, KbSuggestion, EvCallStatus, EvLatency, EvLead, EvPrompt, EvStage, EvTranscript, EvChecklist, EvWrapupSaved,
    Tick, Turn,
)
from gateway.stt import SttChannel
from gateway.turn_engine import merge, process_turn, rules_result
from gateway.wrapup import ConsentError, Recorder, generate_wrapup, save_and_handoff, validate_save

MAX_FRAME_BYTES = 3200 * 4   # accept up to 400 ms per binary frame
MAX_TEXT_BYTES = 16_000
# Cost and memory guards (LLM06 Unbounded Consumption). Audio may run ahead of the call clock by a short
# burst plus 50%; anything faster is dropped before it reaches the recorder or Gemini.
AUDIO_BURST_MS = 2_000
AUDIO_RATE_FACTOR = 1.5


def qa_outcome(result: dict) -> str:
    """Map a save_and_handoff result to what the agent screen shows: sent, failed or not_configured."""
    if result.get("mode") == "gcs":
        return "sent"  # published to Pub/Sub; QA picks it up from there
    if "qa_error" in result:
        return "failed"
    status = result.get("qa_status")
    if status is None:
        return "not_configured"
    return "sent" if 200 <= int(status) < 300 else "failed"
MAX_CALL_MS = 60 * 60 * 1000          # calls auto-end after an hour
ASK_MIN_INTERVAL_S = 2.0
ASK_MAX_PER_CALL = 60
_cmd = TypeAdapter(ClientCommand)


class CallRoom:
    def __init__(self, room_id: str, settings: Settings, campaign: Campaign, *,
                 stt_factory: Callable[..., Any] | None = None, turn_fn=None, ask: AskService | None = None,
                 wrapup_llm=None, kb_llm=None, learned: LearnedStore | None = None):
        self.room_id = room_id
        self.settings = settings
        self.campaign = campaign
        self.call_id = f"{datetime.now(timezone.utc):%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:6]}"
        self.started_at = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
        self.t0 = time.monotonic()
        self.state = CallState(call_id=self.call_id, lead=load_lead())
        self.board = PromptBoard()
        self.seq = 0
        self.sockets: dict[str, dict] = {"agent": {}, "customer": {}}  # role -> {ws: Outbox}
        self.stt: dict[str, Any] = {}
        self._stt_factory = stt_factory or self._make_stt
        self._turn_fn = turn_fn or (self._stub_turn if settings.turn_stub else process_turn)
        self.ask = ask or AskService(campaign, settings.ask_model, location=settings.ask_location)
        self._wrapup_llm = wrapup_llm
        self.recorder = Recorder()
        self.open_turns: dict[str, str] = {}
        self._turn_no = 0
        self.turn_q: asyncio.Queue = asyncio.Queue()
        self._worker = asyncio.create_task(self._turn_worker(), name=f"turns-{room_id}")
        self.prompt_kinds: dict[str, str] = {}
        self.events: list[dict] = []
        self.status = "waiting"
        self.wrapup = None
        self.saved: dict | None = None
        self._save_lock = asyncio.Lock()
        self.qa_outcome: str | None = None
        self.agent_turn_ended = asyncio.Event()  # for HalfLiveReplay
        self._tasks: set[asyncio.Task] = set()
        self._audio_bytes: dict[str, int] = {"agent": 0, "customer": 0}
        self._audio_throttled: set[str] = set()
        self._auto_ended = False
        self._asks = 0
        self._last_ask = float("-inf")
        self.replay_active = False
        self.phone: phone.PhoneCall | None = None
        self._logged_ticks: dict[str, str] = {}
        # Closed loop: Ask answers of this call, KB gaps found at wrap-up, and learned prompts from earlier calls.
        self._kb_llm = kb_llm
        self.learned = learned if learned is not None else LEARNED
        self.asks: list[EvAskAnswer] = []
        self.kb_pending: dict[str, KbSuggestion] = {}
        self.kb_approved: list[str] = []
        self._learned_fired: set[str] = set()
        for c in campaign.checklist:
            self.state.checklist[c.id] = Tick(id=c.id, status="pending")

    # ------------------------------------------------------------------ time + events
    def now_ms(self) -> int:
        return int((time.monotonic() - self.t0) * 1000)

    async def emit(self, ev) -> None:
        ev.t_ms = self.now_ms()  # stamp at send time so t_ms is monotonic across the stream
        data = ev.model_dump(mode="json")
        if isinstance(ev, EvPrompt):
            self.prompt_kinds[ev.prompt_id] = ev.kind
            log("prompt_shown", call_id=self.call_id, t_ms=ev.t_ms, replay=self.replay_active, prompt_id=ev.prompt_id,
                kind=ev.kind, source=ev.source, evidence_turn=ev.evidence_turn)
        elif isinstance(ev, EvChecklist):
            # Analytics: one line per item the first time it becomes done/breached (ids and statuses only).
            for tick in ev.items:
                if tick.status in ("done", "breached") and self._logged_ticks.get(tick.id) != tick.status:
                    self._logged_ticks[tick.id] = tick.status
                    log("checklist_change", call_id=self.call_id, t_ms=ev.t_ms, replay=self.replay_active,
                        item_id=tick.id, status=tick.status, evidence_turn=tick.evidence_turn)
        self.events.append(data)
        targets = ["agent", "customer"] if data["type"] == "call_status" else ["agent"]
        for role in targets:
            for ws, ob in list(self.sockets[role].items()):
                if ob.closed:
                    self.sockets[role].pop(ws, None)
                else:
                    ob.put_json(data)

    def _spawn(self, coro) -> asyncio.Task:
        t = asyncio.create_task(coro)
        self._tasks.add(t)
        t.add_done_callback(self._tasks.discard)
        return t

    # ------------------------------------------------------------------ sockets
    async def join(self, ws, role: str, outbox: Outbox | None = None) -> None:
        ob = self.sockets[role][ws] = outbox or Outbox(ws)
        log("room_join", call_id=self.call_id, room=self.room_id, role=role, t_ms=self.now_ms())
        if role == "agent":
            t = self.now_ms()
            for ev in (EvCallStatus(status=self.status, t_ms=t), EvLead(lead=self.state.lead, t_ms=t),
                       EvStage(stage=self.state.stage, t_ms=t),
                       EvChecklist(items=checklist_items(self.state, self.campaign), t_ms=t)):
                ob.put_json(ev.model_dump(mode="json"))
        else:
            ob.put_json(EvCallStatus(status=self.status, t_ms=self.now_ms()).model_dump(mode="json"))
        if self.status == "waiting" and self.sockets["agent"] and self.sockets["customer"]:
            self.status = "connected"
            await self.emit(EvCallStatus(status="connected", t_ms=self.now_ms()))

    async def leave(self, ws, role: str) -> None:
        ob = self.sockets[role].pop(ws, None)
        if ob is not None:
            await ob.close()
        log("room_leave", call_id=self.call_id, room=self.room_id, role=role, t_ms=self.now_ms())

    @property
    def empty(self) -> bool:
        return not self.sockets["agent"] and not self.sockets["customer"]

    # ------------------------------------------------------------------ audio
    def _make_stt(self, channel: str) -> SttChannel:
        return SttChannel(channel, self.settings.stt_model, self.campaign.custom_vocabulary,
                          self._on_partial, self._on_final, self.now_ms,
                          hybrid_endpointing=self.settings.stt_endpointing == "hybrid", call_id=self.call_id)

    def _relay(self, channel: str, pcm: bytes, source: str) -> None:
        """Send an accepted frame to the other role (and, for a replay, to the speaker's own role too)."""
        frame = bytes([AUDIO_TAG[channel]]) + pcm
        other = "customer" if channel == "agent" else "agent"
        roles = ("agent", "customer") if source == "replay" else (other,)
        for role in roles:
            for ob in self.sockets[role].values():
                ob.put_audio(frame)

    async def on_audio(self, channel: str, pcm: bytes, t_ms: int | None = None, *,
                       source: Literal["mic", "replay"] = "mic") -> None:
        if self.status == "ended" or not pcm or len(pcm) > MAX_FRAME_BYTES or len(pcm) % 2:
            return
        now = self.now_ms()
        if now > MAX_CALL_MS:
            if not self._auto_ended:
                self._auto_ended = True
                log("call_max_duration", "WARNING", call_id=self.call_id, t_ms=now)
                self._spawn(self.end_call())
            return
        budget = int((now + AUDIO_BURST_MS) * 32 * AUDIO_RATE_FACTOR)  # 32 bytes per ms at 16 kHz int16
        if self._audio_bytes[channel] + len(pcm) > budget:
            if channel not in self._audio_throttled:
                self._audio_throttled.add(channel)
                log("audio_throttled", "WARNING", call_id=self.call_id, channel=channel, t_ms=now)
            return
        self._audio_bytes[channel] += len(pcm)
        if self.settings.audio_relay:
            self._relay(channel, pcm, source)
        t = now if t_ms is None else t_ms
        self.recorder.add(channel, pcm, max(0, t - len(pcm) // 32))
        stt = self.stt.get(channel)
        if stt is None:
            stt = self.stt[channel] = self._stt_factory(channel)
            stt.start()
        stt.push(pcm, t)

    async def run_source(self, source: AudioSource) -> None:
        """Feed an AudioSource (replay) into the room on the live clock."""
        self.replay_active = True
        try:
            async for chunk in source.chunks():
                await self.on_audio(chunk.channel, chunk.pcm, source="replay")
        finally:
            self.replay_active = False
            await source.close()

    def _turn_id(self, channel: str) -> str:
        tid = self.open_turns.get(channel)
        if tid is None:
            self._turn_no += 1
            tid = self.open_turns[channel] = f"T{self._turn_no}"
        return tid

    async def _on_partial(self, channel: str, text: str, t_ms: int, start: int, end: int) -> None:
        await self.emit(EvTranscript(turn_id=self._turn_id(channel), speaker=channel, text=text[:2000], final=False, t_ms=t_ms))

    async def _on_final(self, channel: str, text: str, t_ms: int, start: int, end: int) -> None:
        tid = self._turn_id(channel)
        self.open_turns.pop(channel, None)
        turn = Turn(turn_id=tid, speaker=channel, text=text[:2000], start_ms=start, end_ms=max(end, start))
        self.state.turns.append(turn)
        await self.emit(EvTranscript(turn_id=tid, speaker=channel, text=turn.text, final=True, t_ms=t_ms))
        if channel == "agent":
            self.agent_turn_ended.set()
        self.turn_q.put_nowait((turn, end, t_ms))

    async def add_text_turn(self, channel: str, text: str) -> None:
        """Inject a final turn without audio (debug page and tests)."""
        t = self.now_ms()
        await self._on_final(channel, text, t, max(0, t - 2000), t)

    # ------------------------------------------------------------------ turn engine
    async def _turn_worker(self) -> None:
        while True:
            turn, speech_end, final_at = await self.turn_q.get()
            try:
                await self._run_turn(turn, speech_end, final_at)
            except Exception as e:  # noqa: BLE001 - one bad turn must not stop the call
                log("turn_failed", "ERROR", call_id=self.call_id, turn_id=turn.turn_id, error=f"{type(e).__name__}: {e}")
            finally:
                self.turn_q.task_done()

    async def _stub_turn(self, state: CallState, turn: Turn, campaign: Campaign):
        """TURN_STUB=1: stands in for process_turn without any network. Rules result plus a fixed wait for the 'model'."""
        await asyncio.sleep(self.settings.turn_stub_delay_ms / 1000)
        return rules_result(state, turn, campaign)

    async def _emit_result(self, turn: Turn, result, seq: int) -> None:
        for ev in apply_result(self.state, turn, result, self.campaign, self.board, seq, self.now_ms()):
            await self.emit(ev)

    async def _run_turn(self, turn: Turn, speech_end: int, final_at: int) -> None:
        # Two passes over one turn. The rules-only result is applied and emitted at once (no network), then the
        # model result is applied under the same `seq`. apply_result only emits what changed (ticks move forward,
        # a card with the same source is not re-shown, fields are diffed, the stage only advances), so the second
        # pass sends just the model's additions.
        self.seq += 1
        seq = self.seq
        fast = merge(None, rules_result(self.state, turn, self.campaign), self.campaign)  # merge() also derives the breach alert
        await self._emit_result(turn, fast, seq)
        await self._show_learned(turn, seq)
        rules_ms = max(0, self.now_ms() - final_at)
        t_llm = time.monotonic()
        try:
            result = await self._turn_fn(self.state, turn, self.campaign)
        except Exception as e:  # noqa: BLE001 - the rules result is already on screen
            result = None
            log("turn_model_failed", "ERROR", call_id=self.call_id, turn_id=turn.turn_id, error=f"{type(e).__name__}: {e}")
        llm_ms = int((time.monotonic() - t_llm) * 1000)
        if result is not None:
            await self._emit_result(turn, result, seq)
        stt_ms = max(0, final_at - speech_end)
        total = max(0, self.now_ms() - speech_end)
        await self.emit(EvLatency(turn_id=turn.turn_id, stt_ms=stt_ms, llm_ms=llm_ms, total_ms=total, t_ms=self.now_ms()))
        log("turn_latency", call_id=self.call_id, t_ms=self.now_ms(), replay=self.replay_active,
            turn_id=turn.turn_id, speaker=turn.speaker, stt_ms=stt_ms,
            llm_ms=llm_ms, total_ms=total, rules_ms=rules_ms, queue_ms=int((t_llm - self.t0) * 1000) - final_at, stage=self.state.stage)

    async def _show_learned(self, turn: Turn, seq: int) -> None:
        """Closed loop: a customer turn matching a KB answer approved at an earlier call's wrap-up shows it live."""
        item = self.learned.match(self.campaign.id, turn, self.call_id)
        if item is None or item.key in self._learned_fired:
            return
        self._learned_fired.add(item.key)
        s = item.suggestion
        t = self.now_ms()
        prompt = EvPrompt(prompt_id=self.board.new_id("info"), kind="info", title=s.question, body=s.draft_answer,
                          source=f"learned:{s.id}", evidence_turn=turn.turn_id, learned_from=item.from_call, t_ms=t)
        for ev in self.board.add(prompt, seq):
            await self.emit(ev)
        log("learned_prompt_shown", call_id=self.call_id, t_ms=t, replay=self.replay_active, from_call=item.from_call,
            turn_id=turn.turn_id)

    # ------------------------------------------------------------------ commands
    async def on_command(self, role: str, raw: str) -> None:
        t = self.now_ms()
        if role != "agent":
            log("command_rejected_role", "WARNING", call_id=self.call_id, t_ms=t, role=role)
            return
        if len(raw) > MAX_TEXT_BYTES:
            log("command_rejected_size", "WARNING", call_id=self.call_id, t_ms=t, size=len(raw))
            return
        try:
            cmd = _cmd.validate_json(raw)
        except ValidationError as e:
            log("command_invalid", "WARNING", call_id=self.call_id, t_ms=t, error=str(e)[:300])
            return
        self._log_command(cmd, t)
        if isinstance(cmd, CmdCallStart):
            self.state.lead = load_lead(cmd.lead_id)
            await self.emit(EvLead(lead=self.state.lead, t_ms=t))
        elif isinstance(cmd, CmdPhoneDial):
            self._spawn(phone.dial(self, cmd.number))
        elif isinstance(cmd, CmdCallEnd):
            self._spawn(self.end_call())
        elif isinstance(cmd, CmdPromptAction):
            if cmd.action in ("dismiss", "wrong"):
                for ev in self.board.remove(cmd.prompt_id, t):
                    await self.emit(ev)
        elif isinstance(cmd, CmdAsk):
            limited = self._ask_limit()
            if limited:
                log("ask_rate_limited", "WARNING", call_id=self.call_id, t_ms=t, reason=limited)
                await self.emit(EvAskAnswer(question=cmd.question[:500], answer=limited, source=None, t_ms=t))
            else:
                self._spawn(self._ask(cmd.question))
        elif isinstance(cmd, CmdWrapupSave):
            self._spawn(self.save(cmd))
        elif isinstance(cmd, CmdKbApprove):
            await self._approve_kb(cmd.suggestion_id)

    async def _approve_kb(self, suggestion_id: str) -> None:
        """Agent approves a wrap-up KB suggestion: from now on it is a live prompt on later calls."""
        s = self.kb_pending.get(suggestion_id)
        if self.status != "ended" or s is None or suggestion_id in self.kb_approved:
            return
        self.learned.add(self.campaign.id, s, from_call=self.call_id)
        self.kb_approved.append(suggestion_id)
        log("kb_approved", call_id=self.call_id, t_ms=self.now_ms(), suggestion_id=suggestion_id,
            triggers=len(s.triggers))
        await self.emit(EvKbSuggestions(suggestions=list(self.kb_pending.values()), approved=list(self.kb_approved),
                                        t_ms=self.now_ms()))

    def _log_command(self, cmd, t: int) -> None:
        f: dict[str, Any] = {"call_id": self.call_id, "t_ms": t, "replay": self.replay_active, "type": cmd.type}
        if isinstance(cmd, (CmdPromptAction, CmdFeedback)):
            f["prompt_id"] = cmd.prompt_id
            f["prompt_kind"] = self.prompt_kinds.get(cmd.prompt_id)
            f["action" if isinstance(cmd, CmdPromptAction) else "rating"] = getattr(cmd, "action", None) or cmd.rating
        elif isinstance(cmd, CmdAsk):
            f["question_chars"] = len(cmd.question)  # length only: the question text may carry PII
        elif isinstance(cmd, CmdWrapupSave):
            f["disposition"] = cmd.disposition
            f["consent"] = cmd.consent
        elif isinstance(cmd, CmdCallStart):
            f["lead_id"] = cmd.lead_id
        log("command", **f)

    def _ask_limit(self) -> str | None:
        """None if this ask may go to Gemini (and counts it); otherwise the message to show the agent."""
        if self._asks >= ASK_MAX_PER_CALL:
            return "Question limit for this call reached."
        now = time.monotonic()
        if now - self._last_ask < ASK_MIN_INTERVAL_S:
            return "Please wait a moment before asking again."
        self._asks += 1
        self._last_ask = now
        return None

    async def _ask(self, question: str) -> None:
        t0 = time.monotonic()
        llm.CALL_ID.set(self.call_id)   # label for the llm_call ops events
        ev = await self.ask.answer(question, self.now_ms())
        ev.t_ms = self.now_ms()
        self.asks.append(ev)
        log("ask_answered", call_id=self.call_id, t_ms=ev.t_ms, replay=self.replay_active, source=ev.source,
            in_kb=ev.source is not None, latency_ms=int((time.monotonic() - t0) * 1000),
            question_chars=len(question))
        await self.emit(ev)

    async def end_call(self) -> None:
        if self.status == "ended":
            return
        self.status = "ended"
        await self.emit(EvCallStatus(status="ended", t_ms=self.now_ms()))
        await phone.hangup(self)
        await asyncio.sleep(1.0)  # let in-flight finals arrive
        for s in self.stt.values():
            await s.close()
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(self.turn_q.join(), timeout=10)
        # Wrap-up and KB-gap review run side by side; gaps never hold up the wrap-up form.
        self.wrapup, gaps = await asyncio.gather(
            generate_wrapup(self.state, self.campaign, self.settings.ask_model, self.now_ms(),
                            llm_call=self._wrapup_llm, location=self.settings.ask_location),
            find_kb_gaps(self.state, self.campaign, self.asks, self.settings.ask_model,
                         llm_call=self._kb_llm, location=self.settings.ask_location),
        )
        self.wrapup.t_ms = self.now_ms()
        await self.emit(self.wrapup)
        if gaps:
            self.kb_pending = {s.id: s for s in gaps}
            await self.emit(EvKbSuggestions(suggestions=gaps, approved=[], t_ms=self.now_ms()))

    async def save(self, cmd: CmdWrapupSave) -> dict | None:
        try:
            fields = validate_save(cmd, self.campaign)
        except ConsentError as e:
            log("wrapup_save_rejected", "WARNING", call_id=self.call_id, t_ms=self.now_ms(), reason=str(e))
            await self.emit(EvWrapupSaved(ok=False, call_id=self.call_id, reason=str(e), t_ms=self.now_ms()))
            return None
        except ValueError as e:
            log("wrapup_save_invalid", "WARNING", call_id=self.call_id, t_ms=self.now_ms(), reason=str(e))
            await self.emit(EvWrapupSaved(ok=False, call_id=self.call_id, reason=str(e), t_ms=self.now_ms()))
            return None
        async with self._save_lock:  # one handoff per call, even if save is clicked twice
            if self.saved is not None:
                await self.emit(EvWrapupSaved(ok=True, call_id=self.call_id, qa=self.qa_outcome, t_ms=self.now_ms()))
                return self.saved
            try:
                saved = await save_and_handoff(self.settings, self.state, self.recorder, self.started_at, fields,
                                               cmd.disposition)
            except Exception as e:  # noqa: BLE001 - report handoff failure back to the agent screen
                reason = f"{type(e).__name__}: {str(e)[:200]}"
                log("wrapup_save_failed", "ERROR", call_id=self.call_id, t_ms=self.now_ms(), reason=reason)
                await self.emit(EvWrapupSaved(ok=False, call_id=self.call_id, reason=reason, t_ms=self.now_ms()))
                return None
            # Set both inside the lock, so a second Save that was waiting sees the outcome, not None.
            self.qa_outcome = qa_outcome(saved)
            self.saved = saved
        log("wrapup_saved", call_id=self.call_id, t_ms=self.now_ms(), qa=self.qa_outcome,
            **{k: v for k, v in self.saved.items() if k != "dir"})
        await self.emit(EvWrapupSaved(ok=True, call_id=self.call_id, qa=self.qa_outcome, t_ms=self.now_ms()))
        if self.qa_outcome == "sent" and self.settings.qa_url:
            self._spawn(poll_qa(self.settings, self.call_id, self.emit))
        return self.saved

    async def close(self) -> None:
        for s in self.stt.values():
            await s.close()
        self._worker.cancel()
        for t in list(self._tasks):
            t.cancel()
        for role in self.sockets.values():
            for ob in list(role.values()):
                await ob.close()
