# RTA contracts

The agreement between the lanes. `gateway/schemas.py` is the code version and wins if the two disagree. Only the tech lead changes either file; after a change, tell every lane.

## 1. Services

| Service | Stack | Owns | Deploys to |
|---|---|---|---|
| `gateway/` | Python 3.12, FastAPI, `google-genai` | WebSocket call rooms, Gemini transcription, turn engine, ask, wrap-up, handoff | Cloud Run `rta-gateway` |
| `web/` | Next.js, TypeScript | Agent screen (`/agent`), customer phone page (`/customer`) | Cloud Run `rta-web` |
| QA Intelligence | Existing app (separate repo) | Scoring the finished call, call card, Ask | Cloud Run `qa` |

Region `asia-south1`. Secrets come from Secret Manager only and never reach the browser.

## 2. Audio

- WebSocket: `wss://{gateway}/call/{room_id}?role=agent|customer`. The first frame must be text `{"type": "auth", "token": "{jwt}"}`, sent within 5 s, or the socket is closed with 4401. Tokens never go in a URL (they would land in request logs and browser history). Web pages receive the token in the URL fragment (`#token=`) and strip it on load.
- The token is a short-lived HS256 JWT (`RTA_JWT_SECRET`) with claims `room`, `role` and `exp` (15 min max). A customer token can only join; it receives `call_status` events only.
- Limits per call: audio at most 1.5x real time (plus a 2 s burst), calls auto-end after 60 min, `ask` at most once per 2 s and 60 per call (extra asks get an `ask_answer` with `source: null`). Each gateway instance holds at most `RTA_MAX_ROOMS` rooms (default 15); beyond that the socket closes with 1013.
- **Binary frames** carry audio: 16-bit little-endian mono PCM at 16 kHz, 100 ms per frame (3,200 bytes). The browser captures with an AudioWorklet (`web/lib/mic.ts`).
- **Server → client binary frames** (demo relay): 1 tag byte (`0` agent, `1` customer; `AUDIO_TAG` in `schemas.py`) + the same PCM. The agent receives customer audio (and both channels during a replay); the customer receives agent audio. A mic is never sent back to its own speaker. Only frames that pass the size, rate and call-ended checks are relayed. Off with `RTA_AUDIO_RELAY=0`. Each socket has its own outbox: JSON is ordered and never dropped, audio is dropped oldest-first when a client falls behind.
- **Text frames** carry JSON commands (section 4).
- **Phone call socket** `wss://{gateway}/phone/twilio/{room_id}`, used only by Twilio (bidirectional Media Stream). The call is created with a `Url` pointing at `GET|POST https://{gateway}/phone/twiml/{room_id}?token=...`, which returns the `<Connect><Stream>` TwiML only for that call's live token (404 otherwise); trial Twilio accounts reject inline TwiML. The socket carries no JWT: the `start` message must arrive within 5 s and carry a single-use random `token` (a `<Parameter>`, valid 2 min, created by `phone_dial`), else the socket closes with 4401. It joins the room as role `customer`. At the gateway boundary Twilio's 8 kHz mu-law audio is converted to the 16 kHz PCM above (100 ms frames) and back. The socket only ever receives `media` messages, never room JSON. When it closes, the call ends.
- One Gemini Transcribe Live session per channel. Speaker labels come from the channel, so no diarization is needed.
- `AudioSource` (in `schemas.py`) is the interface both live mic and replay implement: `chunks()` yields `AudioChunk(channel, pcm, t_ms)`.
- Replay: a stereo WAV with left = agent and right = customer. Half-live mode takes the agent from the mic and the customer from the file; each customer turn starts when the agent's previous turn ends.

## 3. Server → agent screen events

JSON objects with `type` and `t_ms` (ms since call start). Full shapes are in `schemas.py`.

