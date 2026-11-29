"""RTA gateway: FastAPI app with call rooms over WebSocket.

    uvicorn gateway.main:app --port 8080
"""
from __future__ import annotations

import asyncio
import contextlib
from collections import deque
import hmac
import json
import os
import secrets
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from gateway import auth, ops, phone
from gateway.campaign import load_campaign
from gateway.config import ROOT, get_settings
from gateway.obs import log
from gateway.room import CallRoom
from gateway.schemas import Speaker

STATIC = Path(__file__).parent / "static"
ROOM_IDLE_S = 120
DEMO_START_RATE_LIMIT = 10
DEMO_START_WINDOW_S = 60.0
# Rooms live in this process, so cap them to what one instance's memory and Gemini quota can carry.
MAX_ROOMS = int(os.environ.get("RTA_MAX_ROOMS", "15"))
WS_AUTH_TIMEOUT_S = 5.0

rooms: dict[str, CallRoom] = {}
_reapers: dict[str, asyncio.Task] = {}
_demo_start_hits: dict[str, deque[float]] = {}


async def _warmup_llm(s) -> None:
    if not s.has_llm_credentials:
        return
    try:
        from gateway import llm
        llm.PURPOSE.set("warmup")
        await llm.generate_json(
            s.turn_model, "Return {\"ok\":true}.", "ping",
            {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]},
            max_output_tokens=64, location=s.turn_location,
        )
        log("llm_warmup_ok", model=s.turn_model, location=s.turn_location if s.use_vertexai else "api")
    except Exception as e:  # noqa: BLE001
        log("llm_warmup_failed", "WARNING", error=f"{type(e).__name__}: {str(e)[:200]}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    load_campaign(s.campaign_file)
    log("gateway_start", stt_model=s.stt_model, turn_model=s.turn_model, ask_model=s.ask_model,
        llm_backend="vertexai" if s.use_vertexai else "gemini_api",
        gcp_location=s.gcp_location if s.use_vertexai else "",
        gemini_key_set=bool(s.gemini_api_key), llm_ready=s.has_llm_credentials,
        jwt_ephemeral=s.jwt_secret_is_ephemeral, demo_mint=s.allow_demo_mint,
        handoff="gcs" if s.gcs_bucket else ("qa_post" if s.qa_url else "local_only"))
    warmup_task = asyncio.create_task(_warmup_llm(s)) if s.has_llm_credentials and not os.environ.get("PYTEST_CURRENT_TEST") else None
    yield
    if warmup_task and not warmup_task.done():
        warmup_task.cancel()
    for r in list(rooms.values()):
        await r.close()


app = FastAPI(title="RTA gateway", lifespan=lifespan)
phone.ROOMS = rooms
app.include_router(phone.router)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o for o in os.environ.get("WEB_ORIGINS", "http://localhost:3000").split(",") if o],
    allow_methods=["GET", "POST"],
    allow_headers=["authorization", "content-type", "x-demo-passcode"],
)


class RoomLimitError(Exception):
    """This instance already holds MAX_ROOMS live calls."""


def get_room(room_id: str) -> CallRoom:
    room = rooms.get(room_id)
    if room is None:
        if len(rooms) >= MAX_ROOMS:
            log("room_limit_reached", "WARNING", room=room_id, rooms=len(rooms))
            raise RoomLimitError(room_id)
        s = get_settings()
        room = rooms[room_id] = CallRoom(room_id, s, load_campaign(s.campaign_file))
    task = _reapers.pop(room_id, None)
    if task:
        task.cancel()
    return room


async def _reap(room_id: str) -> None:
    await asyncio.sleep(ROOM_IDLE_S)
    room = rooms.get(room_id)
    if room and room.empty:
        rooms.pop(room_id, None)
        await room.close()
        log("room_closed", room=room_id, call_id=room.call_id)


def _bearer(request: Request, room_id: str, role: str = "agent") -> None:
    h = request.headers.get("authorization", "")
    token = h[7:] if h.lower().startswith("bearer ") else ""
    try:
        auth.verify(get_settings().jwt_secret, token, room_id, role)
    except auth.TokenError as e:
        raise HTTPException(401, "invalid token") from e


@app.get("/healthz")
@app.get("/api/health")  # Cloud Run's front end reserves paths ending in "z", so the browser uses this one
async def healthz():
    """Liveness plus what this gateway can do, so the home screen can say "Gemini key not set" instead of failing.
    Booleans only: never a key or any config value."""
    s = get_settings()
    return {
        "ok": True,
        "rooms": len(rooms),
        "llm": s.has_llm_credentials,
        "phone": s.phone_enabled,
        "demo_login": bool(os.environ.get("RTA_DEMO_AGENT_ID") and os.environ.get("RTA_DEMO_AGENT_PASSWORD")),
    }


