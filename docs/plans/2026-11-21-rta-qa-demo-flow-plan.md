# RTA → QA Demo Flow Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** After a live call ends, the presenter goes from the RTA wrap-up to the same call scored in QA in one click. Prompts from the turn model arrive in time, and a runbook covers the five-step demo with fallbacks.

**Architecture:** The handoff already works: `wrapup_save` → `POST {QA_URL}/api/rta/score` → 202 → QA scores in about 40 s, and stores the call under `stem = call_id`. Three changes:
- The gateway reports the handoff outcome in `wrapup_saved`.
- The agent screen keeps the call id and shows an **Open in QA** card linking to `{QA_PUBLIC_URL}/calls-new?stem=<call_id>`.
- The turn-model timeouts seen on Cloud Run (42 of 91 turns over 2.5 s) are measured and fixed by configuration.

**Tech Stack:** FastAPI gateway, Next.js web, Cloud Build / Cloud Run, BigQuery (`rta_analytics`), the QA frontend (separate repo, unchanged).

**Spec:** The demo flow agreed on 21 Nov 2026, in five steps:
1. Wrap-up.
2. Impact panel, which fills QA's scoring time.
3. Looker chart.
4. The QA call card: why this score, the C5 breach shown as fatal, agent vs AI.
5. `/quality-new` and `/escalations`, then the "next call" roadmap line.

## Global Constraints

- QA deep link: `https://qa-frontend-ljjdhbqxfq-el.a.run.app/calls-new?stem=<call_id>`. QA uses the RTA `call_id` as its stem.
- The QA public URL reaches the web app only as the build-time `NEXT_PUBLIC_QA_URL`. If it is empty, the card is not shown.
- Contract change, approved by this request: `EvWrapupSaved` gains `qa: "sent" | "not_configured" | "failed" | null`. Update `gateway/schemas.py`, `docs/contracts.md` section 3 and `web/src/lib/contracts.ts` together.
- No new dependencies. No QA repo changes. No real client data. Gemini is billed through Vertex AI on `project-de4116f6-00c3-4102-8ad`.
- Keep live Gemini use small: a measurement uses at most 20 turn-model calls per location, plus one replayed call after deploy.
- Commit by path and push to `main`. Other sessions edit this folder, so build from a clean `HEAD` worktree.

## Review Focus

1. **The presenter clicks Open in QA before scoring finishes** (about 40 s). Expected: the card says "QA scores in about 40 s. Refresh if the call isn't there yet", and QA's stem search shows the call once it is ready. Covered by the card copy (Task 2) and the rehearsal in Task 4.
2. **The QA handoff fails** (QA down, wrong token). Expected: the card says "Not sent to QA" with the reason, never a dead link. Test in Task 1 (`qa == "failed"`) and the card states in Task 2.
3. **QA isn't configured** (`QA_URL` empty, local dev). Expected: `qa == "not_configured"` and no card. Test in Task 1.
4. **A double-clicked Save.** Expected: one handoff and one card; the second `wrapup_saved` repeats the first `qa` value. Test in Task 1.
5. **Turn model still slow after the change.** Expected: rules prompts keep appearing first, and model additions arrive late rather than being lost. Covered by the BigQuery check in Task 3 (timeouts under 5%) and the existing progressive-turn tests.

---

### Task 1: Report the QA handoff outcome

**Files:**
- Modify: `gateway/schemas.py` (`EvWrapupSaved`), `gateway/room.py` (`save`), `docs/contracts.md` section 3 (`wrapup_saved` row)
- Test: `tests/test_limits.py` (save tests live there)

**Interfaces:**
- Produces: `EvWrapupSaved.qa: Literal["sent", "not_configured", "failed"] | None = None`. It is `None` when `ok` is false.
- Mapping from the `save_and_handoff` result:
  - `mode == "gcs"` → `"sent"` (published to Pub/Sub).
  - `qa_status` between 200 and 299 → `"sent"`.
  - `qa_status` outside that range, or `qa_error` present → `"failed"`.
  - No `QA_URL` and no bucket → `"not_configured"`.
- Store the value as `CallRoom.qa_outcome`, so a repeated save returns the same value.

