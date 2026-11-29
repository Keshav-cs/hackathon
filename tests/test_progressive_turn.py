"""A2: the rules-only result goes out at once; the model result is applied later and only the delta is emitted."""
from __future__ import annotations

import asyncio

import pytest

from gateway.campaign import load_campaign
from gateway.config import ROOT, get_settings
from gateway.room import CallRoom
from gateway.schemas import ObjectionHit, Tick, TurnResult
from gateway.turn_engine import merge, rules_result

CAMPAIGN = load_campaign(ROOT / "campaign" / "suraksha_health.yaml")
C1_TEXT = "Ye call quality ke liye record ho rahi hai."
OBJ_TEXT = "Premium zyada hai mere liye."


def _types(room, *kinds):
    return [e for e in room.events if e["type"] in kinds]


def _prompts(room):
    return _types(room, "prompt")


def _make_room(turn_fn):
    return CallRoom("r-prog", get_settings(), CAMPAIGN, stt_factory=lambda ch: None, turn_fn=turn_fn, ask=object())


def _delayed_model(gate: asyncio.Event, extra: dict | None = None, calls: list | None = None):
    """Stub turn_fn: waits for `gate` (the 'model'), then returns rules merged with the model's additions."""
    async def turn_fn(state, turn, campaign):
        if calls is not None:
            calls.append(turn.turn_id)
        await gate.wait()
        rules = rules_result(state, turn, campaign)
        model = rules.model_copy(update=extra or {})
        return merge(model, rules, campaign)
    return turn_fn


async def _drain(room):
    await asyncio.wait_for(room.turn_q.join(), timeout=2)


async def test_rules_result_is_emitted_before_the_model_returns():
    gate = asyncio.Event()
    room = _make_room(_delayed_model(gate, {"stage": "need_discovery", "next_question": "Who is covered?"}))
    try:
        await room.add_text_turn("agent", C1_TEXT)
        await asyncio.sleep(0.05)  # model still pending
        checklist = _types(room, "checklist")
        assert checklist and next(i for i in checklist[-1]["items"] if i["id"] == "C1")["status"] == "done"
        assert not _types(room, "latency"), "latency is reported once the model has finished"
        assert not [p for p in _prompts(room) if p["kind"] == "next_question"]
        assert room.state.stage == "opening"
        n_checklist = len(checklist)

        gate.set()
        await _drain(room)
        assert [p for p in _prompts(room) if p["kind"] == "next_question"]
        assert [e["stage"] for e in _types(room, "stage")] == ["need_discovery"]
        assert len(_types(room, "latency")) == 1
        # The model only repeated the C1 tick; the only new checklist event is the stage making items due.
        assert len(_types(room, "checklist")) <= n_checklist + 1
    finally:
        await room.close()


async def test_objection_prompt_is_not_duplicated_when_model_agrees_with_rules():
    gate = asyncio.Event()
    room = _make_room(_delayed_model(gate))
    try:
        await room.add_text_turn("customer", OBJ_TEXT)
        await asyncio.sleep(0.05)
        assert len([p for p in _prompts(room) if p["kind"] == "objection"]) == 1
        gate.set()
        await _drain(room)
        objections = [p for p in _prompts(room) if p["kind"] == "objection"]
        assert len(objections) == 1
        assert not _types(room, "prompt_clear")
        ids = [p["prompt_id"] for p in _prompts(room)]
        assert len(ids) == len(set(ids))
    finally:
        await room.close()


async def test_model_adds_a_prompt_the_rules_did_not_find():
    gate = asyncio.Event()
    extra = {"objection": ObjectionHit(id="ask_spouse", response="x")}
    room = _make_room(_delayed_model(gate, extra))
    try:
        await room.add_text_turn("customer", "Haan ji, dekhte hain.")
        await asyncio.sleep(0.05)
        assert not [p for p in _prompts(room) if p["kind"] == "objection"]
        gate.set()
        await _drain(room)
        assert [p["source"] for p in _prompts(room) if p["kind"] == "objection"] == ["objection:ask_spouse"]
    finally:
        await room.close()


