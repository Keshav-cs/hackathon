# Two-Way Call Audio Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The agent hears the customer and the customer hears the agent during a live browser call, and replays are audible on the agent screen. Transcription and prompts are unchanged.

**Architecture:** The gateway already receives both microphones over the call WebSocket. It now relays every frame it accepts to the other side, using a per-socket outbox: one writer per socket, JSON events never dropped, audio dropped oldest-first when a client falls behind. The browser plays the 16 kHz PCM through an AudioWorklet player with a small jitter buffer. No WebRTC, no new dependencies. In production, voice travels over the dialer and RTA only listens, so this is a demo feature behind `RTA_AUDIO_RELAY`.

**Tech Stack:** Python 3.12 FastAPI WebSockets (gateway), Next.js and Web Audio AudioWorklet (web).

**Spec:** User request, 20 Nov 2026: "agent can listen as well as read what customer said and customer can just listen to what agent said." Current audio contract: `docs/contracts.md` section 2.

**Why not WebRTC:** WebRTC would give lower latency and the browser's echo cancellation, but it needs STUN/TURN on venue Wi-Fi and mobile data, and signalling. That is too much to build and test the day before the demo. The relay reuses the sockets that already work on Cloud Run. Expected one-way delay is about 250–400 ms (100 ms capture frame, network, 120 ms jitter buffer), which is fine for a demo.

## Global Constraints

- Client to server audio is unchanged: 16-bit LE mono PCM, 16 kHz, 100 ms frames (3,200 bytes), untagged.
- Server to client audio frames are `1 tag byte + PCM`. The tag is `0` for the agent channel and `1` for the customer channel. Define it once as `AUDIO_TAG = {"agent": 0, "customer": 1}` in `gateway/schemas.py`, and mirror it in `web/src/lib/contracts.ts`.
- The contract change was approved by this request (20 Nov 2026). Update `docs/contracts.md` section 2 and `schemas.py` together.
- `RTA_AUDIO_RELAY` (default `1`) turns relaying on. With `0`, the behaviour is exactly as today.
- A live mic is never played back to its own speaker. Replay audio goes to both roles.
- Only frames that pass the existing checks are relayed: size, the 1.5× real-time budget, and call not ended.
- Customer sockets still receive no JSON except `call_status`.
- No new npm or Python dependencies. `web/` is Lane B.
- Commit by path and push to `main` (other sessions edit this folder). Build from a clean `HEAD` worktree.
- Demo rule: both people wear headsets or earphones (see Review Focus 1).

## Review Focus

1. **Acoustic echo.** The phone speaker plays the agent's voice, the phone mic picks it up, and the customer channel transcribes the agent's words (the same happens with laptop speakers). Chrome's echo cancellation does not reliably use Web Audio playback as its reference. Expected: with headsets, no line is transcribed on both channels. Covered by the Task 5 live check and the earphone hint added in Task 4.
2. **A slow or backgrounded customer phone.** The gateway must keep serving the agent, and the agent's events must not lag. Audio for the slow socket is dropped; JSON events still arrive in order. Test in Task 1.
3. **Autoplay blocked** (iOS Safari, Chrome before any click). The player stays suspended. Expected: a visible "Tap to hear" state, never silent failure. Covered by `suspended` in Task 3 and the UI in Task 4.
4. **Delay grows over a long call** (clock drift, bursts after a network stall). Expected: the buffer never exceeds 400 ms. It is trimmed back to 120 ms. Covered by the Task 3 stats check over a 5-minute replay.
5. **Customer isolation.** The customer socket gets agent audio and `call_status` only, never customer audio echoed back, transcript or prompts. Test in Task 2.

## File Structure

| File | Responsibility |
|---|---|
| `gateway/outbox.py` (new) | Single writer per WebSocket: ordered JSON, droppable audio |
| `gateway/room.py` | Uses outboxes in `join`/`emit`/`leave`; relays accepted frames in `on_audio` |
| `gateway/schemas.py`, `gateway/config.py` | `AUDIO_TAG`; `Settings.audio_relay` |
| `web/src/lib/player.ts` (new) | 16 kHz PCM player with a two-channel jitter buffer |
| `web/src/lib/eventSource.ts` | Binary frames → `onAudio(channel, pcm)` |
| `web/src/components/AgentScreen.tsx`, `MockDialerBar.tsx`, `web/src/app/customer/page.tsx` | Player lifecycle, speaker toggle, tap-to-hear |

---

### Task 1: Per-socket outbox (single writer)

**Files:**
- Create: `gateway/outbox.py`
- Modify: `gateway/room.py` (`join`, `emit`, `leave`, `close`; remove `_send_lock`)
- Test: `tests/test_outbox.py`

