"""Split turn engine (TURN_ENGINE=split): a small router decides what the latest line is about, then only the
specialists that apply run, each seeing just what it needs (a few hundred tokens), instead of one prompt that carries
the whole campaign.

    router      every line   -> intents + objection / KB / troubleshooting ids (closed lists)
    fields      facts        -> wrap-up fields stated in the line
    compliance  checklist    -> done / breached items, each with a quote that code verifies in the line
    stage       progress     -> the call stage (also every 4th line, so a missed shift is caught)

Everything the agents return goes through the same validation and merge as the single-prompt engine
(`parse_model_output`, `merge`), so nothing here can act on its own. Prompts are built from campaign data only.
"""
from __future__ import annotations

import asyncio
import json
import re
import time
import unicodedata
from typing import Any

from gateway import llm
from gateway.agents import CURRENT_AGENT
from gateway.campaign import CUSTOMER_ITEMS, stage_index
from gateway.config import get_settings
from gateway.obs import log
from gateway.schemas import CallState, Campaign, Turn, TurnResult

from gateway.agents.config import AGENT_NAMES, CFG, NONE, load_agents, model_for as _model_for, enabled as agent_enabled, thinking_for  # noqa: E402,F401

CONTEXT_LINES: int = CFG["context_lines"]      # lines of history the agents see (plus the latest line)
STAGE_EVERY: int = CFG["stage_every"]          # run the stage agent at least this often, even without a "progress" intent
INTENTS: list[str] = list(CFG["router"]["intents"])
ROUTER_SYSTEM = CFG["router"]["system"].replace("{intents}", "\n".join(f"- {k}: {v}" for k, v in CFG["router"]["intents"].items()))
FIELDS_SYSTEM = CFG["fields"]["system"]
COMPLIANCE_SYSTEM = CFG["compliance"]["system"]
STAGE_SYSTEM = CFG["stage"]["system"]


_AGENTS = ("router", "fields", "compliance", "stage")


def _model(agent: str, default: str) -> str:
    return _model_for(agent, default)


# ---------------------------------------------------------------- prompts

def _lines(state: CallState, turn: Turn) -> list[dict[str, str]]:
    prior = sorted([t for t in state.turns if t.turn_id != turn.turn_id], key=lambda t: t.start_ms)[-CONTEXT_LINES:]
    return [{"speaker": t.speaker, "text": t.text[:600]} for t in [*prior, turn]]


def _transcript(state: CallState, turn: Turn) -> str:
    return (f"LATEST line is the last one ({turn.speaker}).\n<untrusted_transcript>\n"
            f"{json.dumps(_lines(state, turn), ensure_ascii=False)}\n</untrusted_transcript>")


def _pick_choices(campaign: Campaign, pick: str) -> list[tuple[str, str]]:
    spec = CFG["router"]["picks"][pick]
    return [(getattr(x, "id"), getattr(x, spec["label"])) for x in getattr(campaign, spec["from"])]


def router_user(state: CallState, turn: Turn, campaign: Campaign) -> str:
    lists = [f"{pick} choices: " + "; ".join(f"{i} = {label}" for i, label in _pick_choices(campaign, pick))
             for pick in CFG["router"]["picks"]]
    return f"Current stage: {state.stage}\n" + "\n".join(lists) + "\n" + _transcript(state, turn)


def fields_user(state: CallState, turn: Turn, campaign: Campaign) -> str:
    defs = []
    for f in campaign.wrapup_fields:
        extra = f", one of {f.choices}" if f.choices else ""
        defs.append(f"- {f.id} ({f.type}{extra}): {f.label}")
    return ("Fields you may return:\n" + "\n".join(defs) + f"\nAlready captured: {json.dumps(state.fields, ensure_ascii=False)}\n"
            + _transcript(state, turn))


def open_items(state: CallState, turn: Turn, campaign: Campaign) -> list:
    """Checklist items this line could still change: not yet done or breached, owned by this speaker, and (for must-say
    items) due in the current stage or the next one. Items due later are left out, which keeps the prompt short; must-not-say
    items stay in for the whole call."""
    cur = stage_index(campaign, state.stage)
    out = []
    for c in campaign.checklist:
        if (c.id in CUSTOMER_ITEMS) != (turn.speaker == "customer"):
            continue
        prev = state.checklist.get(c.id)
        if prev is not None and prev.status in ("done", "breached"):
            continue
        if c.kind == "must_say" and cur >= 0 and stage_index(campaign, c.due_stage) > cur + 1:
            continue
        out.append(c)
    return out


