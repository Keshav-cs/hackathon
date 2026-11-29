# Load test

`python scripts/load_test.py` opens N rooms against a local gateway and streams `fixtures/demo_call.wav`
into each over the real WebSocket protocol (auth frame first, agent on the left channel, customer on the right,
100 ms frames at 1x real time). **No Gemini calls are made.** The gateway child process runs with
`TURN_STUB=1` (rules-only turn engine plus a fixed 300 ms simulated model wait), no credentials, and a stub
STT that emits the fixture text 400 ms after each turn's audio ends. Everything else is the production
path: auth, room, audio guards, recorder, turn queue, rules, prompt board, event fan-out.

Run on 2026-11-20: Windows 11, 16 logical CPUs,
Python 3.13.3. Each level starts a fresh gateway process. About 112 s of audio per call.

| Calls (N) | Turns | p50 turn latency (ms) | p95 turn latency (ms) | p95 minus stub wait (ms) | p95 first update (ms) | Peak RSS (MB) | Gateway CPU (one core = 100%) | Errors |
|---|---|---|---|---|---|---|---|---|
| 1 | 22 | 311 | 313 | 13 | 2 | 69 | 1% | 0 |
| 5 | 110 | 310 | 313 | 13 | 2 | 96 | 2% | 0 |
| 10 | 220 | 310 | 314 | 14 | 5 | 132 | 2% | 0 |
| 15 | 330 | 311 | 315 | 15 | 5 | 169 | 4% | 0 |

- **Turn latency**: final transcript reaching the agent socket until the `latency` event for the same turn
  (the turn fully applied). It includes the 300 ms stub wait; "p95 minus stub wait" is the gateway's own
  overhead (queueing, event loop, serialisation).
- **First update**: final transcript until the first checklist/prompt/stage/fields event, i.e. what the agent sees
  from the rules fast path (A2) before the model answers. Not every turn produces an update, so it is a smaller sample.
- **Peak RSS** is the gateway process's peak resident set, read in-process. **CPU** is the gateway's CPU time
  divided by wall time, so about 100% means one saturated core (the gateway is a single asyncio process).

## Caveats

- Real Gemini latency and STT are not part of this. They are network-bound, not CPU-bound, and add the same wait
  to every call, so they do not change how many calls one instance can multiplex. Re-run with real models before
  quoting end-to-end numbers.
- The load generator runs on the same machine and shares CPU with the gateway, so the numbers are slightly pessimistic.
- This host is not a Cloud Run 1 vCPU instance. Use the CPU column to scale: if N calls use X% of one core here,
  a 1 vCPU instance of similar per-core speed carries about N * 100 / X of them before the event loop saturates.
- `RTA_MAX_ROOMS` defaults to 15 per instance, so the N=15 level is the configured ceiling.