**Interfaces:**
- Produces: `class Outbox(ws, *, max_audio_frames: int = 5)` with `put_json(data: dict) -> None` (never drops), `put_audio(frame: bytes) -> None` (when more than `max_audio_frames` are queued, drop the oldest audio frame and count it in `dropped_audio: int`), `async close() -> None`, and `closed: bool` (set when a send fails). It starts its own writer task. The writer sends JSON with `send_json` and audio with `send_bytes`, in queue order.
- `CallRoom.sockets` becomes `dict[str, dict[ws, Outbox]]`. `emit` calls `put_json` instead of awaiting sends. `join` sends its initial events through the same outbox, so ordering holds.

- [ ] **Step 1: Write the failing tests** in `tests/test_outbox.py`, using a fake ws whose `send_json`/`send_bytes` append to a list and can be made slow (`await asyncio.sleep`):
  - `test_json_order_kept_and_never_dropped`: 50 `put_json` calls on a slow ws all arrive, in order.
  - `test_audio_drops_oldest_when_behind`: slow ws, 20 `put_audio` → at most 5+1 frames arrive, the last frame is the newest, and `dropped_audio >= 14`.
  - `test_slow_socket_does_not_block_room`: a room with a slow customer socket and a normal agent socket; `emit` of 10 events finishes in < 0.2 s, and the agent socket receives all 10.
  - `test_failed_send_marks_closed`: `send_json` raises → `closed is True`, and later puts are ignored.
- [ ] **Step 2: Run** `python -m pytest tests/test_outbox.py -q`. Expect FAIL (`ModuleNotFoundError: gateway.outbox`).
- [ ] **Step 3: Implement** `Outbox` (an `asyncio.Queue` of `("json", dict) | ("audio", bytes)`, plus a counter of queued audio frames), and switch `room.py` to it. `leave` and `close` await `outbox.close()`. The room drops outboxes that are `closed`.
- [ ] **Step 4: Run** `python -m pytest -q`. Expect all PASS, including the existing WebSocket ordering and customer-isolation tests in `tests/test_gateway.py`.
- [ ] **Step 5: Commit** `refactor(gateway): one writer per socket so a slow client can't stall a call`.

### Task 2: Relay accepted audio to the other side

**Files:**
- Modify: `gateway/room.py` (`on_audio`, `run_source`), `gateway/config.py`, `gateway/schemas.py`, `docs/contracts.md` section 2
- Test: `tests/test_relay.py`

**Interfaces:**
- Consumes: `Outbox.put_audio` (Task 1).
- Produces: `AUDIO_TAG` in `schemas.py`; `Settings.audio_relay: bool` (env `RTA_AUDIO_RELAY`, default `"1"`); `CallRoom.on_audio(channel, pcm, t_ms=None, *, source: Literal["mic", "replay"] = "mic")`. `run_source` passes `source="replay"`.
- Rule: after a frame passes all checks, send `bytes([AUDIO_TAG[channel]]) + pcm` to every socket of the other role. When `source == "replay"`, also send it to the same role's sockets.

- [ ] **Step 1: Write the failing tests** in `tests/test_relay.py` (room with fake outboxes, as in `tests/test_limits.py`):
  - `test_agent_mic_reaches_customer_only`: agent frame → customer receives `b"\x00" + pcm`; agent receives no audio.
  - `test_customer_mic_reaches_agent_only`: → agent receives `b"\x01" + pcm`; customer receives none.
  - `test_replay_frames_reach_both_roles`: `on_audio("agent", pcm, source="replay")` → agent and customer each receive `b"\x00" + pcm`.
  - `test_throttled_or_ended_frames_not_relayed`: frames over budget, and frames after `status == "ended"`, are relayed 0 times.
  - `test_relay_off`: `audio_relay=False` → no audio is sent to anyone; transcription still gets the frame.
  - `test_customer_gets_no_customer_audio_or_events` (extends the isolation case): after one turn from each side, the customer socket has only `call_status` JSON and tag-0 audio.
- [ ] **Step 2: Run** `python -m pytest tests/test_relay.py -q`. Expect FAIL.
- [ ] **Step 3: Implement** the relay in `on_audio` (after `self._audio_bytes[channel] += len(pcm)`), the `source` argument, the setting, and `AUDIO_TAG`. In `docs/contracts.md` section 2, add: "Server → client binary frames: 1 tag byte (0 agent, 1 customer) + the same PCM. The agent receives customer audio (and both channels during a replay); the customer receives agent audio. Off with `RTA_AUDIO_RELAY=0`."
- [ ] **Step 4: Run** `python -m pytest -q`. Expect all PASS.
- [ ] **Step 5: Commit** `feat(gateway): relay call audio to the other side (RTA_AUDIO_RELAY)`.

### Task 3: Browser PCM player (Lane B)

**Files:**
- Create: `web/src/lib/player.ts`
- Modify: `web/src/lib/eventSource.ts` (`LiveWsClient`), `web/src/lib/contracts.ts` (`AUDIO_TAG`)

