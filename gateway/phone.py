"""Outbound phone call through Twilio. The phone joins the room as the `customer` socket, so the relay, STT, the
recorder and the agent's speaker/mic all work as in a meet call. Twilio is called with httpx (no SDK); call
progress is polled, so there is no public webhook. The only inbound endpoint is the Media Stream socket,
guarded by a single-use token. The number is never logged or echoed (last 2 digits only)."""
from __future__ import annotations

import asyncio
import base64
import binascii
import contextlib
import hmac
import json
import re
import secrets
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING
from xml.sax.saxutils import quoteattr

import httpx
from fastapi import APIRouter, HTTPException, Query, Response, WebSocket, WebSocketDisconnect

from gateway.obs import log
from gateway.outbox import Outbox
from gateway.phone_audio import FrameBatcher, down2, ulaw_decode, ulaw_encode, up2
from gateway.schemas import EvPhoneStatus

if TYPE_CHECKING:
    from gateway.room import CallRoom

TWILIO_API = "https://api.twilio.com/2010-04-01"
TOKEN_TTL_S = 120
START_TIMEOUT_S = 5.0
MAX_TWILIO_MSG = 64 * 1024
POLL_S = 1.5
MAX_CALL_S = 900
POLL_MAX_S = 60
TERMINAL = {"completed", "busy", "no-answer", "failed", "canceled"}

router = APIRouter()
ROOMS: dict[str, "CallRoom"] = {}   # set by main.py: the live rooms
_ACTIVE: set[str] = set()           # room ids with a phone call in flight (instance cap)
_transport: httpx.AsyncBaseTransport | None = None  # tests inject httpx.MockTransport


@dataclass
class PhoneCall:
    token: str = field(default_factory=lambda: secrets.token_urlsafe(32), repr=False)
    expires: float = field(default_factory=lambda: time.monotonic() + TOKEN_TTL_S)
    sid: str | None = None
    status: str = "dialing"
    used: bool = False
    hung: bool = False


def _client(s) -> httpx.AsyncClient:
    return httpx.AsyncClient(auth=s.twilio_credentials, timeout=10, transport=_transport)


def twiml(ws_url: str, token: str) -> str:
    return (f"<Response><Connect><Stream url={quoteattr(ws_url)}>"
            f"<Parameter name=\"token\" value={quoteattr(token)}/></Stream></Connect></Response>")


async def _status(room: "CallRoom", status: str, reason: str | None = None) -> None:
    await room.emit(EvPhoneStatus(status=status, reason=reason))


async def _release(room: "CallRoom") -> None:
    room.phone = None
    _ACTIVE.discard(room.room_id)


def _refusal(room: "CallRoom", number: str) -> str | None:
    s = room.settings
    if not s.phone_enabled:
        return "phone calls are not configured"
    if not s.audio_relay:
        return "audio relay is off"
    if room.status == "ended":
        return "the call has ended"
    if room.phone is not None:
        return "a phone call is already active"
    if s.phone_allowlist and number not in s.phone_allowlist:
        return "number is not allowed"
    if len(_ACTIVE) >= s.max_phone_calls:
        return "too many phone calls right now"
    return None


async def dial(room: "CallRoom", number: str) -> None:
    reason = _refusal(room, number)
    if reason:
        await _status(room, "failed", reason)
        return
    s = room.settings
    call = room.phone = PhoneCall()
    _ACTIVE.add(room.room_id)
    await _status(room, "dialing")
    log("phone_dial", call_id=room.call_id, last2=number[-2:])
    try:
        async with _client(s) as c:
            r = await c.post(f"{TWILIO_API}/Accounts/{s.twilio_account_sid}/Calls.json", data={
                "To": f"+91{number}", "From": s.twilio_from_number,
                "Url": f"{s.public_ws_url.replace('wss://', 'https://', 1).replace('ws://', 'http://', 1)}"
                       f"/phone/twiml/{room.room_id}?token={call.token}"})
            if r.status_code >= 300:
                raise httpx.HTTPStatusError(str(r.status_code), request=r.request, response=r)
            call.sid = r.json()["sid"]
            room._spawn(_time_limit(room, call))
            await _poll(room, call, c)
    except httpx.HTTPStatusError as e:
        code, msg = _twilio_error(e.response)
        log("phone_twilio_error", "WARNING", call_id=room.call_id, http=e.response.status_code, code=code, message=msg)
        await _fail(room, call, f"Twilio error {e.response.status_code}" + (f" (code {code})" if code else ""))
    except (httpx.HTTPError, KeyError, ValueError) as e:
        await _fail(room, call, f"Twilio unreachable ({type(e).__name__})")


def _twilio_error(r: httpx.Response) -> tuple[int | None, str]:
    """Twilio's error code and message, with long digit runs (phone numbers) masked."""
    try:
        j = r.json()
        return j.get("code"), re.sub(r"\d{7,}", "***", str(j.get("message", "")))[:200]
    except ValueError:
        return None, ""


async def _time_limit(room: "CallRoom", call: PhoneCall) -> None:
    """Trial accounts reject Twilio's TimeLimit parameter, so the 15-minute cap is enforced here."""
    await asyncio.sleep(MAX_CALL_S)
    if room.phone is call and not call.hung:
        log("phone_time_limit", "WARNING", call_id=room.call_id)
        await room.end_call()


async def _fail(room: "CallRoom", call: PhoneCall, reason: str) -> None:
    if room.phone is call:
        await _release(room)
        await _status(room, "failed", reason)


