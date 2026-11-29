"""Short-lived HS256 room tokens (claims: room, role, exp). Stdlib only, so no extra dependency."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import time
from typing import Literal

Role = Literal["agent", "customer"]
MAX_TTL_S = 15 * 60
ROOM_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_HEADER = {"alg": "HS256", "typ": "JWT"}


class TokenError(Exception):
    pass


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def mint(secret: str, room: str, role: Role, ttl_s: int = MAX_TTL_S, now: float | None = None) -> str:
    if not ROOM_RE.match(room):
        raise ValueError("bad room id")
    if role not in ("agent", "customer"):
        raise ValueError("bad role")
    ttl_s = max(1, min(ttl_s, MAX_TTL_S))
    now = time.time() if now is None else now
    payload = {"room": room, "role": role, "iat": int(now), "exp": int(now) + ttl_s}
    signing = f"{_b64(json.dumps(_HEADER, separators=(',', ':')).encode())}.{_b64(json.dumps(payload, separators=(',', ':')).encode())}"
    sig = hmac.new(secret.encode(), signing.encode(), hashlib.sha256).digest()
    return f"{signing}.{_b64(sig)}"


def verify(secret: str, token: str, room: str, role: str, now: float | None = None) -> dict:
    """Return the claims, or raise TokenError. Checks signature, alg, room, role and exp (15 min max)."""
    try:
        h, p, s = token.split(".")
        header = json.loads(_unb64(h))
        claims = json.loads(_unb64(p))
        sig = _unb64(s)
    except Exception as e:  # noqa: BLE001 - any parse failure is a bad token
        raise TokenError("malformed token") from e
    if header.get("alg") != "HS256":
        raise TokenError("bad alg")
    expected = hmac.new(secret.encode(), f"{h}.{p}".encode(), hashlib.sha256).digest()
    if not hmac.compare_digest(sig, expected):
        raise TokenError("bad signature")
    now = time.time() if now is None else now
    exp, iat = claims.get("exp"), claims.get("iat", 0)
    if not isinstance(exp, int) or exp <= now:
        raise TokenError("expired")
    if exp - (iat if isinstance(iat, int) else 0) > MAX_TTL_S:
        raise TokenError("ttl too long")
    if claims.get("room") != room:
        raise TokenError("wrong room")
    if claims.get("role") != role:
        raise TokenError("wrong role")
    return claims
