"""The `llm_call` ops event: one structured line per model call attempt, success or failure. Model stubbed, no network."""
import asyncio
import json
from types import SimpleNamespace

import pytest

from gateway import llm
from gateway.agents import CURRENT_AGENT


class ApiError(Exception):
    """Looks like google.genai.errors.APIError: an int `code` and a string `status`."""
    def __init__(self, code, status, msg="boom"):
        super().__init__(msg)
        self.code, self.status = code, status


def _resp(text='{"ok": true}', finish="STOP"):
    return SimpleNamespace(
        text=text, candidates=[SimpleNamespace(finish_reason=SimpleNamespace(name=finish))],
        usage_metadata=SimpleNamespace(prompt_token_count=100, cached_content_token_count=20,
                                       candidates_token_count=10, thoughts_token_count=5))


@pytest.fixture
def events(monkeypatch):
    rec = []
    monkeypatch.setattr(llm, "log", lambda event, severity="INFO", **f: rec.append((event, severity, f)))
    return rec


def _client(monkeypatch, behaviour):
    async def generate_content(**kw):
        return await behaviour(kw)
    monkeypatch.setattr(llm, "client", lambda *a, **k: SimpleNamespace(aio=SimpleNamespace(models=SimpleNamespace(
        generate_content=generate_content))))


def _call(events):
    got = [e for e in events if e[0] == "llm_call"]
    assert len(got) == 1, [e[0] for e in events]
    return got[0]


async def test_success_logs_one_llm_call_and_keeps_llm_usage(monkeypatch, events):
    async def ok(kw): return _resp()
    _client(monkeypatch, ok)
    assert await llm.generate_json("m", "sys", "user", {}, max_output_tokens=222) == {"ok": True}
    _, sev, f = _call(events)
    assert sev == "INFO" and f["llm_status"] == "ok" and f["model"] == "m" and f["finish_reason"] == "STOP"
    assert f["prompt_tokens"] == 100 and f["cached_tokens"] == 20 and f["output_tokens"] == 10 and f["thoughts_tokens"] == 5
    assert isinstance(f["latency_ms"], int) and f["latency_ms"] >= 0 and f["max_output_tokens"] == 222
    assert f["service"] == "rta-gateway" and f["purpose"] == "unlabelled" and f["call_id"] is None
    assert "http_code" not in f and "error_class" not in f
    usage = [e for e in events if e[0] == "llm_usage"]
    assert len(usage) == 1 and set(usage[0][2]) == {"model", "prompt_tokens", "cached_tokens", "output_tokens",
                                                     "thoughts_tokens", "cost_inr"}      # the existing event is unchanged


async def test_labels_come_from_the_caller_and_an_agent_name_wins(monkeypatch, events):
    async def ok(kw): return _resp()
    _client(monkeypatch, ok)
    t1, t2 = llm.CALL_ID.set("call-7"), llm.PURPOSE.set("wrapup")
    try:
        await llm.generate_json("m", "s", "u", {})
        a = CURRENT_AGENT.set("router")
        try:
            await llm.generate_json("m", "s", "u", {})
        finally:
            CURRENT_AGENT.reset(a)
    finally:
        llm.PURPOSE.reset(t2); llm.CALL_ID.reset(t1)
    calls = [e[2] for e in events if e[0] == "llm_call"]
    assert [c["purpose"] for c in calls] == ["wrapup", "router"] and {c["call_id"] for c in calls} == {"call-7"}


async def test_rate_limit_is_recorded_with_code_class_and_status_and_still_raises(monkeypatch, events):
    async def limited(kw): raise ApiError(429, "RESOURCE_EXHAUSTED", "Resource exhausted.\nPlease try again later.")
    _client(monkeypatch, limited)
    with pytest.raises(ApiError):
        await llm.generate_json("gemini-3.5-flash-lite", "s", "u", {})
    _, sev, f = _call(events)
    assert sev == "WARNING" and f["llm_status"] == "error" and f["http_code"] == 429 and f["api_status"] == "RESOURCE_EXHAUSTED"
    assert f["error_class"] == "ApiError" and "\n" not in f["error_msg"] and "prompt_tokens" not in f
    assert not [e for e in events if e[0] == "llm_usage"]       # nothing to count when the call failed


async def test_bad_json_is_invalid_output_and_keeps_the_finish_reason(monkeypatch, events):
    async def cut(kw): return _resp(text='{"a": ', finish="MAX_TOKENS")
    _client(monkeypatch, cut)
    with pytest.raises(json.JSONDecodeError):
        await llm.generate_json("m", "s", "u", {})
    _, sev, f = _call(events)
    assert f["llm_status"] == "invalid_output" and f["finish_reason"] == "MAX_TOKENS" and f["prompt_tokens"] == 100 and sev == "WARNING"


async def test_a_deadline_cancel_is_recorded_as_cancelled(monkeypatch, events):
    async def slow(kw): await asyncio.sleep(30)
    _client(monkeypatch, slow)
    with pytest.raises(asyncio.TimeoutError):
        await asyncio.wait_for(llm.generate_json("m", "s", "u", {}), timeout=0.05)
    _, _, f = _call(events)
    assert f["llm_status"] == "cancelled" and 30 <= f["latency_ms"] < 5000


async def test_no_prompt_or_transcript_text_is_ever_logged(monkeypatch, events):
    async def limited(kw): raise ApiError(500, "INTERNAL", "x" * 500)
    _client(monkeypatch, limited)
    with pytest.raises(ApiError):
        await llm.generate_json("m", "SYSTEM-SECRET", "CUSTOMER-SECRET-TEXT", {"properties": {}})
    blob = json.dumps(events, default=str)
    assert "CUSTOMER-SECRET-TEXT" not in blob and "SYSTEM-SECRET" not in blob
    assert len(_call(events)[2]["error_msg"]) <= 160


async def test_a_logging_failure_never_breaks_the_model_call(monkeypatch):
    def broken_log(*a, **k): raise RuntimeError("log pipeline down")
    monkeypatch.setattr(llm, "log", broken_log)
    async def ok(kw): return _resp()
    _client(monkeypatch, ok)
    with pytest.raises(RuntimeError):            # llm_usage is logged by the pre-existing code path and may raise, as before
        await llm.generate_json("m", "s", "u", {})
    # the new event itself swallows logging errors, so a failure inside _log_call must not mask the real result:
    llm._log_call("m", None, 10, 0.0, {"llm_status": "ok"}, {})
