"""Phone audio helpers (little-endian hosts only): G.711 mu-law <-> 16-bit PCM, 8 kHz <-> 16 kHz, and 100 ms framing. Stdlib only."""
from __future__ import annotations

from array import array

FRAME_BYTES = 3200  # 100 ms of 16 kHz s16le
_BIAS, _CLIP = 0x84, 32635


def _decode_one(u: int) -> int:
    u = ~u & 0xFF
    t = (((u & 0x0F) << 3) + _BIAS) << ((u & 0x70) >> 4)
    return (_BIAS - t) if u & 0x80 else (t - _BIAS)


_DEC = array("h", (_decode_one(i) for i in range(256)))


def _encode_one(s: int) -> int:
    sign = 0x80 if s < 0 else 0
    s = min(abs(s), _CLIP) + _BIAS
    exp = s.bit_length() - 8
    return ~(sign | (exp << 4) | ((s >> (exp + 3)) & 0x0F)) & 0xFF


def ulaw_decode(data: bytes) -> bytes:
    return array("h", (_DEC[b] for b in data)).tobytes()


def ulaw_encode(pcm: bytes) -> bytes:
    a = array("h")
    a.frombytes(pcm[: len(pcm) // 2 * 2])
    return bytes(_encode_one(s) for s in a)


def up2(pcm: bytes) -> bytes:
    """8 kHz -> 16 kHz by linear interpolation."""
    a = array("h")
    a.frombytes(pcm[: len(pcm) // 2 * 2])
    out = array("h")
    n = len(a)
    for i, s in enumerate(a):
        out.append(s)
        out.append((s + a[i + 1]) // 2 if i + 1 < n else s)
    return out.tobytes()


def down2(pcm: bytes) -> bytes:
    """16 kHz -> 8 kHz by averaging sample pairs."""
    a = array("h")
    a.frombytes(pcm[: len(pcm) // 4 * 4])
    return array("h", ((a[i] + a[i + 1]) // 2 for i in range(0, len(a), 2))).tobytes()


class FrameBatcher:
    """Collects PCM into fixed 100 ms frames."""

    def __init__(self, size: int = FRAME_BYTES):
        self.size = size
        self._buf = bytearray()

    def add(self, pcm: bytes) -> list[bytes]:
        self._buf += pcm
        out = []
        while len(self._buf) >= self.size:
            out.append(bytes(self._buf[: self.size]))
            del self._buf[: self.size]
        return out

    def flush(self) -> bytes:
        rest, self._buf = bytes(self._buf), bytearray()
        return rest
