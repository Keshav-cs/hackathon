"""Replay fixtures/demo_call.json through gateway.turn_engine.process_turn N times.

For every expected trigger in the fixture (stage, checklist tick/breach, objection id, alert),
reports the hit rate across N runs plus per-turn and overall p50/p95 latency, prints tables,
and exits non-zero if any trigger is below the threshold (default 90%).

By default it uses a deterministic stub returning the fixture's expected output, so CI never pays for
Gemini. Pass --live to call the real TURN_MODEL via gateway.turn_engine.process_turn (needs credentials).

    python scripts/eval_turns.py [--runs 10] [--threshold 0.9] [--live]
"""
from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable, Literal

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from gateway import turn_engine  # noqa: E402
from gateway.campaign import load_campaign, stage_index  # noqa: E402
from gateway.schemas import (  # noqa: E402
    Alert,
    CallState,
    Campaign,
    Lead,
    ObjectionHit,
    Tick,
    Turn,
    TurnResult,
)

DEFAULT_RUNS = 10
DEFAULT_THRESHOLD = 0.90
DEFAULT_FIXTURE = ROOT / "fixtures" / "demo_call.json"
DEFAULT_CAMPAIGN = ROOT / "campaign" / "suraksha_health.yaml"
DEFAULT_LEAD = ROOT / "fixtures" / "lead_ankit.json"

TriggerKind = Literal["stage", "tick", "objection", "alert"]
TurnEngineFn = Callable[[CallState, Turn, Campaign], Awaitable[TurnResult]]


@dataclass(frozen=True)
class ExpectedTrigger:
    turn_id: str
    kind: TriggerKind
    expected: str


@dataclass(frozen=True)
class TriggerStat:
    trigger: ExpectedTrigger
    hits: int
    runs: int

    @property
    def hit_rate(self) -> float:
        return self.hits / self.runs if self.runs else 0.0


@dataclass(frozen=True)
class TurnLatencyStat:
    turn_id: str
    p50_ms: float
    p95_ms: float


@dataclass(frozen=True)
class EvalReport:
    mode: Literal["live", "stub"]
    runs: int
    threshold: float
    trigger_stats: list[TriggerStat]
    turn_latencies: list[TurnLatencyStat]
    overall_p50_ms: float
    overall_p95_ms: float

    @property
    def failed_triggers(self) -> list[TriggerStat]:
        return [s for s in self.trigger_stats if s.hit_rate + 1e-12 < self.threshold]

    @property
    def passed(self) -> bool:
        return len(self.failed_triggers) == 0


def percentile(values: list[float], q: float) -> float:
    """Linear-interpolated percentile in [0.0, 1.0]."""
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    pos = q * (len(ordered) - 1)
    lo = math.floor(pos)
    hi = math.ceil(pos)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (pos - lo)


def extract_expected_triggers(call_data: dict[str, Any]) -> list[ExpectedTrigger]:
    """Extract all expected stage, checklist tick/breach, objection id, and alert triggers."""
    triggers: list[ExpectedTrigger] = []
    for raw in call_data["turns"]:
        tid = raw["turn_id"]
        expect = raw.get("expect") or {}
        if "stage" in expect:
            triggers.append(ExpectedTrigger(turn_id=tid, kind="stage", expected=str(expect["stage"])))
        for cid in expect.get("ticks") or []:
            triggers.append(ExpectedTrigger(turn_id=tid, kind="tick", expected=f"{cid}:done"))
        for cid in expect.get("breaches") or []:
            triggers.append(ExpectedTrigger(turn_id=tid, kind="tick", expected=f"{cid}:breached"))
        if expect.get("objection"):
            triggers.append(ExpectedTrigger(turn_id=tid, kind="objection", expected=str(expect["objection"])))
        if expect.get("alert"):
            triggers.append(ExpectedTrigger(turn_id=tid, kind="alert", expected=str(expect["alert"])))
    return triggers


def check_trigger(trigger: ExpectedTrigger, result: TurnResult) -> bool:
    """Check whether `result` satisfies a single expected trigger."""
    if trigger.kind == "stage":
        return result.stage == trigger.expected
    if trigger.kind == "tick":
        cid, _, expected_status = trigger.expected.partition(":")
        return any(t.id == cid and t.status == expected_status for t in result.ticks)
    if trigger.kind == "objection":
        return result.objection is not None and result.objection.id == trigger.expected
    if trigger.kind == "alert":
        return result.alert is not None
    return False


