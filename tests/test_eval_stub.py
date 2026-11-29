"""Tests for scripts/eval_turns.py stub path, threshold gating, and turn_engine integration."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from gateway import turn_engine
from gateway.schemas import CallState, Campaign, Turn, TurnResult
from scripts import eval_turns

ROOT = Path(__file__).resolve().parents[1]


async def test_stub_eval_default_runs_passes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    report = await eval_turns.evaluate_turns()

    assert report.mode == "stub"
    assert report.runs == 10
    assert report.passed is True
    assert report.failed_triggers == []

    by_kind: dict[str, list[eval_turns.TriggerStat]] = {}
    for stat in report.trigger_stats:
        by_kind.setdefault(stat.trigger.kind, []).append(stat)
        assert stat.hits == 10
        assert stat.hit_rate == pytest.approx(1.0)

    assert len(by_kind["stage"]) == 22
    assert {s.trigger.expected for s in by_kind["tick"]} == {
        "C1:done", "C2:done", "C3:done", "C4:done", "C5:breached", "C6:done", "C7:done",
    }
    assert [(s.trigger.turn_id, s.trigger.expected) for s in by_kind["objection"]] == [
        ("T12", "employer_cover"),
    ]
    assert [(s.trigger.turn_id, s.trigger.expected) for s in by_kind["alert"]] == [
        ("T14", "claim_promise"),
    ]

    assert len(report.turn_latencies) == 22
    for lat in report.turn_latencies:
        assert lat.p50_ms >= 0.0
        assert lat.p95_ms >= lat.p50_ms
    assert report.overall_p50_ms >= 0.0
    assert report.overall_p95_ms >= report.overall_p50_ms


def test_main_stub_prints_table_and_exits_zero(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    rc = eval_turns.main(["--runs", "2"])
    out = capsys.readouterr().out

    assert rc == 0
    assert "mode=stub" in out
    assert "Expected Trigger Hit Rates" in out
    assert "Per-Turn Latency (ms)" in out
    assert "employer_cover" in out
    assert "C5:breached" in out
    assert "claim_promise" in out
    assert "OVERALL" in out
    assert "Result: PASS" in out


def test_cli_subprocess_stub_exits_zero() -> None:
    env = {k: v for k, v in os.environ.items() if k != "GEMINI_API_KEY"}
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "eval_turns.py"), "--runs", "2"],
        env=env,
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "mode=stub" in proc.stdout
    assert "Result: PASS" in proc.stdout


async def test_below_90_percent_fails_and_at_90_percent_passes() -> None:
    call_data = json.loads(eval_turns.DEFAULT_FIXTURE.read_text(encoding="utf-8"))
    base_stub = eval_turns.make_stub_process_turn(call_data)

    # Miss T12 objection on 2 out of 10 runs -> 80% < 90% -> FAIL
    t12_calls = 0

    async def flaky_80(state: CallState, turn: Turn, campaign: Campaign) -> TurnResult:
        nonlocal t12_calls
        res = await base_stub(state, turn, campaign)
        if turn.turn_id == "T12":
            t12_calls += 1
            if t12_calls <= 2:
                return res.model_copy(update={"objection": None})
        return res

    fail_report = await eval_turns.evaluate_turns(runs=10, process_turn_fn=flaky_80)
    assert fail_report.passed is False
    assert [(s.trigger.turn_id, s.trigger.kind, s.hits) for s in fail_report.failed_triggers] == [
        ("T12", "objection", 8),
    ]

    # Miss T12 objection on 1 out of 10 runs -> 90% >= 90% -> PASS
    t12_calls = 0

    async def flaky_90(state: CallState, turn: Turn, campaign: Campaign) -> TurnResult:
        nonlocal t12_calls
        res = await base_stub(state, turn, campaign)
        if turn.turn_id == "T12":
            t12_calls += 1
            if t12_calls == 1:
                return res.model_copy(update={"objection": None})
        return res

    pass_report = await eval_turns.evaluate_turns(runs=10, process_turn_fn=flaky_90)
    assert pass_report.passed is True
    assert pass_report.failed_triggers == []


def test_main_exits_nonzero_when_trigger_below_90(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    call_data = json.loads(eval_turns.DEFAULT_FIXTURE.read_text(encoding="utf-8"))
    base_stub = eval_turns.make_stub_process_turn(call_data)

    async def missing_alert(state: CallState, turn: Turn, campaign: Campaign) -> TurnResult:
        res = await base_stub(state, turn, campaign)
        if turn.turn_id == "T14":
            return res.model_copy(update={"alert": None})
        return res

    monkeypatch.setenv("GEMINI_API_KEY", "dummy-key-for-dispatch-test")
    monkeypatch.setattr(turn_engine, "process_turn", missing_alert)

    rc = eval_turns.main(["--runs", "2", "--live"])
    out = capsys.readouterr().out

    assert rc == 1
    assert "mode=live" in out
    assert "FAIL" in out
    assert "Result: FAIL" in out


async def test_live_mode_dispatches_to_turn_engine_and_advances_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    call_data = json.loads(eval_turns.DEFAULT_FIXTURE.read_text(encoding="utf-8"))
    base_stub = eval_turns.make_stub_process_turn(call_data)
    observed: list[tuple[str, str, int, str]] = []

    async def spy_process_turn(state: CallState, turn: Turn, campaign: Campaign) -> TurnResult:
        observed.append((state.call_id, turn.turn_id, len(state.turns), state.stage))
        return await base_stub(state, turn, campaign)

    monkeypatch.setenv("GEMINI_API_KEY", "dummy-key-for-dispatch-test")
    monkeypatch.setattr(turn_engine, "process_turn", spy_process_turn)

    report = await eval_turns.evaluate_turns(runs=2, live=True)
    assert report.mode == "live"
    assert report.passed is True
    assert len(observed) == 44
    # First turn of each run starts fresh with 0 prior turns and opening stage
    assert observed[0][1:] == ("T1", 0, "opening")
    assert observed[22][1:] == ("T1", 0, "opening")
    # Later turns see accumulated turns and progressed stage
    assert observed[21][1:] == ("T22", 21, "payment")

    # --stub overrides --live
    observed.clear()
    stub_report = await eval_turns.evaluate_turns(runs=1, live=True, force_stub=True)
    assert stub_report.mode == "stub"
    assert stub_report.passed is True
    assert observed == []


async def test_real_turn_engine_pipeline_with_stub_llm() -> None:
    """Verify eval_turns passes against the real gateway.turn_engine.process_turn merge/rules logic."""
    call_data = json.loads(eval_turns.DEFAULT_FIXTURE.read_text(encoding="utf-8"))
    expect_by_turn = {raw["turn_id"]: raw.get("expect") or {} for raw in call_data["turns"]}

    async def fake_llm(model: str, system: str, user: str, schema: dict) -> dict:
        # Extract the latest turn_id from the prompt line "LATEST turn to classify: T<n> (...)"
        for line in user.splitlines():
            if line.startswith("LATEST turn to classify: "):
                tid = line.split(": ", 1)[1].split()[0]
                break
        else:
            raise AssertionError("LATEST turn line missing from prompt")
        exp = expect_by_turn[tid]
        ticks = [{"id": cid, "status": "done"} for cid in exp.get("ticks") or []]
        ticks.extend({"id": cid, "status": "breached"} for cid in exp.get("breaches") or [])
        return {
            "stage": exp["stage"],
            "ticks": ticks,
            "objection_id": exp.get("objection") or "none",
            "next_question": "Ask about health conditions." if exp.get("next_question") else "",
            "info_ids": list(exp.get("info") or []),
            "troubleshoot_id": exp.get("troubleshoot") or "none",
            "fields": dict(exp.get("fields") or {}),
            "sentiment": "neutral",
        }

    async def wrapped_process_turn(state: CallState, turn: Turn, campaign: Campaign) -> TurnResult:
        return await turn_engine.process_turn(state, turn, campaign, llm_call=fake_llm)

    report = await eval_turns.evaluate_turns(runs=2, process_turn_fn=wrapped_process_turn)
    assert report.passed is True
    assert report.failed_triggers == []


def test_credentials_alone_never_select_live(monkeypatch: pytest.MonkeyPatch) -> None:
    """Real Gemini calls cost money: live mode needs an explicit --live, whatever the env holds."""
    monkeypatch.setenv("GEMINI_API_KEY", "dummy")
    monkeypatch.setenv("GEMINI_BACKEND", "vertex")
    monkeypatch.setenv("GCP_PROJECT", "dummy-project")
    monkeypatch.setenv("GOOGLE_GENAI_USE_VERTEXAI", "true")
    assert eval_turns.should_use_live() is False
    assert eval_turns.should_use_live(live=True) is True
    assert eval_turns.should_use_live(force_stub=True, live=True) is False


def test_live_without_credentials_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    for k in ("GEMINI_API_KEY", "GEMINI_BACKEND", "GCP_PROJECT", "GOOGLE_CLOUD_PROJECT", "GOOGLE_GENAI_USE_VERTEXAI"):
        monkeypatch.delenv(k, raising=False)
    with pytest.raises(RuntimeError):
        eval_turns.should_use_live(live=True)


def test_percentile_calculation() -> None:
    assert eval_turns.percentile([], 0.5) == 0.0
    assert eval_turns.percentile([42.0], 0.95) == 42.0
    xs = [float(i) for i in range(1, 11)]
    assert eval_turns.percentile(xs, 0.50) == pytest.approx(5.5)
    assert eval_turns.percentile(xs, 0.95) == pytest.approx(9.55)
