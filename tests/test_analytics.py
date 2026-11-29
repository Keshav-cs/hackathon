"""Analytics log lines: what reaches BigQuery through the Cloud Logging sink, and what must never reach it."""
from __future__ import annotations

import asyncio
import json

import pytest

from gateway.campaign import load_campaign
from gateway.config import ROOT, get_settings
from gateway.room import CallRoom
from gateway.schemas import EvAskAnswer, EvChecklist, Tick

CAMPAIGN = load_campaign(ROOT / "campaign/suraksha_health.yaml")
SUNK = {"prompt_shown", "command", "checklist_change", "ask_answered", "turn_latency", "llm_usage"}
PII = "9876543210"


class NullStt:
    def push(self, pcm, t):
        pass

    def start(self):
        pass

    async def close(self):
        pass


class EchoAsk:
    async def answer(self, q, t_ms=0):
        return EvAskAnswer(question=q, answer="30 days", source="free_look", t_ms=t_ms)


import pytest_asyncio


@pytest_asyncio.fixture
async def room(tmp_path, monkeypatch):
    get_settings.cache_clear()
    monkeypatch.setenv("QA_URL", "")
    monkeypatch.setenv("GCS_BUCKET", "")
    s = get_settings()
    object.__setattr__(s, "recordings_dir", tmp_path)

    async def turn_fn(state, turn, campaign):
        from gateway.schemas import TurnResult

        return TurnResult(stage="opening")

    r = CallRoom("r-an", s, CAMPAIGN, stt_factory=lambda ch: NullStt(), turn_fn=turn_fn, ask=EchoAsk())
    yield r
    get_settings.cache_clear()


def lines(logs: list, name: str | None = None) -> list[dict]:
    return [r for r in logs if r.get("message") in ((name,) if name else SUNK)]


async def test_checklist_change_is_logged_once_per_status(room, rta_logs):
    await room.emit(EvChecklist(items=[Tick(id="C1", status="done", evidence_turn="T1"), Tick(id="C2", status="pending")]))
    await room.emit(EvChecklist(items=[Tick(id="C1", status="done", evidence_turn="T1"),
                                       Tick(id="C5", status="breached", evidence_turn="T4")]))
    got = lines(rta_logs, "checklist_change")
    assert [(g["item_id"], g["status"]) for g in got] == [("C1", "done"), ("C5", "breached")]
    assert got[0]["evidence_turn"] == "T1" and got[0]["replay"] is False and got[0]["call_id"] == room.call_id
    await room.close()


async def test_analytics_logs_carry_no_question_or_transcript(room, rta_logs):
    await room.on_command("agent", json.dumps({"type": "ask", "question": f"my phone is {PII}"}))
    await room.add_text_turn("customer", f"mera number {PII} hai, 100% approve hoga na?")
    await room.add_text_turn("agent", "Claim 100% approve hoga, guarantee hai.")  # trips a rule and a prompt
    await asyncio.sleep(0.3)
    got = lines(rta_logs)
    assert {g["message"] for g in got} >= {"command", "ask_answered", "turn_latency"}
    assert not any(PII in json.dumps(g) for g in got)
    assert not any("text" in g or "question" in g for g in got)
    ask = lines(rta_logs, "ask_answered")[0]
    assert ask["question_chars"] == len(f"my phone is {PII}") and ask["in_kb"] is True and ask["source"] == "free_look"
    assert isinstance(ask["latency_ms"], int)
    cmd = lines(rta_logs, "command")[0]
    assert cmd["question_chars"] == len(f"my phone is {PII}")
    await room.close()


async def test_replay_calls_are_flagged(room, rta_logs):
    room.replay_active = True
    await room.on_command("agent", json.dumps({"type": "ask", "question": "free look?"}))
    await asyncio.sleep(0.1)
    assert lines(rta_logs, "command")[0]["replay"] is True
    assert lines(rta_logs, "ask_answered")[0]["replay"] is True
    await room.close()