def make_stub_process_turn(call_data: dict[str, Any]) -> TurnEngineFn:
    """Build a stub matching docs/contracts.md process_turn signature using fixture expectations."""
    expect_by_turn: dict[str, dict[str, Any]] = {
        raw["turn_id"]: dict(raw.get("expect") or {}) for raw in call_data["turns"]
    }

    async def stub_process_turn(state: CallState, turn: Turn, campaign: Campaign) -> TurnResult:
        expect = expect_by_turn.get(turn.turn_id, {})
        stage = expect.get("stage", state.stage)
        ticks: list[Tick] = [
            Tick(id=cid, status="done", evidence_turn=turn.turn_id)
            for cid in (expect.get("ticks") or [])
        ]
        ticks.extend(
            Tick(id=cid, status="breached", evidence_turn=turn.turn_id)
            for cid in (expect.get("breaches") or [])
        )
        objection = None
        if oid := expect.get("objection"):
            obj = next((o for o in campaign.objections if o.id == oid), None)
            objection = ObjectionHit(id=oid, response=obj.response if obj else "")
        alert = None
        if aid := expect.get("alert"):
            alert = Alert(id=str(aid), text=f"Compliance alert: {aid}")
        next_q = "Ask about health conditions for each member." if expect.get("next_question") else None
        return TurnResult(
            stage=stage,
            ticks=ticks,
            objection=objection,
            next_question=next_q,
            info_ids=list(expect.get("info") or []),
            troubleshoot_id=expect.get("troubleshoot"),
            alert=alert,
            fields=dict(expect.get("fields") or {}),
        )

    return stub_process_turn


def _advance_state(state: CallState, turn: Turn, result: TurnResult, campaign: Campaign) -> None:
    """Advance CallState monotonically after one final turn (mirrors gateway/prompts.py)."""
    state.turns.append(turn)
    if stage_index(campaign, result.stage) > stage_index(campaign, state.stage):
        state.stage = result.stage
    for tick in result.ticks:
        cur = state.checklist.get(tick.id)
        if tick.status == "breached" and (cur is None or cur.status != "breached"):
            state.checklist[tick.id] = Tick(
                id=tick.id, status="breached", evidence_turn=tick.evidence_turn or turn.turn_id
            )
        elif tick.status == "done" and (cur is None or cur.status in ("pending", "due")):
            state.checklist[tick.id] = Tick(
                id=tick.id, status="done", evidence_turn=tick.evidence_turn or turn.turn_id
            )
    now_idx = stage_index(campaign, state.stage)
    for item in campaign.checklist:
        if (
            item.kind == "must_say"
            and state.checklist[item.id].status == "pending"
            and stage_index(campaign, item.due_stage) <= now_idx
        ):
            state.checklist[item.id] = Tick(id=item.id, status="due", evidence_turn=turn.turn_id)
    if result.fields:
        state.fields.update(result.fields)


def _has_credentials() -> bool:
    use_vertex = (
        os.environ.get("GEMINI_BACKEND", "").strip().lower() in ("vertex", "vertexai")
        or os.environ.get("GOOGLE_GENAI_USE_VERTEXAI", "").strip().lower() in ("1", "true", "yes")
    )
    if use_vertex:
        return bool((os.environ.get("GCP_PROJECT") or os.environ.get("GOOGLE_CLOUD_PROJECT") or os.environ.get("GEMINI_API_KEY", "")).strip())
    return bool(os.environ.get("GEMINI_API_KEY", "").strip())


def should_use_live(force_stub: bool = False, live: bool = False) -> bool:
    """Real Gemini calls cost money, so live mode is opt-in (--live); credentials alone never select it."""
    if force_stub or not live:
        return False
    if not _has_credentials():
        raise RuntimeError("--live needs GEMINI_API_KEY, or GEMINI_BACKEND=vertex with GCP_PROJECT")
    return True


async def evaluate_turns(
    runs: int = DEFAULT_RUNS,
    *,
    fixture_path: Path = DEFAULT_FIXTURE,
    campaign_path: Path = DEFAULT_CAMPAIGN,
    lead_path: Path = DEFAULT_LEAD,
    threshold: float = DEFAULT_THRESHOLD,
    force_stub: bool = False,
    process_turn_fn: TurnEngineFn | None = None,
    live: bool = False,
) -> EvalReport:
    """Replay the fixture through process_turn `runs` times and collect trigger/latency stats."""
    if runs < 1:
        raise ValueError(f"runs must be >= 1, got {runs}")

    call_data = json.loads(fixture_path.read_text(encoding="utf-8"))
    campaign = load_campaign(campaign_path)
    lead = Lead.model_validate_json(lead_path.read_text(encoding="utf-8"))

    turns = [
        Turn.model_validate({k: v for k, v in raw.items() if k != "expect"})
        for raw in call_data["turns"]
    ]
    triggers = extract_expected_triggers(call_data)
    triggers_by_turn: dict[str, list[ExpectedTrigger]] = {}
    for trig in triggers:
        triggers_by_turn.setdefault(trig.turn_id, []).append(trig)

    if process_turn_fn is not None:
        engine = process_turn_fn
        mode: Literal["live", "stub"] = "live" if should_use_live(force_stub, live) else "stub"
    elif should_use_live(force_stub, live):
        engine = turn_engine.process_turn
        mode = "live"
    else:
        engine = make_stub_process_turn(call_data)
        mode = "stub"

    hit_counts: dict[ExpectedTrigger, int] = {t: 0 for t in triggers}
    latencies_by_turn: dict[str, list[float]] = {t.turn_id: [] for t in turns}
    all_latencies: list[float] = []

    base_call_id = call_data.get("call_id", "demo")
    for run_idx in range(1, runs + 1):
        state = CallState(
            call_id=f"{base_call_id}-eval-{run_idx}",
            lead=lead,
            stage=campaign.stages[0].id,
            turns=[],
            checklist={c.id: Tick(id=c.id, status="pending") for c in campaign.checklist},
            fields={},
        )
        for turn in turns:
            t0 = time.perf_counter()
            result = await engine(state, turn, campaign)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            latencies_by_turn[turn.turn_id].append(elapsed_ms)
            all_latencies.append(elapsed_ms)
            for trig in triggers_by_turn.get(turn.turn_id, ()):
                if check_trigger(trig, result):
                    hit_counts[trig] += 1
            _advance_state(state, turn, result, campaign)

    trigger_stats = [TriggerStat(trigger=t, hits=hit_counts[t], runs=runs) for t in triggers]
    turn_latencies = [
        TurnLatencyStat(
            turn_id=t.turn_id,
            p50_ms=percentile(latencies_by_turn[t.turn_id], 0.50),
            p95_ms=percentile(latencies_by_turn[t.turn_id], 0.95),
        )
        for t in turns
    ]
    return EvalReport(
        mode=mode,
        runs=runs,
        threshold=threshold,
        trigger_stats=trigger_stats,
        turn_latencies=turn_latencies,
        overall_p50_ms=percentile(all_latencies, 0.50),
        overall_p95_ms=percentile(all_latencies, 0.95),
    )


