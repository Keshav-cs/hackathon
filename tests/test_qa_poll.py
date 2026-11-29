"""QA result after Save: the gateway polls QA server-to-server and emits exactly one qa_result."""
from __future__ import annotations

import asyncio

import httpx
import pytest

from gateway import qa_poll
from gateway import room as room_mod
from gateway.campaign import load_campaign
from gateway.config import ROOT, get_settings
from gateway.room import CallRoom
from gateway.schemas import CmdWrapupSave

CAMPAIGN = load_campaign(ROOT / "campaign/suraksha_health.yaml")
DONE = {
    "call_id": "c1", "status": "done", "qa_score": 62.5, "rating": "Average", "fatal": True,
    "breaches": [{"rule": "No promise of claim approval", "turn_id": "T14"}],
    "lost": [{"parameter": "No promise of claim approval", "points": 15, "quote": "claim 100% approve hoga", "turn_id": "T14"}],
}


@pytest.fixture
def settings(monkeypatch, tmp_path):
    get_settings.cache_clear()
    monkeypatch.setenv("QA_URL", "https://qa.example")
    monkeypatch.setenv("QA_RTA_TOKEN", "tok")
    monkeypatch.setenv("GCS_BUCKET", "")
    s = get_settings()
    object.__setattr__(s, "recordings_dir", tmp_path)
    yield s
    get_settings.cache_clear()


def _client(responses: list, seen: list):
    it = iter(responses)

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        status, body = next(it, responses[-1])
        return httpx.Response(status, json=body)

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_poll_emits_done_once_with_header_token(settings):
    seen, events = [], []

    async def emit(ev):
        events.append(ev)

    http = _client([(200, {"status": "scoring"}), (200, {"status": "scoring"}), (200, DONE)], seen)
    res = await qa_poll.poll_qa(settings, "c1", emit, every_s=0.01, timeout_s=2, http=http)
    assert res.status == "done" and res.qa_score == 62.5 and res.fatal is True
    assert len(events) == 1 and events[0].breaches[0].turn_id == "T14"
    assert seen[0].url == httpx.URL("https://qa.example/api/rta/score/c1")
    assert seen[0].headers["x-rta-token"] == "tok" and "token" not in str(seen[0].url.query)


async def test_poll_times_out(settings):
    events = []

    async def emit(ev):
        events.append(ev)

    http = _client([(200, {"status": "scoring"})], [])
    res = await qa_poll.poll_qa(settings, "c1", emit, every_s=0.05, timeout_s=0.2, http=http)
    assert res.status == "timeout" and len(events) == 1


async def test_poll_reports_failed_and_rejected(settings):
    async def emit(ev):
        pass

    assert (await qa_poll.poll_qa(settings, "c1", emit, every_s=0.01, timeout_s=1,
                                  http=_client([(200, {"status": "failed"})], []))).status == "failed"
    assert (await qa_poll.poll_qa(settings, "c1", emit, every_s=0.01, timeout_s=1,
                                  http=_client([(401, {"detail": "no"})], []))).status == "failed"


async def test_poll_survives_404_and_network_error_then_done(settings):
    calls = {"n": 0}

    def handler(req):
        calls["n"] += 1
        if calls["n"] == 1:
            raise httpx.ConnectError("down")
        if calls["n"] == 2:
            return httpx.Response(404, json={})
        return httpx.Response(200, json=DONE)

    async def emit(ev):
        pass

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    assert (await qa_poll.poll_qa(settings, "c1", emit, every_s=0.01, timeout_s=2, http=http)).status == "done"


async def test_poll_caps_untrusted_strings(settings):
    async def emit(ev):
        pass

    long = {**DONE, "lost": [{"parameter": "x", "points": 1, "quote": "q" * 5000, "turn_id": "T1"}]}
    res = await qa_poll.poll_qa(settings, "c1", emit, every_s=0.01, timeout_s=0.1,
                                http=_client([(200, long)], []))
    assert res.status == "timeout"  # invalid summary is never shown; the card falls back to the QA link


class _NullStt:
    def push(self, pcm, t): pass
    def start(self): pass
    async def close(self): pass


async def _saved_room(settings, monkeypatch, handoff):
    started = []

    async def fake_handoff(*a, **k):
        return handoff

    async def fake_poll(s, call_id, emit, **k):
        started.append(call_id)

    monkeypatch.setattr(room_mod, "save_and_handoff", fake_handoff)
    monkeypatch.setattr(room_mod, "poll_qa", fake_poll)
    r = CallRoom("r-qa", settings, CAMPAIGN, stt_factory=lambda ch: _NullStt(), turn_fn=None, ask=object())
    cmd = CmdWrapupSave(fields={}, disposition="sale_paid", consent={"recording": True, "data": True})
    await asyncio.gather(r.save(cmd), r.save(cmd))
    await asyncio.sleep(0.01)
    await r.close()
    return started


async def test_room_polls_once_when_sent(settings, monkeypatch):
    assert await _saved_room(settings, monkeypatch, {"mode": "local", "qa_status": 202}) != []
    assert len(await _saved_room(settings, monkeypatch, {"mode": "local", "qa_status": 202})) == 1


async def test_room_does_not_poll_when_not_sent(settings, monkeypatch):
    assert await _saved_room(settings, monkeypatch, {"mode": "local", "qa_error": "ConnectError"}) == []
