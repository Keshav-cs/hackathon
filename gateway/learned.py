"""Learned prompts: KB answers approved at one call's wrap-up, shown live on later calls (the closed loop).

Kept in process memory per campaign. The gateway runs as one instance, so every room sees them; a restart
clears them (production would keep them in Firestore and feed them from QA's gap scan too). A prompt never
fires in the call that created it, and only on a customer turn that contains one of its triggers.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from gateway.rules import normalize_text
from gateway.schemas import KbSuggestion, Turn

MAX_PER_CAMPAIGN = 50


@dataclass
class Learned:
    key: str  # "<from_call>:<suggestion id>", unique across calls
    suggestion: KbSuggestion
    from_call: str


@dataclass
class LearnedStore:
    by_campaign: dict[str, list[Learned]] = field(default_factory=dict)

    def add(self, campaign_id: str, s: KbSuggestion, from_call: str) -> Learned:
        items = self.by_campaign.setdefault(campaign_id, [])
        key = f"{from_call}:{s.id}"
        for item in items:
            if item.key == key:
                return item
        item = Learned(key=key, suggestion=s, from_call=from_call)
        items.append(item)
        del items[:-MAX_PER_CAMPAIGN]  # keep the newest
        return item

    def match(self, campaign_id: str, turn: Turn, call_id: str) -> Learned | None:
        if turn.speaker != "customer":
            return None
        padded = f" {normalize_text(turn.text)} "
        for item in reversed(self.by_campaign.get(campaign_id, [])):  # newest first
            if item.from_call == call_id:
                continue
            if any(f" {t} " in padded for t in item.suggestion.triggers):
                return item
        return None

    def clear(self) -> None:
        self.by_campaign.clear()


LEARNED = LearnedStore()
