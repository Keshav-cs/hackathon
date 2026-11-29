# RTA score plan

Written 20 Nov 2026, the day before the city round. RTA scores about **7.1 / 10** today. The aim is about **8.5** for RTA alone, before QA is integrated.

**Priorities**
- **P0**: must be done before judging. It either protects the demo or lifts the most-weighted scores.
- **P1**: do on build days if there is time.
- **P2**: put it on the architecture slide as the "production path". Don't build it now.

The effort figures are rough focused hours for one person with an AI coding agent.

---

## 1. Functional product (30%)

| # | Pri | Item | How | Effort | Done when |
|---|---|---|---|---|---|
| F1 | P0 | Deployed live demo works from two devices | Deploy with gateway `--max-instances 1` (see S1). Run the agent on a laptop and the customer on a phone. Rehearse 3 times. | 2h | A live voice call on Cloud Run shows ticks, prompts, Ask and wrap-up |
| F2 | P0 | Replay as the fallback | Keep full and half-live replay one click away on the agent screen. Test it on venue Wi-Fi conditions (throttled). | 0.5h | Replay works even if the mic or network fails |
| F3 | P0 | End-of-call impact panel | After `wrapup`, show: prompts shown/used/dismissed, checklist completion %, breaches caught, fields auto-filled vs typed, and seconds of wrap-up saved. The data is already in the command logs and events. | 3h | Judges see the business metric on screen |
| F4 | P1 | A second scripted call | Use `make_demo_audio.py` to make one call that **breaches C5** (claim promise → alert) and one in **pure Hindi or Tamil**. Add both to the replay picker. | 3h | The demo shows a breach alert and a second language |
| F5 | P1 | Handoff to QA is visible | After save, show "Sent to QA ✓ call_id" with a link to QA's call page. The QA side comes in the QA phase. | 1h (RTA side) | The link opens the scored call |
| F6 | P2 | Dialer and CRM integration | Production path: SIP/dialer media fork into the gateway, and a CRM write-back API. The mocks stay for the demo. | — | On the slide |

## 2. Technical architecture (20%)

| # | Pri | Item | How | Effort |
|---|---|---|---|---|
| A1 | P0 | LLM deadline with fallback to rules | Wrap the model call in `process_turn` (`gateway/turn_engine.py:259`) with `asyncio.wait_for(..., 2.5s)`. On timeout, return the rules-only result and log it. Today a slow Gemini response blocks the per-room turn queue and prompts fall behind. | 1h |
| A2 | P1 | Rules fast path, then model refinement | Emit the `rules_result` events immediately (<50 ms), then emit the model's additions when they arrive. The perceived latency drops to the time of the transcript alone. | 3h |
| A3 | P0 | Fix the stub-eval env leak | `tests/test_eval_stub.py` must also clear `GEMINI_BACKEND`, `GCP_PROJECT`, `GOOGLE_CLOUD_PROJECT` and `GOOGLE_GENAI_USE_VERTEXAI`. Otherwise the "stub" tests call real Vertex and fail. | 0.5h |
| A4 | P0 | Real eval numbers | Run `scripts/eval_turns.py --runs 10` on the Gemini models you will deploy. Fix prompts or rules for any trigger under 90%. Raise the live test bar from 0.6 to 0.85. Put the hit-rate and p50/p95 latency table on a slide. | 3h |
| A5 | P1 | CI with Cloud Build | Add a test step to `deploy/cloudbuild.yaml` before the image build: `pytest`, `tsc --noEmit`, `next lint`, stub eval. A failing build blocks the deploy. | 1.5h |
| A6 | P1 | Persist the event log | Publish every event and command to a Pub/Sub topic `rta-events` with a **BigQuery subscription** (no consumer code). This gives prompt-use analytics and a Looker Studio chart. It also counts for Google AI (G3). | 2h |
| A7 | P2 | Externalize room state | See S6. | — |

## 3. Scalability

Current limits, measured from the code:

- **Room state is in process memory** (`gateway/main.py:81`). With `--max-instances 3`, the agent and customer browsers can land on different instances and end up in two half-rooms. Session affinity only keeps one browser on the same instance.
- **Recordings are buffered in RAM**: 64 KB/s per call, about 230 MB per hour-long call (`gateway/wrapup.py` `Recorder`). Cloud Run's default memory is 512 MiB with concurrency 80, so about 2 hour-long calls or 10 ten-minute calls hit OOM.
- **Each call opens 2 Gemini Live sessions**, plus one Flash-Lite call per final turn (about every 3 s per channel). The project's Gemini quota for Live sessions and RPM becomes the ceiling before CPU does.
- The demo-start rate limiter is per instance and in memory. That's fine at 1 instance.

