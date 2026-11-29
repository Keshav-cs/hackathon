"""Report which configured model is served in which Vertex AI location, and how fast.

Run: python scripts/probe_models.py   (needs GEMINI_BACKEND=vertex + GCP_PROJECT + credentials)
Prints `model | location | ok | ms | error`. Always exits 0: it is a report, not a gate.

Latency mode (real calls, small and billed):
    python scripts/probe_models.py --project <id> --repeat 10 --roles TURN
prints `role | model | location | n | p50 ms | p95 ms | errors` per location. The TURN probe sends the engine's real
prompt (system rules + campaign summary + user prompt for fixture turn T12, max_output_tokens=384), so the timing
matches what a live turn costs. Keep --repeat small: every call is billed.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from gateway.config import get_settings  # noqa: E402

LOCATIONS = ["asia-south1", "global"]
PROBE_TURN_ID = "T12"


def _client(project: str, location: str):
    from google import genai

    return genai.Client(vertexai=True, project=project, location=location)


async def _probe_generate(project: str, model: str, location: str) -> None:
    from google.genai import types

    await _client(project, location).aio.models.generate_content(
        model=model, contents="hi", config=types.GenerateContentConfig(max_output_tokens=8))


async def _probe_live(project: str, model: str, location: str) -> None:
    from google.genai import types

    cfg = types.LiveConnectConfig(
        response_modalities=["TEXT"], input_audio_transcription=types.AudioTranscriptionConfig(language_codes=["hi-IN"]))
    async with _client(project, location).aio.live.connect(model=model, config=cfg):
        pass


async def probe(project: str, role: str, model: str, location: str) -> tuple:
    t0 = time.monotonic()
    try:
        await asyncio.wait_for((_probe_live if role == "STT" else _probe_generate)(project, model, location), 30)
        return role, model, location, True, int((time.monotonic() - t0) * 1000), ""
    except Exception as e:  # noqa: BLE001 - report every failure
        err = f"{type(e).__name__}: {str(e)}".replace("\n", " ")[:110]
        return role, model, location, False, int((time.monotonic() - t0) * 1000), err


def _turn_request():
    """The turn engine's real request for fixture turn T12: (system, user prompt, schema)."""
    from gateway import turn_engine
    from gateway.campaign import load_campaign
    from gateway.schemas import CallState, Lead, Tick, Turn

    campaign = load_campaign(ROOT / "campaign" / "suraksha_health.yaml")
    lead = Lead.model_validate_json((ROOT / "fixtures" / "lead_ankit.json").read_text(encoding="utf-8"))
    call = json.loads((ROOT / "fixtures" / "demo_call.json").read_text(encoding="utf-8"))
    turns = [Turn.model_validate({k: v for k, v in t.items() if k != "expect"}) for t in call["turns"]]
    idx = next(i for i, t in enumerate(turns) if t.turn_id == PROBE_TURN_ID)
    state = CallState(call_id="probe", lead=lead, stage=campaign.stages[0].id, turns=list(turns[:idx]),
                      checklist={c.id: Tick(id=c.id, status="pending") for c in campaign.checklist}, fields={})
    system = turn_engine.SYSTEM_RULES + "\n\n" + turn_engine.summary(campaign)
    return system, turn_engine.build_user_prompt(state, turns[idx], campaign), turn_engine.model_schema(campaign)


async def probe_turn_latency(model: str, location: str, repeat: int) -> tuple[list[float], int]:
    """Sequential real calls through gateway.llm.generate_json (the production call path). Returns (ms list, errors)."""
    from gateway import llm

    system, user, schema = _turn_request()
    times: list[float] = []
    errors = 0
    for _ in range(repeat):
        t0 = time.perf_counter()
        try:
            await asyncio.wait_for(
                llm.generate_json(model, system, user, schema, max_output_tokens=384, location=location), 30)
            times.append((time.perf_counter() - t0) * 1000)
        except Exception as e:  # noqa: BLE001 - count and show, keep going
            errors += 1
            print(f"  {location}: {type(e).__name__}: {str(e)[:100]}", file=sys.stderr)
    return times, errors


def _pct(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    pos = q * (len(ordered) - 1)
    lo, hi = int(pos), min(int(pos) + 1, len(ordered) - 1)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (pos - lo)


async def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project", help="GCP project (default: GCP_PROJECT from the environment)")
    ap.add_argument("--repeat", type=int, default=1, help="calls per model and location; above 1 prints p50/p95")
    ap.add_argument("--roles", default="STT,TURN,ASK", help="comma-separated subset of STT,TURN,ASK")
    ap.add_argument("--locations", default=",".join(LOCATIONS))
    args = ap.parse_args(argv)

    s = get_settings()
    project = args.project or s.gcp_project
    if not (s.use_vertexai and project):
        print("Set GEMINI_BACKEND=vertex and GCP_PROJECT (or pass --project) first.")
        return
    if args.project and args.project != s.gcp_project:
        # llm.client() reads the project from settings, so make the override visible to it.
        object.__setattr__(s, "gcp_project", args.project)
    if args.repeat < 1 or args.repeat > 30:
        print("--repeat must be between 1 and 30 (every call is billed).")
        return
    wanted = {r.strip().upper() for r in args.roles.split(",") if r.strip()}
    locations = [x.strip() for x in args.locations.split(",") if x.strip()]
    models = [(r, m) for r, m in (("STT", s.stt_model), ("TURN", s.turn_model), ("ASK", s.ask_model)) if r in wanted]

    print(f"project={project}")
    if args.repeat == 1:
        rows = [await probe(project, r, m, loc) for r, m in models for loc in locations]
        print("role | model | location | ok | ms | error")
        for role, model, loc, ok, ms, err in rows:
            print(f"{role} | {model} | {loc} | {'yes' if ok else 'NO'} | {ms} | {err}")
        return

    print("role | model | location | n | p50 ms | p95 ms | errors")
    for role, model in models:
        if role != "TURN":
            print(f"{role} | {model} | - | latency mode only supports TURN, skipped")
            continue
        for loc in locations:
            times, errors = await probe_turn_latency(model, loc, args.repeat)
            p50 = statistics.median(times) if times else 0.0
            print(f"{role} | {model} | {loc} | {len(times)} | {p50:.0f} | {_pct(times, 0.95):.0f} | {errors}")


if __name__ == "__main__":
    asyncio.run(main())