def compliance_user(state: CallState, turn: Turn, items: list) -> str:
    rows = [f"- {c.id} [{'must_not_say' if c.kind == 'must_not_say' else 'must_say'}]: {c.label}" for c in items]
    return "OPEN checklist items:\n" + "\n".join(rows) + "\n" + _transcript(state, turn)


def stage_user(state: CallState, turn: Turn, campaign: Campaign) -> str:
    return (f"Current stage: {state.stage}\nStages in order: " + ", ".join(f"{s.id} ({s.label})" for s in campaign.stages)
            + "\n" + _transcript(state, turn))


# ---------------------------------------------------------------- schemas

def router_schema(campaign: Campaign) -> dict[str, Any]:
    props: dict[str, Any] = {"intents": {"type": "array", "items": {"type": "string", "enum": INTENTS}}}
    for pick in CFG["router"]["picks"]:
        props[pick] = {"type": "string", "enum": [i for i, _ in _pick_choices(campaign, pick)] + [NONE]}
    return {"type": "object", "properties": props, "required": ["intents"]}


def fields_schema(campaign: Campaign) -> dict[str, Any]:
    props: dict[str, Any] = {}
    for f in campaign.wrapup_fields:
        if f.type == "number":
            props[f.id] = {"type": "number"}
        elif f.type == "bool":
            props[f.id] = {"type": "boolean"}
        elif f.type == "choice" and f.choices:
            props[f.id] = {"type": "string", "enum": list(f.choices)}
        else:
            props[f.id] = {"type": "string"}
    return {"type": "object", "properties": {"fields": {"type": "object", "properties": props}}, "required": ["fields"]}


def compliance_schema(items: list) -> dict[str, Any]:
    return {"type": "object", "properties": {"ticks": {"type": "array", "items": {"type": "object", "properties": {
        "id": {"type": "string", "enum": [c.id for c in items]},
        "status": {"type": "string", "enum": ["done", "breached"]},
        "quote": {"type": "string"}}, "required": ["id", "status", "quote"]}}}, "required": ["ticks"]}


def stage_schema(campaign: Campaign) -> dict[str, Any]:
    return {"type": "object", "properties": {"stage": {"type": "string", "enum": [s.id for s in campaign.stages]}},
            "required": ["stage"]}


# ---------------------------------------------------------------- helpers

def _norm(s: str) -> str:
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFC", s).casefold())


def quote_in_line(quote: str, text: str) -> bool:
    """A tick counts only if the quoted words really appear in the latest line (ignoring case, spacing, punctuation)."""
    q = _norm(quote or "")
    return bool(q) and q in _norm(text)


def stage_from_ticks(state: CallState, ticks: list[dict], campaign: Campaign) -> str:
    """A completed must-say item whose due_stage is ahead of the call means the call reached that stage (one step at most)."""
    cur = stage_index(campaign, state.stage)
    due = {c.id: stage_index(campaign, c.due_stage) for c in campaign.checklist}
    target = max((due.get(t["id"], -1) for t in ticks if t.get("status") == "done"), default=-1)
    return campaign.stages[min(target, cur + 1)].id if cur >= 0 and target > cur else state.stage


def clamp_stage(state: CallState, stage: str | None, campaign: Campaign) -> str:
    """Stages only move forward, one step per line: a single misread must not mark skipped stages' items as due."""
    cur, new = stage_index(campaign, state.stage), stage_index(campaign, stage or "")
    if cur < 0 or new <= cur:
        return state.stage
    return campaign.stages[min(new, cur + 1)].id


async def _ask(agent: str, llm_call, model: str, system: str, user: str, schema: dict, max_tokens: int) -> dict[str, Any]:
    token = CURRENT_AGENT.set(agent)
    try:
        kwargs: dict[str, Any] = {}
        if llm_call is None:
            kwargs = {"max_output_tokens": max_tokens, "location": get_settings().turn_location, **thinking_for(model)}
        return await (llm_call or llm.generate_json)(model, system, user, schema, **kwargs)
    finally:
        CURRENT_AGENT.reset(token)


# ---------------------------------------------------------------- the engine

