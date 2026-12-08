# Wiser: buy health insurance by talking, not by filling a form

**Wispr voice-first hackathon, Round 2 · Theme: Healthcare access · Team NautAI**

Most people in India who start an online health-insurance form never finish it. The form is long, it is in English, and it is full of words like "sum insured", "pre-existing disease" and "waiting period". So insurers call them back, and a tele-sales agent tries to sell over the phone while juggling a CRM, a script, compliance rules and a long application form.

Wiser turns that form into a conversation:

1. **The customer just talks.** On a normal phone call or a browser link, in Hindi, English or both. No form, no typing, no app.
2. **The agent hears what to say.** Wiser listens to both sides live and shows the next question, the answer to each objection, and the disclosures the regulator requires, ticking them off as they are said. The agent can also **ask the knowledge base by voice** (the customer doesn't hear it).
3. **The application fills itself.** Members, ages, health conditions, sum insured, nominee and payment mode are filled from what was said, with the quote that filled each one. The agent checks and approves, and the call goes to quality scoring.

The main task, collecting a health-insurance application, is done entirely by speaking.

## Run it (one command, no keys)

```bash
git clone https://github.com/Keshav-cs/hackathon.git
cd hackathon
docker compose up --build
```

Open **http://localhost:3000**.

- With **no `.env` and no keys**, the home screen opens and says "Gemini key not set". **Play the recorded Hinglish call** runs the whole flow in the browser: the call audio plays, prompts appear, the compliance checklist ticks, the application fills from speech, and the wrap-up is saved and handed to QA.
- For **live calls**, copy `.env.example` to `.env`, set `GEMINI_API_KEY`, and run `docker compose up --build` again. Then click **Start a live call**, sign in (pre-filled), and open the customer link on a second device or browser tab. Talk.

Ports: web on `3000`, gateway on `8080` (the browser calls it directly).

## What is voice-first here

| Task | Before (typing, tapping) | With Wiser (speaking) |
|---|---|---|
| Customer applies for health insurance | 30+ field online form, in English | Talks on a call in Hindi/Hinglish |
| Agent fills the policy application | Types while listening, misses fields | Fields fill from the conversation; agent approves |
| Agent looks up a policy rule mid-call | Searches a PDF or asks a supervisor | Asks the knowledge base by voice, gets an answer with its source |
| Compliance disclosures | Read from a script, checked days later on 2% of calls | Ticked live as they are said, alerts on a mis-sell line |
| Call wrap-up and disposition | Typed after the call | Drafted from the call; agent approves |

## How it works

```
customer (phone / browser mic) ─┐                          ┌─ Gemini Transcribe Live, per speaker (Hinglish)
                                ├─ WebSocket ─ gateway ────┼─ rules engine (instant checklist + alerts)
agent (browser mic) ────────────┘   FastAPI                ├─ Gemini Flash-Lite turn engine: stage, prompts, form fields
                                                           ├─ Gemini Flash: knowledge-base answers with a verified quote
                                                           └─ call end: wrap-up + hand-off to QA scoring
```

- `gateway/`: Python 3.12 FastAPI service. Call rooms, speech-to-text, rules engine, turn engine, KB answers, wrap-up, Twilio phone bridge.
- `web/`: Next.js. Home screen (`/`), agent screen (`/agent`), customer page (`/customer`), sign-in (`/login`).
- `campaign/suraksha_health.yaml`: the campaign: stages, must-say checklist, objections, knowledge base. **Suraksha Health is fictional; all demo data is invented.**
- `fixtures/`: the demo lead, the scripted Hinglish call and its event stream.

Safety: transcript text is treated as untrusted input; model output is schema-validated and can only pick approved prompts; nothing is saved without the agent's approval and the customer's recorded consent; keys stay on the server; agent and customer links use short-lived tokens.

## Built during this hackathon (Round 2, 27–30 Nov 2026)

The repo starts from our earlier Real-Time Assist prototype (first commit, built 20–24 Nov). Everything after it was built for this round:

- `docker-compose.yml` and `.dockerignore`: one-command start, no keys needed.
- Home screen (`web/src/components/Home.tsx`) for the Healthcare access story, with a live "Gemini key not set" check against the gateway.
- `GET /api/health` (and `/healthz`) reports what works (`llm`, `phone`, `demo_login`), never a value (`gateway/main.py`, `tests/test_healthz.py`).
- **Voice ask**: the agent speaks a question to the knowledge base instead of typing; the call mic is muted while it listens, so the customer never hears it (`web/src/lib/voiceAsk.ts`, `floater/parts.tsx`, `AgentScreen.tsx`).
- The recorded demo answers asks honestly instead of waiting forever.
- CI that runs `docker compose up` on a clean machine and checks both ports (`.github/workflows/compose.yml`).
- The pitch deck (`deck/`) and demo video script (`docs/video-script.md`).

## Develop

```bash
pip install -e . pytest pytest-asyncio
python -m pytest -q
cd web && npm ci && npm run dev
```

Cloud Run deploy: [docs/deploy.md](docs/deploy.md). Contracts between the gateway and the web app: [docs/contracts.md](docs/contracts.md).

## Environment

Every variable is listed in [.env.example](.env.example) with placeholder values. The app starts without a `.env`.

## Licence

Business Source License 1.1 (see [LICENSE](LICENSE)). You may read, run, modify and share this code for non-production use, such as evaluating it or judging this hackathon entry. Production use needs a commercial licence from NautAI. Each version converts to GPL v2.0 or later four years after its release. "Wiser" and "NautAI" are our names; the licence grants no right to use them.
