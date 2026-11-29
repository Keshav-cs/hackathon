"""Load test: open N call rooms on a local gateway and stream fixtures/demo_call.wav into each.

No Gemini anywhere. The gateway child process runs with TURN_STUB=1 (rules-only turn engine plus a fixed
simulated model wait), no LLM credentials, and a stub STT that emits the fixture text at the scheduled time of
each turn. Everything else is the real code path: WebSocket auth frame, room, audio guards, recorder, turn
queue, rules, prompt board, event fan-out.

    python scripts/load_test.py                       # N = 1,5,10,15, writes docs/load-test.md
    python scripts/load_test.py --levels 1,5 --no-doc # quick look

Per level it starts a fresh gateway (so RSS is per level), runs N rooms at once, then reads the gateway's own
peak RSS and CPU time from a /__stats route that exists only in this script's server mode.

Turn latency = time from the final-transcript event reaching the agent socket to the `latency` event for the
same turn (the turn fully applied). "Update" latency = final transcript to the first checklist/prompt/stage/
fields event for that turn (what the agent sees first, from the rules fast path).
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import platform
import socket
import statistics
import subprocess
import sys
import time
import urllib.request
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

FIXTURES = ROOT / "fixtures"
WAV = FIXTURES / "demo_call.wav"
ENDPOINT_MS = 400          # stub STT: delay after the end of speech before the final text, like VAD hangover
JWT_SECRET = "load-test-secret-not-a-real-secret-0123456789"
UPDATE_EVENTS = {"checklist", "prompt", "stage", "fields", "prompt_clear"}


# ---------------------------------------------------------------------------------- shared helpers
def percentile(values: list[float], pct: float) -> float:
    """Nearest-rank percentile (pct in 0..100); 0.0 for an empty list."""
    if not values:
        return 0.0
    s = sorted(values)
    k = max(0, min(len(s) - 1, -(-len(s) * pct // 100) - 1))
    return float(s[int(k)])


def load_script() -> dict[str, list[dict]]:
    """Per channel: [{turn_id, text, start_ms, end_ms}] in order. Text from demo_call.json, timing from the audio file."""
    text = {t["turn_id"]: t["text"] for t in json.loads((FIXTURES / "demo_call.json").read_text(encoding="utf-8"))["turns"]}
    out: dict[str, list[dict]] = {"agent": [], "customer": []}
    for t in json.loads((FIXTURES / "demo_call_audio.json").read_text(encoding="utf-8"))["turns"]:
        out[t["speaker"]].append({"turn_id": t["turn_id"], "text": text[t["turn_id"]],
                                  "start_ms": t["start_ms"], "end_ms": t["end_ms"]})
    return out


class StubStt:
    """Stands in for SttChannel: counts audio time pushed and emits each fixture turn's text after it has 'been spoken'."""

    def __init__(self, channel: str, turns: list[dict], on_final, now_ms) -> None:
        self.channel = channel
        self._turns = list(turns)
        self._on_final = on_final
        self._now_ms = now_ms
        self._audio_ms = 0
        self._tasks: set[asyncio.Task] = set()

    def start(self) -> None:
        pass

    def push(self, pcm: bytes, t_ms: int) -> None:
        self._audio_ms += len(pcm) // 32
        while self._turns and self._audio_ms >= self._turns[0]["end_ms"] + ENDPOINT_MS:
            turn = self._turns.pop(0)
            task = asyncio.get_running_loop().create_task(
                self._on_final(self.channel, turn["text"], self._now_ms(), turn["start_ms"], turn["end_ms"]))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

    async def close(self) -> None:
        for t in list(self._tasks):
            t.cancel()


