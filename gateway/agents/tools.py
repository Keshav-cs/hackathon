"""Read-only tools over the campaign, for the KB and objection agents.

An agent may ask for a tool (by name and one text argument) but never runs it: this module does, so a model can only
read what the campaign file already holds. Nothing here writes state or triggers an action.
"""
from __future__ import annotations

from gateway.ask import section_texts
from gateway.rules import normalize_text
from gateway.schemas import CallState, Campaign

TOOL_NAMES = ("search_kb", "read_section", "get_rebuttal")
_STOP = {"the", "and", "for", "are", "can", "does", "with", "what", "how", "any", "this", "that", "ye", "hai", "hain", "kya",
         "ka", "ki", "ke", "ko", "se", "me", "mein", "kitne", "kitna", "aur", "nahi", "toh", "bhi", "hoga", "hota", "ho",
         "mujhe", "aap", "main", "tha", "thi"}
SECTION_CHARS = 1400


def _tokens(text: str) -> set[str]:
    return {t for t in normalize_text(text).split() if len(t) >= 3 and t not in _STOP}


class CampaignTools:
    def __init__(self, campaign: Campaign, state: CallState | None = None):
        self.campaign = campaign
        self.state = state
        self.texts = section_texts(campaign)
        self.titles = {k.id: k.title for k in campaign.kb} | {t.id: t.title for t in campaign.troubleshooting}
        self._tok = {sid: (_tokens(self.titles[sid]), _tokens(txt)) for sid, txt in self.texts.items()}
        self._objections = {o.id: o for o in campaign.objections}

    # ------------------------------------------------------------ what the agent is told about
    def catalogue(self) -> str:
        return ("Tools you may request (one text argument each): "
                "search_kb <words> finds the best matching sections; read_section <section id> returns one section; "
                "get_rebuttal <objection id> returns the scripted answer to a customer objection.")

    def titles_line(self) -> str:
        return "; ".join(f"{sid} = {title}" for sid, title in self.titles.items())

    def objection_ids_line(self) -> str:
        return "; ".join(f"{o.id} = {o.label}" for o in self._objections.values())

    # ------------------------------------------------------------ the tools
    def search_kb(self, query: str, k: int = 3) -> list[str]:
        """Section ids ranked by how many normalised words the query shares with the title (counted double) and text."""
        q = _tokens(query)
        scored = []
        for sid, (title_tok, text_tok) in self._tok.items():
            score = 2 * len(q & title_tok) + len(q & text_tok)
            if score:
                scored.append((score, sid))
        return [sid for _, sid in sorted(scored, key=lambda x: (-x[0], x[1]))[:k]]

    def read_section(self, sid: str) -> str | None:
        sid = (sid or "").strip()
        return self.texts.get(sid)

    def get_rebuttal(self, oid: str) -> str | None:
        o = self._objections.get((oid or "").strip())
        return f"{o.label}: {o.response}" if o else None

    def lead_summary(self) -> str:
        """Who the customer is and what has been captured so far (empty when no call state is attached)."""
        if self.state is None:
            return ""
        lead = self.state.lead
        members = ", ".join(f"{m.relation} {m.age}" for m in lead.members)
        parts = [f"Lead: {lead.name}, {lead.age}, {lead.city}; interest: {lead.interest}"]
        if members:
            parts.append(f"people on the lead: {members}")
        if lead.existing_cover:
            parts.append(f"existing cover: {lead.existing_cover}")
        if self.state.fields:
            parts.append(f"captured on this call: {self.state.fields}")
        return "; ".join(parts)

    # ------------------------------------------------------------ run one requested tool
    def run(self, name: str, arg: str) -> str:
        """The text block an agent gets back for one request. Unknown tools or ids return a short 'not found' note."""
        if name == "search_kb":
            ids = self.search_kb(arg)
            return "\n\n".join(self.block(i) for i in ids) or f"search_kb '{arg[:60]}': no matching section"
        if name == "read_section":
            return self.block(arg.strip()) if self.read_section(arg) else f"read_section '{arg[:40]}': no such section id"
        if name == "get_rebuttal":
            return self.get_rebuttal(arg) or f"get_rebuttal '{arg[:40]}': no such objection id"
        return f"unknown tool '{name[:30]}'"

    def block(self, sid: str) -> str:
        return f"[section id: {sid}] {self.titles.get(sid, '')}\n{(self.texts.get(sid) or '')[:SECTION_CHARS]}"
