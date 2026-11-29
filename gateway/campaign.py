"""Campaign + lead loading and the compact campaign summary given to the models."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import yaml

from gateway.config import ROOT
from gateway.schemas import Campaign, Lead

CUSTOMER_ITEMS = {"C2", "C7"}  # contracts section 5: tick on the customer's turn


@lru_cache
def load_campaign(path: str | Path) -> Campaign:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    return Campaign.model_validate(data)


def load_lead(lead_id: str | None = None) -> Lead:
    """Demo leads live in fixtures/. Unknown ids fall back to the demo lead."""
    for p in sorted((ROOT / "fixtures").glob("lead_*.json")):
        lead = Lead.model_validate_json(p.read_text(encoding="utf-8"))
        if lead_id is None or lead.lead_id == lead_id:
            return lead
    return Lead.model_validate_json((ROOT / "fixtures/lead_ankit.json").read_text(encoding="utf-8"))


def stage_index(campaign: Campaign, stage: str) -> int:
    ids = [s.id for s in campaign.stages]
    return ids.index(stage) if stage in ids else -1


def summary(campaign: Campaign) -> str:
    """Compact campaign description for the turn engine prompt (no KB bodies, to keep it fast)."""
    lines = [f"Campaign: {campaign.name} ({campaign.insurer}, product {campaign.product})."]
    lines.append("Stages in order: " + ", ".join(f"{s.id} ({s.label})" for s in campaign.stages))
    lines.append("Checklist:")
    for c in campaign.checklist:
        who = "customer" if c.id in CUSTOMER_ITEMS else "agent"
        kind = "MUST NOT SAY (breach if said)" if c.kind == "must_not_say" else "must say"
        lines.append(f"- {c.id} [{kind}, said by {who}, due in {c.due_stage}]: {c.label}. e.g. {'; '.join(c.keywords[:3])}")
    lines.append("Objections (customer pushback):")
    for o in campaign.objections:
        lines.append(f"- {o.id}: {o.label}. e.g. {'; '.join(o.triggers[:3])}")
    lines.append("Knowledge-base sections (info cards to show the agent):")
    for k in campaign.kb:
        lines.append(f"- {k.id}: {k.title}")
    lines.append("Troubleshooting (customer reports a payment/tech problem):")
    for t in campaign.troubleshooting:
        lines.append(f"- {t.id}: {t.title}. e.g. {'; '.join(t.triggers[:3])}")
    lines.append("Wrap-up fields:")
    for f in campaign.wrapup_fields:
        extra = f" one of {f.choices}" if f.choices else ""
        lines.append(f"- {f.id} ({f.type}{extra}): {f.label}")
    return "\n".join(lines)


def kb_text(campaign: Campaign) -> str:
    """KB + troubleshooting, for the ask model's cached context."""
    parts = []
    for k in campaign.kb:
        parts.append(f"[section id: {k.id}] {k.title}\n{k.text}")
    for t in campaign.troubleshooting:
        steps = "\n".join(f"{i}. {s}" for i, s in enumerate(t.steps, 1))
        parts.append(f"[section id: {t.id}] {t.title}\n{steps}")
    return "\n\n".join(parts)


def coerce_field(campaign: Campaign, fid: str, value) -> object | None:
    """Validate one extracted field against its wrap-up definition; None means drop it."""
    spec = next((f for f in campaign.wrapup_fields if f.id == fid), None)
    if spec is None or value is None or value == "":
        return None
    try:
        if spec.type == "number":
            if isinstance(value, str):
                value = value.replace(",", "").replace("Rs", "").replace("₹", "").strip()
            n = float(value)
            return int(n) if n.is_integer() else n
        if spec.type == "bool":
            return bool(value) if not isinstance(value, str) else value.lower() in ("true", "yes", "1")
        if spec.type == "choice":
            v = str(value).strip().lower()
            return v if spec.choices and v in spec.choices else None
        return str(value).strip()[:300]
    except (TypeError, ValueError):
        return None


def to_json(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)
