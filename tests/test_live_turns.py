"""Opt-in live eval: runs fixtures/demo_call.json through the real turn engine (TURN_MODEL).

Calls the real model, so it costs money: runs only with RTA_LIVE_TESTS=1 and credentials set:
    RTA_LIVE_TESTS=1 python -m pytest -q -s tests/test_live_turns.py
Prints the per-trigger hit rate, false positives and p50/p95 turn-engine latency.
"""
from __future__ import annotations

import json
import os
import time

import pytest

from gateway.campaign import load_campaign, load_lead
from gateway.config import ROOT, get_settings
from gateway.prompts import PromptBoard, apply_result
from gateway.schemas import CallState, Turn
from gateway.turn_engine import process_turn

pytestmark = pytest.mark.skipif(
    os.environ.get("RTA_LIVE_TESTS") != "1" or not get_settings().has_llm_credentials,
    reason="Live Gemini test: set RTA_LIVE_TESTS=1 and credentials to run (costs money)",
)


def _pct(xs, q):
    s = sorted(xs)
    return s[min(len(s) - 1, int(q * len(s)))] if s else 0


async def run_eval(verbose: bool = True) -> dict:
    campaign = load_campaign(get_settings().campaign_file)
    call = json.loads((ROOT / "fixtures/demo_call.json").read_text(encoding="utf-8"))
    state = CallState(call_id="eval", lead=load_lead(call.get("lead_id")))
    board = PromptBoard()
    hits: dict[str, list[int]] = {}
    fps: dict[str, int] = {}
    lat: list[int] = []

    def score(kind: str, ok: bool) -> None:
        hits.setdefault(kind, [0, 0])
        hits[kind][0] += int(ok)
        hits[kind][1] += 1

    for i, raw in enumerate(call["turns"], 1):
        x = raw["expect"]
        turn = Turn.model_validate({k: v for k, v in raw.items() if k != "expect"})
        t0 = time.perf_counter()
        r = await process_turn(state, turn, campaign)
        lat.append(int((time.perf_counter() - t0) * 1000))
        state.turns.append(turn)
        apply_result(state, turn, r, campaign, board, i, turn.end_ms)
        ticked = {t.id for t in r.ticks if t.status == "done"}
        breached = {t.id for t in r.ticks if t.status == "breached"}
        miss = []
        score("stage", state.stage == x["stage"])
        if state.stage != x["stage"]:
            miss.append(f"stage={state.stage}")
        for c in x.get("ticks", []):
            score("tick", c in ticked)
            if c not in ticked:
                miss.append(f"tick {c}")
        for c in x.get("breaches", []):
            score("breach", c in breached)
            if c not in breached:
                miss.append(f"breach {c}")
        if x.get("alert"):
            score("alert", r.alert is not None)
        if x.get("objection"):
            ok = r.objection is not None and r.objection.id == x["objection"]
            score("objection", ok)
            if not ok:
                miss.append(f"objection {r.objection.id if r.objection else None}")
        elif r.objection:
            fps["objection"] = fps.get("objection", 0) + 1
            miss.append(f"FP objection {r.objection.id}")
        for k in x.get("info", []):
            score("info", k in r.info_ids)
            if k not in r.info_ids:
                miss.append(f"info {k}")
        if r.info_ids and not x.get("info"):
            fps["info"] = fps.get("info", 0) + 1
            miss.append(f"FP info {r.info_ids}")
        if x.get("troubleshoot"):
            score("troubleshoot", r.troubleshoot_id == x["troubleshoot"])
        elif r.troubleshoot_id:
            fps["troubleshoot"] = fps.get("troubleshoot", 0) + 1
        for k, v in (x.get("fields") or {}).items():
            ok = r.fields.get(k) == v or state.fields.get(k) == v
            score("field", ok)
            if not ok:
                miss.append(f"field {k}={r.fields.get(k)!r}")
        if x.get("next_question"):
            score("next_question", bool(r.next_question))
        elif r.next_question:
            fps["next_question"] = fps.get("next_question", 0) + 1
        extra_ticks = ticked - set(x.get("ticks", []))
        if extra_ticks:
            fps["tick"] = fps.get("tick", 0) + len(extra_ticks)
            miss.append(f"FP ticks {sorted(extra_ticks)}")
        if verbose:
            print(f"{turn.turn_id:>4} {turn.speaker:<8} {lat[-1]:>5} ms  {'; '.join(miss) or 'ok'}")

    total_hit = sum(h for h, _ in hits.values())
    total = sum(n for _, n in hits.values())
    trig = {k: v for k, v in hits.items() if k != "stage"}
    trig_hit = sum(h for h, _ in trig.values())
    trig_n = sum(n for _, n in trig.values())
    out = {"hits": hits, "false_positives": fps, "p50_ms": _pct(lat, 0.5), "p95_ms": _pct(lat, 0.95),
           "trigger_rate": trig_hit / trig_n if trig_n else 0, "overall_rate": total_hit / total if total else 0}
    if verbose:
        print("\nper-trigger hit rate:")
        for k, (h, n) in hits.items():
            print(f"  {k:<14} {h}/{n}")
        print(f"false positives: {fps}")
        print(f"trigger hit rate {out['trigger_rate']:.0%} (stage incl.: {out['overall_rate']:.0%}); "
              f"turn engine p50 {out['p50_ms']} ms, p95 {out['p95_ms']} ms  [{get_settings().turn_model}]")
    return out


async def test_live_demo_call_hit_rate():
    out = await run_eval()
    assert out["trigger_rate"] >= 0.85
