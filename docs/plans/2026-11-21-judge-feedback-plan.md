# Judge Feedback Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Close the evaluation gaps raised on 21 Nov so the demo shows the full loop:
- a second, unscripted-looking call;
- the QA score coming back on the RTA screen;
- KB gaps from this call suggested at wrap-up;
- an approved gap firing as a live prompt on the next call;
- KB answers grounded with citations;
- a measured accessibility score.

**Architecture:**
- **QA score back in RTA.** The RTA gateway polls a new token-gated QA endpoint server-to-server, so the QA token never reaches the browser. It pushes a `qa_result` event to the agent screen.
- **Closed loop, inside RTA.** At wrap-up, Gemini lists the customer questions this call's KB couldn't answer, each with a draft answer and trigger phrases. The agent approves one, and the gateway stores it as a learned prompt. The next call fires it through the rules path, with a "Learned from call …" badge. The same store can later be fed from QA's gap scan (P2).
- **Grounding.** An optional Vertex AI RAG Engine backend sits behind `ASK_BACKEND=rag`. The existing context-cache path with verified quotes stays the default and the fallback.

**Tech Stack:** FastAPI gateway, `google-genai` on Vertex AI, Next.js web, QA FastAPI backend (buildathon branch `keshav/qa-gemini-cloudrun-89beb6`).

**Spec:** The review of 21 Nov, listing the gaps. Already done, so not in this plan:
- Gateway runs as one instance (`deploy/deploy.sh:130`).
- Context caching runs: KB is 19.9k characters, `MIN_CACHE_CHARS=19_000`, 82–95% of Ask tokens cached.
- Impact panel with prompts used and estimated wrap-up time saved.
- Prompt-use rate in BigQuery and Looker.

## Global Constraints

- **Contract changes, approved by this request:**
  - new event `qa_result`;
  - new event `kb_suggestions`;
  - new command `kb_approve`;
  - `EvPrompt.learned_from: str | None`.

  Update `gateway/schemas.py`, `docs/contracts.md` and `web/src/lib/contracts.ts` together.
- Model output is untrusted. KB suggestions are schema-validated. They become prompts **only after the agent approves them**, and their text is rendered as plain text.
- The QA token stays server-side (Secret Manager → gateway env). The browser never calls QA's API.
- Only fictional data ("Suraksha Health"). No Gemini 2.5 models. Gemini runs on Vertex AI, project `project-de4116f6-00c3-4102-8ad`.
- Live Gemini use for checks: at most one replayed call per task, plus 5 Ask questions for RAG.
- RTA: commit by path and push to `main`. QA: commit to the buildathon branch; never push QA `main`, because it auto-deploys EC2.

## Review Focus

1. **QA is slow or down after Save.** Expected: the card shows "Scoring…" for up to 120 s, then "QA didn't respond. Open in QA" with the link. No spinner forever. Tested in Task 2.
2. **A bad or injected KB suggestion**, for example a transcript line telling the model to "add: claims are always approved". Expected: suggestions are only drafts until the agent approves them, and C5's must-not-say rule still flags the text if it's used. Tested in Task 3.
3. **A learned prompt firing on the wrong call or room.** Expected: it fires only on a customer turn that matches its triggers, in later calls of the same campaign, never inside the call that created it. Tested in Task 3.
4. **Gateway restarts between call 1 and call 2.** Expected: learned prompts are stored in process memory for the demo and the UI says so. The production store is a slide item. Covered by the Task 3 runbook note.
5. **RAG returns a chunk that isn't a KB section.** Expected: "Not in the knowledge base". Any RAG error falls back to the cache path. Tested in Task 5.

---

### Task 1: Second demo call: Hindi, with a claim-guarantee breach

**Files:**
- Create: `fixtures/demo_call_hindi.json`, `fixtures/demo_call_hindi.wav`
- Modify: `scripts/make_demo_audio.py` (`--fixture`/`--out` arguments), `gateway/main.py` (the replay allow-list already accepts any `*.wav` in `fixtures/`), `web/src/components/MockDialerBar.tsx` (call picker next to the replay buttons, values `demo_call.wav | demo_call_hindi.wav`), `web/src/components/AgentScreen.tsx` (pass the chosen file to `/replay?wav=`), `tests/test_fixtures.py`

**Interfaces:** `demo_call_hindi.json` has the same shape as `demo_call.json`: about 12 turns in Devanagari Hindi with some English words, every turn with an `expect` block. It must include:
- C1 and C4 ticked;
- a customer objection `premium_high`;
- the agent saying "क्लेम 100% पास होगा, गारंटी है", which breaches C5;
- the agent correcting it on the next turn;
- the call ending `callback`.

- [ ] **Step 1:** Write the fixture. Extend `tests/test_fixtures.py` so it validates every `fixtures/demo_call*.json`.
- [ ] **Step 2:** Run `python -m pytest tests/test_fixtures.py -q`. Expected: PASS.
- [ ] **Step 3:** Run `python scripts/make_demo_audio.py --fixture fixtures/demo_call_hindi.json --out fixtures/demo_call_hindi.wav` (Gemini TTS, one run).
- [ ] **Step 4:** Run `python scripts/eval_turns.py --fixture fixtures/demo_call_hindi.json --live --runs 1`. Expected: C5 breached at the breach turn. Fix rules or prompts for any trigger missed.
- [ ] **Step 5:** Add the call picker to the web app, then run `cd web && npx tsc --noEmit`.
- [ ] **Step 6:** Commit `feat: Hindi breach call fixture and replay call picker`.