async def _poll(room: "CallRoom", call: PhoneCall, c: httpx.AsyncClient) -> None:
    s = room.settings
    url = f"{TWILIO_API}/Accounts/{s.twilio_account_sid}/Calls/{call.sid}.json"
    deadline = time.monotonic() + POLL_MAX_S
    while room.phone is call and not call.hung and time.monotonic() < deadline:
        r = await c.get(url)
        r.raise_for_status()
        st = r.json().get("status", "")
        if st != call.status and room.phone is call and not call.hung:
            call.status = st
            await _status(room, st)
        if st == "in-progress":
            return
        if st in TERMINAL:
            if room.phone is call:
                await _release(room)   # redial allowed; room stays as it was
            return
        await asyncio.sleep(POLL_S)


async def hangup(room: "CallRoom") -> None:
    """Idempotent: cancel while ringing, complete after answer."""
    call = room.phone
    if call is None or call.hung:
        return
    call.hung = True
    _ACTIVE.discard(room.room_id)
    if call.sid is None:
        return
    s = room.settings
    to = "canceled" if call.status in ("dialing", "queued", "ringing") else "completed"
    with contextlib.suppress(httpx.HTTPError):
        async with _client(s) as c:
            await c.post(f"{TWILIO_API}/Accounts/{s.twilio_account_sid}/Calls/{call.sid}.json", data={"Status": to})
    log("phone_hangup", call_id=room.call_id, to=to)


class TwilioOutbox(Outbox):
    """Customer-role outbox for a Twilio socket: only converted audio goes out, never room JSON."""

    def __init__(self, ws, stream_sid: str, **kw):
        self.stream_sid = stream_sid
        super().__init__(ws, **kw)

    async def _send_json(self, payload: dict) -> None:
        return None

    async def _send_audio(self, frame: bytes) -> None:
        mulaw = ulaw_encode(down2(frame[1:]))   # drop the tag byte; 16 kHz PCM -> 8 kHz mu-law
        await self.ws.send_text(json.dumps({"event": "media", "streamSid": self.stream_sid,
                                            "media": {"payload": base64.b64encode(mulaw).decode()}}))


@router.api_route("/phone/twiml/{room_id}", methods=["GET", "POST"])
async def twiml_for_call(room_id: str, token: str = Query(max_length=100)) -> Response:
    """Twilio fetches this when the callee answers (trial accounts cannot send inline TwiML). The call's own
    token authorises it; it is not consumed here, the stream socket consumes it."""
    room = ROOMS.get(room_id)
    call = room.phone if room else None
    if (call is None or call.used or call.hung or time.monotonic() > call.expires
            or not hmac.compare_digest(token.encode(), call.token.encode())):
        raise HTTPException(404)
    ws_url = room.settings.public_ws_url
    return Response(twiml(f"{ws_url}/phone/twilio/{room_id}", call.token), media_type="application/xml")


async def _read_start(ws: WebSocket) -> dict:
    while True:
        raw = await ws.receive_text()
        if len(raw) > MAX_TWILIO_MSG:
            continue
        msg = json.loads(raw)
        if isinstance(msg, dict) and msg.get("event") == "start":
            return msg


def _claim(room: "CallRoom | None", token: object) -> bool:
    call = room.phone if room else None
    if (call is None or call.used or call.hung or room.status == "ended" or not isinstance(token, str)
            or time.monotonic() > call.expires or not hmac.compare_digest(token.encode(), call.token.encode())):
        return False
    call.used = True
    return True


@router.websocket("/phone/twilio/{room_id}")
async def twilio_ws(ws: WebSocket, room_id: str):
    await ws.accept()
    room = ROOMS.get(room_id)
    try:
        start = await asyncio.wait_for(_read_start(ws), timeout=START_TIMEOUT_S)
        info = start.get("start") or {}
        token = (info.get("customParameters") or {}).get("token")
        stream_sid = info.get("streamSid") or start.get("streamSid")
        ok = isinstance(stream_sid, str) and _claim(room, token)
    except (asyncio.TimeoutError, ValueError, AttributeError, WebSocketDisconnect, RuntimeError):
        ok = False
    if not ok:
        log("phone_ws_rejected", "WARNING", room=room_id)
        with contextlib.suppress(Exception):
            await ws.close(code=4401)
        return
    batcher = FrameBatcher()
    await room.join(ws, "customer", outbox=TwilioOutbox(ws, stream_sid))
    try:
        while True:
            msg = await ws.receive()
            if msg["type"] == "websocket.disconnect":
                break
            raw = msg.get("text")
            if raw is None or len(raw) > MAX_TWILIO_MSG:
                continue
            try:
                m = json.loads(raw)
                if m.get("event") == "stop":
                    break
                if m.get("event") != "media" or m["media"].get("track", "inbound") != "inbound":
                    continue
                pcm = up2(ulaw_decode(base64.b64decode(m["media"]["payload"], validate=True)))
            except (ValueError, KeyError, TypeError, AttributeError, binascii.Error):
                continue
            for frame in batcher.add(pcm):
                await room.on_audio("customer", frame)
        rest = batcher.flush()
        if rest:
            await room.on_audio("customer", rest)
    except WebSocketDisconnect:
        pass
    except Exception as e:  # noqa: BLE001
        log("phone_ws_error", "ERROR", call_id=room.call_id, error=type(e).__name__)
    finally:
        await room.leave(ws, "customer")
        await room.end_call()