def _client_ip(request: Request) -> str:
    xff = request.headers.get("x-forwarded-for", "")
    if xff:
        # Cloud Run appends the real client IP last; earlier entries are client-supplied.
        last = xff.split(",")[-1].strip()
        if last:
            return last
    return request.client.host if request.client and request.client.host else "unknown"


def _check_demo_start_rate_limit(ip: str, now: float | None = None) -> None:
    ts = time.monotonic() if now is None else now
    cutoff = ts - DEMO_START_WINDOW_S
    bucket = _demo_start_hits.get(ip)
    if bucket is None:
        bucket = _demo_start_hits[ip] = deque()
    while bucket and bucket[0] <= cutoff:
        bucket.popleft()
    if len(bucket) >= DEMO_START_RATE_LIMIT:
        retry_after = max(1, int(DEMO_START_WINDOW_S - (ts - bucket[0])) + 1)
        raise HTTPException(
            429,
            "rate limit exceeded",
            headers={"Retry-After": str(retry_after)},
        )
    bucket.append(ts)


@app.get("/api/ops/summary")
async def ops_summary(request: Request, window: str = "1h"):
    """Ops monitoring numbers from BigQuery for the /logs page. Passcode-gated like the demo launcher, read-only, cached
    for 30 s, aggregates only. 404 when no passcode is set or OPS_ENABLED=0."""
    s = get_settings()
    if not s.demo_passcode or os.environ.get("OPS_ENABLED", "1") == "0":
        raise HTTPException(404)
    if not ops.limiter.allow(_client_ip(request)):
        raise HTTPException(429, "rate limit exceeded", headers={"Retry-After": "30"})
    given = request.headers.get("x-demo-passcode", "")
    if not given or not hmac.compare_digest(given.encode("utf-8"), s.demo_passcode.encode("utf-8")):
        raise HTTPException(401, "invalid passcode")
    if window not in ops.WINDOWS:
        raise HTTPException(400, "window must be one of: " + ", ".join(ops.WINDOWS))
    return JSONResponse(await ops.summary(window), headers={"Cache-Control": "no-store"})


@app.post("/api/demo/start")
async def start_demo_room(request: Request):
    """Passcode-gated demo room launcher (safe with RTA_ALLOW_DEMO_MINT=0 on Cloud Run)."""
    s = get_settings()
    if not s.demo_passcode:
        raise HTTPException(404)
    ip = _client_ip(request)
    _check_demo_start_rate_limit(ip)
    given = request.headers.get("x-demo-passcode", "")
    if not given or not hmac.compare_digest(given.encode("utf-8"), s.demo_passcode.encode("utf-8")):
        log("demo_start_rejected", "WARNING", ip=ip)
        raise HTTPException(401, "invalid passcode")
    room = "demo-" + secrets.token_hex(4)
    log("demo_start_minted", room=room)
    return {
        "room": room,
        "agent_token": auth.mint(s.jwt_secret, room, "agent"),
        "customer_token": auth.mint(s.jwt_secret, room, "customer"),
        "expires_in": auth.MAX_TTL_S,
    }


class DemoLogin(BaseModel):
    agent_id: str = Field(max_length=64)
    password: str = Field(max_length=128)


@app.post("/api/demo/login")
async def demo_login(body: DemoLogin, request: Request):
    """Sign-in for the pre-filled demo login screen. Checks a demo agent id and password from the environment
    (RTA_DEMO_AGENT_ID / RTA_DEMO_AGENT_PASSWORD) and mints a fresh room, exactly like the launcher but without the
    presenter passcode. 404 unless both are set. These credentials are meant to be shown pre-filled, so the protection
    here is the shared per-IP rate limit, the room cap and the 15-minute tokens; set them only on demo deployments."""
    s = get_settings()
    want_id, want_pw = os.environ.get("RTA_DEMO_AGENT_ID", ""), os.environ.get("RTA_DEMO_AGENT_PASSWORD", "")
    if not want_id or not want_pw:
        raise HTTPException(404)
    ip = _client_ip(request)
    _check_demo_start_rate_limit(ip)
    ok = hmac.compare_digest(body.agent_id.encode("utf-8"), want_id.encode("utf-8")) & \
        hmac.compare_digest(body.password.encode("utf-8"), want_pw.encode("utf-8"))
    if not ok:
        log("demo_login_rejected", "WARNING", ip=ip)
        raise HTTPException(401, "invalid agent id or password")
    room = "demo-" + secrets.token_hex(4)
    log("demo_login_minted", room=room)
    return {
        "room": room,
        "agent_token": auth.mint(s.jwt_secret, room, "agent"),
        "customer_token": auth.mint(s.jwt_secret, room, "customer"),
        "expires_in": auth.MAX_TTL_S,
    }


