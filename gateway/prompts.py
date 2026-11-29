"""Turn a TurnResult into agent-screen events, applying contracts section 3:
priority (alert 0 ... info/troubleshoot 4), at most 2 prompts shown, same kind replaces.
"""
from __future__ import annotations

import itertools
from dataclasses import dataclass, field

from gateway.brief import two_points
from gateway.campaign import stage_index
from gateway.schemas import (
    PROMPT_PRIORITY, CallState, Campaign, EvChecklist, EvFields, EvPrompt, EvPromptClear, EvStage, Tick, Turn,
    TurnResult,
)

MAX_SHOWN = 2
# How many final turns a prompt lives after it is shown. Compliance prompts live until satisfied.
TTL_TURNS = {"alert": 1, "next_question": 2, "objection": 3, "info": 3, "troubleshoot": 3}


@dataclass
class _Shown:
    prompt: EvPrompt
    seq: int  # turn sequence number when shown
    order: int  # insertion order, for tie-breaks


@dataclass
class PromptBoard:
    max_shown: int = MAX_SHOWN
    shown: dict[str, _Shown] = field(default_factory=dict)
    _ids: itertools.count = field(default_factory=lambda: itertools.count(1))
    _order: itertools.count = field(default_factory=lambda: itertools.count())

    def new_id(self, kind: str) -> str:
        return f"p-{kind}-{next(self._ids)}"

    def by_kind(self, kind: str) -> EvPrompt | None:
        return next((s.prompt for s in self.shown.values() if s.prompt.kind == kind), None)

    def remove(self, prompt_id: str, t_ms: int) -> list[EvPromptClear]:
        if self.shown.pop(prompt_id, None) is None:
            return []
        return [EvPromptClear(prompt_id=prompt_id, t_ms=t_ms)]

    def add(self, prompt: EvPrompt, seq: int) -> list:
        """Show `prompt`. Same kind replaces; if full, evict the lowest priority (oldest on ties) or drop the new one."""
        out: list = []
        old = self.by_kind(prompt.kind)
        if old:
            out += self.remove(old.prompt_id, prompt.t_ms)
        if len(self.shown) >= self.max_shown:
            worst = max(self.shown.values(), key=lambda s: (PROMPT_PRIORITY[s.prompt.kind], -s.order))
            if PROMPT_PRIORITY[prompt.kind] <= PROMPT_PRIORITY[worst.prompt.kind]:
                out += self.remove(worst.prompt.prompt_id, prompt.t_ms)
            else:
                return out  # board full of higher-priority prompts: don't show
        self.shown[prompt.prompt_id] = _Shown(prompt, seq, next(self._order))
        out.append(prompt)
        return out

    def expire(self, seq: int, t_ms: int) -> list[EvPromptClear]:
        out: list[EvPromptClear] = []
        for pid, s in list(self.shown.items()):
            ttl = TTL_TURNS.get(s.prompt.kind)
            if ttl is not None and seq - s.seq >= ttl:
                out += self.remove(pid, t_ms)
        return out


def checklist_items(state: CallState, campaign: Campaign) -> list[Tick]:
    return [state.checklist.get(c.id) or Tick(id=c.id, status="pending") for c in campaign.checklist]


def apply_result(
    state: CallState, turn: Turn, result: TurnResult, campaign: Campaign, board: PromptBoard, seq: int, t_ms: int
) -> list:
    """Update `state` from `result` and return the events to send, in order."""
    ev: list = []
    ev += board.expire(seq, t_ms)

    # Stage only moves forward.
    if stage_index(campaign, result.stage) > stage_index(campaign, state.stage):
        state.stage = result.stage
        ev.append(EvStage(stage=state.stage, t_ms=t_ms))

    items = {c.id: c for c in campaign.checklist}
    for c in campaign.checklist:
        state.checklist.setdefault(c.id, Tick(id=c.id, status="pending"))
    changed = False
    new_breaches: list[str] = []
    for t in result.ticks:
        cur = state.checklist[t.id]
        if t.status == "breached" and cur.status != "breached":
            state.checklist[t.id] = Tick(id=t.id, status="breached", evidence_turn=t.evidence_turn or turn.turn_id)
            new_breaches.append(t.id)
            changed = True
        elif t.status == "done" and cur.status in ("pending", "due"):
            state.checklist[t.id] = Tick(id=t.id, status="done", evidence_turn=t.evidence_turn or turn.turn_id)
            changed = True
    now_idx = stage_index(campaign, state.stage)
    for cid, item in items.items():
        if item.kind == "must_say" and state.checklist[cid].status == "pending" and stage_index(campaign, item.due_stage) <= now_idx:
            state.checklist[cid] = Tick(id=cid, status="due", evidence_turn=turn.turn_id)
            changed = True
    if changed:
        ev.append(EvChecklist(items=checklist_items(state, campaign), t_ms=t_ms))

    # Prompts, highest priority first so lower ones are the ones dropped when the board is full.
    if new_breaches and result.alert:
        ev += board.add(EvPrompt(prompt_id=board.new_id("alert"), kind="alert", title="Compliance alert",
                                 body=two_points(result.alert.text), source=f"checklist:{new_breaches[0]}",
                                 evidence_turn=turn.turn_id, t_ms=t_ms), seq)

    due = [cid for cid in items if state.checklist[cid].status == "due"]
    current = board.by_kind("compliance")
    want_source = "checklist:" + ",".join(due) if due else None
    if current and current.source != want_source:
        ev += board.remove(current.prompt_id, t_ms)
        current = None
    if due and current is None:
        labels = [items[c].label for c in due]
        ev += board.add(EvPrompt(prompt_id=board.new_id("compliance"), kind="compliance",
                                 title="Due now: " + labels[0] + (f" (+{len(labels) - 1} more)" if len(labels) > 1 else ""),
                                 body=two_points("\n".join(f"{c}: {items[c].label}" for c in due)),
                                 source=want_source, evidence_turn=turn.turn_id, t_ms=t_ms), seq)

    def show(kind: str, title: str, body: str, source: str | None) -> None:
        body = two_points(body)  # every suggestion: at most two short points
        cur = board.by_kind(kind)
        if cur and source and cur.source == source and cur.body == body:
            return  # same card with the same text already showing; don't churn it (a changed body replaces it)
        ev.extend(board.add(EvPrompt(prompt_id=board.new_id(kind), kind=kind, title=title, body=body,
                                     source=source, evidence_turn=turn.turn_id, t_ms=t_ms), seq))

    if result.objection:
        o = next((o for o in campaign.objections if o.id == result.objection.id), None)
        if o:
            show("objection", f"Objection: {o.label}", result.objection.response or o.response, f"objection:{o.id}")
    if result.next_question:
        show("next_question", "Ask next", result.next_question, None)
    for kid in result.info_ids[:1]:
        k = next((k for k in campaign.kb if k.id == kid), None)
        if k:
            show("info", k.title, k.text, f"kb:{k.id}")
    if result.troubleshoot_id:
        t = next((t for t in campaign.troubleshooting if t.id == result.troubleshoot_id), None)
        if t:
            show("troubleshoot", t.title, "\n".join(f"{i}. {s}" for i, s in enumerate(t.steps, 1)), f"kb:{t.id}")

    changed_fields = {k: v for k, v in result.fields.items() if state.fields.get(k) != v}
    if changed_fields:
        state.fields.update(changed_fields)
        ev.append(EvFields(fields=changed_fields, source_turns=[turn.turn_id], t_ms=t_ms))
    return ev
