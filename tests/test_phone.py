"""Twilio phone call: dial/poll/hang-up with a mocked Twilio, and the Media Stream socket with a fake WebSocket."""
from __future__ import annotations

import asyncio
import base64
import json
from array import array
from urllib.parse import parse_qs

import httpx
import pytest
from pydantic import TypeAdapter, ValidationError

from gateway import phone
from gateway.room import CallRoom
from gateway.schemas import ClientCommand, CmdPhoneDial
from tests.test_relay import CAMPAIGN, NullStt, Ws, settings  # noqa: F401  (settings is a fixture)

SID, TOKEN = "ACtest", "secret-token"


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    phone._ACTIVE.clear()
    phone.ROOMS.clear()
    monkeypatch.setattr(phone, "POLL_S", 0.01)
    yield
    phone._transport = None
    phone._ACTIVE.clear()
    phone.ROOMS.clear()


def configure(s, **kw):
    vals = dict(twilio_account_sid=SID, twilio_auth_token=TOKEN, twilio_from_number="+15005550006",
                public_ws_url="wss://gw.example", phone_allowlist=(), max_phone_calls=2, audio_relay=True)
    vals.update(kw)
    for k, v in vals.items():
        object.__setattr__(s, k, v)


class Twilio:
    def __init__(self, statuses=("queued", "ringing", "in-progress"), create_code=201):
        self.reqs: list[httpx.Request] = []
        self.statuses = list(statuses)
        self.create_code = create_code
        phone._transport = httpx.MockTransport(self.handle)

    def handle(self, req: httpx.Request) -> httpx.Response:
        self.reqs.append(req)
        if req.method == "POST" and req.url.path.endswith("/Calls.json"):
            return httpx.Response(self.create_code, json={"sid": "CA1"})
        if req.method == "GET":
            st = self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]
            return httpx.Response(200, json={"status": st})
        return httpx.Response(200, json={})

    def form(self, i):
        return {k: v[0] for k, v in parse_qs(self.reqs[i].content.decode()).items()}

    def posts(self):
        return [i for i, q in enumerate(self.reqs) if q.method == "POST"]


async def make_room(settings, rid="r-ph"):
    r = CallRoom(rid, settings, CAMPAIGN, stt_factory=lambda ch: NullStt())
    phone.ROOMS[rid] = r
    agent = Ws()
    await r.join(agent, "agent")
    return r, agent


def statuses(agent):
    return [(e["status"], e.get("reason")) for e in agent.events if e["type"] == "phone_status"]


async def sts(agent):
    await asyncio.sleep(0.05)
    return statuses(agent)


async def settle():
    await asyncio.sleep(0.2)


def test_number_validation():
    ta = TypeAdapter(ClientCommand)
    assert isinstance(ta.validate_python({"type": "phone_dial", "number": "9876543210"}), CmdPhoneDial)
    for bad in ("+919876543210", "987654321", "5876543210", "98765abcde", "98765432100"):
        with pytest.raises(ValidationError):
            ta.validate_python({"type": "phone_dial", "number": bad})


async def test_dial_request_and_status_progress(settings):
    configure(settings)
    tw = Twilio()
    r, agent = await make_room(settings)
    await phone.dial(r, "9876543210")
    await settle()
    f = tw.form(0)
    assert tw.reqs[0].url.path == f"/2010-04-01/Accounts/{SID}/Calls.json"
    assert f["To"] == "+919876543210" and f["From"] == "+15005550006"
    assert "TimeLimit" not in f and "Timeout" not in f  # both rejected on trial accounts
    assert "Twiml" not in f  # trial accounts reject inline TwiML
    assert f["Url"] == f"https://gw.example/phone/twiml/r-ph?token={r.phone.token}"
    xml = (await phone.twiml_for_call("r-ph", r.phone.token)).body.decode()
    assert 'url="wss://gw.example/phone/twilio/r-ph"' in xml and r.phone.token in xml
    for bad in ("nope", ""):
        with pytest.raises(phone.HTTPException):
            await phone.twiml_for_call("r-ph", bad)
    with pytest.raises(phone.HTTPException):
        await phone.twiml_for_call("unknown", r.phone.token)
    assert tw.reqs[0].headers["authorization"].startswith("Basic ")
    assert [s for s, _ in (await sts(agent))] == ["dialing", "queued", "ringing", "in-progress"]
    assert len([q for q in tw.reqs if q.method == "GET"]) == 3  # polling stopped at in-progress
    await r.close()


async def test_busy_clears_slot_and_allows_redial(settings):
    configure(settings)
    tw = Twilio(statuses=("busy",))
    r, agent = await make_room(settings)
    await phone.dial(r, "9876543210")
    assert ("busy", None) in (await sts(agent)) and r.phone is None and not phone._ACTIVE
    await phone.dial(r, "9876543210")
    assert len(tw.posts()) == 2
    await r.close()


@pytest.mark.parametrize("kw,reason", [
    ({"twilio_auth_token": ""}, "phone calls are not configured"),
    ({"audio_relay": False}, "audio relay is off"),
    ({"phone_allowlist": ("9000000000",)}, "number is not allowed"),
])
async def test_refusals_make_no_request(settings, kw, reason):
    configure(settings, **kw)
    tw = Twilio()
    r, agent = await make_room(settings)
    try:
        await phone.dial(r, "9876543210")
        assert (await sts(agent)) == [("failed", reason)] and tw.reqs == []
    finally:
        configure(settings)
        await r.close()


