"""Loads and checks gateway/agents/agents.yaml: prompts, intents, closed-list picks, token limits, per-agent switches."""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

NONE = "none"
AGENTS_FILE = Path(__file__).with_name("agents.yaml")
_CORE = ("router", "fields", "compliance", "stage")        # always present
_OPTIONAL = ("objection", "kb")                            # may be switched off
AGENT_NAMES = _CORE + _OPTIONAL
_PICKS = {"objection_id": "objections", "info_id": "kb", "problem_id": "troubleshooting"}   # pick name -> campaign list
_ENV_SWITCH = {"objection": "OBJECTION_AGENT", "kb": "KB_AGENT"}


@lru_cache
def load_agents(path: str | None = None) -> dict[str, Any]:
    """Read and check agents.yaml. Fails loudly on a bad file."""
    p = Path(path) if path else AGENTS_FILE
    cfg = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    for name in _CORE + tuple(n for n in _OPTIONAL if n in cfg):
        a = cfg.get(name)
        if not isinstance(a, dict) or not str(a.get("system", "")).strip() or not isinstance(a.get("max_output_tokens"), int):
            raise ValueError(f"{p.name}: agent '{name}' needs a system prompt and an integer max_output_tokens")
        if "untrusted_" not in a["system"]:
            raise ValueError(f"{p.name}: the '{name}' prompt must keep the untrusted_transcript / untrusted_question warning")
    router = cfg["router"]
    if not router.get("intents") or "{intents}" not in router["system"]:
        raise ValueError(f"{p.name}: router needs intents and an {{intents}} placeholder in its system prompt")
    for pick, src in (router.get("picks") or {}).items():
        if _PICKS.get(pick) != (src or {}).get("from"):
            raise ValueError(f"{p.name}: router pick '{pick}' must come from '{_PICKS.get(pick)}'")
    cfg.setdefault("context_lines", 3)
    cfg.setdefault("stage_every", 6)
    return cfg


CFG = load_agents(os.environ.get("AGENTS_FILE"))


def model_for(agent: str, default: str) -> str:
    """<AGENT>_MODEL env (e.g. KB_MODEL) wins, then ROUTER_MODEL / SPECIALIST_MODEL, then agents.yaml, then the default."""
    env = os.environ.get(f"{agent.upper()}_MODEL") or os.environ.get("ROUTER_MODEL" if agent == "router" else "SPECIALIST_MODEL")
    return env or (CFG.get(agent) or {}).get("model") or default


def enabled(agent: str) -> bool:
    """Optional agents (objection, kb): the env switch (OBJECTION_AGENT / KB_AGENT = 1 or 0) wins, then `enabled` in the YAML."""
    env = os.environ.get(_ENV_SWITCH.get(agent, ""), "").strip().lower()
    if env in ("1", "true", "on", "yes"):
        return agent in CFG
    if env in ("0", "false", "off", "no"):
        return False
    return bool((CFG.get(agent) or {}).get("enabled", False))


def thinking_for(model: str) -> dict[str, str]:
    """gemini-3.8-flash rejects the default `minimal` thinking level; give it `low`."""
    return {"thinking_level": "low"} if "3.8" in model else {}
