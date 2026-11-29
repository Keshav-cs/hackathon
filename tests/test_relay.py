"""Audio relay between the agent and customer sockets."""
from __future__ import annotations

import asyncio

import pytest

from gateway import room as room_mod
from gateway.campaign import load_campaign
from gateway.config import ROOT, get_settings
from gateway.room import CallRoom

CAMPAIGN = load_campaign(ROOT / "campaign/suraksha_health.yaml")
PCM = b"\x01\x02" * 1600


class NullStt:
    def __init__(self):
        self.frames = 0

    def push(self, pcm, t):
        self.frames += 1

    def start(self):
        pass

    async def close(self):
        pass


class Ws:
    def __init__(self):
        self.sent: list = []

    async def send_json(self, data):
        self.sent.append(data)

    async def send_bytes(self, data):
        self.sent.append(data)

    @property
    def audio(self):
        return [m for m in self.sent if isinstance(m, bytes)]

    @property
    def events(self):
        return [m for m in self.sent if isinstance(m, dict)]


@pytest.fixture
def settings(tmp_path, monkeypatch):
    get_settings.cache_clear()
    monkeypatch.setenv("QA_URL", "")
    monkeypatch.setenv("GCS_BUCKET", "")
    s = get_settings()
    object.__setattr__(s, "recordings_dir", tmp_path)
    yield s
    get_settings.cache_clear()


async def _setup(settings):
    stt = NullStt()
    r = CallRoom("r-relay", settings, CAMPAIGN, stt_factory=lambda ch: stt)
    agent, cust = Ws(), Ws()
    await r.join(agent, "agent")
    await r.join(cust, "customer")
    return r, stt, agent, cust


async def _flush():
    await asyncio.sleep(0.05)


async def test_agent_mic_reaches_customer_only(settings):
    r, _, agent, cust = await _setup(settings)
    await r.on_audio("agent", PCM)
    await _flush()
    assert cust.audio == [b"\x00" + PCM]
    assert agent.audio == []
    await r.close()


async def test_customer_mic_reaches_agent_only(settings):
    r, _, agent, cust = await _setup(settings)
    await r.on_audio("customer", PCM)
    await _flush()
    assert agent.audio == [b"\x01" + PCM]
    assert cust.audio == []
    await r.close()


async def test_replay_frames_reach_both_roles(settings):
    r, _, agent, cust = await _setup(settings)
    await r.on_audio("agent", PCM, source="replay")
    await _flush()
    assert agent.audio == [b"\x00" + PCM]
    assert cust.audio == [b"\x00" + PCM]
    await r.close()


async def test_throttled_or_ended_frames_not_relayed(settings):
    r, _, agent, cust = await _setup(settings)
    for _ in range(200):
        await r.on_audio("agent", PCM)
    await _flush()
    assert len(cust.audio) < 60  # over-budget frames were dropped before the relay
    n = len(cust.audio)
    r.status = "ended"
    await r.on_audio("agent", PCM)
    await _flush()
    assert len(cust.audio) == n
    await r.close()


async def test_relay_off(settings):
    object.__setattr__(settings, "audio_relay", False)
    try:
        r, stt, agent, cust = await _setup(settings)
        await r.on_audio("agent", PCM)
        await r.on_audio("customer", PCM)
        await _flush()
        assert agent.audio == [] and cust.audio == []
        assert stt.frames == 2
        await r.close()
    finally:
        object.__setattr__(settings, "audio_relay", True)


async def test_customer_gets_no_customer_audio_or_events(settings):
    r, _, agent, cust = await _setup(settings)
    await r.add_text_turn("agent", "namaste")
    await r.add_text_turn("customer", "haan boliye")
    await r.on_audio("agent", PCM)
    await r.on_audio("customer", PCM)
    await asyncio.sleep(0.2)
    assert {e["type"] for e in cust.events} == {"call_status"}
    assert cust.audio == [b"\x00" + PCM]
    await r.close()
