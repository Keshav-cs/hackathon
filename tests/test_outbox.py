"""Per-socket outbox: ordered JSON, droppable audio, a slow client can't stall the room."""
from __future__ import annotations

import asyncio
import time

from gateway.campaign import load_campaign
from gateway.config import ROOT, get_settings
from gateway.outbox import Outbox
from gateway.room import CallRoom
from gateway.schemas import EvCallStatus

CAMPAIGN = load_campaign(ROOT / "campaign/suraksha_health.yaml")


class FakeWs:
    def __init__(self, delay: float = 0.0, fail: bool = False):
        self.delay, self.fail = delay, fail
        self.sent: list = []

    async def send_json(self, data):
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.fail:
            raise RuntimeError("closed")
        self.sent.append(("json", data))

    async def send_bytes(self, data):
        if self.delay:
            await asyncio.sleep(self.delay)
        self.sent.append(("audio", data))


async def _drain(ob: Outbox, ws: FakeWs, timeout: float = 3.0):
    end = time.monotonic() + timeout
    while ob._q and time.monotonic() < end:
        await asyncio.sleep(0.01)
    await asyncio.sleep(ws.delay * 2 + 0.02)


async def test_json_order_kept_and_never_dropped():
    ws = FakeWs(delay=0.002)
    ob = Outbox(ws)
    for i in range(50):
        ob.put_json({"i": i})
    await _drain(ob, ws)
    assert [d["i"] for k, d in ws.sent if k == "json"] == list(range(50))
    await ob.close()


async def test_audio_drops_oldest_when_behind():
    ws = FakeWs(delay=0.02)
    ob = Outbox(ws)
    for i in range(20):
        ob.put_audio(bytes([i]))
    await _drain(ob, ws)
    frames = [d for k, d in ws.sent if k == "audio"]
    assert len(frames) <= 6
    assert frames[-1] == bytes([19])
    assert ob.dropped_audio >= 14
    await ob.close()


async def test_slow_socket_does_not_block_room(monkeypatch):
    get_settings.cache_clear()
    room = CallRoom("r-ob", get_settings(), CAMPAIGN)
    slow, fast = FakeWs(delay=0.5), FakeWs()
    await room.join(slow, "customer")
    await room.join(fast, "agent")
    t0 = time.monotonic()
    for _ in range(10):
        await room.emit(EvCallStatus(status="connected", t_ms=0))
    assert time.monotonic() - t0 < 0.2
    await asyncio.sleep(0.1)
    assert sum(1 for k, d in fast.sent if k == "json" and d["type"] == "call_status") >= 10
    await room.close()
    get_settings.cache_clear()


async def test_failed_send_marks_closed():
    ws = FakeWs(fail=True)
    ob = Outbox(ws)
    ob.put_json({"a": 1})
    await asyncio.sleep(0.05)
    assert ob.closed is True
    ob.put_json({"b": 2})
    ob.put_audio(b"x")
    assert not ob._q
    await ob.close()