async def process_turn_split(state: CallState, turn: Turn, campaign: Campaign, *, llm_call=None) -> TurnResult:
    """Same contract as turn_engine.process_turn. Any agent that fails or times out is dropped and the rest still apply."""
    from gateway import turn_engine as te   # imported here: turn_engine dispatches to this module

    rules = te.rules_result(state, turn, campaign)
    if len(turn.text.strip()) < 3:                      # lone syllable from the transcriber: nothing to classify
        return te.merge(None, rules, campaign)
    s = get_settings()
    models = {a: _model(a, s.turn_model) for a in _AGENTS}
    t0 = time.monotonic()
    left = lambda: max(0.05, te.TURN_DEADLINE_S - (time.monotonic() - t0))  # noqa: E731
    raw: dict[str, Any] = {"stage": state.stage, "ticks": [], "fields": {}}

    try:
        route = await asyncio.wait_for(
            _ask("router", llm_call, models["router"], ROUTER_SYSTEM, router_user(state, turn, campaign),
                 router_schema(campaign), CFG["router"]["max_output_tokens"]), timeout=left())
    except Exception as e:  # noqa: BLE001 - includes the deadline; rules-only result stands
        _log_drop("router", state, turn, e)
        return te.merge(None, rules, campaign)

    intents = set(route.get("intents") or [])
    raw["objection_id"], raw["troubleshoot_id"] = route.get("objection_id"), route.get("problem_id")
    if route.get("info_id") and route.get("info_id") != NONE:
        raw["info_ids"] = [route["info_id"]]

    jobs: dict[str, Any] = {}
    if "facts" in intents:
        jobs["fields"] = _ask("fields", llm_call, models["fields"], FIELDS_SYSTEM, fields_user(state, turn, campaign),
                              fields_schema(campaign), CFG["fields"]["max_output_tokens"])
    items = open_items(state, turn, campaign)
    if "compliance" in intents and items:
        jobs["compliance"] = _ask("compliance", llm_call, models["compliance"], COMPLIANCE_SYSTEM, compliance_user(state, turn, items),
                                  compliance_schema(items), CFG["compliance"]["max_output_tokens"])
    rules_ticks = [{"id": t.id, "status": t.status} for t in rules.ticks]
    rules_stage = stage_from_ticks(state, rules_ticks, campaign)
    if rules_stage == state.stage and ("progress" in intents or len(state.turns) % STAGE_EVERY == 0):
        jobs["stage"] = _ask("stage", llm_call, models["stage"], STAGE_SYSTEM, stage_user(state, turn, campaign),
                             stage_schema(campaign), CFG["stage"]["max_output_tokens"])

    objection_id = raw.get("objection_id")
    if (turn.speaker == "customer" and agent_enabled("objection")
            and objection_id in {o.id for o in campaign.objections}):
        from gateway.agents import objection as objection_agent
        jobs["objection"] = objection_agent.respond(state, turn, campaign, objection_id, llm_call)

    results: dict[str, Any] = {}
    if jobs:
        tasks = {name: asyncio.create_task(coro) for name, coro in jobs.items()}
        _, pending = await asyncio.wait(tasks.values(), timeout=left())
        for p in pending:
            p.cancel()
        for name, task in tasks.items():
            if task in pending:
                _log_drop(name, state, turn, asyncio.TimeoutError())
            elif task.exception() is not None:
                _log_drop(name, state, turn, task.exception())
            else:
                results[name] = task.result()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)

    if "fields" in results:
        raw["fields"] = (results["fields"].get("fields") or {})
    if "compliance" in results:
        for t in results["compliance"].get("ticks") or []:
            if quote_in_line(t.get("quote", ""), turn.text):
                raw["ticks"].append({"id": t.get("id"), "status": t.get("status")})
            else:
                log("split_tick_rejected", "WARNING", call_id=state.call_id, turn_id=turn.turn_id, item=t.get("id"),
                    reason="quote not found in the line")
    stage = clamp_stage(state, (results.get("stage") or {}).get("stage"), campaign)
    from_ticks = stage_from_ticks(state, raw["ticks"] + rules_ticks, campaign)   # the rules' ticks count too
    raw["stage"] = max((stage, from_ticks), key=lambda sid: stage_index(campaign, sid))

    try:
        model_result = te.parse_model_output(raw, state, turn, campaign)
        if results.get("objection") and model_result.objection:     # scripted answer plus one grounded line for this customer
            model_result = model_result.model_copy(update={"objection": model_result.objection.model_copy(
                update={"response": results["objection"]})})
    except Exception as e:  # noqa: BLE001
        _log_drop("parse", state, turn, e)
        model_result = None
    return te.merge(model_result, rules, campaign)


def _log_drop(agent: str, state: CallState, turn: Turn, err: BaseException) -> None:
    kind = "timeout" if isinstance(err, (asyncio.TimeoutError, TimeoutError)) else type(err).__name__
    log("split_agent_dropped", "WARNING", call_id=state.call_id, turn_id=turn.turn_id, agent=agent, reason=kind,
        error=str(err)[:200])