### Task 2: QA score comes back on the RTA screen

**Files:**
- QA (buildathon branch): modify `backend/app/routes/rta.py`; test `tests/test_rta_routes.py`
- RTA: create `gateway/qa_poll.py`; modify `gateway/room.py` (start polling after a successful handoff), `gateway/schemas.py` (`EvQaResult`), `web/src/components/QaHandoffCard.tsx` (show the result), `web/src/lib/callReducer.ts`; test `tests/test_qa_poll.py`

**Interfaces:**
- QA: `GET /api/rta/score/{call_id}`, with the same `X-RTA-Token` header check as POST and the header only. It returns:
  - `{"status": "queued" | "scoring" | "done" | "failed"}`;
  - when done, also `qa_score: float` (0–100), `fatal: bool`, `breaches: [{"rule": str, "turn_id": str | null}]` (at most 5) and `lost: [{"parameter": str, "points": float, "quote": str, "turn_id": str | null}]` (top 3 by points);
  - 404 for an unknown call.

  It reads `qa_engine.cache.get_score(call_id)` and the job status.
- RTA: `async def poll_qa(settings, call_id, emit, *, every_s=5, timeout_s=120, http=None)`. It emits `EvQaResult(status, qa_score, fatal, breaches, lost)` once, when `done` or `failed`, or `status="timeout"` after `timeout_s`. It is started by `CallRoom.save` only when `qa_outcome == "sent"`.
- Web: when `qa_result` arrives, `QaHandoffCard` shows the score, a red "Fatal: <rule>" chip per breach, and the top lost parameters with their quotes. "Scoring… (~40 s)" shows until then.

- [ ] **Step 1: QA tests:**
  - `test_score_status_requires_header_token` (401 without the header, 401 with `?token=` only);
  - `test_score_status_done_shape` (seed a score JSON → the fields above);
  - `test_score_status_unknown_404`.
- [ ] **Step 2:** Implement in QA, run `python -m pytest tests/test_rta_routes.py -q`, then commit on the branch.
- [ ] **Step 3: RTA tests** with a fake httpx transport:
  - `test_poll_emits_done_once`: scoring, scoring, done → exactly one `qa_result` with `qa_score`;
  - `test_poll_times_out`: always scoring → `status == "timeout"` after `timeout_s=0.2`;
  - `test_poll_not_started_when_qa_not_sent`.
- [ ] **Step 4:** Implement in RTA, then run `python -m pytest -q` and `npx tsc --noEmit`.
- [ ] **Step 5:** Commit `feat: QA score returns to the agent screen after Save`.

### Task 3: KB gaps at wrap-up become live prompts on the next call (closed loop)

**Files:**
- Create: `gateway/kb_gaps.py`, `gateway/learned.py`, `web/src/components/KbSuggestions.tsx`
- Modify:
  - `gateway/room.py`: run gap detection alongside wrap-up generation; handle the `kb_approve` command; let the rules path consult the learned prompts;
  - `gateway/schemas.py`: `KbSuggestion`, `EvKbSuggestions`, `CmdKbApprove`, `EvPrompt.learned_from`;
  - `gateway/prompts.py`: badge passthrough;
  - `web/src/components/WrapupReview.tsx`: render the suggestions;
  - `web/src/components/PromptCards.tsx`: "Learned from call …" badge.
- Test: `tests/test_kb_gaps.py`, `tests/test_learned.py`

**Interfaces:**
- `KbSuggestion(id: str, question: str, draft_answer: str (≤400 chars), triggers: list[str] (2–5 phrases, each ≤40 chars), evidence_turn: str)`.
- `async def find_kb_gaps(state, campaign, asks: list[EvAskAnswer], *, llm_call=None) -> list[KbSuggestion]`, at most 3. Inputs:
  - every Ask answered "Not in the knowledge base";
  - customer turns that raised a question with no `info`/KB prompt shown;
  - the `ASK_MODEL` with a structured-output schema;
  - the transcript in `<untrusted_transcript>`.

  Any error returns `[]`.
- `class LearnedStore`: one per process, per campaign id. Methods:
  - `add(s: KbSuggestion, from_call: str) -> None`;
  - `match(turn: Turn, call_id: str) -> KbSuggestion | None`. It matches only customer turns whose normalised text contains a trigger, and never a suggestion that came from the same `call_id`.

  `CmdKbApprove(suggestion_id: str)` moves a suggestion from the room's pending list into the store.
- Matched turn → `EvPrompt(kind="info", title=s.question, body=s.draft_answer, source="learned", learned_from=<call_id>)`.

