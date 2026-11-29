from array import array

from gateway.phone_audio import FrameBatcher, down2, ulaw_decode, ulaw_encode, up2


def _pcm(samples):
    return array("h", samples).tobytes()


def test_ulaw_table_values():
    assert array("h", ulaw_decode(bytes([0xFF])))[0] == 0
    assert array("h", ulaw_decode(bytes([0x00])))[0] == -32124


def test_ulaw_round_trip_within_quantisation():
    xs = list(range(-32000, 32000, 997)) + [0, 1, -1, 32635, -32635]
    out = array("h", ulaw_decode(ulaw_encode(_pcm(xs))))
    for x, y in zip(xs, out):
        assert abs(x - y) <= abs(x) // 16 + 8


def test_up2_down2():
    xs = [0, 100, 200, 300, 400, 500, 600, 700]
    up = up2(_pcm(xs))
    assert len(up) == len(xs) * 2 * 2
    down = array("h", down2(up))
    assert len(down) == len(xs)
    assert all(abs(a - b) <= 60 for a, b in zip(xs[:-1], down))  # linear interp: end sample repeats


def test_frame_batcher():
    b = FrameBatcher()
    out = []
    for _ in range(7):
        out += b.add(b"\x00" * 640)
    assert [len(f) for f in out] == [3200]
    assert len(b.flush()) == 1280
    assert b.flush() == b""