@app.post("/api/demo/rooms")
async def mint_demo_room():
    """Mint a fresh room id plus an agent and a customer token (15 min). Disabled on Cloud Run unless allowed."""
    s = get_settings()
    if not s.allow_demo_mint:
        raise HTTPException(404)
    room = "demo-" + secrets.token_hex(4)
    return {
        "room": room,
        "agent_token": auth.mint(s.jwt_secret, room, "agent"),
        "customer_token": auth.mint(s.jwt_secret, room, "customer"),
        "expires_in": auth.MAX_TTL_S,
    }


@app.get("/debug")
async def debug_page():
    if not get_settings().allow_demo_mint:
        raise HTTPException(404)
    return FileResponse(STATIC / "debug.html", media_type="text/html")


class TextTurn(BaseModel):
    speaker: Speaker
    text: str = Field(min_length=1, max_length=2000)


@app.post("/api/rooms/{room_id}/text-turn")
async def text_turn(room_id: str, body: TextTurn, request: Request):
    """Debug: inject a final turn as text (skips STT). Agent token required."""
    if not get_settings().allow_demo_mint:
        raise HTTPException(404)
    _bearer(request, room_id)
    await get_room(room_id).add_text_turn(body.speaker, body.text)
    return {"ok": True}


@app.post("/api/rooms/{room_id}/replay")
async def replay(room_id: str, request: Request, wav: str = Query(pattern=r"^[A-Za-z0-9_-]{1,64}\.wav$"),
                 mode: str = Query("full", pattern="^(full|half)$")):
    """Replay a stereo WAV from fixtures/ into the room (full) or the customer side only (half-live)."""
    _bearer(request, room_id)
    path = ROOT / "fixtures" / wav
    if not path.is_file():
        raise HTTPException(404, "wav not found")
    try:
        from gateway.replay import HalfLiveReplay, WavReplay
    except ImportError as e:
        raise HTTPException(501, "replay module not available") from e
    try:
        room = get_room(room_id)
    except RoomLimitError as e:
        raise HTTPException(503, "gateway is at capacity, try again shortly") from e
    if room.replay_active:
        raise HTTPException(409, "a replay is already running in this room")
    if mode == "full":
        source = WavReplay(path)
    else:
        source = HalfLiveReplay(path, ROOT / "fixtures/demo_call.json", agent_turn_ended=room.agent_turn_ended)
    room.replay_active = True  # set before the task starts so a second request can't slip in
    room._spawn(room.run_source(source))
    log("replay_started", call_id=room.call_id, wav=wav, mode=mode)
    return {"ok": True, "call_id": room.call_id}


@app.websocket("/call/{room_id}")
async def call_ws(ws: WebSocket, room_id: str, role: str = Query(pattern="^(agent|customer)$")):
    """The token comes in the first text frame, {"type": "auth", "token": ...}, never in the URL,
    so it stays out of request logs, browser history and Referer headers."""
    s = get_settings()
    await ws.accept()
    try:
        first = await asyncio.wait_for(ws.receive_text(), timeout=WS_AUTH_TIMEOUT_S)
        msg = json.loads(first) if len(first) <= 4096 else {}
        if not isinstance(msg, dict) or msg.get("type") != "auth" or not isinstance(msg.get("token"), str):
            raise auth.TokenError("first frame must be an auth frame")
        auth.verify(s.jwt_secret, msg["token"], room_id, role)
    except (auth.TokenError, asyncio.TimeoutError, ValueError, KeyError, WebSocketDisconnect, RuntimeError) as e:
        log("ws_auth_failed", "WARNING", room=room_id, role=role, reason=f"{type(e).__name__}: {str(e)[:100]}")
        with contextlib.suppress(Exception):
            await ws.close(code=4401)
        return
    try:
        room = get_room(room_id)
    except RoomLimitError:
        await ws.close(code=1013)  # try again later
        return
    await room.join(ws, role)
    try:
        while True:
            msg = await ws.receive()
            if msg["type"] == "websocket.disconnect":
                break
            if msg.get("bytes") is not None:
                await room.on_audio(role, msg["bytes"])
            elif msg.get("text") is not None:
                await room.on_command(role, msg["text"])
    except WebSocketDisconnect:
        pass
    except Exception as e:  # noqa: BLE001
        log("ws_error", "ERROR", call_id=room.call_id, role=role, error=f"{type(e).__name__}: {e}")
    finally:
        await room.leave(ws, role)
        if room.empty and room_id not in _reapers:
            _reapers[room_id] = asyncio.create_task(_reap(room_id))


@app.get("/api/rooms/{room_id}/events")
async def room_events(room_id: str, request: Request):
    """Debug: the event log so far (agent token required)."""
    _bearer(request, room_id)
    room = rooms.get(room_id)
    if room is None:
        raise HTTPException(404)
    return json.loads(json.dumps(room.events, ensure_ascii=False))