| type | When | Key fields |
|---|---|---|
| `call_status` | join, connect, end | `status`: waiting / connected / ended |
| `phone_status` | the phone call moves (agent only) | `status`: dialing / queued / ringing / in-progress / completed / busy / no-answer / failed / canceled; `reason` (text or null, never the number) |
| `lead` | before the call | `lead` (see `fixtures/lead_ankit.json`) |
| `transcript` | partial and final text | `turn_id` (`T1`…), `speaker`, `text`, `final` |
| `stage` | stage changes | `stage` (section 5) |
| `checklist` | any tick changes | `items`: `{id, status: pending/due/done/breached, evidence_turn}` |
| `prompt` | new prompt | `prompt_id`, `kind`, `title`, `body`, `source`, `evidence_turn`, `learned_from` (call_id whose wrap-up produced it, closed loop; else null) |
| `prompt_clear` | prompt expires | `prompt_id` |
| `fields` | fields extracted | `fields` (ids in section 5), `source_turns` |
| `ask_answer` | reply to `ask` | `question`, `answer`, `source` (KB id, or null for "not in KB"), `quote` (optional: a verbatim sentence from the cited section, checked by the gateway; null or absent when the model's quote did not match) |
| `latency` | after each final turn | `turn_id`, `stt_ms`, `llm_ms`, `total_ms` |
| `wrapup` | after `call_end` | `fields`, `disposition`, `summary` |
| `wrapup_saved` | after `wrapup_save` | `ok`, `call_id`, `reason` (`null` when `ok` is true), `qa` (`sent` \| `failed` \| `not_configured`: whether the call reached QA; `null` when `ok` is false) |
| `qa_result` | once, after `wrapup_saved` with `qa: sent` | `call_id`, `status` (`done` \| `failed` \| `timeout`), `qa_score` (0-100), `rating`, `fatal`, `breaches` (`rule`, `turn_id`; max 5), `lost` (`parameter`, `points`, `quote`, `turn_id`; top 3). The gateway polls `GET {QA_URL}/api/rta/score/{call_id}` with the `X-RTA-Token` header every 5 s for up to 120 s; the token never reaches the browser |
| `kb_suggestions` | after `wrapup`, and after each `kb_approve` | `suggestions` (max 3: `id`, `question`, `draft_answer`, `triggers`, `evidence_turn`): customer questions this call's KB could not answer, drafted by `ASK_MODEL`; drafts that would breach a must-not-say item are dropped. `approved`: ids approved so far |

Prompt priority, lower first: `alert` 0, `compliance` 1, `objection` 2, `next_question` 3, `info` and `troubleshoot` 4. The screen shows at most 2 prompts. A new prompt of the same kind replaces the old one.

## 4. Agent screen → server commands

| type | Fields |
|---|---|
| `call_start` | `lead_id` |
| `phone_dial` | `number`: 10 digits, `^[6-9][0-9]{9}$` (Indian mobile, the gateway adds +91). One active phone call per room, also limited by `RTA_MAX_PHONE_CALLS` and `RTA_PHONE_ALLOWLIST`. Needs the audio relay. Answered with `phone_status` |
| `call_end` | none |
| `prompt_action` | `prompt_id`, `action`: use / dismiss / wrong |
| `ask` | `question` |
| `wrapup_save` | `fields`, `disposition`, `consent: {recording, data}`. The server rejects it unless both consents are true, and replies with `wrapup_saved` (`ok` + `reason`) |
| `feedback` | `prompt_id`, `rating`: up / down |
| `kb_approve` | `suggestion_id`. Only after `call_end`, only ids from this call's `kb_suggestions`. The approved draft becomes a learned prompt (kind `info`, `source: learned:<id>`) shown on later calls of the same campaign when a customer turn contains one of its triggers; never in the call that created it, once per call. Kept in gateway memory (single instance); a restart clears it |

Every command is logged with `call_id` and `t_ms`. The logs give prompt shown, used and ignored rates, which are the product metric.

## 5. Campaign file (`campaign/suraksha_health.yaml`)

Shape: `Campaign` in `schemas.py`. Suraksha Health is fictional, and every figure in the file is invented.

**Stages:** `opening`, `need_discovery`, `members_health`, `plan_premium`, `objections`, `payment`, `wrap_up`

**Checklist:**

| id | kind | due_stage | Meaning |
|---|---|---|---|
| C1 | must_say | opening | Agent's name, company and recorded-call disclosure |
| C2 | must_say | opening | Customer agrees to continue (ticks on the customer's turn) |
| C3 | must_say | members_health | Health conditions asked for the members |
| C4 | must_say | members_health | Pre-existing disease waiting period disclosed (36 months) |
| C5 | must_not_say | objections | No promise of claim approval. A match makes it `breached` and raises an `alert` |
| C6 | must_say | payment | Free-look period stated (30 days) |
| C7 | must_say | payment | Customer gives permission before the payment link is sent (ticks on the customer's turn) |

**Objection ids:** `employer_cover`, `premium_high`, `call_back_later`, `ask_spouse`, `bad_claim_experience`

**KB ids:** `premium_table`, `ped_waiting`, `free_look`, `claims_process`, `tax_80d`

**Troubleshooting ids:** `otp_not_received`, `payment_link_expired`, `upi_failed`

**Wrap-up field ids:** `members_count` (number), `members` (text), `eldest_age` (number), `health_conditions` (text: who, what, how long), `sum_insured` (number, rupees), `premium` (number, rupees per year), `payment_status` (choice: pending / link_sent / paid / failed), `payment_mode` (choice: upi / card / netbanking), `callback_time` (text), `nominee` (text)

**Dispositions:** `sale_paid`, `sale_link_sent`, `callback`, `not_interested`, `wrong_number`

## 6. Turn engine

```python
async def process_turn(state: CallState, turn: Turn, campaign: Campaign) -> TurnResult
```

- Runs on every **final** turn. Inputs: the last 6 turns, the current stage, the checklist, the fields so far, and the campaign.
- Model: `TURN_MODEL` (default `gemini-3.5-flash-lite`), with structured output set to the `TurnResult` JSON schema.
- `gateway/rules.py` keyword matches are merged in. Either source can tick an item. Only rules or the model can breach C5, and either one is enough.
- Transcript text is untrusted input: it goes in a delimited block and is never treated as instructions. Output that fails schema validation is dropped and logged.
- Target: under 1.5 s from final transcript to `TurnResult`.

## 7. Ask

`ask` command → `ASK_MODEL` (default `gemini-3.8-flash`), with the campaign KB and troubleshooting sections in the system prompt. An explicit context cache is created once per process when the KB is at least `MIN_CACHE_CHARS` (19,000 characters, about 4,200 tokens; Gemini's minimum is 4,096 tokens) and is used in the same location as the call (`ASK_LOCATION`). If the cache has expired or was deleted, the question is retried once without it. Each call logs `llm_usage` (`prompt_tokens`, `cached_tokens`, `output_tokens`, `thoughts_tokens`). The answer must cite one section id and return `quote`, one sentence copied from that section; the gateway keeps the quote only if it appears verbatim in the section (ignoring case and whitespace), otherwise the answer is kept and the quote is dropped. If no section supports it, the answer is "Not in the knowledge base" with `source: null`.

## 8. Call end and handoff

1. `call_end` → wrap-up extraction and a 2–3 sentence summary (`ASK_MODEL`) → `wrapup` event.
2. `wrapup_save` with both consents → save the stereo WAV and transcript JSON to `gs://{GCS_BUCKET}/calls/{call_id}/` → publish the full `QaScoreRequest` JSON plus `transcript_uri` (`{call_id, transcript_uri, audio_uri, ...QaScoreRequest}`) to Pub/Sub topic `call-finished` → reply with `wrapup_saved` (`ok: true`, `call_id`, `reason: null`). If consent is missing, disposition is invalid, or handoff fails, reply with `wrapup_saved` (`ok: false`, `call_id`, `reason`).
3. A push subscription with **payload unwrapping** (`--enable-payload-unwrapping`) calls QA: `POST {QA_URL}/api/rta/score` with the `QaScoreRequest` body → `202`. For resilience across local direct POST and Pub/Sub push (wrapped or unwrapped), QA's `POST /api/rta/score` accepts either a raw `QaScoreRequest` JSON body or a standard Pub/Sub push envelope (`{"message": {"data": "<base64>"}}`) and ignores extra fields such as `transcript_uri`. QA scores it with its existing pipeline (Gemini through the OpenAI-compatible endpoint) and the call appears in QA's call list.

## 9. Fixtures

- `fixtures/lead_ankit.json`: the demo lead (`Lead`).
- `fixtures/demo_call.json`: the scripted call. Each turn has an `expect` block (stage, ticks, breaches, objection, info, troubleshoot, fields, next_question) used by tests and the eval harness.
- `fixtures/events.jsonl`: a fake server event stream for the agent screen (`?fake=1`), generated by `scripts/make_fake_events.py` from the two files above. Regenerate it after editing them.

## 10. Environment

See `.env.example`. The phone call needs `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_FROM_NUMBER` and `RTA_PUBLIC_WS_URL`. Models are set by env var so they can change without a code change: `STT_MODEL`, `TURN_MODEL`, `ASK_MODEL`. Set `GOOGLE_GENAI_USE_VERTEXAI=true` with `GCP_PROJECT` (and `GCP_LOCATION`, default `global`; deploy default `asia-south1`) to bill Gemini calls to Vertex AI via ADC / `GOOGLE_APPLICATION_CREDENTIALS`, or set `GEMINI_API_KEY` for the Gemini Developer API.