async def test_second_dial_and_instance_cap(settings):
    configure(settings, max_phone_calls=1)
    tw = Twilio(statuses=("ringing",))
    r, agent = await make_room(settings)
    r2, agent2 = await make_room(settings, "r-other")
    t = asyncio.create_task(phone.dial(r, "9876543210"))
    await asyncio.sleep(0.1)
    await phone.dial(r, "9876543210")
    await phone.dial(r2, "9876543211")
    assert ("failed", "a phone call is already active") in (await sts(agent))
    assert ("failed", "too many phone calls right now") in (await sts(agent2))
    assert len(tw.posts()) == 1
    await phone.hangup(r)
    await t
    await r.close()
    await r2.close()


async def test_twilio_error_hides_token_and_number(settings, rta_logs):
    configure(settings)
    Twilio(create_code=500)
    r, agent = await make_room(settings)
    await phone.dial(r, "9876543210")
    assert (await sts(agent))[-1] == ("failed", "Twilio error 500") and r.phone is None
    logged = json.dumps(rta_logs)
    assert TOKEN not in logged and "9876543210" not in logged
    await r.close()


async def test_hangup_cancels_while_ringing_once(settings):
    configure(settings)
    tw = Twilio(statuses=("ringing",))
    r, _ = await make_room(settings)
    t = asyncio.create_task(phone.dial(r, "9876543210"))
    await asyncio.sleep(0.1)
    await phone.hangup(r)
    await phone.hangup(r)
    await t
    posts = [i for i in tw.posts() if "Calls/CA1" in tw.reqs[i].url.path]
    assert len(posts) == 1 and tw.form(posts[0]) == {"Status": "canceled"}
    await r.close()


async def test_hangup_completes_after_answer(settings):
    configure(settings)
    tw = Twilio(statuses=("in-progress",))
    r, _ = await make_room(settings)
    await phone.dial(r, "9876543210")
    await phone.hangup(r)
    assert tw.form(len(tw.reqs) - 1) == {"Status": "completed"}
    await r.close()


# ---------------------------------------------------------------- Media Stream socket
class FakeWs:
    def __init__(self):
        self.inbox: asyncio.Queue = asyncio.Queue()
        self.sent: list[str] = []
        self.closed: int | None = None

    async def accept(self):
        pass

    async def receive_text(self):
        m = await self.inbox.get()
        if m is None:
            raise phone.WebSocketDisconnect()
        return m

    async def receive(self):
        m = await self.inbox.get()
        if m is None:
            return {"type": "websocket.disconnect"}
        return {"type": "websocket.receive", "text": m}

    async def send_text(self, t):
        self.sent.append(t)

    async def close(self, code=1000):
        self.closed = code

    def feed(self, obj):
        self.inbox.put_nowait(obj if isinstance(obj, str) else json.dumps(obj))


def start_msg(token, sid="MZ1"):
    return {"event": "start", "streamSid": sid, "start": {"streamSid": sid, "customParameters": {"token": token}}}


def media(n=160, track="inbound"):
    return {"event": "media", "media": {"track": track, "payload": base64.b64encode(bytes([0xFF]) * n).decode()}}


async def armed_room(settings, rid="r-ws"):
    configure(settings)
    r, agent = await make_room(settings, rid)
    r.phone = phone.PhoneCall()
    return r, agent


async def test_stream_joins_relays_and_hangs_up(settings):
    r, agent = await armed_room(settings)
    ws = FakeWs()
    ws.feed({"event": "connected"})
    ws.feed(start_msg(r.phone.token))
    task = asyncio.create_task(phone.twilio_ws(ws, "r-ws"))
    await asyncio.sleep(0.05)
    assert r.status == "connected" and r.phone.used
    for _ in range(25):
        ws.feed(media())
    ws.feed("{not json")
    ws.feed(json.dumps({"event": "media", "media": {"payload": "!!!"}}))
    ws.feed("x" * (phone.MAX_TWILIO_MSG + 1))
    await asyncio.sleep(0.1)
    assert not task.done()  # junk is ignored, socket stays up
    assert [len(f) for f in agent.audio] == [3201] * 5 and agent.audio[0][0] == 1
    await r.on_audio("agent", array("h", [1000] * 1600).tobytes())
    await asyncio.sleep(0.1)
    out = [json.loads(m) for m in ws.sent]
    assert len(out) == 1 and out[0]["event"] == "media" and out[0]["streamSid"] == "MZ1"
    assert len(base64.b64decode(out[0]["media"]["payload"])) == 800
    ws.feed({"event": "stop"})
    await asyncio.wait_for(task, 10)
    assert r.status == "ended"
    assert any(e["type"] == "wrapup" for e in agent.events)
    await r.close()


@pytest.mark.parametrize("case", ["wrong", "missing", "expired", "reused", "noroom", "nostart"])
async def test_stream_rejected(settings, monkeypatch, case):
    r, agent = await armed_room(settings)
    monkeypatch.setattr(phone, "START_TIMEOUT_S", 0.2)
    ws = FakeWs()
    rid = "r-ws"
    if case == "wrong":
        ws.feed(start_msg("nope"))
    elif case == "missing":
        ws.feed({"event": "start", "streamSid": "MZ1", "start": {}})
    elif case == "expired":
        r.phone.expires = 0
        ws.feed(start_msg(r.phone.token))
    elif case == "reused":
        r.phone.used = True
        ws.feed(start_msg(r.phone.token))
    elif case == "noroom":
        rid = "unknown"
        ws.feed(start_msg(r.phone.token))
    await phone.twilio_ws(ws, rid)
    assert ws.closed == 4401 and not r.sockets["customer"] and r.status == "waiting"
    await r.close()