| # | Pri | Item | How | Effort |
|---|---|---|---|---|
| S1 | P0 | Pin for the demo | Gateway `--max-instances 1 --concurrency 20 --memory 2Gi --cpu 2 --no-cpu-throttling`. That is enough for about 15 parallel calls, far beyond the demo. | 0.5h |
| S2 | P0 | Cap each call | Set a maximum call length of 60 min (auto `call_end`), a maximum number of rooms per instance (return 503 beyond it), and a recorder byte cap. This avoids OOM and runaway cost. | 1.5h |
| S3 | P1 | Stream the recording | Write audio chunks to GCS with a resumable upload (or append 30 s chunks) instead of buffering the whole call. In production, the dialer's own recording can be used instead. | 3h |
| S4 | P1 | Load test | A script that opens N rooms and plays `demo_call.wav` into each, using the existing `WavReplay`. Measure p95 turn latency and memory for 1, 5, 10 and 20 calls, and put the chart on a slide: "1 vCPU handles N calls". | 3h |
| S5 | P1 | Quota plan | Note the Gemini Live concurrent-session and RPM quotas for the project. Ask for increases, and mention Provisioned Throughput for production. | 0.5h |
| S6 | P2 | Horizontal scale design | Make one instance the **room owner** (it holds the audio WebSockets and the STT sessions). Fan events out through **Memorystore (Redis) pub/sub**, so an agent screen can attach to any instance. Keep room metadata in Firestore. In production, the dialer sends both channels on one connection, so each call goes naturally to one instance. Draw it on the architecture slide. | — |

## 4. Security (best-practice review, OWASP 2025 + LLM Top 10 2026)

**Already good**:
- Transcript text is fenced off from the model, and model output is limited to enums and validated against a schema. Model output never triggers actions.
- The customer role cannot send commands.
- Room tokens are short-lived, room- and role-scoped, compared in constant time, and the token's `alg` is checked.
- Secrets come from Secret Manager, and the gateway refuses to start on Cloud Run without a JWT secret.
- Debug routes are off on Cloud Run, and deploy refuses to combine public ingress with them.
- Containers run as non-root, and the demo launcher's rate limit uses an IP that clients can't spoof.

Findings, highest first:

| # | Pri | Severity | Finding | Fix | Effort |
|---|---|---|---|---|---|
| X1 | P0 | Medium | **`?gateway=` is taken from the URL** (`web/src/app/start/page.tsx:35`, `AgentScreen.tsx:38`, `customer/page.tsx:22`). A crafted link such as `/start?gateway=https://attacker` sends the presenter passcode, and on `/agent` the agent's mic audio and transcript, to the attacker's server. (CWE-200, A01) | Use only the build-time `NEXT_PUBLIC_GATEWAY_URL`. Allow the query parameter only when `NODE_ENV=development`. | 1h |
| X2 | P0 | Medium | **Unbounded consumption** (LLM06 Unbounded Consumption): an agent socket can send audio faster than real time (unbounded recorder memory), spam `ask` (Gemini cost), and start replays repeatedly. | Per-room token bucket: audio ≤1.5× real time, `ask` ≤1 per 2 s and ≤60 per call, one replay per room at a time. Add S2's caps. | 2h |
| X3 | P0 | Low–Medium | **Tokens in URLs**: page links and the WebSocket URL carry `token=`. They leak into browser history, Cloud Run request logs and Referer headers, and **onto the projector during the demo**. A 15-minute TTL limits the damage. (ASVS 14.2.1) | Put page tokens in the URL **fragment** (`#token=`) and remove it with `history.replaceState`. Authenticate the WebSocket with the first text frame (`{"type":"auth","token":…}`) or the `Sec-WebSocket-Protocol` header instead of the query string. | 2h |
| X4 | P1 | Low | **PII stored unmasked**: the transcript and audio go to GCS and Pub/Sub as they are, the first 200 characters of each Ask question are logged, and the lead's details are in events. This matters for the DPDP story. | Mask card, Aadhaar, phone and OTP numbers before publishing (a small regex masker, mirroring QA's). Stop logging question text. Use a CMEK-encrypted bucket with uniform access and a retention lifecycle rule. | 2h |
| X5 | P1 | Low | **Double handoff race**: two quick `wrapup_save` commands both pass `self.saved is None` (`gateway/room.py:270`) before either finishes, which uploads and publishes twice. | Add an `asyncio.Lock` around save, and an idempotent object name and Pub/Sub ordering key per `call_id`. | 0.5h |
| X6 | P1 | Low | **Supply chain** (A03): Python dependencies are `>=` with no lockfile, the Docker install isn't frozen, and base images aren't pinned by digest. | `uv lock` + `uv sync --frozen` in the Dockerfile. Pin `python:3.12-slim@sha256:…` and `node:22-alpine@sha256:…`. Add `pip-audit` and `npm audit --omit=dev` to CI (A5). | 1.5h |
| X7 | P1 | Info | **No security headers on the web app** (`web/next.config.ts`). | Add `headers()`: CSP (`connect-src` limited to the gateway origin), `frame-ancestors 'none'`, `Referrer-Policy: no-referrer`, `Permissions-Policy: microphone=(self)`, HSTS. | 1h |
| X8 | P1 | Info | Demo passcode strength | Use ≥16 random characters, store it in Secret Manager, and rotate it after the event. | 0.2h |
| X9 | P2 | Info | Edge protection | Cloud Armor rate-limit rule plus IAP for the agent screen in production. | — |