def _memory_mb() -> tuple[float, float]:
    """(current, peak) resident set of this process in MB."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class PMC(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                        ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                        ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]
        pmc = PMC()
        pmc.cb = ctypes.sizeof(PMC)
        proc = ctypes.windll.kernel32.GetCurrentProcess()
        ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(proc), ctypes.byref(pmc), pmc.cb)
        return pmc.WorkingSetSize / 2**20, pmc.PeakWorkingSetSize / 2**20
    cur = peak = 0.0
    for line in Path("/proc/self/status").read_text().splitlines():
        if line.startswith("VmRSS:"):
            cur = int(line.split()[1]) / 1024
        elif line.startswith("VmHWM:"):
            peak = int(line.split()[1]) / 1024
    return cur, peak


# ---------------------------------------------------------------------------------- server mode
def serve(port: int) -> None:
    """Run the real gateway app with a stub STT injected. Only used as a child process of the driver."""
    os.environ["TURN_STUB"] = "1"
    import uvicorn

    from gateway import main
    from gateway.room import CallRoom

    script = load_script()
    real_room = CallRoom

    class LoadRoom(real_room):  # type: ignore[misc, valid-type]
        def __init__(self, *a, **kw):
            kw["stt_factory"] = lambda ch: StubStt(ch, script[ch], self._on_final, self.now_ms)
            super().__init__(*a, **kw)

    main.CallRoom = LoadRoom

    @main.app.get("/__stats")
    async def stats():
        cur, peak = _memory_mb()
        return {"rss_mb": cur, "peak_rss_mb": peak, "cpu_s": time.process_time(), "rooms": len(main.rooms)}

    uvicorn.run(main.app, host="127.0.0.1", port=port, log_level="error", access_log=False)


# ---------------------------------------------------------------------------------- client
@dataclass
class RoomResult:
    turn_latency_ms: list[float] = field(default_factory=list)
    update_latency_ms: list[float] = field(default_factory=list)
    finals: int = 0
    errors: list[str] = field(default_factory=list)


def _http(method: str, url: str, timeout: float = 10) -> dict:
    req = urllib.request.Request(url, method=method, data=b"" if method == "POST" else None)
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 - localhost only
        return json.loads(r.read())


async def run_room(base: str, speed: float, max_audio_s: float | None) -> RoomResult:
    from websockets.asyncio.client import connect

    from gateway.replay import WavReplay

    res = RoomResult()
    mint = await asyncio.to_thread(_http, "POST", f"{base}/api/demo/rooms")
    room_id = mint["room"]
    ws_base = base.replace("http://", "ws://")
    t_final: dict[str, float] = {}
    got_update: set[str] = set()
    done: set[str] = set()
    pending_turns: set[str] = set()

    async def reader(ws, agent: bool) -> None:
        async for raw in ws:
            if not agent or isinstance(raw, bytes):
                continue
            ev = json.loads(raw)
            now = time.perf_counter()
            typ = ev.get("type")
            if typ == "transcript" and ev.get("final"):
                t_final[ev["turn_id"]] = now
                pending_turns.add(ev["turn_id"])
                res.finals += 1
            elif typ in UPDATE_EVENTS:
                for tid in list(pending_turns):
                    if tid not in got_update and tid in t_final:
                        got_update.add(tid)
                        res.update_latency_ms.append((now - t_final[tid]) * 1000)
                        break  # attribute to the oldest turn still waiting for its first update
            elif typ == "latency" and ev.get("turn_id") in t_final:
                tid = ev["turn_id"]
                res.turn_latency_ms.append((now - t_final[tid]) * 1000)
                pending_turns.discard(tid)
                done.add(tid)

    async with connect(f"{ws_base}/call/{room_id}?role=agent", max_size=None) as agent, \
            connect(f"{ws_base}/call/{room_id}?role=customer", max_size=None) as customer:
        await agent.send(json.dumps({"type": "auth", "token": mint["agent_token"]}))
        await customer.send(json.dumps({"type": "auth", "token": mint["customer_token"]}))
        readers = [asyncio.create_task(reader(agent, True)), asyncio.create_task(reader(customer, False))]
        await asyncio.sleep(0.3)  # let both joins land (status -> connected)
        replay = WavReplay(WAV, speed=speed)
        socks = {"agent": agent, "customer": customer}
        limit_ms = None if max_audio_s is None else int(max_audio_s * 1000)
        try:
            async for chunk in replay.chunks():
                if limit_ms is not None and chunk.t_ms >= limit_ms:
                    break
                await socks[chunk.channel].send(chunk.pcm)
        except Exception as e:  # noqa: BLE001
            res.errors.append(f"{type(e).__name__}: {e}")
        finally:
            await replay.close()
        # Give the last finals (stub STT endpoint delay + queued turns) time to complete.
        for _ in range(100):
            if res.finals and len(done) >= res.finals:
                break
            await asyncio.sleep(0.1)
        for r in readers:
            r.cancel()
        await asyncio.gather(*readers, return_exceptions=True)
    return res


@dataclass
class LevelResult:
    n: int
    turns: int
    p50_ms: float
    p95_ms: float
    update_p95_ms: float
    rss_mb: float
    peak_rss_mb: float
    cpu_pct: float
    wall_s: float
    errors: int


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start_server(port: int, n: int, delay_ms: int) -> subprocess.Popen:
    env = dict(os.environ)
    env.update({
        "RTA_ALLOW_DEMO_MINT": "1", "TURN_STUB": "1", "TURN_STUB_DELAY_MS": str(delay_ms),
        "RTA_JWT_SECRET": JWT_SECRET, "RTA_MAX_ROOMS": str(max(n, 15)),
        # Belt and braces: even if TURN_STUB were ignored, there is nothing to call Gemini with.
        "GEMINI_API_KEY": "", "GCP_PROJECT": "", "GOOGLE_CLOUD_PROJECT": "", "GOOGLE_APPLICATION_CREDENTIALS": "",
        "GOOGLE_GENAI_USE_VERTEXAI": "0", "GEMINI_BACKEND": "", "GCS_BUCKET": "", "QA_URL": "",
        "PYTHONUNBUFFERED": "1",
    })
    return subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--serve", "--port", str(port)],
                            env=env, cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


async def run_level(n: int, speed: float, delay_ms: int, max_audio_s: float | None) -> LevelResult:
    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    proc = start_server(port, n, delay_ms)
    try:
        for _ in range(150):
            if proc.poll() is not None:
                raise RuntimeError("gateway child exited early")
            with contextlib.suppress(Exception):
                _http("GET", f"{base}/healthz", timeout=1)
                break
            await asyncio.sleep(0.2)
        else:
            raise RuntimeError("gateway did not become ready")
        before = _http("GET", f"{base}/__stats")
        t0 = time.perf_counter()
        results = await asyncio.gather(*(run_room(base, speed, max_audio_s) for _ in range(n)), return_exceptions=True)
        wall = time.perf_counter() - t0
        after = _http("GET", f"{base}/__stats")
    finally:
        proc.terminate()
        with contextlib.suppress(Exception):
            proc.wait(timeout=10)
        if proc.poll() is None:
            proc.kill()
    lat: list[float] = []
    upd: list[float] = []
    errors = 0
    turns = 0
    for r in results:
        if isinstance(r, BaseException):
            errors += 1
            continue
        lat += r.turn_latency_ms
        upd += r.update_latency_ms
        turns += r.finals
        errors += len(r.errors)
    return LevelResult(
        n=n, turns=turns, p50_ms=statistics.median(lat) if lat else 0.0, p95_ms=percentile(lat, 95),
        update_p95_ms=percentile(upd, 95), rss_mb=after["rss_mb"], peak_rss_mb=after["peak_rss_mb"],
        cpu_pct=100 * (after["cpu_s"] - before["cpu_s"]) / wall if wall else 0.0, wall_s=wall, errors=errors)


def render_doc(levels: list[LevelResult], speed: float, delay_ms: int, max_audio_s: float | None) -> str:
    audio_s = max_audio_s if max_audio_s is not None else 112
    rows = "\n".join(
        f"| {r.n} | {r.turns} | {r.p50_ms:.0f} | {r.p95_ms:.0f} | {r.p95_ms - delay_ms:.0f} | {r.update_p95_ms:.0f} | "
        f"{r.peak_rss_mb:.0f} | {r.cpu_pct:.0f}% | {r.errors} |" for r in levels)
    return f"""# Load test

