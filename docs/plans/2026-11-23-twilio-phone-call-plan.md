# Twilio Phone Call Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The dialer bar gets a **Phone call** button next to the renamed **Meet call** button (formerly "Start Live Simulation Call"). Phone call opens a dialer: the agent types a 10-digit Indian mobile number and presses Call. Twilio rings that phone. The agent talks and listens through the browser, exactly as in a meet call: the customer's voice plays on the agent's system speaker, the agent's mic goes to the customer's phone, and both sides go to the model (transcript, prompts, checklist, wrap-up, QA).

**Supersedes** `2026-11-23-real-phone-call-plan.md` (Plivo, agent on their own phone). Decided 23 Nov 2026: Twilio, agent stays in the browser.

**Spec:** user request, 23 Nov 2026: "add another button as phone call, name previous button as meet call … show a dialer to add the Indian phone number … ensure it is streamed in agent's system speaker as well as model, just like current scenarios, ensure code is minimal and robust." This request approves the contract change below.

## Core idea: the phone is just another customer socket

In a meet call, the customer's browser joins the room as role `customer`. `CallRoom` already:
- sends `on_audio("customer", …)` to STT and the recorder, and relays it to the agent's speaker (`_relay` → agent outbox → `player.ts`);
- relays the agent's mic (`useAgentMic`, which starts when `call_status` is `connected`) to every `customer` socket.

A Twilio **bidirectional Media Stream** (`<Connect><Stream>`) is one WebSocket that carries the phone's audio in and accepts audio to play into the call. So the gateway accepts Twilio's socket, joins it to the room as `customer` with a codec-translating outbox, and everything else is unchanged:

```
Agent browser ── /call WS (unchanged) ──▶ CallRoom ◀── /phone/twilio/{room} WS ── Twilio ══ PSTN ══ customer's mobile
  mic 16 kHz PCM  ─────────────────────▶ on_audio("agent")  ─relay─▶ TwilioOutbox: 16k→8k→μ-law→{"event":"media"}
  speaker ◀─ player.ts ◀─relay─ on_audio("customer") ◀─ 8k μ-law→16k PCM, 20 ms → 100 ms frames ◀─ inbound media
```

