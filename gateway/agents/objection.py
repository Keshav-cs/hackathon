"""Objection agent: tailors the scripted answer to an objection for this customer, grounded in the knowledge base.

The router already picked the objection id. Code then gathers everything the model needs (the scripted answer, who the
customer is, what was captured so far, the best matching KB sections), so one model call is enough. The suggestion must
cite a KB section and a quote that code finds word for word in it; without that the scripted answer is used alone.
Nothing here replaces the script: the tailored line is added under it.
"""
from __future__ import annotations

import json
from typing import Any, Awaitable, Callable

from gateway import llm
from gateway.agents import CURRENT_AGENT
from gateway.agents.config import CFG, NONE, model_for, thinking_for
from gateway.agents.tools import CampaignTools
from gateway.ask import verify_quote
from gateway.brief import points
from gateway.config import get_settings
from gateway.obs import log
from gateway.schemas import CallState, Campaign, Turn


def objection_schema(tools: CampaignTools) -> dict[str, Any]:
    return {"type": "object", "properties": {
        "suggestion": {"type": "string"},
        "source": {"type": "string", "enum": list(tools.texts) + [NONE]},
        "quote": {"type": "string"}}, "required": ["suggestion", "source", "quote"]}


def build_user(state: CallState, turn: Turn, tools: CampaignTools, objection_id: str) -> str:
    prior = sorted([t for t in state.turns if t.turn_id != turn.turn_id], key=lambda t: t.start_ms)[-CFG["context_lines"]:]
    lines = [{"speaker": t.speaker, "text": t.text[:500]} for t in [*prior, turn]]
    found = tools.search_kb(f"{turn.text} {tools.get_rebuttal(objection_id) or ''}", k=2)
    return (f"Objection: {tools.get_rebuttal(objection_id)}\n{tools.lead_summary()}\n\nKB sections that may help:\n"
            + ("\n\n".join(tools.block(i) for i in found) or "(none found)")
            + f"\n\nLATEST line is the last one ({turn.speaker}).\n<untrusted_transcript>\n"
            f"{json.dumps(lines, ensure_ascii=False)}\n</untrusted_transcript>")


async def respond(state: CallState, turn: Turn, campaign: Campaign, objection_id: str,
                  llm_call: Callable[..., Awaitable[dict]] | None = None) -> str | None:
    """The full card text (scripted answer plus one grounded line for this customer), or None to keep the script alone."""
    tools = CampaignTools(campaign, state)
    scripted = next((o.response for o in campaign.objections if o.id == objection_id), None)
    if scripted is None:
        return None
    cfg = CFG["objection"]
    model = model_for("objection", get_settings().turn_model)
    token = CURRENT_AGENT.set("objection")
    try:
        extra = {"location": get_settings().turn_location} if llm_call is None else {}
        raw = await (llm_call or llm.generate_json)(model, cfg["system"], build_user(state, turn, tools, objection_id),
                                                    objection_schema(tools), max_output_tokens=cfg["max_output_tokens"],
                                                    **thinking_for(model), **extra)
    finally:
        CURRENT_AGENT.reset(token)
    suggestion, source = (raw.get("suggestion") or "").strip(), raw.get("source")
    if not suggestion or source not in tools.texts:
        return None
    if verify_quote(str(raw.get("quote") or ""), tools.texts[source]) is None:
        log("objection_agent_ungrounded", "WARNING", call_id=state.call_id, turn_id=turn.turn_id, source=source)
        return None
    log("objection_agent_grounded", call_id=state.call_id, turn_id=turn.turn_id, source=source)
    # Two short points on the card (gateway.brief clips each): the script's opening line, then the tailored line.
    return f"{points(scripted, 1)[0]}\nFor this customer: {suggestion}"