`python scripts/load_test.py` opens N rooms against a local gateway and streams `fixtures/demo_call.wav`
into each over the real WebSocket protocol (auth frame first, agent on the left channel, customer on the right,
100 ms frames at {speed:g}x real time). **No Gemini calls are made.** The gateway child process runs with
`TURN_STUB=1` (rules-only turn engine plus a fixed {delay_ms} ms simulated model wait), no credentials, and a stub
STT that emits the fixture text {ENDPOINT_MS} ms after each turn's audio ends. Everything else is the production
path: auth, room, audio guards, recorder, turn queue, rules, prompt board, event fan-out.

Run on {date.today().isoformat()}: {platform.system()} {platform.release()}, {os.cpu_count()} logical CPUs,
Python {platform.python_version()}. Each level starts a fresh gateway process. About {audio_s:.0f} s of audio per call.

| Calls (N) | Turns | p50 turn latency (ms) | p95 turn latency (ms) | p95 minus stub wait (ms) | p95 first update (ms) | Peak RSS (MB) | Gateway CPU (one core = 100%) | Errors |
|---|---|---|---|---|---|---|---|---|
{rows}

- **Turn latency**: final transcript reaching the agent socket until the `latency` event for the same turn
  (the turn fully applied). It includes the {delay_ms} ms stub wait; "p95 minus stub wait" is the gateway's own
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
"""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--levels", default="1,5,10,15", help="comma-separated room counts")
    ap.add_argument("--speed", type=float, default=1.0, help="audio speed vs real time (gateway allows up to 1.5)")
    ap.add_argument("--delay-ms", type=int, default=300, help="simulated model wait in the stub turn engine")
    ap.add_argument("--max-audio-s", type=float, default=None, help="stop each call after this many seconds of audio")
    ap.add_argument("--doc", type=Path, default=ROOT / "docs" / "load-test.md")
    ap.add_argument("--no-doc", action="store_true", help="print the table but do not write the doc")
    ap.add_argument("--serve", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--port", type=int, default=0, help=argparse.SUPPRESS)
    args = ap.parse_args()
    if args.serve:
        serve(args.port)
        return 0
    if not 0 < args.speed <= 1.5:
        ap.error("--speed must be in (0, 1.5]: the gateway drops audio faster than 1.5x real time")
    levels: list[LevelResult] = []
    for n in (int(x) for x in args.levels.split(",") if x.strip()):
        print(f"N={n} ...", flush=True)
        r = asyncio.run(run_level(n, args.speed, args.delay_ms, args.max_audio_s))
        levels.append(r)
        print(f"  turns={r.turns} p50={r.p50_ms:.0f}ms p95={r.p95_ms:.0f}ms first-update p95={r.update_p95_ms:.0f}ms "
              f"peak_rss={r.peak_rss_mb:.0f}MB cpu={r.cpu_pct:.0f}% errors={r.errors}", flush=True)
    doc = render_doc(levels, args.speed, args.delay_ms, args.max_audio_s)
    if not args.no_doc:
        args.doc.parent.mkdir(parents=True, exist_ok=True)
        args.doc.write_text(doc, encoding="utf-8")
        print(f"wrote {args.doc}")
    return 1 if any(r.errors or not r.turns for r in levels) else 0


if __name__ == "__main__":
    raise SystemExit(main())