Bidirectional streams only give the inbound track (the phone's voice). That is exactly what we need, because the agent's voice already comes from the browser mic.

**No new dependencies.** Twilio REST calls go through `httpx` (already a dependency). The μ-law codec and resampling are about 40 lines of stdlib code (`audioop` is deprecated and removed in Python 3.13). There is no Twilio SDK and no browser voice SDK.

**No public webhooks.** The TwiML goes inline in the create-call request (`Twiml=` parameter), and call progress is read by polling `GET Calls/{sid}.json`. So there is no answer URL and no status callback URL to sign-verify. The only inbound endpoint is the stream socket, protected by a single-use token.

## Contract changes (update `docs/contracts.md`, `gateway/schemas.py`, `web/src/lib/contracts.ts` together)

1. **Section 2 (Audio):** new socket `wss://{gateway}/phone/twilio/{room_id}`, used only by Twilio. It is authenticated by a single-use random `token` (32 bytes, kept on the room, valid 2 min, consumed on first use) sent as a `<Parameter>`, which Twilio delivers in the `start` message's `customParameters`. The `start` message must arrive within 5 s, else the socket closes with 4401. The socket joins the room as role `customer`. At the gateway boundary, Twilio's μ-law 8 kHz audio is converted to the contract's 16 kHz s16le PCM in 100 ms frames, and back.
2. **Section 4 (Commands):** `phone_dial` with `number` (10 digits, `^[6-9]\d{9}$`, an Indian mobile; the gateway adds `+91`). Agent role only, as for all commands.
3. **Section 3 (Events):** `phone_status` with `status` (`dialing | queued | ringing | in-progress | completed | busy | no-answer | failed | canceled`) and `reason` (short text or null, never the number). These are agent only.

The `call_status` lifecycle is unchanged: `connected` when the phone's stream joins (the customer answered), and `ended` on `call_end` or hang-up.

## Robustness and security rules

- **Abuse and toll fraud:** at most one active phone call per room and `RTA_MAX_PHONE_CALLS` (default 2) per instance. The optional `RTA_PHONE_ALLOWLIST` (comma-separated 10-digit numbers) restricts who can be dialled; set it on any public demo deployment, because the demo login is pre-filled. Twilio `TimeLimit=900` (15 min) and `Timeout=30` (ring time). A Twilio trial also only rings verified numbers.
- **Hang-up has one path.** `CallRoom.end_call()` (agent End, 60-min auto-end) hangs up through REST (`Status=canceled` while queued or ringing, `completed` after that). When Twilio closes the stream (the customer hung up), the phone socket handler calls `end_call()`. Both are idempotent.
- **Dial failure:** busy, no-answer, failed or canceled → `phone_status` with the reason, the room's phone slot is cleared and the room stays `waiting`, so the agent can redial.
- **Slow Twilio socket:** the existing outbox behaviour applies: audio is dropped oldest-first and never blocks the room.
- **Echo:** the customer's voice plays on the agent's speakers. Without headphones, the agent's mic picks it up and the customer hears themselves. The dialer shows "Use headphones", the same rule as meet calls.
- **Secrets:** `TWILIO_AUTH_TOKEN` comes from Secret Manager or `.env`. It never reaches the browser and is never logged. `TWILIO_ACCOUNT_SID` and `TWILIO_FROM_NUMBER` are env vars.
- **PII:** the number is never logged (log only the last 2 digits), never put in a URL, and never echoed in events.
- **Untrusted input:** Twilio frames are capped at 64 KB and parsed with `json.loads`. Base64 is decoded with `validate=True`. Unknown events are ignored. The phone socket only ever sends `media` messages, never room JSON.
- **Phone calls need the audio relay:** if `RTA_AUDIO_RELAY=0`, `phone_dial` replies with `phone_status: failed`, reason "audio relay is off".

## File structure

| File | Change |
|---|---|
| `gateway/phone_audio.py` (new, ~50 lines) | `ulaw_decode`, `ulaw_encode`, `up2` (8→16 kHz, linear), `down2` (16→8 kHz, pair average), `FrameBatcher` (collects 16 kHz PCM into 3,200-byte frames) |
| `gateway/phone.py` (new, ~150 lines) | `TwilioClient` (create, status, hang-up through httpx), `twiml(ws_url, token)`, `TwilioOutbox(Outbox)`, `PhoneCall` state, `dial()` task with status polling, WS route `/phone/twilio/{room_id}` on an `APIRouter` |
| `gateway/outbox.py` | Split `_run`'s two sends into overridable `_send_json` / `_send_audio` methods. Behaviour unchanged |
| `gateway/room.py` | `join(ws, role, outbox=None)`; `self.phone: PhoneCall \| None`; `on_command` handles `CmdPhoneDial`; `end_call()` hangs up |
| `gateway/main.py` | `app.include_router(phone.router)` |
| `gateway/config.py` | `twilio_account_sid`, `twilio_auth_token` (repr=False), `twilio_from_number`, `public_ws_url` (`RTA_PUBLIC_WS_URL`), `phone_allowlist`, `max_phone_calls`; `phone_enabled` property |
| `gateway/schemas.py`, `docs/contracts.md`, `web/src/lib/contracts.ts` | Contract changes above |
| `web/src/lib/callReducer.ts` | `phone_status` → `state.phone` |
| `web/src/components/MockDialerBar.tsx` | Rename the button label to **Meet call** (keep `data-testid="btn-live-sim"`); add a **Phone call** button (`Phone` icon, `data-testid="btn-phone-call"`); each is disabled while the other kind of call is active |
| `web/src/components/PhoneDialer.tsx` (new) | Popover with the same look as `ShareCustomerLink`: fixed `+91` prefix, numeric input, Call / End buttons, status line, headphones hint |
| `web/src/components/AgentScreen.tsx` | Phone dialer state; on Call: `call_start` (as meet call does) then `phone_dial`. Mic and speaker need no change |
| `.env.example`, `deploy/deploy.sh` | New env vars; `TWILIO_AUTH_TOKEN` via `--set-secrets` |
| `tests/test_phone_audio.py`, `tests/test_phone.py` (new) | See tasks |

## Tasks

### Task 0: Twilio account setup (the user does this; about 20 min)

- [ ] Sign up for a Twilio trial. In Console → Phone Numbers → Verified Caller IDs, verify each Indian mobile you will call (trial: up to 5).
- [ ] Console → Voice → Settings → Geo permissions: enable **India**.
- [ ] Note the Account SID, the Auth Token and the trial phone number. Put them in `.env` (`TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_FROM_NUMBER`).
- [ ] Twilio must reach the gateway over public `wss://`. Locally, run a tunnel (`cloudflared tunnel --url http://localhost:8080`) and set `RTA_PUBLIC_WS_URL=wss://<tunnel-host>`. On Cloud Run, set it to the gateway URL.
- [ ] **Things to check on the first real call** (trial behaviour that isn't documented clearly): (a) trial calls play a short Twilio notice and may ask the callee to press a key before our TwiML runs, so the call reaches `connected` only after that; (b) the trial is limited to the sign-up country, so confirm a call to a verified +91 number goes through. If either blocks the demo, upgrade the account (pay-as-you-go), which removes both.

### Task 1: Audio codec (TDD) — `gateway/phone_audio.py`

- [ ] Tests first (`tests/test_phone_audio.py`):
  - `ulaw_decode(bytes([0xFF])) == 0` and `ulaw_decode(bytes([0x00]))` is −32124 (G.711 table values).
  - Round trip: for samples across the range, `decode(encode(x))` is within G.711 quantisation error (≤ 1/16 of `|x|` + 8).
  - `up2` doubles the sample count and `down2` halves it; `down2(up2(x))` ≈ `x`.
  - `FrameBatcher`: feeding seven 640-byte chunks emits exactly one 3,200-byte frame and holds 1,280 bytes; `flush()` returns the rest.
- [ ] Implement with stdlib `array("h")` only. Encode uses the standard G.711 μ-law algorithm (bias 0x84, clip 32635). Decode uses a 256-entry table built once.

### Task 2: Contract and schemas

- [ ] `CmdPhoneDial(type="phone_dial", number: constr(pattern=r"^[6-9]\d{9}$"))` added to `ClientCommand`; `EvPhoneStatus(type="phone_status", status: Literal[...], reason: str | None)`.
- [ ] Update contracts.md sections 2–4 and `contracts.ts`.
- [ ] Tests: a valid number parses; `+91…`, 9 digits, a number starting with 5, or letters → `ValidationError`.

### Task 3: Outbox send hooks

- [ ] Refactor `Outbox._run` to call `await self._send_json(payload)` / `await self._send_audio(payload)`. The base class calls `ws.send_json` / `ws.send_bytes`.
- [ ] The existing `tests/test_outbox.py` and `tests/test_relay.py` must pass unchanged.

### Task 4: Twilio client and dial (TDD) — `gateway/phone.py`, `gateway/room.py`

- [ ] Tests first (`tests/test_phone.py`, Twilio mocked with `httpx.MockTransport`, fake STT as in `test_relay.py`):
  - `phone_dial` posts to `/2010-04-01/Accounts/{sid}/Calls.json` with `To=+91…`, `From`, `TimeLimit=900`, `Timeout=30`, and `Twiml` containing `<Connect><Stream url="{RTA_PUBLIC_WS_URL}/phone/twilio/{room}">` and `<Parameter name="token" …/>`. Basic auth is the SID plus the token.
  - Status polling emits `phone_status` for `queued` → `ringing` → `in-progress`, and stops polling at `in-progress` or a terminal status.
  - `busy` → `phone_status(busy)`, `room.phone` is cleared, and a second `phone_dial` is then accepted.
  - A second `phone_dial` while one is active → `phone_status(failed, "a phone call is already active")`, with no HTTP request.
  - A number not on the allowlist (when set), the instance cap reached, Twilio not configured, or relay off → `phone_status(failed, reason)` with no HTTP request.
  - A Twilio 4xx or 5xx on create → `phone_status(failed, "Twilio error {code}")`. The auth token is never in the reason or the log.
  - `end_call()` while ringing → POST `Status=canceled`; while in progress → `Status=completed`; a second `end_call()` → no second request.
- [ ] Implement `TwilioClient` (three async methods with one shared `httpx.AsyncClient`, 10 s timeout), `PhoneCall` (`sid`, `token`, `token_expires`, `status`), and `CallRoom` wiring. The dial runs in `room._spawn`, so a slow Twilio response never blocks the socket loop.

### Task 5: Phone stream socket (TDD) — `/phone/twilio/{room_id}`

- [ ] Tests (FastAPI `TestClient.websocket_connect`, with the room and fake STT pre-created):
  - `connected` + `start` with the right token → the socket joins as `customer`, `call_status: connected` is emitted, and the token is consumed.
  - 25 inbound `media` frames (160 bytes of μ-law each, 20 ms) → STT gets five 3,200-byte frames on the `customer` channel, and the agent socket gets five tagged (`1`) relay frames.
  - Agent mic audio (a 3,200-byte frame) → the Twilio socket gets `{"event":"media","streamSid":…,"media":{"payload":<800 bytes μ-law, base64>}}`, and never any room JSON.
  - `stop`, or the socket closing → `end_call()` runs once and `wrapup` is emitted.
  - Wrong, missing, expired or reused token, an unknown room, or no `start` within 5 s → close 4401, and the room is not joined.
  - An oversized frame (> 64 KB) or bad base64 → ignored, and the socket stays up.
- [ ] Implement `TwilioOutbox(Outbox)`: `_send_json` does nothing; `_send_audio(frame)` strips the tag byte, runs `down2` → `ulaw_encode` → base64, and calls `ws.send_text(json.dumps(...))`. The handler only creates the outbox after `start` (it needs `streamSid`). The handler loop: `media` with `track == "inbound"` → decode → `up2` → batcher → `room.on_audio("customer", frame)`; at the end, flush the batcher; `finally`: `room.leave`, then `end_call()` if not ended.

### Task 6: Agent screen (Lane B)

- [ ] `MockDialerBar`: change the label "Start Live Simulation Call" to **Meet call** (keep "Customer link" once it is active) and update the title text. Add a **Phone call** button with `onPhoneCall` and `phoneActive` props. Each button is disabled while the other kind of call is active, and both are disabled when `callStatus === "ended"`.
- [ ] `PhoneDialer.tsx`: `+91` label, `<input inputMode="numeric" maxLength={10} pattern="[6-9][0-9]{9}">`. Call is enabled only when the input matches. The status line shows "Calling…", "Ringing…", "Connected", or the failure reason. The End button sends `call_end`. Add the hint "Use headphones so the customer doesn't hear themselves." Style it with the existing `share-link` classes.
- [ ] `AgentScreen`: on Call, send `call_start` (if waiting) then `phone_dial`, and render `state.phone` in the dialer. The mic, player and End call need no change.
- [ ] Verify in the browser preview with the gateway running and Twilio mocked: the buttons, validation and the status line. Then run Task 7.

### Task 7: Deploy and live check

- [ ] `deploy.sh`: add the `TWILIO_ACCOUNT_SID`, `TWILIO_FROM_NUMBER`, `RTA_PUBLIC_WS_URL` and `RTA_PHONE_ALLOWLIST` env vars, and `TWILIO_AUTH_TOKEN` from Secret Manager. Cloud Run is already `--max-instances 1` with session affinity and a 3,600 s timeout, so Twilio's socket lands on the instance that holds the room.
- [ ] Live check (with headphones): from the agent screen, Phone call → a verified mobile. Expected:
  - the phone rings, and after answering (and any trial key press), the screen shows Connected;
  - each side hears the other with under about 0.5 s delay;
  - both speakers are transcribed on the right channel, C1/C2 tick, and an objection prompt fires;
  - the customer hanging up ends the call on screen → wrap-up → save → QA card;
  - Phone call again → End while ringing stops the ringing.
- [ ] Record p50 `total_ms` from `/logs` and compare it with a meet call (phone audio is 8 kHz, so transcription accuracy may drop; note it).
- [ ] `python -m pytest -q` passes; commit by path and push to `main`.

## Out of scope

- Inbound calls (a customer calling a Twilio number).
- Indian caller ID or domestic routing. The trial and pay-as-you-go plans call from Twilio's number.
- Call recording on Twilio's side. RTA already records both channels for QA, after consent.