**Interfaces:**
- Produces: `createPcmPlayer(): Promise<PcmPlayer>`, where `PcmPlayer` is `{ push(channel: 0 | 1, pcm: ArrayBuffer): void; setMuted(muted: boolean): void; readonly suspended: boolean; stats(): { bufferedMs: number; underruns: number; droppedMs: number }; close(): Promise<void> }`.
- `WsConnectionOptions.onAudio?: (channel: 0 | 1, pcm: ArrayBuffer) => void`. `LiveWsClient` sets `ws.binaryType = "arraybuffer"`. Binary messages go to `onAudio` with `channel = bytes[0]` and `pcm = data.slice(1)`; tags other than 0 or 1 are ignored.
- Player behaviour: `new AudioContext({ sampleRate: 16000 })` (the browser resamples on output). One AudioWorklet node with a ring buffer per channel; the two channels are mixed. Each channel starts playing once 120 ms is buffered. If a channel's buffer exceeds 400 ms, drop the oldest samples back to 120 ms (add to `droppedMs`). An underrun outputs silence, re-primes at 120 ms and increments `underruns`. Resume on the first `pointerdown`/`keydown`, as `web/src/lib/mic.ts` does. Publish `stats()` to `window.__RTA_AUDIO__` for checks.

- [ ] **Step 1: Implement** `player.ts`, plus the `LiveWsClient` and `contracts.ts` changes.
- [ ] **Step 2: Typecheck** with `cd web && npx tsc --noEmit`. Expect no errors.
- [ ] **Step 3: Drift check (Review Focus 4).** Run locally with the gateway and `RTA_ALLOW_DEMO_MINT=1`, open the agent page, start **Full replay**, and read `window.__RTA_AUDIO__` every 30 s for 2 minutes (in Task 5, for 5 minutes on the deploy). Expected: `bufferedMs` stays between 80 and 400, and `droppedMs` grows only after stalls.
- [ ] **Step 4: Commit** `feat(web): PCM player with jitter buffer for relayed call audio`.

### Task 4: Wire playback into both pages (Lane B)

**Files:**
- Modify: `web/src/components/AgentScreen.tsx`, `web/src/components/MockDialerBar.tsx`, `web/src/app/customer/page.tsx`

**Interfaces:**
- Consumes: `createPcmPlayer`, `onAudio` (Task 3).
- Agent screen: create the player once a live (non-fake) WebSocket is open, and pass `onAudio` → `player.push`. Add a **Speaker** toggle next to Mute (default on, calls `setMuted`). When `suspended`, the dialer bar shows "Click anywhere to hear the call". Close the player on unmount or when the room changes.
- Customer page: create the player inside `handleToggleMic`, which is a tap and so unlocks iOS audio. Also add a "Tap to listen" button for listening without the mic. Show a "Use earphones" hint under the mic button.

- [ ] **Step 1: Implement** both pages.
- [ ] **Step 2: Typecheck** with `cd web && npx tsc --noEmit`. Expect no errors.
- [ ] **Step 3: Local check.** Gateway and web in dev mode; agent tab and customer tab, then **Half-live** replay. Expected: the agent tab's `window.__RTA_AUDIO__.bufferedMs > 0` while customer lines play, and the customer tab receives no tag-1 frames (log the tags). The browser pane blocks microphones, so live mic-to-speaker is checked in Task 5.
- [ ] **Step 4: Commit** `feat(web): agent hears the customer, customer hears the agent`.

### Task 5: Deploy and live two-device check

**Files:** none (deploy only). Note the results in the commit message of any fix.

- [ ] **Step 1: Build from a clean `HEAD` worktree and deploy** with `deploy/cloudbuild.yaml` and `deploy/deploy.sh`, using the same env as the current revision (public ingress, `QA_URL`, both `WEB_ORIGINS`, secrets `qa-rta-token` and `rta-demo-passcode`, `GCP_LOCATION=asia-south1`).
- [ ] **Step 2: Live call with headsets on both devices** (laptop agent, phone customer). Expected:
  - (a) each side hears the other within about half a second;
  - (b) no line appears in the transcript as both agent and customer;
  - (c) agent Mute silences the agent for the customer and in the transcript;
  - (d) Speaker off silences only the agent's own playback.
- [ ] **Step 3: Repeat once without headsets** to note the echo behaviour for the demo script.
- [ ] **Step 4: Rollback path** if anything regresses: redeploy with `RTA_AUDIO_RELAY=0` (gateway env only), or `gcloud run services update-traffic` back to the previous revisions.

## Effort

| Task | Effort |
|---|---|
| 1 Outbox | 1.5h |
| 2 Relay | 1h |
| 3 Player | 2h |
| 4 Wiring | 1.5h |
| 5 Deploy and live check | 1h |
| **Total** | **≈7h** |

Tasks 1–2 (gateway) and 3 (web) can run in parallel, because they share only the `AUDIO_TAG` and frame format fixed above.