- [ ] **Step 1: Write the failing tests:**
  - `test_saved_event_reports_qa_sent`: fake handoff returns `{"mode": "local", "qa_status": 202}`, so the last `wrapup_saved` has `qa == "sent"`.
  - `test_saved_event_reports_qa_failed`: `{"mode": "local", "qa_error": "ConnectError"}` gives `qa == "failed"`, with `ok` still `True`, because the call was saved locally.
  - `test_saved_event_reports_not_configured`: `{"mode": "local"}` gives `"not_configured"`.
  - `test_double_save_repeats_qa_outcome`: two concurrent saves produce one handoff, and both events carry `qa == "sent"`.
- [ ] **Step 2: Run** `python -m pytest tests/test_limits.py -q`. Expected: FAIL (`qa` is not a field).
- [ ] **Step 3: Implement** the field, the mapping in `room.save`, and the contracts row.
- [ ] **Step 4: Run** `python -m pytest -q`. Expected: all PASS.
- [ ] **Step 5: Commit** `feat(gateway): wrapup_saved reports whether the call reached QA`.

### Task 2: "Open in QA" card on the agent screen

**Files:**
- Create: `web/src/components/QaHandoffCard.tsx`
- Modify: `web/src/lib/contracts.ts` (the `qa` field and its parsing), `web/src/lib/callReducer.ts` (store `savedCallId: string | null` and `qaOutcome`), `web/src/components/PrompterPanel.tsx` (render the card above `ImpactPanel` once the wrap-up is saved), `web/Dockerfile` (`ARG`/`ENV NEXT_PUBLIC_QA_URL`), `deploy/cloudbuild.yaml` (`--build-arg NEXT_PUBLIC_QA_URL=${_NEXT_PUBLIC_QA_URL}`, substitution default `""`), `README.md` (deploy section)

**Interfaces:**
- Consumes: `wrapup_saved.call_id` and `wrapup_saved.qa` (Task 1).
- `QaHandoffCard({ callId, qa }: { callId: string; qa: "sent" | "not_configured" | "failed" | null })` renders:
  - `"sent"` and `NEXT_PUBLIC_QA_URL` set: the heading "Sent to QA ✓", the line "QA scores in about 40 s. Refresh if the call isn't there yet", an **Open in QA** link to `${NEXT_PUBLIC_QA_URL}/calls-new?stem=${encodeURIComponent(callId)}` (`target="_blank" rel="noopener noreferrer"`), and a **Copy call ID** button.
  - `"failed"`: the text "Not sent to QA". No link.
  - `"not_configured"`, `null`, or no QA URL: nothing.

- [ ] **Step 1: Implement** the card, the reducer fields, the parsing and the build-arg plumbing.
- [ ] **Step 2: Typecheck** with `cd web && npx tsc --noEmit`. Expected: no errors.
- [ ] **Step 3: Local check.** Start the gateway and the web app with `NEXT_PUBLIC_QA_URL=https://qa-frontend-ljjdhbqxfq-el.a.run.app` and `QA_URL` empty. Run a short replay, then end the call and save it. Expected: no card, because the outcome is `not_configured`. Then set the gateway's `QA_URL` to a local stub that returns 202, and expect the card with a link ending in `?stem=<the call_id shown in the saved event>`.
- [ ] **Step 4: Commit** `feat(web): Open in QA card after the wrap-up is saved`.

### Task 3: Measure and fix turn-model latency on Cloud Run

**Files:**
- Modify: `scripts/probe_models.py` (add `--repeat N` and `--project`; print p50/p95 ms per model and location), `deploy/deploy.sh` (`TURN_LOCATION`, `TURN_DEADLINE_S` env pass-through), `.env.example`
- No unit test. This task is measurement and configuration; the existing deadline and progressive-turn tests cover behaviour.

**Interfaces:**
- `python scripts/probe_models.py --project project-de4116f6-00c3-4102-8ad --repeat 10 --roles TURN` prints `model | location | n | p50 ms | p95 ms | errors` for `asia-south1` and `global`.