async def test_stage_only_moves_forward_and_late_regression_is_ignored():
    gate = asyncio.Event()
    room = _make_room(_delayed_model(gate, {"stage": "need_discovery"}))
    try:
        await room.add_text_turn("agent", "Aapne family floater dekha tha.")
        gate.set()
        await _drain(room)
        assert room.state.stage == "need_discovery"

        gate2 = asyncio.Event()
        room._turn_fn = _delayed_model(gate2, {"stage": "opening"})  # model goes backwards
        await room.add_text_turn("agent", "Ji aur kuch?")
        gate2.set()
        await _drain(room)
        assert room.state.stage == "need_discovery"
        assert [e["stage"] for e in _types(room, "stage")] == ["need_discovery"]
    finally:
        await room.close()


async def test_breach_alert_from_model_fires_once():
    gate = asyncio.Event()
    extra = {"ticks": [Tick(id="C5", status="breached", evidence_turn="T1")]}
    room = _make_room(_delayed_model(gate, extra))
    try:
        await room.add_text_turn("agent", "Claim 100% approve ho jayega.")
        await asyncio.sleep(0.05)
        gate.set()
        await _drain(room)
        alerts = [p for p in _prompts(room) if p["kind"] == "alert"]
        assert len(alerts) == 1
    finally:
        await room.close()


async def test_model_failure_still_leaves_rules_result_on_screen():
    async def boom(state, turn, campaign):
        raise RuntimeError("model down")

    room = _make_room(boom)
    try:
        await room.add_text_turn("agent", C1_TEXT)
        await _drain(room)
        checklist = _types(room, "checklist")
        assert checklist and next(i for i in checklist[-1]["items"] if i["id"] == "C1")["status"] == "done"
    finally:
        await room.close()


async def test_one_model_call_per_turn_and_turns_stay_ordered():
    gate = asyncio.Event()
    calls: list = []
    room = _make_room(_delayed_model(gate, calls=calls))
    try:
        await room.add_text_turn("agent", C1_TEXT)
        await room.add_text_turn("customer", OBJ_TEXT)
        await asyncio.sleep(0.05)
        assert calls == ["T1"], "the next turn waits for the previous one"
        gate.set()
        await _drain(room)
        assert calls == ["T1", "T2"]
    finally:
        await room.close()


def test_turn_result_is_what_rules_say_at_stage_zero():
    # Sanity for the stub above: rules never move the stage.
    from gateway.schemas import CallState, Turn
    from gateway.campaign import load_lead
    st = CallState(call_id="x", lead=load_lead())
    r = rules_result(st, Turn(turn_id="T1", speaker="agent", text=C1_TEXT, start_ms=0, end_ms=1), CAMPAIGN)
    assert isinstance(r, TurnResult) and r.stage == st.stage


# ---------------------------------------------------------------- TURN_STUB (config + room)
def _stub_settings(monkeypatch, **env):
    from gateway import config
    for k in ("K_SERVICE", "TURN_STUB", "TURN_STUB_DELAY_MS"):
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    config.get_settings.cache_clear()
    try:
        return config.get_settings()
    finally:
        config.get_settings.cache_clear()


def test_turn_stub_env_flag(monkeypatch):
    assert _stub_settings(monkeypatch).turn_stub is False
    s = _stub_settings(monkeypatch, TURN_STUB="1", TURN_STUB_DELAY_MS="40")
    assert s.turn_stub and s.turn_stub_delay_ms == 40
    assert s.has_llm_credentials is False  # no startup warmup call to Gemini


def test_turn_stub_is_ignored_on_cloud_run(monkeypatch):
    s = _stub_settings(monkeypatch, TURN_STUB="1", K_SERVICE="rta-gateway", RTA_JWT_SECRET="x" * 32)
    assert s.turn_stub is False


async def test_stub_room_never_calls_the_model(monkeypatch):
    import dataclasses
    from gateway import turn_engine

    async def forbidden(*a, **k):
        raise AssertionError("Gemini must not be called in stub mode")

    monkeypatch.setattr(turn_engine, "process_turn", forbidden)
    monkeypatch.setattr("gateway.llm.generate_json", forbidden)
    s = dataclasses.replace(get_settings(), turn_stub=True, turn_stub_delay_ms=10)
    room = CallRoom("r-stub", s, CAMPAIGN, stt_factory=lambda ch: None, ask=object())
    try:
        await room.add_text_turn("agent", C1_TEXT)
        await _drain(room)
        assert _types(room, "latency")
        assert next(i for i in _types(room, "checklist")[-1]["items"] if i["id"] == "C1")["status"] == "done"
    finally:
        await room.close()
