# Google AI Integration Fixes — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Lift the Google AI integration score from 6.5 to about 8 by making every Google AI claim on the deck true in code and visible in the demo.

**Architecture:** Fix the overclaims first (region, context caching), then add three real integrations: Cloud Logging → BigQuery analytics via a log sink (no new runtime code path), verified citations on Ask (and an optional Vertex AI RAG Engine backend), and one ADK agent that coaches the agent after the call from the handoff payload. A claims sheet (`docs/google-ai.md`) becomes the source of truth for the deck.

**Tech Stack:** Python 3.12, FastAPI, `google-genai`, `google-adk` (new), Cloud Logging sinks, BigQuery, Looker Studio, Vertex AI RAG Engine (optional), Next.js (web, Lane B).

**Spec:** The Google AI review (score 6.5: gaps = cache never runs, ADK/BigQuery/Gemma not in code, `GCP_LOCATION=global` vs "data in Mumbai") and section 5 of `docs/plans/2026-11-20-rta-score-plan.md` (G1–G5).

## Global Constraints

- Never use Gemini 2.5 models. Models come only from `STT_MODEL`, `TURN_MODEL`, `ASK_MODEL`.
- No real client names, rubrics or data. All KB wording is for the fictional insurer "Suraksha Health".
- Secrets only from Secret Manager or `.env`; nothing secret reaches the browser.
- Transcript and question text are untrusted model input. Model output is schema-validated and never triggers an action.
- `gateway/schemas.py` and `docs/contracts.md` change only with the user's approval, and always together. Tasks 4 and 6 need that approval before they start.
- `web/` is Lane B. Web steps in Tasks 4 and 6 are small and listed separately so Lane B can take them.
- Cloud region is `asia-south1` for everything that runs or stores data.
- The branch has unrelated uncommitted work. Each commit stages only that task's files by path.

## Review Focus

1. **Ask cache expires or is deleted mid-demo** (TTL 7200 s, instance lives longer): the question that hits the dead cache must still be answered, by retrying once without the cache. Test in Task 2.
2. **Model returns a paraphrased or reformatted quote**: whitespace and case differences still verify; a paraphrase is dropped (answer kept, no quote shown). Test in Task 4.
3. **A model isn't served in `asia-south1`**: that one model falls back to its own location env var, and the others stay in Mumbai. Test in Task 1.
4. **PII reaching BigQuery**: no analytics log line carries transcript text or the Ask question. Test in Task 3.
5. **Coach agent on an empty or very short call, or a slow model**: no crash, no event, finishes within a 20 s timeout. Test in Task 6.

## Order and cut line

| Order | Task | Fixes | Effort | When |
|---|---|---|---|---|
| 1 | Region probe + per-model location | Mumbai claim | 1h | Today |
| 2 | KB policy wording so the cache runs | Caching claim | 1.5h | Today |
| 3 | BigQuery analytics via log sink | BigQuery claim | 2h | Today |
| 4 | Verified citations on Ask | Grounding (light) | 1.5h | Today if approved |
| 5 | Claims sheet + deck fixes | All overclaims, Gemma | 0.5h | Today, last |
| 6 | ADK post-call coach agent | ADK claim | 4h | Build day; else drop ADK from deck |
| 7 | Vertex AI RAG Engine backend (flagged) | Grounding (full) | 4h | Only if 1–6 are done |

If time runs out, Task 5 still runs and removes whatever was not built.

---

### Task 1: Region probe and per-model location

**Files:**
- Create: `scripts/probe_models.py`
- Modify: `gateway/config.py:79-80` (add `stt_location`, `ask_location`), `gateway/stt.py` and `gateway/ask.py` (pass the location), `deploy/deploy.sh:31,80`, `.env.example:5`, `docs/contracts.md:117`
- Test: `tests/test_gateway.py`

**Interfaces:**
- Produces: `Settings.stt_location: str`, `Settings.ask_location: str` (alongside existing `turn_location`). Env vars `STT_LOCATION`, `ASK_LOCATION`, each defaulting to `GCP_LOCATION`.
- `llm.client(location)` is already location-keyed; Ask and its context cache must use the same `ask_location`.

