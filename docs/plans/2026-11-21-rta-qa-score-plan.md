# RTA + QA score plan (latest code)

Written 21 Nov 2026. This replaces the RTA-only plan of 20 Nov (`2026-11-20-rta-score-plan.md`). It covers both repos as they stand now:
- **RTA:** `main` @ `cc176c7`. Deployed: `b86e23a`.
- **QA:** the buildathon branch `keshav/qa-gemini-cloudrun-89beb6` @ `d31f33a`. It exists **only on this machine**; it is not pushed. Deployed: `5a5ea79`. GitHub `main` is still the 16 Nov AWS/OpenAI version.

Priorities:
- **P0**: before judging. It protects the demo or fixes a claim a judge can check.
- **P1**: build days, ordered by score gained per hour.
- **P2**: goes on the "production path" slide; don't build it now.

## 1. Where we are

### What RTA shipped since 20 Nov

**Plan items done:**
- **Scalability (S):** single instance (S1), call caps and recorder cap (S2), load test (S4, `docs/load-test.md`: 15 calls on about 4% of one core).
- **Architecture (A):** model deadline (A1), rules-first progressive turns (A2), Cloud Build test gate (A5), BigQuery analytics (A6).
- **Security (X):** locked gateway URL (X1), rate and cost limits (X2), tokens off URLs (X3), handoff once (X5), hash-locked dependencies and pinned images with audits in CI (X6), security headers (X7).
- **Google AI (G):** removed overclaims (G1).

**Features added:**
- An explicit KB cache that is really used: 82–95% of Ask prompt tokens come from the cache.
- Verified citation quotes on Ask answers.
- BigQuery views and Looker access.
- A per-model region (turn model in Mumbai).
- The agent mic, two-way call audio, the impact panel, and the Open in QA card.

**Tests:** 141 passing.

### What QA has on the buildathon branch

**What it does well:**
- A mature product: about 20 pages for different roles, a call card with quotes and jumps to turns, disputes, escalations, funnel, and Ask.
- Scoring is on Gemini, through Vertex AI's OpenAI-compatible endpoint.
- `/api/rta/score` works: a call is scored about 40 s after it's sent.
- PII masking before scoring.
- Passwords hashed with Argon2id, with a 5-minute lockout after repeated failures.
- Short-lived media tokens scoped to one call.

**Gaps:**