- [ ] **Step 1: Baseline from BigQuery.** Use the turn-latency breakdown query from 20 Nov: `llm_ms` p50 and p95 per speaker over `rta_analytics.run_googleapis_com_stdout`. Record it: p50 was about 2.1–2.3 s, and 42 of 91 turns timed out.
- [ ] **Step 2: Probe both locations** for `TURN_MODEL` with the turn engine's real prompt size: use `build_user_prompt` on fixture turn T12 and `max_output_tokens=384`. Run 10 calls per location. Expected: a table. Pick the location with the lower p95.
- [ ] **Step 3: Configure.**
  - Set `TURN_LOCATION` to the faster location.
  - Set `TURN_DEADLINE_S=4.0`. Rules prompts are already shown before the model answers, so a longer deadline only lets model additions arrive later instead of being dropped.
  - Pass both through `deploy.sh`.
- [ ] **Step 4: Commit** `perf(turn): serve the turn model from the faster location; 4 s deadline`, with the probe table in the message.

### Task 4: Demo runbook, deploy and rehearsal

**Files:**
- Create: `docs/demo-runbook.md`

**Interfaces:**
- The runbook has five steps, each with **screen**, **click**, **say** (one line) and **if it fails**:
  1. Wrap-up.
  2. Impact panel.
  3. Looker chart.
  4. QA call card.
  5. `/quality-new` and `/escalations`, plus the roadmap line.

  It also covers:
  - **Pre-flight list:** headsets on both devices; agent mic allowed and showing "Mic live"; QA tab logged in as TMGR1; Looker chart open; one fresh room per run.
  - **Lines that must be said on the live call**, including the C5 trigger "Claim 100% approve hoga, guarantee hai".
  - **Backup call:** QA link `…/calls-new?stem=20261120-155421-b878b6` (scored, `sale_paid`, C5 breached).
  - **Fallbacks:** half-live replay if live audio fails; the backup call if scoring is slow; `RTA_AUDIO_RELAY=0` or traffic rollback if the deploy regresses.
  - **Not to show:** QA audio. RTA doesn't send the recording, because `GCS_BUCKET` is empty.

- [ ] **Step 1: Write** `docs/demo-runbook.md`.
- [ ] **Step 2: Build and deploy** from a clean `HEAD` worktree with `_NEXT_PUBLIC_GATEWAY_URL=https://rta-gateway-ljjdhbqxfq-el.a.run.app` and `_NEXT_PUBLIC_QA_URL=https://qa-frontend-ljjdhbqxfq-el.a.run.app`. Use the current env: public ingress, `QA_URL`, both `WEB_ORIGINS`, the secrets `qa-rta-token` and `rta-demo-passcode`, `GCP_LOCATION=asia-south1`, and the Task 3 values.
- [ ] **Step 3: Rehearse once, live, with a person on each device.** Pass when all of these hold:
  - (a) "Mic live" shows on the agent screen, and both sides hear each other.
  - (b) The C5 line raises the breach alert.
  - (c) After Save, the card shows "Sent to QA ✓".
  - (d) **Open in QA** shows the scored call within 60 s, with C5 marked fatal.
  - (e) In Cloud Logging, `turn_model_timeout` count for the rehearsal call is under 5% of its turns.
  - (f) After a refresh, `v_prompt_use_rate` in Looker includes the rehearsal's prompts.
- [ ] **Step 4: Note anything that failed** in the runbook's "if it fails" column.
- [ ] **Step 5: Commit** `docs: demo runbook for the RTA → QA flow`.

## Order and effort

| Task | Effort | Parallel? |
|---|---|---|
| 1 Handoff outcome (gateway) | 45 min | With Task 3 |
| 2 Open in QA card (web) | 1h | After Task 1 |
| 3 Turn latency (config) | 1h | With Task 1 |
| 4 Runbook, deploy, rehearsal | 1.5h | Last |
| **Total** | **≈4h** | |

Out of scope for the demo:
- the closed loop from QA gap to live RTA prompt (roadmap line only);
- QA audio, which needs `GCS_BUCKET` plus a Pub/Sub push subscription;
- a scoring-progress indicator in RTA, which needs a cross-origin authenticated QA call.
