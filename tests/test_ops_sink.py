"""Keeps the log sink filter, the table columns the setup script adds, and the fields the code logs in step.

The sink maps every log field name to one BigQuery column with one type. A field with no column, or one name used with two
different types, makes BigQuery drop the row, silently. These checks make that a failing test instead.
"""
import glob
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = (ROOT / "deploy/setup_analytics.sh").read_text(encoding="utf-8")
VIEWS = (ROOT / "deploy/bq_ops_views.sql").read_text(encoding="utf-8")

# Columns that already exist in the live table (from the original six events), with their types.
EXISTING = {"action": "STRING", "cached_tokens": "FLOAT", "call_id": "STRING", "disposition": "STRING", "evidence_turn": "STRING",
            "in_kb": "BOOLEAN", "item_id": "STRING", "kind": "STRING", "latency_ms": "FLOAT", "lead_id": "STRING", "llm_ms": "FLOAT",
            "message": "STRING", "model": "STRING", "output_tokens": "FLOAT", "prompt_id": "STRING", "prompt_kind": "STRING",
            "prompt_tokens": "FLOAT", "question_chars": "FLOAT", "queue_ms": "FLOAT", "replay": "BOOLEAN", "rules_ms": "FLOAT",
            "source": "STRING", "speaker": "STRING", "stage": "STRING", "status": "STRING", "stt_ms": "FLOAT", "t_ms": "FLOAT",
            "thoughts_tokens": "FLOAT", "total_ms": "FLOAT", "ts": "FLOAT", "turn_id": "STRING", "type": "STRING"}
ORIGINAL_EVENTS = {"prompt_shown", "command", "checklist_change", "ask_answered", "turn_latency", "llm_usage"}


def _filter_events():
    line = next(l for l in SCRIPT.splitlines() if l.startswith("FILTER="))
    return set(re.findall(r'\\"([a-z_]+)\\"', line.split("jsonPayload.message=")[1]))


def _added_columns():
    block = SCRIPT.split("add = {", 1)[1].split("\n}\n", 1)[0]
    return dict(re.findall(r'"([a-z_]+)": "(STRING|FLOAT|BOOLEAN)"', block))


def _logged_kwargs(event):
    for f in glob.glob(str(ROOT / "gateway/**/*.py"), recursive=True):
        m = re.search(r'\blog\(\s*"%s"(.*?)\)\s*\n' % event, Path(f).read_text(encoding="utf-8"), re.S)
        if m:
            return set(re.findall(r"\b([a-z_]+)\s*=(?!=)", m.group(1)))
    return None


def test_sink_filter_includes_the_ops_events_and_keeps_the_original_ones():
    events = _filter_events()
    assert ORIGINAL_EVENTS <= events
    for e in ("llm_call", "stt_session_error", "split_agent_dropped", "wrapup_saved", "turn_model_timeout", "kb_agent_error"):
        assert e in events


def test_added_columns_never_redefine_an_existing_column_with_another_type():
    added = _added_columns()
    clash = {k: (EXISTING[k], v) for k, v in added.items() if k in EXISTING and EXISTING[k] != v}
    assert not clash, clash


# Events the QA backend emits (qa_engine/ops_log.py and backend/app/logger.py in the QA repo), with the field names it sends.
# The QA repo's tests/test_ops_log.py checks the other half of this contract.
QA_EVENTS = {
    "stage_done": {"job_id", "stem", "stage", "elapsed_sec", "cost_usd", "call_id"},
    "stage_failed": {"job_id", "stem", "stage", "error", "will_retry", "attempt", "call_id"},
    "rta_score_accepted": {"stem", "job_id", "status", "turns", "call_id"},
    "qa_score_done": {"job_id", "stem", "elapsed_sec", "cost_usd", "qa_score", "call_result", "fatal_trigger", "param_count", "call_id"},
}
COMMON = {"severity", "message", "service", "revision"}


def test_qa_events_are_in_the_sink_and_every_field_they_send_has_a_column():
    known = {**EXISTING, **_added_columns()}
    assert set(QA_EVENTS) <= _filter_events()
    assert 'service_name=\\"${QA_SERVICE}\\"' in SCRIPT                       # the sink watches the QA service too
    for event, fields in QA_EVENTS.items():
        missing = fields - set(known) - COMMON
        assert not missing, f"{event}: no column for {sorted(missing)}"


def test_qa_llm_call_fields_all_have_columns():
    known = {**EXISTING, **_added_columns()}
    qa_llm_call = {"purpose", "call_id", "engine", "model", "backend", "llm_status", "latency_ms", "prompt_tokens",
                   "output_tokens", "cost_usd", "error_class", "error_msg", "http_code"}
    assert not (qa_llm_call - set(known) - COMMON)


def test_every_field_an_ops_event_logs_has_a_column_with_a_known_type():
    known = {**EXISTING, **_added_columns()}
    for event in sorted(_filter_events() - ORIGINAL_EVENTS - {"llm_call"} - set(QA_EVENTS)):
        kwargs = _logged_kwargs(event)
        assert kwargs is not None, f"no log call found for {event}"
        missing = kwargs - set(known) - {"event", "severity"}
        assert not missing, f"{event} logs field(s) with no declared column: {sorted(missing)}"


def test_no_event_in_the_sink_logs_a_conflicting_status_field():
    # `status` is a STRING column (checklist_change). handoff_posted logs an int `status`, so it must stay out of the sink.
    assert "handoff_posted" not in _filter_events()
    for event in _filter_events() - {"checklist_change"}:
        assert "status" not in (_logged_kwargs(event) or set()), event


def test_llm_call_fields_all_have_columns(monkeypatch):
    from gateway import llm
    rec = []
    monkeypatch.setattr(llm, "log", lambda event, severity="INFO", **f: rec.append((event, f)))
    llm._log_call("m", None, 10, 0.0, {"llm_status": "error", "finish_reason": "STOP", "error_class": "E", "error_msg": "x",
                                       "http_code": 429, "api_status": "RESOURCE_EXHAUSTED"},
                  {"prompt_tokens": 1, "cached_tokens": 0, "output_tokens": 1, "thoughts_tokens": 0, "cost_inr": 0.1})
    fields = rec[0][1]
    known = {**EXISTING, **_added_columns()}
    assert not (set(fields) - set(known)), sorted(set(fields) - set(known))


@pytest.mark.parametrize("view", ["v_ops_llm_calls", "v_ops_health_5m", "v_ops_model_scorecard", "v_ops_cost",
                                  "v_ops_failures_recent", "v_ops_turn_latency", "v_ops_stt_health", "v_ops_guardrails",
                                  "v_ops_handoff", "v_ops_call_scorecard", "v_qa_scores", "v_ops_qa_pipeline", "v_ops_qa_received"])
def test_ops_views_are_defined_and_replace_nothing_that_existed(view):
    assert f"CREATE OR REPLACE VIEW rta_analytics.{view} AS" in VIEWS
    assert "v_log" not in VIEWS.replace("v_ops_", "")      # views read the base table, so no existing view is replaced or redefined