| Area | Gap |
|---|---|
| Process | The branch is unpushed, so one disk problem loses it. Merging to QA `main` **auto-deploys the AWS EC2 app used by the pilot client** (the QA CLAUDE.md says so). |
| Architecture / scalability | The SQLite database and transcripts sit on Cloud Run's in-memory disk, so **every redeploy or restart wipes scored calls**. One instance with 1 vCPU. The job queue runs in-process (3 scoring jobs at once), so queued jobs are lost on restart. |
| Google AI | Gemini is called only through the OpenAI-compatible API. Uploaded calls are still transcribed by Sarvam. `GCP_LOCATION=global`. No context caching, no ADK, no BigQuery. The deck claims Gemini Transcribe post-call, 4 ADK agents and BigQuery dashboards. |
| Security | `qa-backend` runs as the **default compute service account (Editor on the project)**. `/api/rta/score` also accepts its token as `?token=`, so it can land in request logs. All demo users share one password. The role-detection model call still receives unmasked text (QA's own security review found this). |

### Scores now (1–10)

| Criterion | Weight | RTA | QA | Combined | Weighted |
|---|---|---|---|---|---|
| Functional product | 30% | 8 | 8.5 | 8.5 | 2.55 |
| Architecture and engineering | 20% | 8.5 | 6.5 | 7.5 | 1.50 |
| Google AI depth | 20% | 7.5 | 5 | 6.5 | 1.30 |
| Problem–solution fit | 15% | 8.5 | 8.5 | 8.5 | 1.28 |
| UX and accessibility | 10% | 7.5 | 7.5 | 7.5 | 0.75 |
| Innovation | 5% | 6.5 | 7 | 7 | 0.35 |
| **Total** | | | | | **≈7.7** |

Target after P0: about **8.2**. After P1: about **8.7**.

---

## 2. P0: before judging

| # | Repo | Item | Why | How | Effort |
|---|---|---|---|---|---|
| 1 | QA | **Push the buildathon branch and open a PR. Don't merge.** | One disk failure loses the whole QA Gemini integration, and judges looking at GitHub see AWS and OpenAI. | `git push -u origin keshav/qa-gemini-cloudrun-89beb6`, then open a PR to `main` with a "do not merge: main auto-deploys EC2" note. Point judges at the branch. | 10 min |
| 2 | RTA | **Deploy `HEAD`, then measure the turn model** | The live gateway is 4 commits behind: no Open in QA card, no security headers, and the 4 s deadline isn't live. 42 of 91 turns timed out yesterday. | Build from a clean `HEAD` with `_NEXT_PUBLIC_QA_URL`. After one replayed call, check `turn_model_timeout` in Cloud Logging and `v_turn_latency`. Target: under 5% timeouts. | 45 min |
| 3 | QA | **Don't lose data on demo day** | Any QA redeploy or restart wipes the RTA-scored calls and the backup call. | Freeze QA deploys after rehearsal. Add the backup call to `scripts/dev/seed_suraksha_demo.py`, so a restart brings it back already scored. Note "Cloud SQL" on the production-path slide. | 1h |
| 4 | QA | **Least-privilege service account** | The default compute account has Editor on the project. | Create `qa-backend@` with only `aiplatform.user`, `secretmanager.secretAccessor` (3 secrets) and `logging.logWriter`, and redeploy with `--service-account`. | 30 min |
| 5 | QA | **Header-only RTA token** | A token in the query string ends up in Cloud Run request logs. | Accept `?token=` only when `QA_RTA_ALLOW_QUERY_TOKEN=1`, which is needed only for Pub/Sub push. RTA sends the header. Add a test. | 30 min |
| 6 | QA | **Run Gemini from Mumbai where it's served** | Same Mumbai claim as RTA. | Run `scripts/probe_models.py` from the RTA repo with the QA models. Set `GCP_LOCATION=asia-south1` for the models that pass, with a per-model fallback (same pattern as RTA). | 45 min |
| 7 | RTA | **PII masking before handoff** | DPDP story. Raw card, Aadhaar, phone and OTP numbers currently leave RTA. | `gateway/masking.py`: mask the transcript before `save_and_handoff`, and stop logging Ask question text. Property tests. | 1.5h |
| 8 | Both | **Claims sheet and deck fixes** | Judges check claims against code. | `docs/google-ai.md` in RTA, plus a QA section: each claim → `file:line` → how it was verified. Deck: remove Gemma; mark ADK and Gemini post-call transcription as "next" unless P1 ships them; say "Gemini via Vertex AI" for QA. | 45 min |
| 9 | Both | **Demo runbook and rehearsal** | A practised demo is the highest-weighted outcome. | `docs/demo-runbook.md` (demo-flow plan Task 4): 5 steps, a pre-flight checklist, the line that triggers the C5 breach, the backup call link, and fallbacks. One live rehearsal on two devices with headsets. | 1.5h |

P0 total: about 7h, split across two people (RTA lane: 2, 7, 9; QA lane: 1, 3, 4, 5, 6; both: 8).

---

## 3. P1: build days (most score per hour first)

### Google AI depth: lifts QA from 5 to about 7.5, and the combined score from 6.5 to about 8

| # | Repo | Item | How | Effort |
|---|---|---|---|---|
| G-1 | QA | **One ADK agent** (makes the deck's post-call-agents claim partly true) | A trainer/coach agent built with `google-adk` on Vertex Gemini. It gets read-only tools over a scored call (lost parameters, quotes, compliance, the KB) and returns an escalation and module suggestion as a schema-validated object. It runs after scoring, has a 20 s timeout, and is shown on the call card. Check the ADK API in context7 first, and pin the version. | 4h |
| G-2 | QA | **Scores to BigQuery and a client-vs-BPO Looker view** | Log one `call_scored` line per call: per-parameter pass/fail, compliance flags, disposition, agent, team, and no transcript. Reuse RTA's log-sink pattern (`deploy/setup_analytics.sh`). Views: compliance by team, conversion by lead source, and AI vs agent disposition. | 2h |
| G-3 | QA | **Prompt caching on scoring** | Put the rubric and KB first in the prompt as a fixed prefix, ahead of the transcript. Log `cached_tokens` from the usage data and show it in the same BigQuery view as RTA. Measure first: keep it only if cached tokens are above 0. | 1.5h |
| G-4 | QA | **Gemini transcription for uploaded calls** (behind a flag) | `STT_BACKEND=gemini|sarvam`: Gemini with speaker labels and timestamps through structured output. Compare 5 synthetic calls against Sarvam before the deck claims it. | 4h |

### Innovation and problem fit: the closed loop

| # | Repo | Item | How | Effort |
|---|---|---|---|---|
| L-1 | Both | **QA gaps become live RTA prompts** | QA: `GET /api/rta/learned-prompts?client_id=` returns the top recurring knowledge gaps from the FAQ/gap scan (id, triggers, title, body). It is token-gated, like `/api/rta/score`. RTA: at room start, load those into `campaign.learned_prompts`, fire them through the rules path, and show a "Learned from QA" badge. Demo: a gap on call 1 appears as a prompt on call 2. | 3h |

### Architecture and scalability

| # | Repo | Item | How | Effort |
|---|---|---|---|---|
| S-1 | QA | **Durable demo data** | Move transcripts and score JSON to a Cloud Storage bucket. The cache layer already abstracts S3, so add a GCS backend. Keep SQLite as a cache that is rebuilt from the bucket at boot. | 3h |
| S-2 | QA | **Load test for scoring** | Send 10 RTA payloads at once. Measure queue wait and scoring time with 3 scoring jobs at once on 1 vCPU, and record it in `docs/load-test.md` (same format as RTA). | 1h |
| S-3 | RTA | **Recording handoff with audio** | Set `GCS_BUCKET`, create the Pub/Sub topic and a push subscription to QA (unwrapped payloads, header token). QA then has audio for RTA calls. | 2h |

### Security

| # | Repo | Item | How | Effort |
|---|---|---|---|---|
| X-1 | QA | Mask before role detection | Run `mask_pii` before `roles._llm_detect_agent` (the gap from QA's own review). Add a test. | 1h |
| X-2 | QA | Supply-chain checks on the Cloud Run path | `uv sync --frozen`, base images pinned by digest, `pip-audit` and `npm audit` in a Cloud Build test step (copy RTA's `deploy/cloudbuild.yaml`). | 1.5h |
| X-3 | QA | Demo users | A different random password per demo user, printed once and stored in Secret Manager. | 30 min |
| X-4 | RTA | Passcode handling (X8) | Use 16+ random characters, rotate after the event, and document it in the README. | 15 min |

### UX and accessibility

| # | Repo | Item | How | Effort |
|---|---|---|---|---|
| U-1 | RTA | Accessibility pass | The wrap-up consent checkboxes have no label (they read as "on"), mark Hindi text `lang="hi"`, support reduced motion, check contrast. Record Lighthouse before and after in `docs/a11y.md`. | 2h |
| U-2 | QA | Call card pass | The same checks on `CallCardNew` and `/calls-new`, plus keyboard access to the jump-to-turn buttons. | 1.5h |
| U-3 | RTA | A second-language call and a breach call (F4) | TTS fixtures, so the multilingual claim and the C5 alert can be replayed without a live speaker. | 3h |

---

## 4. P2: production-path slide

- **RTA:** one instance owns each room. Events fan out through Redis (Memorystore), and room metadata lives in Firestore. The dialer sends both channels on one connection.
- **QA:** Cloud SQL (Postgres) instead of SQLite. Cloud Tasks instead of the in-process queue (durable, with retries, scales out). Scoring workers become their own Cloud Run job.
- **Both:** Cloud Armor rate rules, IAP in front of internal pages, encryption keys per client (CMEK), and a data retention policy (DPDP).
- **Google AI:** Vertex AI RAG Engine for large policy documents. Evaluate Gemma 4 for lower-cost scoring (`feat/gemma-small-context-scoring` has the groundwork).

## 5. Decisions needed

1. **QA push policy.** The QA repo says never push directly to `main`, and merging to `main` deploys AWS EC2 for the pilot client. Should the buildathon branch be pushed and opened as a PR without merging (recommended), or should the EC2 auto-deploy be split from Cloud Run first?
2. **ADK placement.** Build it in QA (recommended: it matches the deck's post-call agents) or as RTA's post-call coach (Google AI plan Task 6)?
3. **Gemini transcription (G-4).** Build it, or change the deck to "Sarvam today, Gemini under evaluation"?
