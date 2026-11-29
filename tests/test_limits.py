"""P0 hardening: model deadline, per-call caps, rate limits and the single-handoff guard. Gemini is stubbed."""
from __future__ import annotations

import asyncio
import time

import pytest

from gateway import room as room_mod
from gateway import turn_engine
from gateway.campaign import load_campaign
from gateway.config import ROOT, get_settings
from gateway.room import CallRoom
from gateway.schemas import CallState, CmdWrapupSave, Turn
from gateway.campaign import load_lead

CAMPAIGN = load_campaign(ROOT / "campaign/suraksha_health.yaml")


class NullStt:
    def __init__(self):
        self.frames = 0

    def push(self, pcm, t):
        self.frames += 1

    def start(self):
        pass

    async def close(self):
        pass


class CountingAsk:
    def __init__(self):
        self.calls = 0

    async def answer(self, q, t_ms=0):
        from gateway.schemas import EvAskAnswer
        self.calls += 1
        return EvAskAnswer(question=q, answer="30 days", source="free_look", t_ms=t_ms)


@pytest.fixture
def settings(tmp_path, monkeypatch):
    get_settings.cache_clear()
    monkeypatch.setenv("QA_URL", "")
    monkeypatch.setenv("GCS_BUCKET", "")
    s = get_settings()
    object.__setattr__(s, "recordings_dir", tmp_path)
    yield s
    get_settings.cache_clear()


def _room(settings, **kw):
    stt = NullStt()
    r = CallRoom("r-lim", settings, CAMPAIGN, stt_factory=lambda ch: stt, turn_fn=None, **kw)
    return r, stt


# ---------------------------------------------------------------- A1: model deadline

async def test_slow_model_falls_back_to_rules_within_deadline(monkeypatch):
    monkeypatch.setattr(turn_engine, "TURN_DEADLINE_S", 0.05)
    st = CallState(call_id="c", lead=load_lead())
    turn = Turn(turn_id="T14", speaker="agent", text="Aur sir, claim 100% approve hoga, guarantee hai.", start_ms=0, end_ms=1)

    async def slow(*a, **k):
        await asyncio.sleep(5)
        return {"stage": "opening", "fields": {}}

    t0 = time.monotonic()
    r = await turn_engine.process_turn(st, turn, CAMPAIGN, llm_call=slow)
    assert time.monotonic() - t0 < 1.0
    assert any(t.id == "C5" and t.status == "breached" for t in r.ticks)  # rules still catch the breach


# ---------------------------------------------------------------- X2 / S2: audio budget and call cap

async def test_audio_faster_than_real_time_is_dropped(settings):
    r, stt = _room(settings, ask=CountingAsk())
    frame = b"\x00\x01" * 1600  # 100 ms
    for _ in range(200):  # 20 s of audio sent at once, at t ~ 0
        await r.on_audio("agent", frame)
    # budget = burst + 1.5x real time, so only a few seconds' worth gets through
    assert stt.frames < 60
    assert len(r.recorder.tracks["agent"]) <= 60 * len(frame)
    await r.close()


async def test_call_auto_ends_after_max_duration(settings, monkeypatch):
    monkeypatch.setattr(room_mod, "MAX_CALL_MS", 1000)
    r, stt = _room(settings, ask=CountingAsk(), wrapup_llm=_wrap_llm)
    monkeypatch.setattr(r, "now_ms", lambda: 2000)
    await r.on_audio("agent", b"\x00\x01" * 1600)
    assert stt.frames == 0
    for _ in range(50):
        if r.status == "ended":
            break
        await asyncio.sleep(0.05)
    assert r.status == "ended"
    await r.close()


async def _wrap_llm(*a, **k):
    return {"fields": {}, "disposition": "callback", "summary": "x"}


# ---------------------------------------------------------------- X2: ask rate limit

async def test_ask_is_rate_limited(settings):
    ask = CountingAsk()
    r, _ = _room(settings, ask=ask)
    for _ in range(5):
        await r.on_command("agent", '{"type": "ask", "question": "free look?"}')
    await asyncio.sleep(0.05)
    assert ask.calls == 1
    answers = [e for e in r.events if e["type"] == "ask_answer"]
    assert len(answers) == 5 and sum(a["source"] is None for a in answers) == 4
    await r.close()


async def test_ask_has_per_call_cap(settings, monkeypatch):
    monkeypatch.setattr(room_mod, "ASK_MIN_INTERVAL_S", 0)
    monkeypatch.setattr(room_mod, "ASK_MAX_PER_CALL", 3)
    ask = CountingAsk()
    r, _ = _room(settings, ask=ask)
    for _ in range(6):
        await r.on_command("agent", '{"type": "ask", "question": "free look?"}')
        await asyncio.sleep(0.01)
    assert ask.calls == 3
    await r.close()


