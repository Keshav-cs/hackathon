"""Run the scripted call end to end through a running gateway and score it.

    python -m uvicorn gateway.main:app --port 8080      # in another terminal
    python scripts/make_demo_audio.py                    # once, to make fixtures/demo_call.wav
    python scripts/run_demo_e2e.py [--base http://localhost:8080]

Creates a demo room, joins as agent and customer, replays fixtures/demo_call.wav into the room (real
Gemini STT + turn engine), asks one KB question, ends the call, saves the wrap-up with consent, then prints
transcript similarity, trigger hits and latency.
"""
from __future__ import annotations

import argparse
import asyncio
import difflib
import json
import re
import statistics
import sys
import time
from pathlib import Path

import httpx
import websockets

ROOT = Path(__file__).resolve().parents[1]


def norm(s: str) -> list[str]:
    return re.sub(r"[^\w\s]", " ", s.lower()).split()


def similarity(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, norm(a), norm(b)).ratio()


async def main(base: str) -> int:
    call = json.loads((ROOT / "fixtures/demo_call.json").read_text(encoding="utf-8"))
    async with httpx.AsyncClient(base_url=base, timeout=30) as http:
        r = (await http.post("/api/demo/rooms")).json()
        room, at, ct = r["room"], r["agent_token"], r["customer_token"]
        ws_base = base.replace("http", "ws", 1)
        events: list[dict] = []
        async with websockets.connect(f"{ws_base}/call/{room}?role=agent", max_size=2**22) as agent, \
                websockets.connect(f"{ws_base}/call/{room}?role=customer") as cust:
            await agent.send(json.dumps({"type": "auth", "token": at}))
            await cust.send(json.dumps({"type": "auth", "token": ct}))

            async def reader():
                async for m in agent:
                    e = json.loads(m)
                    events.append(e)
                    if e["type"] == "transcript" and e["final"]:
                        print(f"  {e['turn_id']:>4} {e['speaker']:<8} {e['text']}")
                    elif e["type"] == "latency":
                        print(f"       latency stt {e['stt_ms']} llm {e['llm_ms']} total {e['total_ms']} ms")
                    elif e["type"] in ("prompt", "stage", "fields", "ask_answer", "wrapup", "wrapup_saved"):
                        print(f"       -> {e['type']}: {json.dumps({k: v for k, v in e.items() if k not in ('type', 't_ms', 'body')}, ensure_ascii=False)[:200]}")

            rt = asyncio.create_task(reader())
            await agent.send(json.dumps({"type": "call_start", "lead_id": call["lead_id"]}))
            res = await http.post(f"/api/rooms/{room}/replay", params={"wav": "demo_call.wav", "mode": "full"},
                                  headers={"authorization": f"Bearer {at}"})
            res.raise_for_status()
            audio = json.loads((ROOT / "fixtures/demo_call_audio.json").read_text(encoding="utf-8"))
            dur_s = audio["turns"][-1]["end_ms"] / 1000 + 4
            print(f"replaying {dur_s:.0f} s of audio into room {room} ...")
            await asyncio.sleep(dur_s / 2)
            await agent.send(json.dumps({"type": "ask", "question": "free look kitne din ka hai?"}))
            await asyncio.sleep(dur_s / 2 + 3)
            await agent.send(json.dumps({"type": "call_end"}))
            for _ in range(120):
                if any(e["type"] == "wrapup" for e in events):
                    break
                await asyncio.sleep(0.5)
            wrap = next((e for e in events if e["type"] == "wrapup"), None)
            if wrap:
                await agent.send(json.dumps({"type": "wrapup_save", "fields": wrap["fields"], "disposition": wrap["disposition"],
                                             "consent": {"recording": True, "data": True}}))
                for _ in range(40):
                    if any(e["type"] == "wrapup_saved" for e in events):
                        break
                    await asyncio.sleep(0.25)
            rt.cancel()

    # ---------------------------------------------------------------- scoring
    finals = [e for e in events if e["type"] == "transcript" and e["final"]]
    print("\n== transcript similarity (word-level, per speaker) ==")
    for sp in ("agent", "customer"):
        got = " ".join(e["text"] for e in finals if e["speaker"] == sp)
        want = " ".join(t["text"] for t in call["turns"] if t["speaker"] == sp)
        print(f"  {sp:<8} {similarity(got, want):.0%}")
    print(f"  finals: {len(finals)} (script has {len(call['turns'])} turns)")

    prompts = [e for e in events if e["type"] == "prompt"]
    checklist = next((e for e in reversed(events) if e["type"] == "checklist"), {"items": []})
    status = {i["id"]: i["status"] for i in checklist["items"]}
    stages = [e["stage"] for e in events if e["type"] == "stage"]
    fields: dict = {}
    for e in events:
        if e["type"] == "fields":
            fields.update(e["fields"])
    exp_fields = {}
    for t in call["turns"]:
        exp_fields.update(t["expect"].get("fields") or {})
    checks = {
        "C1 C2 C3 C4 C6 C7 done": all(status.get(c) == "done" for c in ("C1", "C2", "C3", "C4", "C6", "C7")),
        "C5 breached": status.get("C5") == "breached",
        "alert shown": any(p["kind"] == "alert" for p in prompts),
        "objection employer_cover": any(p.get("source") == "objection:employer_cover" for p in prompts),
        "info ped_waiting": any(p.get("source") == "kb:ped_waiting" for p in prompts),
        "troubleshoot otp_not_received": any(p.get("source") == "kb:otp_not_received" for p in prompts),
        "next_question shown": any(p["kind"] == "next_question" for p in prompts),
        "stage reaches payment": "payment" in stages,
        "stage reaches wrap_up": "wrap_up" in stages,
    }
    for k, v in exp_fields.items():
        if k != "payment_status":
            checks[f"field {k}={v}"] = fields.get(k) == v
    ask = next((e for e in events if e["type"] == "ask_answer"), None)
    checks["ask cites free_look"] = bool(ask and ask["source"] == "free_look")
    checks["wrapup disposition sale_paid"] = bool(wrap and wrap["disposition"] == "sale_paid")
    saved_ev = next((e for e in events if e["type"] == "wrapup_saved"), None)
    checks["wrapup_saved ok"] = bool(saved_ev and saved_ev.get("ok") is True)
    print("\n== triggers ==")
    for k, v in checks.items():
        print(f"  {'PASS' if v else 'MISS'}  {k}")
    print(f"  hit rate {sum(checks.values())}/{len(checks)}; checklist {status}")
    print(f"  prompts shown {len(prompts)}: {[p['kind'] for p in prompts]}")
    lats = [e for e in events if e["type"] == "latency"]
    if lats:
        for key in ("stt_ms", "llm_ms", "total_ms"):
            xs = sorted(e[key] for e in lats)
            print(f"  {key:<9} p50 {statistics.median(xs):.0f}  p95 {xs[min(len(xs) - 1, int(0.95 * len(xs)))]}")
    if ask:
        print(f"  ask: {ask['answer']!r} source={ask['source']}")
    if wrap:
        print(f"  wrapup: {wrap['disposition']} | {wrap['summary']}")
    (ROOT / "recordings").mkdir(exist_ok=True)
    (ROOT / "recordings" / f"e2e-{room}.json").write_text(json.dumps(events, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:8080")
    sys.exit(asyncio.run(main(ap.parse_args().base)))
