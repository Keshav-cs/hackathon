"""Knowledge-base agent: answers an agent's question using campaign tools instead of reading the whole KB every time.

Flow: code prefetches the best matching sections for the question; the model answers from those notes, or asks for more
(`need`: a tool name and one argument); code runs the tools and the model answers again (at most `kb.max_rounds`
rounds). The answer must cite one section id and a quote that code finds word for word in that section, otherwise the
quote is dropped; if no section supports an answer the reply is "Not in the knowledge base", as with AskService.

It returns None when the model fails, so AskService can fall back to its single-call path. Tool use here goes through
structured output (a closed list of tool names), which works with any model; native function calling can replace it later.
"""
from __future__ import annotations

import json
from typing import Any, Awaitable, Callable

from gateway import llm
from gateway.agents import CURRENT_AGENT
from gateway.agents.config import CFG, NONE, model_for, thinking_for
from gateway.agents.tools import TOOL_NAMES, CampaignTools
from gateway.ask import NOT_IN_KB, verify_quote
from gateway.brief import two_points
from gateway.obs import log
from gateway.schemas import Campaign, EvAskAnswer


def kb_schema(tools: CampaignTools) -> dict[str, Any]:
    return {"type": "object", "properties": {
        "answer": {"type": "string"},
        "source": {"type": "string", "enum": list(tools.texts) + [NONE]},
        "quote": {"type": "string"},
        "need": {"type": "array", "items": {"type": "object", "properties": {
            "tool": {"type": "string", "enum": list(TOOL_NAMES)}, "arg": {"type": "string"}}, "required": ["tool", "arg"]}},
    }, "required": ["answer", "source", "quote"]}


class KbAgent:
    def __init__(self, campaign: Campaign, model: str, llm_call: Callable[..., Awaitable[dict]] | None = None,
                 location: str | None = None):
        self.campaign, self.model, self.location = campaign, model_for("kb", model), location
        self.llm_call = llm_call or llm.generate_json
        self.tools = CampaignTools(campaign)
        self.cfg = CFG["kb"]

    def _user(self, question: str, notes: list[str], rounds_left: int) -> str:
        more = (f"You may request tools in `need` ({rounds_left} round(s) left). " + self.tools.catalogue()
                if rounds_left > 0 else "No more tool requests are possible: answer now or return source none.")
        return (f"Section ids: {self.tools.titles_line()}\n{more}\n\nNOTES SO FAR:\n" + "\n\n".join(notes) +
                f"\n\n<untrusted_question>{question}</untrusted_question>")

    async def _call(self, user: str) -> dict[str, Any]:
        token = CURRENT_AGENT.set("kb")
        try:
            extra = {"location": self.location} if self.llm_call is llm.generate_json and self.location else {}
            return await self.llm_call(self.model, self.cfg["system"], user, kb_schema(self.tools),
                                       max_output_tokens=self.cfg["max_output_tokens"], **thinking_for(self.model), **extra)
        finally:
            CURRENT_AGENT.reset(token)

    async def answer(self, question: str, t_ms: int = 0) -> EvAskAnswer | None:
        question = question.strip()[:500]
        notes = ["Best matches for the question (from search_kb):\n" +
                 ("\n\n".join(self.tools.block(i) for i in self.tools.search_kb(question, k=int(self.cfg.get("prefetch", 3)))) or "(none)")]
        rounds = max(1, int(self.cfg.get("max_rounds", 1)))
        try:
            raw: dict[str, Any] = {}
            for r in range(rounds):
                raw = await self._call(self._user(question, notes, rounds - r - 1))
                need = [n for n in (raw.get("need") or []) if isinstance(n, dict)][:2]
                if raw.get("source") != NONE or not need or r == rounds - 1:
                    break
                for n in need:
                    notes.append(f"Result of {n.get('tool')} '{str(n.get('arg'))[:60]}':\n{self.tools.run(str(n.get('tool')), str(n.get('arg') or ''))}")
        except Exception as e:  # noqa: BLE001 - the caller falls back to the single-call Ask
            log("kb_agent_error", "ERROR", error=f"{type(e).__name__}: {str(e)[:300]}")
            return None
        source, answer = raw.get("source"), (raw.get("answer") or "").strip()
        if source in self.tools.texts and answer:
            quote = verify_quote(str(raw.get("quote") or ""), self.tools.texts[source])
            if raw.get("quote") and quote is None:
                log("kb_agent_quote_unverified", "WARNING", source=source)
            return EvAskAnswer(question=question, answer=two_points(answer), source=source, quote=quote, t_ms=t_ms)
        return EvAskAnswer(question=question, answer=NOT_IN_KB, source=None, t_ms=t_ms)