# ---------------------------------------------------------------- X5: one handoff per call

async def test_concurrent_saves_hand_off_once(settings, monkeypatch):
    calls = 0

    async def fake_handoff(*a, **k):
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.05)
        return {"mode": "local"}

    monkeypatch.setattr(room_mod, "save_and_handoff", fake_handoff)
    r, _ = _room(settings, ask=CountingAsk())
    cmd = CmdWrapupSave(fields={}, disposition="sale_paid", consent={"recording": True, "data": True})
    await asyncio.gather(r.save(cmd), r.save(cmd), r.save(cmd))
    assert calls == 1
    assert [e["ok"] for e in r.events if e["type"] == "wrapup_saved"] == [True, True, True]
    await r.close()


# ---------------------------------------------------------------- S2: rooms per instance

def test_room_limit_per_instance(monkeypatch):
    import gateway.main as main

    monkeypatch.setattr(main, "MAX_ROOMS", 1)
    main.rooms.clear()
    main.rooms["busy"] = object()  # type: ignore[assignment]
    try:
        with pytest.raises(main.RoomLimitError):
            main.get_room("another")
        assert main.get_room("busy") is main.rooms["busy"]
    finally:
        main.rooms.clear()


# ---------------------------------------------------------------- S2: recorder byte cap

def test_recorder_stops_growing_at_the_byte_cap():
    from gateway.wrapup import BYTES_PER_MS, Recorder

    rec = Recorder(max_bytes=10_000)
    chunk = b"\x01\x00" * 1600  # 100 ms
    for i in range(20):
        rec.add("agent", chunk, i * 100)
        rec.add("customer", chunk, i * 100)
    assert sum(len(t) for t in rec.tracks.values()) <= 10_000
    assert rec.truncated is True
    # A late chunk after truncation neither raises nor allocates a huge silence gap.
    rec.add("agent", chunk, 50 * 60 * 1000)
    assert sum(len(t) for t in rec.tracks.values()) <= 10_000
    assert rec.stereo_wav()[:4] == b"RIFF"


def test_recorder_default_cap_does_not_truncate_a_normal_call():
    from gateway.wrapup import Recorder

    rec = Recorder()
    rec.add("agent", b"\x00\x00" * 1600, 0)
    assert rec.truncated is False


# ---------------------------------------------------------------- QA handoff outcome on wrapup_saved

def _saved_events(r):
    return [e for e in r.events if e["type"] == "wrapup_saved"]


async def _save_with(settings, monkeypatch, handoff_result):
    calls = 0

    async def fake_handoff(*a, **k):
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.02)
        return handoff_result

    monkeypatch.setattr(room_mod, "save_and_handoff", fake_handoff)
    r, _ = _room(settings, ask=CountingAsk())
    cmd = CmdWrapupSave(fields={}, disposition="sale_paid", consent={"recording": True, "data": True})
    await asyncio.gather(r.save(cmd), r.save(cmd))
    return r, lambda: calls


async def test_saved_event_reports_qa_sent(settings, monkeypatch):
    r, calls = await _save_with(settings, monkeypatch, {"mode": "local", "qa_status": 202})
    assert [e["qa"] for e in _saved_events(r)] == ["sent", "sent"]  # a double save repeats the outcome
    assert calls() == 1
    await r.close()


async def test_saved_event_reports_qa_sent_via_pubsub(settings, monkeypatch):
    r, _ = await _save_with(settings, monkeypatch, {"mode": "gcs"})
    assert _saved_events(r)[-1]["qa"] == "sent"
    await r.close()


async def test_saved_event_reports_qa_failed(settings, monkeypatch):
    r, _ = await _save_with(settings, monkeypatch, {"mode": "local", "qa_error": "ConnectError"})
    ev = _saved_events(r)[-1]
    assert ev["ok"] is True and ev["qa"] == "failed"  # the call itself was saved locally
    await r.close()


async def test_saved_event_reports_qa_failed_on_bad_status(settings, monkeypatch):
    r, _ = await _save_with(settings, monkeypatch, {"mode": "local", "qa_status": 401})
    assert _saved_events(r)[-1]["qa"] == "failed"
    await r.close()


async def test_saved_event_reports_not_configured(settings, monkeypatch):
    r, _ = await _save_with(settings, monkeypatch, {"mode": "local"})
    assert _saved_events(r)[-1]["qa"] == "not_configured"
    await r.close()


async def test_rejected_save_has_no_qa_value(settings):
    r, _ = _room(settings, ask=CountingAsk())
    await r.save(CmdWrapupSave(fields={}, disposition="sale_paid", consent={"recording": True, "data": False}))
    ev = _saved_events(r)[-1]
    assert ev["ok"] is False and ev.get("qa") is None
    await r.close()
