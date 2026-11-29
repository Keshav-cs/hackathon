from __future__ import annotations

import json
from types import SimpleNamespace

from gateway import llm
from gateway.ask import MIN_CACHE_CHARS, AskService, verify_quote
from gateway.campaign import load_campaign
from gateway.config import ROOT

CAMPAIGN = load_campaign(ROOT / "campaign" / "suraksha_health.yaml")
KB = {k.id: k.text for k in CAMPAIGN.kb}
GOOD_QUOTE = "refund of the premium paid"


def last_json_log(logs: list, message: str) -> dict:
    recs = [r for r in logs if r.get("message") == message]
    assert recs, f"no {message!r} log line"
    return recs[-1]


def fake_cache_client(monkeypatch, locations: list | None = None):
    async def create(**kw):
        return SimpleNamespace(name="cachedContents/1")

    def client(location=None):
        if locations is not None:
            locations.append(location)
        return SimpleNamespace(aio=SimpleNamespace(caches=SimpleNamespace(create=create)))

    monkeypatch.setattr(llm, "client", client)


# ---------------------------------------------------------------- Task 2: context cache

def test_shipped_kb_is_large_enough_to_cache():
    svc = AskService(CAMPAIGN, "m")
    assert len(svc.system) >= MIN_CACHE_CHARS


async def test_ask_passes_cache_name_when_kb_is_large(monkeypatch):
    calls = []

    async def recorder(model, system, user, schema, **kw):
        calls.append(kw)
        return {"answer": "30 days", "source": "free_look", "quote": GOOD_QUOTE}

    monkeypatch.setattr(llm, "generate_json", recorder)
    locations: list = []
    fake_cache_client(monkeypatch, locations)
    svc = AskService(CAMPAIGN, "m", location="global")
    ans = await svc.answer("free look kitne din?")
    assert calls[0]["cached_content"] == "cachedContents/1"
    assert calls[0]["location"] == "global" and locations == ["global"]  # cache and call share the location
    assert ans.source == "free_look"


async def test_expired_cache_retries_once_without_cache(monkeypatch):
    calls = []

    async def recorder(model, system, user, schema, **kw):
        calls.append(kw["cached_content"])
        if len(calls) == 1:
            raise Exception("cached content not found")
        return {"answer": "30 days", "source": "free_look", "quote": GOOD_QUOTE}

    monkeypatch.setattr(llm, "generate_json", recorder)
    fake_cache_client(monkeypatch)
    ans = await AskService(CAMPAIGN, "m").answer("free look kitne din?")
    assert ans.source == "free_look"
    assert calls == ["cachedContents/1", None]


async def test_non_cache_error_is_not_retried(monkeypatch):
    calls = []

    async def recorder(model, system, user, schema, **kw):
        calls.append(kw["cached_content"])
        raise Exception("boom")

    monkeypatch.setattr(llm, "generate_json", recorder)
    fake_cache_client(monkeypatch)
    ans = await AskService(CAMPAIGN, "m").answer("free look?")
    assert ans.source is None and ans.answer == "Not in the knowledge base"
    assert len(calls) == 1


async def test_generate_json_logs_usage(monkeypatch, rta_logs):
    usage = SimpleNamespace(prompt_token_count=5000, cached_content_token_count=4200,
                            candidates_token_count=30, thoughts_token_count=None)
    resp = SimpleNamespace(text='{"a":1}', usage_metadata=usage)

    async def generate_content(**kw):
        return resp

    fake = SimpleNamespace(aio=SimpleNamespace(models=SimpleNamespace(generate_content=generate_content)))
    monkeypatch.setattr(llm, "client", lambda location=None: fake)
    out = await llm.generate_json("m", "sys", "u", {"type": "object"})
    assert out == {"a": 1}
    rec = last_json_log(rta_logs, "llm_usage")
    assert rec["cached_tokens"] == 4200 and rec["prompt_tokens"] == 5000
    assert rec["output_tokens"] == 30 and rec["thoughts_tokens"] == 0 and rec["model"] == "m"
    assert rec["cost_inr"] is None  # no price configured for "m"


def test_estimate_cost_inr(monkeypatch):
    monkeypatch.setenv("LLM_PRICES_USD_PER_M", '{"m": [1.0, 0.1, 4.0]}')
    monkeypatch.setenv("USD_INR", "80")
    # 800 uncached*1 + 200 cached*0.1 + 100 out*4 = 1220 / 1e6 USD = 0.00122 USD * 80
    assert llm.estimate_cost_inr("m", 1000, 200, 100) == round(0.00122 * 80, 6)
    assert llm.estimate_cost_inr("other", 1000, 0, 0) is None
    monkeypatch.setenv("LLM_PRICES_USD_PER_M", "not json")
    assert llm.estimate_cost_inr("m", 1000, 0, 0) is None


# ---------------------------------------------------------------- Task 4: verified citations

def test_verify_quote_accepts_reformatted_exact_text():
    assert verify_quote("Refund of the  premium\npaid", KB["free_look"]) is not None


def test_verify_quote_rejects_paraphrase_and_short_quotes():
    assert verify_quote("you get all your money back", KB["free_look"]) is None
    assert verify_quote("30-day", KB["free_look"]) is None  # under 12 characters
    assert verify_quote("", KB["free_look"]) is None


def fake_llm(source: str, answer: str, quote: str | None):
    async def call(model, system, user, schema, **kw):
        out = {"answer": answer, "source": source}
        if quote is not None:
            out["quote"] = quote
        return out

    return call


async def test_verified_quote_is_returned():
    ans = await AskService(CAMPAIGN, "m", fake_llm("free_look", "30 days", GOOD_QUOTE)).answer("free look?")
    assert ans.quote == GOOD_QUOTE


async def test_unverified_quote_keeps_answer_drops_quote(rta_logs):
    svc = AskService(CAMPAIGN, "m", fake_llm("free_look", "30 days", "invented text that is not there"))
    ans = await svc.answer("my phone is 9876543210")
    assert ans.answer == "30 days" and ans.quote is None
    assert any(r["message"] == "ask_quote_unverified" for r in rta_logs)
    assert "9876543210" not in json.dumps(rta_logs)


async def test_troubleshooting_quote_is_verified_against_joined_steps():
    quote = "Wait 30 seconds and ask the customer to tap Resend OTP once."
    ans = await AskService(CAMPAIGN, "m", fake_llm("otp_not_received", "Resend once.", quote)).answer("otp?")
    assert ans.quote == quote


async def test_not_in_kb_has_no_quote():
    ans = await AskService(CAMPAIGN, "m", fake_llm("none", "", GOOD_QUOTE)).answer("weather?")
    assert ans.quote is None and ans.source is None


def test_ask_schema_requires_quote():
    from gateway.ask import ask_schema

    schema = ask_schema(CAMPAIGN)
    assert "quote" in schema["required"] and schema["properties"]["quote"]["type"] == "string"
