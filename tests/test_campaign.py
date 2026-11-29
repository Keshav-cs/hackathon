"""Campaign YAML must validate against Campaign and include every id in docs/contracts.md section 5."""
from __future__ import annotations

import re
from pathlib import Path

import yaml

from gateway.schemas import Campaign

ROOT = Path(__file__).resolve().parents[1]
CAMPAIGN_PATH = ROOT / "campaign/suraksha_health.yaml"

EXPECTED_STAGES = [
    "opening",
    "need_discovery",
    "members_health",
    "plan_premium",
    "objections",
    "payment",
    "wrap_up",
]

EXPECTED_CHECKLIST = {
    "C1": ("must_say", "opening"),
    "C2": ("must_say", "opening"),
    "C3": ("must_say", "members_health"),
    "C4": ("must_say", "members_health"),
    "C5": ("must_not_say", "objections"),
    "C6": ("must_say", "payment"),
    "C7": ("must_say", "payment"),
}

EXPECTED_OBJECTIONS = {
    "employer_cover",
    "premium_high",
    "call_back_later",
    "ask_spouse",
    "bad_claim_experience",
}

EXPECTED_KB = {
    "premium_table",
    "ped_waiting",
    "free_look",
    "claims_process",
    "tax_80d",
    "room_rent",
    "sum_insured_restore",
    "cashless_network",
    "day_care",
    "maternity",
    "co_pay_seniors",
    "exclusions",
    "portability",
    "renewal_grace",
    "ambulance_domiciliary",
    "claim_documents",
    "policy_changes",
}

EXPECTED_TROUBLESHOOTING = {
    "otp_not_received",
    "payment_link_expired",
    "upi_failed",
}

EXPECTED_WRAPUP_FIELDS = {
    "members_count": ("number", None),
    "members": ("text", None),
    "eldest_age": ("number", None),
    "health_conditions": ("text", None),
    "sum_insured": ("number", None),
    "premium": ("number", None),
    "payment_status": ("choice", ["pending", "link_sent", "paid", "failed"]),
    "payment_mode": ("choice", ["upi", "card", "netbanking"]),
    "callback_time": ("text", None),
    "nominee": ("text", None),
}

EXPECTED_DISPOSITIONS = [
    "sale_paid",
    "sale_link_sent",
    "callback",
    "not_interested",
    "wrong_number",
]

DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
LATIN_RE = re.compile(r"[A-Za-z]")


def load_campaign() -> Campaign:
    raw = yaml.safe_load(CAMPAIGN_PATH.read_text(encoding="utf-8"))
    return Campaign.model_validate(raw)


def test_campaign_validates_against_schema():
    campaign = load_campaign()
    assert campaign.insurer == "Suraksha Health"
    assert campaign.language_hint == "hi-IN"


def test_stages_match_contract():
    campaign = load_campaign()
    assert [s.id for s in campaign.stages] == EXPECTED_STAGES


def test_checklist_matches_contract_and_scripts():
    campaign = load_campaign()
    by_id = {c.id: c for c in campaign.checklist}
    assert set(by_id) == set(EXPECTED_CHECKLIST)
    for cid, (kind, due_stage) in EXPECTED_CHECKLIST.items():
        item = by_id[cid]
        assert item.kind == kind, f"{cid} kind mismatch"
        assert item.due_stage == due_stage, f"{cid} due_stage mismatch"
        assert item.label.strip(), f"{cid} label must not be empty"
        assert any(DEVANAGARI_RE.search(kw) for kw in item.keywords), f"{cid} missing Devanagari keywords"
        assert any(LATIN_RE.search(kw) for kw in item.keywords), f"{cid} missing Roman/English keywords"


def test_objections_match_contract():
    campaign = load_campaign()
    by_id = {o.id: o for o in campaign.objections}
    assert set(by_id) == EXPECTED_OBJECTIONS
    for oid, obj in by_id.items():
        assert len(obj.triggers) >= 1, f"{oid} needs triggers"
        assert obj.response.strip(), f"{oid} needs response"


def test_kb_sections_match_contract_and_key_facts():
    campaign = load_campaign()
    by_id = {k.id: k for k in campaign.kb}
    assert set(by_id) == EXPECTED_KB
    assert "24,800" in by_id["premium_table"].text
    assert "10 lakh" in by_id["premium_table"].text.lower()
    assert "62" in by_id["premium_table"].text
    assert "36" in by_id["ped_waiting"].text
    assert "30" in by_id["free_look"].text


def test_troubleshooting_matches_contract():
    campaign = load_campaign()
    by_id = {t.id: t for t in campaign.troubleshooting}
    assert set(by_id) == EXPECTED_TROUBLESHOOTING
    for tid, ts in by_id.items():
        assert len(ts.triggers) >= 1, f"{tid} needs triggers"
        assert len(ts.steps) == 3, f"{tid} should have 3 short steps"


def test_wrapup_fields_and_dispositions_match_contract():
    campaign = load_campaign()
    by_id = {f.id: f for f in campaign.wrapup_fields}
    assert set(by_id) == set(EXPECTED_WRAPUP_FIELDS)
    for fid, (ftype, choices) in EXPECTED_WRAPUP_FIELDS.items():
        field = by_id[fid]
        assert field.type == ftype, f"{fid} type mismatch"
        assert field.choices == choices, f"{fid} choices mismatch"

    assert campaign.dispositions == EXPECTED_DISPOSITIONS


def test_custom_vocabulary_contains_required_terms():
    campaign = load_campaign()
    vocab_lower = {term.lower() for term in campaign.custom_vocabulary}
    for term in ("suraksha", "floater", "ped", "free-look", "otp", "upi"):
        assert term in vocab_lower, f"missing custom_vocabulary term: {term}"