def format_report(report: EvalReport) -> str:
    """Format trigger hit rates and per-turn p50/p95 latencies as readable ASCII tables."""
    lat_by_turn = {item.turn_id: item for item in report.turn_latencies}
    lines: list[str] = [
        f"Turn Engine Evaluation | mode={report.mode} | runs={report.runs} | threshold={report.threshold:.0%}",
        "",
        "Expected Trigger Hit Rates",
        f"{'Turn':<6} {'Type':<10} {'Expected':<18} {'Hits':>7} {'Rate':>7} {'p50 ms':>9} {'p95 ms':>9} {'Status':>6}",
        "-" * 79,
    ]
    for stat in report.trigger_stats:
        t = stat.trigger
        lat = lat_by_turn[t.turn_id]
        status = "PASS" if stat.hit_rate + 1e-12 >= report.threshold else "FAIL"
        hits_str = f"{stat.hits}/{stat.runs}"
        lines.append(
            f"{t.turn_id:<6} {t.kind:<10} {t.expected:<18} "
            f"{hits_str:>7} {stat.hit_rate:>6.1%} "
            f"{lat.p50_ms:>9.2f} {lat.p95_ms:>9.2f} {status:>6}"
        )

    lines.extend([
        "",
        "Per-Turn Latency (ms)",
        f"{'Turn':<8} {'p50 ms':>10} {'p95 ms':>10}",
        "-" * 30,
    ])
    for item in report.turn_latencies:
        lines.append(f"{item.turn_id:<8} {item.p50_ms:>10.2f} {item.p95_ms:>10.2f}")
    lines.append("-" * 30)
    lines.append(f"{'OVERALL':<8} {report.overall_p50_ms:>10.2f} {report.overall_p95_ms:>10.2f}")

    passed_count = len(report.trigger_stats) - len(report.failed_triggers)
    verdict = "PASS" if report.passed else "FAIL"
    lines.append("")
    lines.append(
        f"Result: {verdict} ({passed_count}/{len(report.trigger_stats)} triggers >= {report.threshold:.0%}, "
        f"overall latency p50={report.overall_p50_ms:.2f} ms p95={report.overall_p95_ms:.2f} ms)"
    )
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Replay fixtures/demo_call.json through gateway.turn_engine.process_turn N times."
    )
    parser.add_argument("-n", "--runs", type=int, default=DEFAULT_RUNS, help=f"Number of replay runs (default: {DEFAULT_RUNS})")
    parser.add_argument("--fixture", type=Path, default=DEFAULT_FIXTURE, help="Path to call fixture JSON")
    parser.add_argument("--campaign", type=Path, default=DEFAULT_CAMPAIGN, help="Path to campaign YAML")
    parser.add_argument("--lead", type=Path, default=DEFAULT_LEAD, help="Path to lead JSON")
    parser.add_argument(
        "--threshold",
        type=float,
        default=DEFAULT_THRESHOLD,
        help=f"Minimum hit rate per trigger (default: {DEFAULT_THRESHOLD:.2f})",
    )
    parser.add_argument("--live", action="store_true", help="Call the real TURN_MODEL (costs money); default is the stub")
    parser.add_argument("--stub", action="store_true", help="Force stub mode (overrides --live)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.live and not args.stub:
        from gateway.config import get_settings

        get_settings()  # loads .env into the environment, only when a live run was asked for
    report = asyncio.run(
        evaluate_turns(
            runs=args.runs,
            fixture_path=args.fixture,
            campaign_path=args.campaign,
            lead_path=args.lead,
            threshold=args.threshold,
            force_stub=args.stub,
            live=args.live,
        )
    )
    print(format_report(report))
    return 0 if report.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
