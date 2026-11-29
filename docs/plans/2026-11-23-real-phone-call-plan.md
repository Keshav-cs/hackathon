# Real Phone Call Implementation Plan

> **Superseded (23 Nov 2026)** by `2026-11-23-twilio-phone-call-plan.md`: Twilio, agent talks from the browser.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The agent clicks "Call customer" on the agent screen, a real phone call is placed over the PSTN (agent's phone ↔ customer's phone), and RTA listens to both sides live: transcript, stage, checklist, prompts, wrap-up and QA handoff all work exactly as in the browser live simulation.

**Status:** Draft, 23 Nov 2026. Needs two decisions before Task 1: the provider (Plivo recommended) and approval of the contract change in section "Contract changes".

## How the live simulation works today

- `AgentScreen.handleStartLiveSim` sends `call_start` and shows a customer link (`ShareCustomerLink`). The person playing the customer opens `/customer` on their phone browser.
- Both browsers capture the mic with `web/lib/mic.ts` (AudioWorklet, 16 kHz s16le mono, 100 ms frames) and send binary frames on `wss://{gateway}/call/{room}?role=agent|customer` after a JWT auth frame.
- `gateway/main.py:call_ws` → `CallRoom.on_audio(role, pcm)` (`gateway/room.py:180`): rate budget → relay to the other browser (`RTA_AUDIO_RELAY`) → `Recorder` → one `SttChannel` (Gemini Transcribe Live) per channel → finals go through the turn engine.
- The channel label comes from the socket's role, so no diarization is needed.

**Key point:** everything downstream of `on_audio(channel, pcm16k)` is transport-agnostic. A phone call only needs a new *source* that produces `(channel, 16 kHz PCM)` for both legs. The turn engine, prompts, wrap-up, recorder and QA handoff do not change.

## Architecture

```
Agent screen ──"dial"──▶ gateway ──REST: create call──▶ Provider (Plivo / Twilio / Exotel)
                                                            │ 1. rings AGENT phone
                                                            │ 2. on answer: answer-URL XML =
                                                            │      <Stream both tracks, one-way> + <Dial customer>
                                                            ▼
 Customer phone ◀══ PSTN ══▶ Provider ◀══ PSTN ══▶ Agent phone
                                │ media fork (WebSocket, JSON + base64 audio)
                                ▼
            gateway  /phone/{provider}/{room}  ──▶ PhoneAdapter
                     inbound track  → on_audio("agent", pcm16k)
                     outbound track → on_audio("customer", pcm16k)
                                ▼
                  CallRoom (unchanged) ──events──▶ agent screen (unchanged)
```

- **Agent-first click-to-call:** the provider rings the agent's phone, and only after the agent answers does it dial the customer. The customer never hears dead air. On the agent leg, the *inbound* track is the agent's voice and the *outbound* track is what the agent hears (the customer).
- **Listen-only media fork.** RTA never injects audio into the call. This is how RTA would sit beside a real dialer in production (contracts.md section 2 already says "in production, voice travels over the dialer and RTA only listens"), so the demo shows the real deployment shape. There is no echo problem and no added voice latency.
- **Audio relay is off for phone rooms.** Both people already hear each other over the PSTN.
- **Agent screen mic is not captured in phone mode.** The agent's voice comes from the fork.
- **Hang-up:** the provider's `stop` event (or a hang-up status callback) → `room.end_call()`. "End call" on the agent screen → provider REST hang-up → the same path.

### Why not bridge the browser into the call

Bridging (agent talks in the browser and the gateway plays their PCM into a bidirectional stream) needs a bidirectional stream, and both Twilio and Plivo only give you the *inbound* track on bidirectional streams. It also adds browser→gateway→provider latency and the echo issues listed in the two-way-audio plan. If a browser softphone is wanted later, use the provider's own WebRTC browser SDK as the agent leg (Phase 2). The media fork stays exactly the same.

## Provider choice

| | Plivo (recommended) | Twilio | Exotel |
|---|---|---|---|
| One-way fork, both tracks | Yes: `audioTrack="both"`, `bidirectional=false` | Yes: `<Start><Stream track="both_tracks">` | Voicebot applet is bidirectional; both-track fork not confirmed |
| Format | `audio/x-l16;rate=16000` (already our format, no transcoding) | μ-law 8 kHz only (decode + upsample to 16 kHz) | 16-bit PCM at 8, 16 or 24 kHz (`sample-rate` query param) |
| Indian numbers / calling Indian mobiles | Indian presence; check KYC lead time | Indian numbers need regulatory docs; domestic India-to-India termination is restricted, so verify first | India-native; KYC needed |
| Fit | Best: matches our audio contract, both tracks in one socket | Good fallback; best docs and trial | Best for India production, weaker fit for the both-track fork |