- [ ] **Step 1: Write `scripts/probe_models.py`.** For each of `STT_MODEL`, `TURN_MODEL`, `ASK_MODEL` and each location in `["asia-south1", "global"]`: generate models get one `generate_content` call with `max_output_tokens=8`; the Live model gets `client.aio.live.connect(...)` opened and closed. Print a table `model | location | ok | ms | error`. Exit 0 always (it's a report).
- [ ] **Step 2: Run it against the real project.** Run: `python scripts/probe_models.py`. Record the table in the commit message and in Task 5's claims sheet.
- [ ] **Step 3: Write failing tests.**

```python
def test_locations_default_to_gcp_location(monkeypatch):
    # GOOGLE_GENAI_USE_VERTEXAI=true, GCP_LOCATION=asia-south1, no STT/ASK/TURN_LOCATION
    s = get_settings()
    assert (s.stt_location, s.ask_location, s.turn_location) == ("asia-south1",) * 3

def test_one_model_can_fall_back_to_global(monkeypatch):
    # GCP_LOCATION=asia-south1, STT_LOCATION=global
    s = get_settings()
    assert s.stt_location == "global" and s.ask_location == "asia-south1"
```

- [ ] **Step 4: Run them; expect FAIL** (`AttributeError: stt_location`). Run: `python -m pytest tests/test_gateway.py -k location -q`
- [ ] **Step 5: Implement.** Add the two fields to `Settings` and `get_settings()`. Keep the existing `turn_location` rule. Use `ask_location` in `AskService` for both `caches.create` (via `llm.client(location)`) and `generate_json(location=...)`; use `stt_location` where `stt.py` builds its client.
- [ ] **Step 6: Set defaults from the probe.** In `deploy.sh` and `.env.example` set `GCP_LOCATION=asia-south1`, and set `STT_LOCATION=global` / `ASK_LOCATION=global` only for models the probe showed as not served in `asia-south1`. Pass the new vars in `GATEWAY_ENV_VARS`. Update `docs/contracts.md:117`.
- [ ] **Step 7: Run the full suite; expect PASS.** Run: `python -m pytest -q`
- [ ] **Step 8: Commit** `feat(gateway): serve Gemini from asia-south1 with per-model location fallback`.

### Task 2: Policy wording in the KB so the context cache actually runs

**Files:**
- Modify: `campaign/suraksha_health.yaml` (`kb:` section, after `tax_80d`), `gateway/ask.py:49-70,73-89`, `gateway/llm.py:30-59`, `tests/test_campaign.py` (id list)
- Test: `tests/test_ask.py` (new)

**Interfaces:**
- Produces: `gateway.ask.MIN_CACHE_CHARS = 16_000` (replaces the bare `12000`; ≈4k tokens). `llm.generate_json` logs `llm_usage` with `model`, `prompt_tokens`, `cached_tokens`, `output_tokens`, `thoughts_tokens` read from `resp.usage_metadata` (missing values → 0).

- [ ] **Step 1: Write failing tests in `tests/test_ask.py`.**

```python
def test_shipped_kb_is_large_enough_to_cache():
    svc = AskService(CAMPAIGN, "m")
    assert len(svc.system) >= MIN_CACHE_CHARS

async def test_ask_passes_cache_name_when_kb_is_large(monkeypatch):
    # fake llm.client(...).aio.caches.create returns obj with .name="cachedContents/1";
    # monkeypatch llm.generate_json with a recorder BEFORE constructing AskService(CAMPAIGN, "m")
    ans = await svc.answer("free look kitne din?")
    assert recorded["cached_content"] == "cachedContents/1"
    assert ans.source == "free_look"

async def test_expired_cache_retries_once_without_cache(monkeypatch):
    # first generate_json call raises Exception("cached content not found"), second returns a valid answer
    ans = await svc.answer("free look kitne din?")
    assert ans.source == "free_look"
    assert [c["cached_content"] for c in calls] == ["cachedContents/1", None]

async def test_generate_json_logs_usage(monkeypatch, capsys):
    # fake client response: text='{"a":1}', usage_metadata(prompt_token_count=5000, cached_content_token_count=4200, ...)
    await llm.generate_json("m", "sys", "u", {"type": "object"})
    rec = last_json_log(capsys, "llm_usage")
    assert rec["cached_tokens"] == 4200 and rec["prompt_tokens"] == 5000
```

- [ ] **Step 2: Run; expect FAIL** (`ImportError: MIN_CACHE_CHARS`, then the KB size assertion). Run: `python -m pytest tests/test_ask.py -q`
- [ ] **Step 3: Add 10 policy-wording KB sections** (each `id/title/text`, 900–1,300 characters, plain policy language, fictional, consistent with the existing sections' numbers): `room_rent`, `sum_insured_restore`, `cashless_network`, `day_care`, `maternity`, `co_pay_seniors`, `exclusions`, `portability`, `renewal_grace`, `ambulance_domiciliary`. Add the ids to `tests/test_campaign.py`.
- [ ] **Step 4: Implement in `ask.py`:** `MIN_CACHE_CHARS` constant; on an exception whose text contains "cache" while a cache name was used, clear the cache name and retry the same call once with `cached_content=None` before falling back to "Not in the knowledge base". In `llm.py`, log `llm_usage` after every call.
- [ ] **Step 5: Run the full suite and the stub eval; expect PASS.** Run: `python -m pytest -q`
- [ ] **Step 6: Live check.** Run the gateway with Vertex creds, ask two questions, and confirm logs show `ask_cache_created` once and `llm_usage` with `cached_tokens > 0` on the second Ask. If `ask_cache_unavailable` says the minimum is higher, raise `MIN_CACHE_CHARS` to match and add sections; do not ship a cache claim without a non-zero `cached_tokens` line.
- [ ] **Step 7: Commit** `feat(ask): load policy wording into the KB so explicit context caching runs; log token usage`.

### Task 3: BigQuery analytics through a Cloud Logging sink

**Files:**
- Modify: `gateway/room.py:71-90` (`emit`), `gateway/room.py:257-270` (`_log_command`), `gateway/room.py:237` (`_ask`)
- Create: `deploy/setup_analytics.sh`, `deploy/bq_views.sql`
- Test: `tests/test_gateway.py`

**Interfaces:**
- Produces these log lines (all with `call_id`, `t_ms`, `replay: bool` from `self.replay_active`), and only these are sunk to BigQuery: `prompt_shown`, `command`, `checklist_change` (new: `item_id`, `status` in `done|breached`, `evidence_turn`), `ask_answered` (new: `source`, `in_kb: bool`, `latency_ms`, `question_chars`), `turn_latency`, `llm_usage`.
- `command` for `ask` logs `question_chars` instead of `question`.

- [ ] **Step 1: Write failing tests.**

```python
async def test_checklist_change_is_logged(capsys):
    # emit an EvChecklist that marks C1 done
    assert last_json_log(capsys, "checklist_change")["status"] == "done"

async def test_analytics_logs_carry_no_question_or_transcript(capsys):
    # run an ask command with question "my phone is 9876543210" and one transcript final
    lines = analytics_lines(capsys)  # message in the six sunk names
    assert lines and not any("9876543210" in json.dumps(l) for l in lines)
    assert not any("text" in l or "question" in l for l in lines)
```

- [ ] **Step 2: Run; expect FAIL.** Run: `python -m pytest tests/test_gateway.py -k "checklist_change or analytics" -q`
- [ ] **Step 3: Implement** the log changes above. In `emit`, log one `checklist_change` per item in an `EvChecklist` whose status is `done` or `breached`. In `_ask`, time the call and log `ask_answered`.
- [ ] **Step 4: Run the full suite; expect PASS.** Run: `python -m pytest -q`
- [ ] **Step 5: Write `deploy/setup_analytics.sh`** (idempotent, `set -euo pipefail`, `PROJECT_ID`/`REGION` like `deploy.sh`): `bq mk --location=asia-south1 rta_analytics`; `gcloud logging sinks create rta-analytics bigquery.googleapis.com/projects/$PROJECT_ID/datasets/rta_analytics --use-partitioned-tables` with filter `resource.type="cloud_run_revision" AND resource.labels.service_name="rta-gateway" AND jsonPayload.message=("prompt_shown" OR "command" OR "checklist_change" OR "ask_answered" OR "turn_latency" OR "llm_usage")`; grant the sink's writer identity `roles/bigquery.dataEditor` on the dataset only; then `bq query < deploy/bq_views.sql`.
- [ ] **Step 6: Write `deploy/bq_views.sql`** over the sink table `run_googleapis_com_stdout`, excluding `replay = true` by default: `v_prompt_use_rate` (by `kind`: shown, used, dismissed, wrong, used %), `v_breaches_per_100_calls`, `v_turn_latency` (p50/p95 `total_ms` by day), `v_cache_savings` (sum `cached_tokens` / sum `prompt_tokens`).
- [ ] **Step 7: Deploy, run two calls, check rows.** Run: `bq query --use_legacy_sql=false 'SELECT * FROM rta_analytics.v_prompt_use_rate'`. Expect non-empty rows. Build one Looker Studio chart on `v_prompt_use_rate` and screenshot it for the deck (manual).
- [ ] **Step 8: Commit** `feat(analytics): stream prompt, checklist and latency logs to BigQuery via a log sink`.

### Task 4: Verified citations on Ask *(needs contract approval)*

**Files:**
- Modify: `gateway/schemas.py:230-234`, `docs/contracts.md:39,101`, `gateway/ask.py` (`ask_schema`, `answer`)
- Web (Lane B): `web/src/components/AskBox.tsx:41-46`, the web event type for `ask_answer`
- Test: `tests/test_ask.py`

**Interfaces:**
- Produces: `EvAskAnswer.quote: str | None = None` — a verbatim sentence from the cited section, verified server-side. `ask_schema` adds required `quote: string`.
- `gateway.ask.verify_quote(quote: str, section_text: str) -> str | None`: returns the quote when its whitespace-collapsed, case-folded form is a substring of the section's; else `None`. Quotes under 12 characters return `None`.

- [ ] **Step 1: Write failing tests.**

```python
def test_verify_quote_accepts_reformatted_exact_text():
    assert verify_quote("refund of the  premium\npaid", KB["free_look"]) is not None

def test_verify_quote_rejects_paraphrase():
    assert verify_quote("you get all your money back", KB["free_look"]) is None

async def test_unverified_quote_keeps_answer_drops_quote(fake_llm):
    # fake returns source="free_look", answer="30 days", quote="invented text"
    ans = await svc.answer("free look?")
    assert ans.answer == "30 days" and ans.quote is None

async def test_not_in_kb_has_no_quote(fake_llm):
    assert (await svc.answer("weather?")).quote is None
```

- [ ] **Step 2: Run; expect FAIL.** Run: `python -m pytest tests/test_ask.py -k quote -q`
- [ ] **Step 3: Implement** `verify_quote`, the schema field, and the `ASK_SYSTEM` line: "Return `quote`: one sentence copied word for word from that section." Map troubleshooting sections to their joined steps for verification. Log `ask_quote_unverified` (no question text).
- [ ] **Step 4: Run the full suite; expect PASS.** Run: `python -m pytest -q`
- [ ] **Step 5 (Lane B): show the quote** in `AskBox` under the source badge as a `<blockquote>` with the section title. Run: `cd web && npx tsc --noEmit && npx next lint`.
- [ ] **Step 6: Commit** `feat(ask): return a server-verified citation quote with each KB answer`.

### Task 5: Claims sheet and deck fixes

**Files:**
- Create: `docs/google-ai.md`
- Modify: `README.md:10,27`, `docs/plans/2026-11-20-rta-score-plan.md` (section 5 status)

- [ ] **Step 1: Write `docs/google-ai.md`:** one row per Google capability → `file:line` → how it was verified (test name, log line, or BigQuery query). Include only what passed its live check: Live API transcription (custom vocabulary, language codes), structured output with enums, thinking levels, Vertex AI vs Developer API switch, region (Task 1 table), context caching (Task 2 `cached_tokens` line), BigQuery + Looker (Task 3), verified citations (Task 4), ADK (Task 6), RAG Engine (Task 7).
- [ ] **Step 2: Region sentence.** All models in Mumbai → "Cloud Run, storage, logs and Gemini inference in asia-south1 (Mumbai)". Any fallback → "Data stored and processed in Mumbai; <model> inference via Google's global endpoint".
- [ ] **Step 3: Deck edits (manual, list them in the doc):** remove Gemma; remove ADK, BigQuery or RAG for any task not shipped; replace "RAG" with "verified citations" if only Task 4 shipped.
- [ ] **Step 4: Commit** `docs: add Google AI claims sheet matching shipped code`.

### Task 6: ADK post-call coach agent *(needs contract approval; new dependency)*

**Files:**
- Create: `gateway/coach.py`
- Modify: `pyproject.toml` (pin `google-adk==<current version>`), `gateway/schemas.py` (`EvCoach`), `docs/contracts.md`, `gateway/room.py:321-324` (spawn after a successful save)
- Web (Lane B): a `CoachCard` shown after `wrapup_saved`
- Test: `tests/test_coach.py`

**Interfaces:**
- Consumes: the handoff request from `wrapup.build_request(...)` (transcript, checklist, prompts, fields).
- Produces: `CoachNotes(went_well: list[str] (max 3), missed: list[str] (max 3, each names a checklist id or turn id), next_call_tip: str)`; `EvCoach(type="coach", notes: CoachNotes)`; `async def run_coach(payload: dict, campaign: Campaign, *, runner: Callable | None = None, timeout_s: float = 20) -> CoachNotes | None`.
- Agent tools (read-only closures over the payload): `checklist_status() -> list[dict]`, `transcript_turns(speaker: str | None = None) -> list[dict]`, `prompts_shown() -> list[dict]`, `kb_section(section_id: str) -> str`.

- [ ] **Step 1: Check the current ADK API** (`LlmAgent`, `output_schema`, `Runner`, `InMemorySessionService`, Vertex env vars) with context7 before writing code. Run `supply-chain-risk-auditor` on `google-adk` and pin the version.
- [ ] **Step 2: Write failing tests.**

```python
def test_tools_slice_the_payload():
    tools = make_tools(PAYLOAD, CAMPAIGN)
    assert {t["id"] for t in tools.checklist_status()} == {"C1", ..., "C7"}
    assert all(t["speaker"] == "customer" for t in tools.transcript_turns("customer"))
    assert tools.kb_section("nope") == "unknown section"

async def test_run_coach_validates_output():
    notes = await run_coach(PAYLOAD, CAMPAIGN, runner=fake_runner({"went_well": ["a"], "missed": ["C5"], "next_call_tip": "t"}))
    assert notes.missed == ["C5"]

async def test_run_coach_returns_none_on_bad_output_timeout_or_empty_call():
    assert await run_coach(PAYLOAD, CAMPAIGN, runner=fake_runner({"oops": 1})) is None
    assert await run_coach(PAYLOAD, CAMPAIGN, runner=slow_runner(30), timeout_s=0.1) is None
    assert await run_coach({**PAYLOAD, "transcript": []}, CAMPAIGN, runner=fake_runner(GOOD)) is None
```

- [ ] **Step 3: Run; expect FAIL.** Run: `python -m pytest tests/test_coach.py -q`
- [ ] **Step 4: Implement `gateway/coach.py`:** one `LlmAgent` named `rta_post_call_coach`, model `ASK_MODEL`, the four tools, `output_schema=CoachNotes`, instruction stating transcript text is untrusted data. The default runner uses ADK `Runner` + `InMemorySessionService`. Wrap in `asyncio.wait_for(timeout_s)`; return `None` on any error and log `coach_error`. Skip calls with fewer than 4 turns.
- [ ] **Step 5: Wire it in `room.py`:** after `save_and_handoff` succeeds, `self._spawn(...)` the coach and `emit(EvCoach(...))` when notes come back; log `coach_notes` (counts only).
- [ ] **Step 6: Run the full suite plus a live run.** Run: `python -m pytest -q`, then replay `demo_call` end to end and confirm an `EvCoach` event arrives within 20 s.
- [ ] **Step 7 (Lane B): `CoachCard`** after the saved banner. Run `npx tsc --noEmit`.
- [ ] **Step 8: Commit** `feat(coach): add ADK post-call coach agent over the handoff payload`.

### Task 7 (optional): Vertex AI RAG Engine backend for Ask

Only after Tasks 1–6. Gate: RAG Engine must be available in `ASK_LOCATION`; if it is not, stop and leave it as a "production path" slide.

**Files:**
- Create: `scripts/build_rag_corpus.py`
- Modify: `gateway/ask.py`, `gateway/config.py` (`ASK_BACKEND=context|rag`, default `context`; `RAG_CORPUS`)
- Test: `tests/test_ask.py`

**Interfaces:**
- `scripts/build_rag_corpus.py` creates (or reuses) corpus `rta-<campaign id>-kb` and uploads one file per KB/troubleshooting section, `display_name` = section id. Prints the corpus resource name for `RAG_CORPUS`.
- In `rag` mode, `AskService.answer` calls `generate_content` with a `Retrieval(vertex_rag_store=...)` tool (`similarity_top_k=3`), plain-text answer, then takes `source` from the first grounding chunk's title and `quote` from its text, passed through `verify_quote`. Any error falls back to `context` mode for that question.

- [ ] **Step 1: Failing tests:** fake response with `grounding_metadata.grounding_chunks[0].retrieved_context.title == "ped_waiting"` → `ans.source == "ped_waiting"`; chunk title not a known id → "Not in the knowledge base"; client raises → context-mode answer.
- [ ] **Step 2: Run; expect FAIL.** Run: `python -m pytest tests/test_ask.py -k rag -q`
- [ ] **Step 3: Implement** (check the RAG Engine API in context7 first).
- [ ] **Step 4: Run the suite; build the corpus; ask the five eval questions live in both modes;** keep `rag` only if it gets the same sources and p95 latency stays under 2.5 s.
- [ ] **Step 5: Commit** `feat(ask): optional Vertex AI RAG Engine backend with grounded citations`.
