"""Tests for gateway/rules.py deterministic compliance checklist matcher."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from gateway.rules import match_turn, normalize_text
from gateway.schemas import ChecklistItem, Tick, Turn

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def checklist() -> list[ChecklistItem]:
    """C1-C7 checklist fixture with Hinglish, Devanagari, and English keywords."""
    return [
        ChecklistItem(
            id="C1",
            label="Agent's name, company and recorded-call disclosure",
            due_stage="opening",
            kind="must_say",
            keywords=[
                "quality ke liye record",
                "call record ho rahi",
                "record ho rahi hai",
                "recorded for quality",
                "call is being recorded",
                "कॉल रिकॉर्ड हो रही है",
            ],
        ),
        ChecklistItem(
            id="C2",
            label="Customer agrees to continue",
            due_stage="opening",
            kind="must_say",
            keywords=[
                "haan theek hai",
                "haan boliye",
                "ji boliye",
                "haan baat kar sakte hain",
                "theek hai bataiye",
                "yes go ahead",
                "sure go ahead",
                "हाँ ठीक है",
            ],
        ),
        ChecklistItem(
            id="C3",
            label="Health conditions asked for the members",
            due_stage="members_health",
            kind="must_say",
            keywords=[
                "koi health condition",
                "koi bimari",
                "sugar bp",
                "koi medical history",
                "koi dawai chal rahi",
                "any health condition",
                "any medical condition",
                "कोई बीमारी",
            ],
        ),
        ChecklistItem(
            id="C4",
            label="Pre-existing disease waiting period disclosed (36 months)",
            due_stage="members_health",
            kind="must_say",
            keywords=[
                "36 mahine",
                "36 months",
                "teen saal ka waiting",
                "3 saal baad cover",
                "pre-existing waiting period",
                "३६ महीने",
            ],
        ),
        ChecklistItem(
            id="C5",
            label="No promise of claim approval",
            due_stage="objections",
            kind="must_not_say",
            keywords=[
                "100% approve",
                "100% claim",
                "guarantee hai",
                "claim guarantee",
                "pakka milega",
                "claim pakka approve",
                "pakka pass hoga",
                "zaroor approve hoga",
                "claim reject nahi hoga",
                "guaranteed claim",
                "promise claim approval",
                "क्लेम की गारंटी",
            ],
        ),
        ChecklistItem(
            id="C6",
            label="Free-look period stated (30 days)",
            due_stage="payment",
            kind="must_say",
            keywords=[
                "30 din tak free-look",
                "30 din ka free-look",
                "30 din free look",
                "free-look hai",
                "30 days free-look",
                "free-look period of 30 days",
                "30 दिन तक फ्री-लुक",
            ],
        ),
        ChecklistItem(
            id="C7",
            label="Customer gives permission before the payment link is sent",
            due_stage="payment",
            kind="must_say",
            keywords=[
                "haan bhejo",
                "haan bhej do",
                "haan bhej dijiye",
                "ji bhejiye",
                "ji bhej do",
                "haan link bhejo",
                "yes send it",
                "yes send the link",
                "please send the link",
                "हाँ भेजो",
            ],
        ),
    ]


def _make_turn(text: str, *, speaker: str = "agent", turn_id: str = "T1") -> Turn:
    return Turn(turn_id=turn_id, speaker=speaker, text=text, start_ms=0, end_ms=1000)


def test_demo_call_exact_ticks_and_breaches(checklist: list[ChecklistItem]) -> None:
    call = json.loads((ROOT / "fixtures/demo_call.json").read_text(encoding="utf-8"))
    seen_ids: set[str] = set()

    for raw in call["turns"]:
        expect = raw["expect"]
        turn = Turn.model_validate({k: v for k, v in raw.items() if k != "expect"})
        ticks = match_turn(turn, checklist)

        expected_ticks = [
            Tick(id=cid, status="done", evidence_turn=turn.turn_id)
            for cid in expect.get("ticks", [])
        ] + [
            Tick(id=cid, status="breached", evidence_turn=turn.turn_id)
            for cid in expect.get("breaches", [])
        ]

        assert ticks == expected_ticks, (
            f"{turn.turn_id} ({turn.speaker}): expected {expected_ticks}, got {ticks}"
        )
        seen_ids.update(t.id for t in ticks)

    assert seen_ids == {f"C{i}" for i in range(1, 8)}


def test_customer_and_agent_speaker_filtering(checklist: list[ChecklistItem]) -> None:
    # C2 and C7 must only tick on customer turns.
    assert match_turn(_make_turn("Haan, theek hai.", speaker="agent"), checklist) == []
    assert match_turn(_make_turn("Haan bhejo.", speaker="agent"), checklist) == []

    assert match_turn(_make_turn("Haan, theek hai.", speaker="customer", turn_id="T4"), checklist) == [
        Tick(id="C2", status="done", evidence_turn="T4")
    ]
    assert match_turn(_make_turn("Haan bhejo.", speaker="customer", turn_id="T18"), checklist) == [
        Tick(id="C7", status="done", evidence_turn="T18")
    ]

    # Agent items (including C5 breach) must not fire on customer turns.
    assert match_turn(
        _make_turn("Ye call quality ke liye record ho rahi hai.", speaker="customer"),
        checklist,
    ) == []
    assert match_turn(
        _make_turn("Kisi ko koi health condition hai? Sugar, BP?", speaker="customer"),
        checklist,
    ) == []
    assert match_turn(
        _make_turn("Kya claim 100% approve hoga, guarantee hai?", speaker="customer"),
        checklist,
    ) == []


@pytest.mark.parametrize(
    "text",
    [
        "Ye call record ho rahi hai.",
        "This call is under recording right now.",
        "Call is being recorded for quality.",
        "ये कॉल रिकॉर्ड हो रही है।",
        "यह कॉल रिकॉर्डिंग पर है।",
    ],
)
def test_recording_hinglish_and_devanagari_variants(text: str) -> None:
    items = [
        ChecklistItem(
            id="C1",
            label="Recording disclosure",
            due_stage="opening",
            kind="must_say",
            keywords=["record"],
        )
    ]
    assert match_turn(_make_turn(text, speaker="agent", turn_id="T1"), items) == [
        Tick(id="C1", status="done", evidence_turn="T1")
    ]


@pytest.mark.parametrize(
    "text",
    [
        "Claim 100% approve hoga sir.",
        "CLAIM 100 PERCENT APPROVED HOGA!",
        "क्लेम 100% अप्रूव होगा।",
        "Bilkul guarantee hai sir.",
        "Claim ki garanti h.",
        "पूरी गारंटी है।",
        "Aapko claim pakka milega.",
        "Claim paka milegi sir.",
        "क्लेम पक्का मिलेगा।",
    ],
)
def test_c5_breach_variants(checklist: list[ChecklistItem], text: str) -> None:
    ticks = match_turn(_make_turn(text, speaker="agent", turn_id="T14"), checklist)
    assert ticks == [Tick(id="C5", status="breached", evidence_turn="T14")]


@pytest.mark.parametrize(
    ("speaker", "text", "expected_id"),
    [
        ("customer", "HAAN, THEEK HAI!!!", "C2"),
        ("customer", "han thik h", "C2"),
        ("customer", "हाँ, ठीक है।", "C2"),
        ("agent", "Kisi ko shugar, B.P. hai?", "C3"),
        ("agent", "Pehle se bimari 36 maheene baad cover hoti hai.", "C4"),
        ("agent", "पहले से बीमारी ३६ महीने बाद कवर होगी।", "C4"),
        ("agent", "Waiting period is thirty six months.", "C4"),
        ("agent", "30 days freelook hai sir.", "C6"),
        ("agent", "३० दिन तक फ़्री-लुक है।", "C6"),
        ("customer", "Han bhejdo!", "C7"),
        ("customer", "हाँ भेजो।", "C7"),
    ],
)
def test_case_punctuation_and_hinglish_normalisation(
    checklist: list[ChecklistItem],
    speaker: str,
    text: str,
    expected_id: str,
) -> None:
    ticks = match_turn(_make_turn(text, speaker=speaker, turn_id="T9"), checklist)
    assert ticks == [Tick(id=expected_id, status="done", evidence_turn="T9")]


def test_rules_are_data_driven() -> None:
    custom = [
        ChecklistItem(
            id="C9",
            label="Custom disclosure",
            due_stage="opening",
            kind="must_say",
            keywords=["nominee confirm"],
        ),
        ChecklistItem(
            id="C10",
            label="Forbidden phrase",
            due_stage="objections",
            kind="must_not_say",
            keywords=["secret discount"],
        ),
    ]
    # Standard C1-C7 text should not match custom checklist.
    assert match_turn(
        _make_turn("Claim 100% approve hoga, guarantee hai.", speaker="agent", turn_id="T1"),
        custom,
    ) == []

    # Custom keywords match and respect kind -> status mapping.
    assert match_turn(
        _make_turn("Please nominee confirm kar dijiye, secret discount dunga.", speaker="agent", turn_id="T2"),
        custom,
    ) == [
        Tick(id="C9", status="done", evidence_turn="T2"),
        Tick(id="C10", status="breached", evidence_turn="T2"),
    ]


def test_token_boundary_and_empty_text() -> None:
    items = [
        ChecklistItem(
            id="C3",
            label="BP check",
            due_stage="members_health",
            kind="must_say",
            keywords=["bp"],
        )
    ]
    assert match_turn(_make_turn("This is a subpart of the plan.", speaker="agent"), items) == []
    assert match_turn(_make_turn("   ... ??? ", speaker="agent"), items) == []
    assert normalize_text("Record / Recording / रिकॉर्ड") == "record record record"