**Decision needed:** Plivo first. The adapter layer below keeps Twilio as a one-file fallback if Plivo KYC or Indian calling is blocked before the demo.

## Contract changes (need approval: CLAUDE.md says stop and ask)

Update `docs/contracts.md` and `gateway/schemas.py` together:

1. **Section 2 (Audio):** new inbound socket `wss://{gateway}/phone/{provider}/{room_id}` used only by the telephony provider. Auth: a single-use stream token (HS256, `room`, `role: "phone"`, `exp` ≤ 2 min) passed as a provider custom stream parameter (Plivo `extraHeaders`, Twilio `<Parameter>`), checked on the `start` message within 5 s, else close 4401. The provider's audio is converted to the existing 16 kHz s16le format and batched into 100 ms frames before `on_audio`.
2. **Section 4 (Commands):** `dial` with `to` (E.164 string). Agent role only. Rejected unless phone mode is configured and `to` is on `RTA_DIAL_ALLOWLIST`. `call_end` also hangs up the provider call.
3. **Section 3 (Events):** `call_status` gets an optional `phone` field: `ringing_agent | ringing_customer | in_progress | completed | failed | busy | no_answer`, and `reason` (short text, no numbers). `status` stays `waiting/connected/ended`.
4. **New HTTP endpoints** (provider webhooks, signature-verified): `POST /phone/{provider}/answer/{room_id}` (returns the stream+dial XML), `POST /phone/{provider}/status/{room_id}` (call status callbacks), and `GET /api/phone/config` (agent token; returns `{enabled, provider}` only, so the screen can show the button).

## Security (vibesec / owasp)

- **Toll fraud is the main risk.** `dial` only calls numbers on `RTA_DIAL_ALLOWLIST` (E.164, comma-separated, from Secret Manager or `.env`). Also enforce at most 1 active phone call per room, `RTA_MAX_PHONE_CALLS` (default 2) per instance, and a per-call `timeLimit` of 15 min on the provider side.
- **Webhook authenticity:** verify `X-Plivo-Signature-V3` (or `X-Twilio-Signature`) on answer and status callbacks against the exact public URL. Reject with 403 otherwise.
- **Stream authenticity:** the single-use stream token above. Its `jti` is consumed on first use, and the room must have a pending dial.
- **Secrets:** `PHONE_AUTH_ID`, `PHONE_AUTH_TOKEN`, `PHONE_FROM_NUMBER`, `PHONE_AGENT_NUMBER` come from Secret Manager or `.env` only. They are never sent to the browser.
- **PII:** phone numbers are never logged. Log the last 2 digits and a hash. Never put numbers in a URL. The agent screen shows the masked lead number.
- **Consent:** the scripted C1 disclosure ("this call is recorded") already exists. The phone mode label in the UI says the call is recorded. The wrap-up consent gate is unchanged.
- **Untrusted input:** provider JSON frames are size-capped (64 KB) and schema-validated. Base64 is decoded with `validate=True`. Unknown events are ignored.

## File structure

| File | Lane | Responsibility |
|---|---|---|
| `gateway/telephony/__init__.py` (new) | A | `PhoneProvider` protocol: `create_call`, `hangup`, `answer_xml`, `verify_signature`, `parse(frame) -> list[PhoneEvent]` |
| `gateway/telephony/audio.py` (new) | A | μ-law → s16le table decode, 8→16 kHz upsample (linear, stdlib `array`, no `audioop`: it is removed in Python 3.13), `FrameBatcher` (20 ms frames → 100 ms frames per channel) |
| `gateway/telephony/plivo.py` (new) | A | Plivo REST (httpx), Stream XML, message parsing (`start`/`media`/`stop`, track → channel), signature V3 |
| `gateway/telephony/twilio.py` (new, Task 6) | A | Same for Twilio (μ-law path) |
| `gateway/phone.py` (new) | A | `/phone/...` routes + WS handler: auth on `start`, adapter → `room.on_audio`, `stop` → `end_call` |
| `gateway/room.py` | A | `source_kind = "browser" \| "phone"`; skip relay for phone; `dial`/`call_end` hooks; `connected` when the fork starts instead of when both sockets join |
| `gateway/schemas.py`, `docs/contracts.md` | lead | Contract changes above |
| `gateway/config.py` | A | Phone settings, allowlist parsing |
| `web/src/components/MockDialerBar.tsx` | B | "Call customer (phone)" button when `/api/phone/config` says enabled; phone status chip |
| `web/src/components/AgentScreen.tsx` | B | Send `dial`; don't start `useAgentMic` in phone mode |
| `web/src/lib/contracts.ts` | B | Mirror schema changes |
| `tests/test_phone_*.py` (new) | A | See tasks |