## 5. Google AI integration (20%)

| # | Pri | Item | How | Effort |
|---|---|---|---|---|
| G1 | P0 | Remove overclaims | The KB context cache never runs: the KB is about 4.2k characters, under the 12k threshold in `gateway/ask.py:58`. Either load the real policy wording to go over the threshold, or say "implicit caching". `GCP_LOCATION=global` contradicts "data in Mumbai". Check whether the models are served in `asia-south1` and set it, or say "data stored in Mumbai; Gemini inference via Google's global endpoint". | 1h |
| G2 | P1 | Grounded Ask | Move the KB to **Vertex AI RAG Engine or Search grounding** with citations shown in the answer card. This scales to real policy PDFs instead of a prompt-stuffed YAML. | 4h |
| G3 | P1 | BigQuery analytics | This is A6. A Looker Studio chart of "prompt used rate by kind" and "breaches per 100 calls". | (A6) |
| G4 | P1 | Multilingual proof | Set `language_codes` per campaign or lead, and demo F4's second-language call. Gemini Live transcription handling code-switching is the headline Google capability, so show it. | (F4) |
| G5 | P2 | ADK for post-call | Build the wrap-up/summary step as an ADK agent. It naturally belongs with the QA agents, so do it in the QA phase. | — |

## 6. UX and accessibility (10%)

| # | Pri | Item | How | Effort |
|---|---|---|---|---|
| U1 | P0 | Browser walkthrough | Run through `/start → /agent → /customer → wrap-up` in a real browser at 1366×768 and on a phone. Fix anything broken or clipped. | 1.5h |
| U2 | P1 | Accessibility pass | Run axe or Lighthouse and fix contrast. Mark transcript lines `lang="hi"`. Add `prefers-reduced-motion`. Make prompt cards reachable by keyboard. Show the score on a slide. | 2h |
| U3 | P1 | Prompt card clarity | Keep the evidence quote ("because customer said …") on every card. Use colour plus icon for kind, not colour alone. | 1h |

## 7. Problem fit and innovation (15% + 5%)

| # | Pri | Item | How | Effort |
|---|---|---|---|---|
| P1 | P0 | Story arc in the demo | Show, in order: a missed disclosure caught live, an objection handled, a KB answer with its source, a breach alert, the wrap-up auto-filled, the impact panel (F3), then the handoff to QA. | 1h |
| P2 | P1 | Closed-loop hook | Add a `learned_prompts:` section to the campaign YAML that QA will write to later. For now, seed it by hand with one "knowledge gap from QA" prompt and show it firing. | 1.5h |

---

## Order of work

**Today (P0, about 15h total; split across the team):**
1. S1 + F1: pin the instance, deploy, run the two-device live call. Everything else depends on a working deploy.
2. A1, A3, X5: small correctness fixes.
3. X1, X2, X3, S2: the security and cost P0s.
4. A4: the real eval. Fix weak triggers and record the numbers.
5. F3: the impact panel.
6. G1: remove overclaims from the deck.
7. U1 + P1 story: browser walkthrough and rehearsal.

**Build days (P1), in order of score per hour:** A6/G3 → F4/G4 → S4 → X4 → X6 + A5 → X7 → U2 → F5 → G2 → P2 → A2 → S3.

**Slide only (P2):** S6 horizontal design, F6 dialer/CRM, X9 Cloud Armor/IAP, G5 ADK.

## Expected effect

| Criterion | Now | After P0 | After P1 |
|---|---|---|---|
| Functional (30%) | 7 | 8 | 8.5 |
| Architecture (20%) | 7.5 | 8 | 8.5 |
| Google AI (20%) | 6.5 | 7 | 8 |
| Problem fit (15%) | 8 | 8.5 | 8.5 |
| UX (10%) | 7 | 7.5 | 8 |
| Innovation (5%) | 6 | 6.5 | 7.5 |
| **Weighted** | **7.1** | **≈7.8** | **≈8.3** |
