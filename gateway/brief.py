"""Keep every suggestion the agent sees short: at most two points, each one short line."""
from __future__ import annotations

import re

MAX_POINTS = 2
MAX_POINT_CHARS = 160
_BULLET = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s*")
_SENTENCE_END = re.compile(r"(?<=[^\d\s][.!?।])\s+")  # not after "1." numbering


def _clip(text: str, limit: int = MAX_POINT_CHARS) -> str:
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    cut = text[:limit - 1].rsplit(" ", 1)[0].rstrip(",;:—-")
    return cut + "…"


def points(text: str, max_points: int = MAX_POINTS) -> list[str]:
    """The first `max_points` points of a text: its lines if it has several, else its sentences."""
    lines = [_BULLET.sub("", ln).strip() for ln in (text or "").splitlines()]
    lines = [ln for ln in lines if ln]
    if len(lines) <= 1:
        lines = [_BULLET.sub("", s).strip() for s in _SENTENCE_END.split(lines[0] if lines else "") if s.strip()]
    return [_clip(p) for p in lines[:max_points]]


def two_points(text: str) -> str:
    """At most two short points; two become bullet lines, one stays a plain line."""
    ps = points(text)
    if len(ps) <= 1:
        return ps[0] if ps else ""
    return "\n".join(f"• {p}" for p in ps)
