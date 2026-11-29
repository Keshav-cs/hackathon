"""Deterministic compliance checklist matcher for RTA.

Matches a single final Turn against a list of ChecklistItem definitions from
gateway.schemas using data-driven keywords with Hinglish, Hindi (Devanagari),
and English normalisation.
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Collection, Sequence

from gateway.schemas import ChecklistItem, Speaker, Tick, Turn

# By contract (docs/contracts.md §5), C2 and C7 tick on customer turns; all
# other checklist items apply to agent turns.
CUSTOMER_ITEM_IDS: frozenset[str] = frozenset({"C2", "C7"})

_NUKTA = "\u093c"
_CHANDRABINDU = "\u0901"
_ANUSVARA = "\u0902"

_DOTTED_ABBR_RE = re.compile(r"(?i)\b(?:[a-z]\.){2,}|\b(?:[a-z]\.)+[a-z]\b")
_APOSTROPHE_RE = re.compile(r"['’]")


def _fold_script(text: str) -> str:
    """Fold case, strip Devanagari nukta, and unify chandrabindu/anusvara."""
    decomposed = unicodedata.normalize("NFD", text)
    cleaned = decomposed.replace(_NUKTA, "").replace(_CHANDRABINDU, _ANUSVARA)
    return unicodedata.normalize("NFC", cleaned).casefold()


def _extract_tokens(text: str) -> list[str]:
    """Split text into word tokens while preserving Unicode combining marks."""
    tokens: list[str] = []
    buf: list[str] = []
    for ch in text:
        cat = unicodedata.category(ch)
        if cat == "Nd":
            buf.append(str(unicodedata.digit(ch)))
        elif cat[0] in ("L", "N", "M"):
            buf.append(ch)
        else:
            if buf:
                tokens.append("".join(buf))
                buf.clear()
    if buf:
        tokens.append("".join(buf))
    return tokens


# Variant groups mapping Hinglish, Devanagari, and English spellings to a
# shared canonical token sequence. Every variant and canonical token is
# folded through _fold_script at module load time.
_VARIANT_GROUPS: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    # Recording / call disclosure
    (("record",), (
        "record", "recorded", "recording", "recoding", "rekord", "rekording",
        "रिकॉर्ड", "रिकॉर्डिंग", "रिकार्ड", "रिकार्डिंग", "रिकॉड",
    )),
    (("call",), ("call", "kaul", "कॉल", "काल")),
    (("quality",), ("quality", "kwality", "क्वालिटी", "क्वलिटी")),
    (("suraksha",), ("suraksha", "सुरक्षा")),
    (("health",), ("health", "helth", "हेल्थ")),
    # Affirmatives / conversational Hindi
    (("haan",), ("haan", "han", "ha", "हाँ", "हां")),
    (("haan", "ji"), ("haanji", "hanji", "हाँजी", "हांजी")),
    (("ji",), ("ji", "jee", "जी")),
    (("theek",), ("theek", "thik", "theekh", "thk", "ठीक")),
    (("hai",), ("hai", "hain", "hein", "h", "है", "हैं")),
    (("ho",), ("ho", "हो")),
    (("rahi",), ("rahi", "rhi", "रही")),
    (("raha",), ("raha", "rha", "रहा")),
    (("hoga",), ("hoga", "hogi", "honge", "होगा", "होगी", "होंगे")),
    (("boliye",), ("boliye", "bolie", "boliyega", "बोलिए", "बोलिये")),
    (("bataiye",), ("bataiye", "bataie", "bataiyega", "बताइए", "बताइये")),
    (("baat",), ("baat", "बात")),
    (("kar",), ("kar", "कर")),
    (("sakte",), ("sakte", "sakti", "सकते", "सकती")),
    (("okay",), ("ok", "okay", "okey", "ओके")),
    (("yes",), ("yes", "yeah", "yep", "यस")),
    (("sure",), ("sure", "श्योर")),
    # Health conditions & waiting periods
    (("condition",), ("condition", "conditions", "kandishan", "कंडीशन", "कंडिशन")),
    (("bimari",), ("bimari", "beemari", "bimariya", "bimariyan", "बीमारी", "बिमारी", "बीमारियां")),
    (("sugar",), ("sugar", "shugar", "शुगर")),
    (("diabetes",), ("diabetes", "diabetic", "डायबिटीज")),
    (("bp",), ("bp", "बीपी")),
    (("dawai",), ("dawai", "dawa", "dava", "davai", "दवाई", "दवा")),
    (("medical",), ("medical", "medikal", "मेडिकल")),
    (("history",), ("history", "histry", "हिस्ट्री")),
    (("koi",), ("koi", "koyi", "कोई")),
    (("kisi",), ("kisi", "किसी")),
    (("pehle",), ("pehle", "pahle", "pehele", "पहले")),
    (("chal",), ("chal", "चल")),
    (("mahine",), ("mahine", "maheene", "mahina", "maheena", "mahino", "महीने", "महीना", "month", "months")),
    (("saal",), ("saal", "साल", "year", "years")),
    (("baad",), ("baad", "बाद")),
    (("waiting",), ("waiting", "wait", "वेटिंग")),
    (("period",), ("period", "पीरियड")),
    (("cover",), ("cover", "covered", "kavar", "कवर")),
    (("pre", "existing"), ("preexisting",)),
    (("disease",), ("disease", "diseases", "डिजीज")),
    # Numbers frequently used in disclosures & breaches
    (("36",), ("36", "chhattis", "chhatis", "छत्तीस")),
    (("30",), ("30", "tees", "तीस", "thirty")),
    (("3",), ("3", "teen", "तीन", "three")),
    (("100",), ("100", "sau", "सौ", "hundred")),
    # Claim approval breach phrases (C5)
    (("claim",), ("claim", "claims", "klem", "क्लेम")),
    (("approve",), (
        "approve", "approved", "approval", "approv", "aprove", "aproved",
        "अप्रूव", "अप्रूवल", "अप्रूव्ड",
    )),
    (("guarantee",), (
        "guarantee", "guaranteed", "guaranty", "garanti", "garantee",
        "garranty", "garentee", "गारंटी", "गारन्टी", "गैरंटी",
    )),
    (("pakka",), ("pakka", "paka", "pakki", "पक्का", "पक्की")),
    (("milega",), ("milega", "milegi", "milenge", "मिलेगा", "मिलेगी", "मिलेंगे")),
    (("pass",), ("pass", "paas", "पास")),
    (("zaroor",), ("zaroor", "zarur", "jaroor", "jarur", "जरूर", "जरुर")),
    (("reject",), ("reject", "rejected", "रिजेक्ट")),
    (("nahi",), ("nahi", "nahin", "nhi", "nai", "नहीं", "नही")),
    (("percent",), ("percent", "pratisat", "pratishat", "प्रतिशत", "परसेंट")),
    (("definitely",), ("definitely", "definitly", "डेफिनेटली")),
    (("promise",), ("promise", "promised", "प्रॉमिस")),
    (("assured",), ("assured", "assure", "एश्योर्ड")),
    (("full",), ("full", "फुल")),
    # Free-look & payment link permission
    (("din",), ("din", "दिन", "day", "days")),
    (("tak",), ("tak", "तक")),
    (("free",), ("free", "phree", "फ्री")),
    (("look",), ("look", "luk", "लुक")),
    (("free", "look"), ("freelook", "फ्रीलुक")),
    (("cancel",), ("cancel", "kansel", "कैंसल", "कैंसिल")),
    (("link",), ("link", "लिंक")),
    (("payment",), ("payment", "pement", "पेमेंट")),
    (("bhejo",), ("bhejo", "भेजो")),
    (("bhejiye",), ("bhejiye", "bhejie", "भेजिए", "भेजिये")),
    (("bhej",), ("bhej", "भेज")),
    (("bhej", "do"), ("bhejdo",)),
    (("bhej", "dijiye"), ("bhejdijiye",)),
    (("dijiye",), ("dijiye", "dijie", "दीजिए", "दीजिये")),
    (("do",), ("do", "दो")),
    (("send",), ("send", "सेंड")),
    # Common Hindi particles (Devanagari -> Roman)
    (("se",), ("se", "से")),
    (("ke",), ("ke", "के")),
    (("ki",), ("ki", "की")),
    (("ka",), ("ka", "का")),
    (("ko",), ("ko", "को")),
    (("liye",), ("liye", "lie", "लिए", "लिये")),
    (("mein",), ("mein", "में")),
    (("ye",), ("ye", "yeh", "यह", "ये")),
    (("aur",), ("aur", "और")),
    (("abhi",), ("abhi", "अभी")),
    (("sir",), ("sir", "सर")),
)

_TOKEN_CANON: dict[str, tuple[str, ...]] = {
    _fold_script(variant): canon
    for canon, variants in _VARIANT_GROUPS
    for variant in variants
}

_PHRASE_CANON: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    (("30", "six"), ("36",)),
    (("blood", "pressure"), ("bp",)),
)


def _apply_phrase_canon(tokens: list[str]) -> list[str]:
    if len(tokens) < 2:
        return tokens
    out: list[str] = []
    i = 0
    n = len(tokens)
    while i < n:
        matched = False
        for src, dst in _PHRASE_CANON:
            m = len(src)
            if i + m <= n and tuple(tokens[i : i + m]) == src:
                out.extend(dst)
                i += m
                matched = True
                break
        if not matched:
            out.append(tokens[i])
            i += 1
    return out


def normalize_text(text: str) -> str:
    """Normalise case, punctuation, scripts, and common Hinglish variants."""
    if not text:
        return ""
    s = text.replace("%", " percent ")
    s = _DOTTED_ABBR_RE.sub(lambda m: m.group(0).replace(".", ""), s)
    s = _APOSTROPHE_RE.sub("", s)
    s = _fold_script(s)

    raw_tokens = _extract_tokens(s)
    canon_tokens: list[str] = []
    for tok in raw_tokens:
        canon_tokens.extend(_TOKEN_CANON.get(tok, (tok,)))
    canon_tokens = _apply_phrase_canon(canon_tokens)
    return " ".join(canon_tokens)


def _expected_speaker(
    item: ChecklistItem,
    customer_item_ids: Collection[str],
) -> Speaker:
    if item.id in customer_item_ids:
        return "customer"
    if item.label.strip().lower().startswith("customer "):
        return "customer"
    return "agent"


def _matches_any_keyword(padded_text: str, keywords: Sequence[str]) -> bool:
    for kw in keywords:
        norm_kw = normalize_text(kw)
        if norm_kw and f" {norm_kw} " in padded_text:
            return True
    return False


def match_turn(
    turn: Turn,
    checklist: Sequence[ChecklistItem],
    *,
    customer_item_ids: Collection[str] = CUSTOMER_ITEM_IDS,
) -> list[Tick]:
    """Match a single Turn against the checklist and return ticked/breached Ticks.

    - ``must_say`` items produce ``status="done"``.
    - ``must_not_say`` items produce ``status="breached"``.
    - Every returned Tick carries ``evidence_turn=turn.turn_id``.
    - Customer-owned items (C2, C7, or labels starting with "Customer ") match
      only on customer turns; all other items match only on agent turns.
    """
    norm_text = normalize_text(turn.text)
    if not norm_text:
        return []
    padded = f" {norm_text} "

    ticks: list[Tick] = []
    for item in checklist:
        if turn.speaker != _expected_speaker(item, customer_item_ids):
            continue
        if _matches_any_keyword(padded, item.keywords):
            status = "breached" if item.kind == "must_not_say" else "done"
            ticks.append(Tick(id=item.id, status=status, evidence_turn=turn.turn_id))
    return ticks
