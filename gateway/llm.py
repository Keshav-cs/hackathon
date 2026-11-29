"""Thin Gemini wrapper: one shared client, structured JSON calls. The key stays server-side."""
from __future__ import annotations

import asyncio
import contextvars
import json
import os
import time
from functools import lru_cache
from typing import Any

from gateway.agents import CURRENT_AGENT
from gateway.config import get_settings
from gateway.obs import log

# Ops monitoring labels for the `llm_call` event. Callers set them (call id, and a purpose such as "ask" or "wrapup");
# the split-engine agents set CURRENT_AGENT instead, which takes precedence. They only label log lines.
CALL_ID: contextvars.ContextVar[str | None] = contextvars.ContextVar("llm_call_id", default=None)
PURPOSE: contextvars.ContextVar[str | None] = contextvars.ContextVar("llm_purpose", default=None)


@lru_cache
def client(location: str | None = None):
    from google import genai

    s = get_settings()
    if s.use_vertexai:
        if s.gcp_project:
            return genai.Client(vertexai=True, project=s.gcp_project, location=location or s.gcp_location)
        if s.gemini_api_key:
            return genai.Client(vertexai=True, api_key=s.gemini_api_key)
        raise RuntimeError(
            "GOOGLE_GENAI_USE_VERTEXAI is enabled, but neither GCP_PROJECT nor GEMINI_API_KEY is set"
        )
    if not s.gemini_api_key:
        raise RuntimeError("GEMINI_API_KEY is not set (or set GOOGLE_GENAI_USE_VERTEXAI=true with GCP_PROJECT)")
    return genai.Client(api_key=s.gemini_api_key, http_options={"api_version": "v1beta"})


async def generate_json(
    model: str,
    system: str,
    user: str,
    schema: dict[str, Any],
    *,
    thinking_level: str | None = "minimal",
    cached_content: str | None = None,
    max_output_tokens: int = 1024,
    location: str | None = None,
) -> dict[str, Any]:
    """Call `model` with JSON-schema structured output and return the parsed object (raises on bad JSON)."""
    from google.genai import types

    cfg: dict[str, Any] = {
        "response_mime_type": "application/json",
        "response_json_schema": schema,
        "temperature": 0.1,
        "max_output_tokens": max_output_tokens,
    }
    if cached_content:
        cfg["cached_content"] = cached_content
    else:
        cfg["system_instruction"] = system
    if thinking_level:
        cfg["thinking_config"] = types.ThinkingConfig(thinking_level=thinking_level.upper())
    t0 = time.monotonic()
    outcome: dict[str, Any] = {"llm_status": "ok"}
    usage: dict[str, Any] = {}
    try:
        resp = await client(location).aio.models.generate_content(
            model=model, contents=user, config=types.GenerateContentConfig(**cfg)
        )
        usage = _log_usage(model, resp)
        outcome["finish_reason"] = _finish_reason(resp)
        text = resp.text or ""
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            outcome["llm_status"] = "invalid_output"
            raise
    except asyncio.CancelledError:      # the caller's deadline (asyncio.wait_for) cancelled this call
        outcome["llm_status"] = "cancelled"
        raise
    except Exception as e:
        if outcome["llm_status"] == "ok":
            outcome["llm_status"] = "error"
        outcome.update(_describe_error(e))
        raise
    finally:
        _log_call(model, location, max_output_tokens, t0, outcome, usage)


def _finish_reason(resp: Any) -> str | None:
    try:
        fr = resp.candidates[0].finish_reason
        return getattr(fr, "name", None) or (str(fr) if fr else None)
    except (AttributeError, IndexError, TypeError):
        return None


def _describe_error(e: BaseException) -> dict[str, Any]:
    """Class, HTTP code and a short message. Never the prompt: the SDK's error text is the API's own, truncated."""
    out: dict[str, Any] = {"error_class": type(e).__name__, "error_msg": " ".join(str(e).split())[:160]}
    code, status = getattr(e, "code", None), getattr(e, "status", None)
    if isinstance(code, int):
        out["http_code"] = code
    if isinstance(status, str):
        out["api_status"] = status
    return out


def _log_call(model: str, location: str | None, max_tokens: int, t0: float, outcome: dict[str, Any],
              usage: dict[str, Any]) -> None:
    """One structured line per model call attempt, success or failure (feeds the BigQuery ops views).
    Field names are unique and always the same type, because the log sink maps them to table columns."""
    try:
        s = get_settings()
        ok = outcome["llm_status"] == "ok"
        log("llm_call", "INFO" if ok else "WARNING",
            service="rta-gateway", revision=os.environ.get("K_REVISION", "local"),
            purpose=CURRENT_AGENT.get() or PURPOSE.get() or "unlabelled", call_id=CALL_ID.get(),
            engine=os.environ.get("TURN_ENGINE", "monolith"), model=model,
            backend="vertex" if s.use_vertexai else "api-key",
            location=(location or s.gcp_location) if s.use_vertexai else "api",
            latency_ms=int((time.monotonic() - t0) * 1000), max_output_tokens=max_tokens, **outcome, **usage)
    except Exception:  # noqa: BLE001 - monitoring must never break a model call
        pass


def _log_usage(model: str, resp: Any) -> dict[str, Any]:
    """Token counts per call (counts only, no text). `cached_tokens > 0` proves the context cache is hit."""
    u = getattr(resp, "usage_metadata", None)

    def n(name: str) -> int:
        return int(getattr(u, name, 0) or 0)

    prompt, cached = n("prompt_token_count"), n("cached_content_token_count")
    output, thoughts = n("candidates_token_count"), n("thoughts_token_count")
    cost = estimate_cost_inr(model, prompt, cached, output + thoughts)
    log("llm_usage", model=model, prompt_tokens=prompt, cached_tokens=cached, output_tokens=output,
        thoughts_tokens=thoughts, cost_inr=cost)
    return {"prompt_tokens": prompt, "cached_tokens": cached, "output_tokens": output, "thoughts_tokens": thoughts,
            "cost_inr": cost}


def estimate_cost_inr(model: str, prompt: int, cached: int, output: int) -> float | None:
    """Estimated cost of one call in rupees, or None when the model has no price set.

    Prices come from env, never hard-coded: LLM_PRICES_USD_PER_M is JSON {"model": [input, cached_input, output]}
    in USD per 1M tokens, and USD_INR is the exchange rate (default 88). Thought tokens bill at the output rate.
    """
    try:
        price = json.loads(os.environ.get("LLM_PRICES_USD_PER_M", "{}")).get(model)
        if not price:
            return None
        p_in, p_cached, p_out = (float(x) for x in price)
        usd = ((max(prompt - cached, 0)) * p_in + cached * p_cached + output * p_out) / 1_000_000
        return round(usd * float(os.environ.get("USD_INR", "88")), 6)
    except (ValueError, TypeError, AttributeError):
        return None
