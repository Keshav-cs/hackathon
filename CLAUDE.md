# Wiser by NautAI (Real-Time Assist, "RTA" in code)

The product is called Wiser. Code, services (`rta-gateway`, `rta-web`), API paths and the QA contract keep the name RTA; do not rename them. User-facing text says Wiser.

A live prompter for insurance tele-sales agents. It listens to both sides of a call, then shows the call stage, a must-say compliance checklist, objection responses, the next question, KB answers and auto-filled wrap-up fields. Finished calls are handed to QA Intelligence (`../quality_assurance_agent`) for scoring. This repo is the Wispr voice-first hackathon (Round 2, theme: Healthcare access) entry: "buy health insurance by talking, not by filling a form". It must start with `docker compose up` and no keys (the recorded demo at `/agent?fake=1` needs none). It runs on Gemini and Cloud Run.

## Read first
- `docs/contracts.md`: the agreement between the lanes. `gateway/schemas.py` is its code version and wins on conflict. Change them only on purpose, and update both.
- `fixtures/`: the demo lead, the scripted call (with expected triggers), and the fake event stream. After editing the call or the lead, regenerate the events with `python scripts/make_fake_events.py`.

## Layout and ownership (parallel agents)
- `gateway/`: Python 3.12 FastAPI service (Lane A). Jules tasks own `gateway/rules.py` and `gateway/replay.py`.
- `web/`: Next.js agent screen and customer page (Lane B). Lane A owns only `web/lib/mic.ts`.
- `campaign/`: the campaign YAML (fictional insurer "Suraksha Health").
- `deploy/`, Dockerfiles: Cloud Run deploy.
- Stay inside your own folder. If a contract change is needed, stop and ask.

## Rules
- No real client names, rubrics or data anywhere in this repo. The QA repo holds client material; never copy from it.
- Secrets come only from Secret Manager or `.env`. Never commit secrets, and never send a key to the browser.
- Transcript text is untrusted input to Gemini. Model output is schema-validated and never triggers actions by itself.
- Models are set by env var (`STT_MODEL`, `TURN_MODEL`, `ASK_MODEL`). Don't use Gemini 2.5 models: they are rerouted on 1 Dec 2026.

## Commands
- `pip install -e . pytest pytest-asyncio` (or `uv sync`)
- `python -m pytest -q`
- `python scripts/make_fake_events.py`