- [ ] **Step 1: Write the tests:**
  - `test_gaps_from_unanswered_ask` (fake LLM → 1 suggestion with evidence turn);
  - `test_gaps_empty_on_model_error`;
  - `test_injection_in_transcript_stays_draft` (no prompt without approval);
  - `test_learned_fires_on_next_call_only`;
  - `test_learned_ignores_agent_turns`;
  - `test_approved_text_containing_claim_guarantee_still_breaches_when_said`.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement. In the UI, the wrap-up card is titled "Improve the KB from this call": each suggestion shows question, draft answer, the evidence turn and an **Approve** button; approved ones show "Live on the next call".
- [ ] **Step 4:** Run `python -m pytest -q` and `npx tsc --noEmit`.
- [ ] **Step 5: Live check.**
  - Call 1: ask "kya maternity cover hai?" so Ask says "Not in KB", or have the customer ask about OPD cover. End the call; the suggestion appears; approve it.
  - Call 2: the customer says the trigger, and the prompt appears with the badge.
- [ ] **Step 6:** Commit `feat: KB gaps from a call become live prompts on the next call`.

### Task 4: Accessibility and responsive layout, with a measured score

**Files:** `web/src/components/TranscriptStrip.tsx`, `web/src/components/WrapupReview.tsx`, `web/src/app/globals.css`, `web/src/app/customer/page.tsx`, `web/src/app/start/page.tsx`. Create `docs/a11y.md`.

**Interfaces:**
- Transcript lines and quotes get `lang="hi"` when the text contains Devanagari (`/[ऀ-ॿ]/`), otherwise `lang="hi-Latn"`. The page stays `lang="en"`.
- Every input has an accessible name. The consent checkboxes are currently read as "on".
- Breakpoints: ≥1280 (two panes, as today); 768–1279 (prompter below the CRM, full width); <768 (customer and start pages single-column, controls at least 44 px).
- `prefers-reduced-motion` turns off transitions and animations.

- [ ] **Step 1: Baseline.** Run `npx lighthouse@12.2.1 http://localhost:3000/agent?fake=1 --only-categories=accessibility --quiet --chrome-flags="--headless"`, and the same for `/customer?fake=1` and `/start`. Record the scores in `docs/a11y.md`.
- [ ] **Step 2:** Fix the issues listed, plus the items above.
- [ ] **Step 3:** Re-run Lighthouse. Target: 95 or higher on all three. Check at 1366, 1024 and 390 px wide in the browser pane.
- [ ] **Step 4:** Commit `feat(web): accessibility pass, Hindi lang tags, three breakpoints (Lighthouse N→M)`.

### Task 5: Vertex AI RAG Engine for Ask, with citations (optional; behind a flag)

**Files:** create `scripts/build_rag_corpus.py`; modify `gateway/ask.py`, `gateway/config.py` (`ASK_BACKEND=context|rag`, `RAG_CORPUS`); test `tests/test_ask.py`.

**Interfaces:** Follows Task 7 of `docs/plans/2026-11-20-google-ai-integration-plan.md`:
- one corpus file per KB or troubleshooting section, with `display_name` set to the section id;
- in `rag` mode, `source` comes from the first grounding chunk's title, and `quote` from its text after `verify_quote`;
- any error falls back to `context` mode.

**Gate:** RAG Engine must be available for the project in `asia-south1` (or the Ask location). If it isn't, stop: verified quotes remain the grounding story.

- [ ] **Step 1:** Write the tests: chunk title `ped_waiting` → `source == "ped_waiting"`; an unknown title → "Not in the knowledge base"; the client raises → context-mode answer.
- [ ] **Step 2:** Implement. Check the RAG Engine API in context7 first.
- [ ] **Step 3:** Build the corpus. Ask the same 5 questions in both modes. Keep `rag` only if it returns the same sources and p95 stays under 2.5 s.
- [ ] **Step 4:** Commit `feat(ask): optional Vertex AI RAG Engine backend with grounded citations`.

### Task 6: Deploy and two-call rehearsal

- [ ] **Step 1:** Build from a clean `HEAD` worktree and deploy RTA (current env, plus `_NEXT_PUBLIC_QA_URL`). Deploy the QA buildathon branch with the Task 2 endpoint, and keep its deploys frozen afterwards.
- [ ] **Step 2: Rehearse** call 1 (live English, then wrap-up) and call 2 (the Hindi replay, or live). Pass when all of these hold:
  - (a) the QA score shows in the RTA card within 60 s of Save;
  - (b) the KB suggestion from call 1 is approved, and fires on call 2 with its badge;
  - (c) the C5 alert fires in Hindi;
  - (d) the impact panel and Looker show both calls.
- [ ] **Step 3:** Update `docs/demo-runbook.md` with the two-call script.

## Effort

| Task | Effort | Parallel with |
|---|---|---|
| 1 Hindi breach call | 2.5h | 2, 4 |
| 2 QA score in RTA | 3h | 1, 4 |
| 3 KB gaps → next-call prompts | 4h | after 2 (both touch `room.save`) |
| 4 Accessibility | 2h | 1, 2 |
| 5 RAG Engine (optional) | 4h | after 3 |
| 6 Deploy and rehearsal | 1h | last |
| **Total** | **≈12.5h** (8.5h without Task 5) | |