No new Python dependencies (httpx is already used, signature check uses `hmac`). No new npm dependencies.

## Tasks

- [ ] **Task 0: Spike (½ day, throwaway).** Create a Plivo trial account (the user does the sign-up and KYC; Claude does not create accounts). Buy or verify a number, expose a local gateway with a tunnel, make one agent-first call with the both-track fork, and dump 30 s of raw frames to `scratch/`. Confirm: the `track` field values, the frame size and cadence, the `start` payload (where `extraHeaders` lands), and stop/hang-up events. Save one sanitized transcript of the message shapes as `tests/fixtures/plivo_stream.jsonl` (no numbers, no real audio: replace payloads with synthetic tones).
- [ ] **Task 1: Audio utilities (TDD).** `telephony/audio.py`: μ-law decode against known table values, upsample length and continuity, `FrameBatcher` emits exactly 3,200-byte frames per channel and flushes on stop. Property test (Hypothesis, already in dev deps if present, else plain parametrized): output length = 2× input samples.
- [ ] **Task 2: Contract + schemas.** After approval: `CmdDial`, `call_status.phone`, `PhoneEvent` types; update contracts.md sections 2–4; mirror in `web/src/lib/contracts.ts`. Test: schema round-trip, `dial` rejected for the customer role.
- [ ] **Task 3: Plivo adapter (TDD).** Parse the Task 0 fixture into `PhoneEvent(start|audio|stop, channel, pcm)`; answer XML contains `<Stream bidirectional="false" audioTrack="both" contentType="audio/x-l16;rate=16000">` and `<Dial>` with the allowlisted number; signature V3 verification with a known-good vector from Plivo's docs; `create_call` / `hangup` against a mocked httpx transport.
- [ ] **Task 4: Gateway routes + room wiring (TDD).** `dial` → allowlist → mint stream token → `create_call`; answer webhook → XML; WS `/phone/plivo/{room}` with FastAPI `TestClient.websocket_connect` replaying the fixture → assert transcript events on both channels (fake STT factory), relay not called, `Recorder` has both tracks, `stop` → `wrapup` emitted. Negative tests: bad signature 403, missing or reused stream token 4401, number not on allowlist rejected, second dial in the same room rejected.
- [ ] **Task 5: Agent screen (Lane B).** Phone button + status chip (`ringing agent… / ringing customer… / live / ended`), masked number, mic not started in phone mode, "End call" hangs up. Verify in the preview with `?fake=1`-style mocked events, then for real.
- [ ] **Task 6: Twilio fallback (optional).** `telephony/twilio.py` using the μ-law path, `<Start><Stream track="both_tracks">` + `<Dial>`. Same test set against a Twilio fixture.
- [ ] **Task 7: Deploy + live check.** Secrets in Secret Manager, `deploy.sh` env, the provider's answer URL points to the Cloud Run gateway (already `--max-instances 1` + session affinity, so the fork lands on the instance that holds the room). Live check: a 3-minute scripted call between two teammates' allowlisted phones. Expected: both channels transcribed with the right speaker, C1/C2 tick, an objection prompt fires, end → wrap-up → QA card. Record p50 `total_ms` from `/logs` and compare with browser calls.

## Risks and open questions

1. **Indian PSTN rules and KYC lead time.** Provider number purchase and Indian calling may need business documents and days of approval. Start Task 0 first; if blocked, demo with an international number calling allowlisted Indian mobiles (Twilio trial can only call verified numbers), and say so on stage.
2. **8 kHz audio quality.** PSTN audio is narrowband. Gemini transcription accuracy on Hinglish over 8 kHz may drop compared with the 16 kHz browser path. Measure in Task 7 against `fixtures/demo_call.json` read aloud; tune `custom_vocabulary` if needed.
3. **Track timing.** The two tracks arrive in one socket, so they share a clock; `on_audio` stamps with `now_ms`, which is fine. If the provider batches tracks unevenly, use the provider's timestamp/sequence fields for `t_ms` instead.
4. **Silence on a held leg.** While the customer's phone rings, the outbound track may carry ringback tone. Ignore audio until the customer leg's `answered` status callback, or the STT may transcribe ring tones.
5. **Cost.** Each demo call = two PSTN legs + stream minutes + two Gemini Live sessions. Cap with the allowlist, `timeLimit` and `RTA_MAX_PHONE_CALLS`.

## Phase 2 (not in this plan)

- Browser softphone: the agent leg is the provider's WebRTC browser SDK instead of the agent's mobile; the fork is unchanged.
- Production dialer integration: the same `PhoneProvider` adapter for a contact center's media fork (SIPREC or the dialer's stream API), so RTA plugs into an existing dialer without owning the call.
