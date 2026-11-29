"""Tests for gateway/replay.py: chunk size, channel split, resampling, pacing, and half-live ordering."""
from __future__ import annotations

import asyncio
import math
import sys
import wave
from array import array
from pathlib import Path

import pytest

from gateway.replay import (
    CHUNK_BYTES,
    CHUNK_MS,
    TARGET_SAMPLE_RATE,
    HalfLiveReplay,
    WavReplay,
    load_customer_turns,
)
from gateway.schemas import AudioChunk

ROOT = Path(__file__).resolve().parents[1]


class FakeClock:
    """Deterministic clock for tests: records sleep durations and advances time immediately."""

    def __init__(self, start: float = 0.0) -> None:
        self.current = start
        self.sleeps: list[float] = []

    def now(self) -> float:
        return self.current

    def advance(self, seconds: float) -> None:
        self.current += seconds

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.current += seconds
        await asyncio.sleep(0)


def _write_stereo_sine_wav(
    path: Path,
    *,
    sample_rate: int = 48_000,
    duration_s: float = 2.0,
    left_hz: float = 440.0,
    right_hz: float = 1000.0,
    amplitude: int = 16_000,
) -> Path:
    n_frames = round(sample_rate * duration_s)
    interleaved = array("h")
    two_pi = 2.0 * math.pi
    for i in range(n_frames):
        t = i / sample_rate
        left = round(amplitude * math.sin(two_pi * left_hz * t))
        right = round(amplitude * math.sin(two_pi * right_hz * t))
        interleaved.append(left)
        interleaved.append(right)
    if sys.byteorder != "little":
        interleaved.byteswap()

    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(interleaved.tobytes())
    return path


def _pcm_to_samples(pcm: bytes) -> array:
    samples = array("h")
    samples.frombytes(pcm)
    if sys.byteorder != "little":
        samples.byteswap()
    return samples


def _tone_magnitude(pcm: bytes, freq_hz: float, sample_rate: int = TARGET_SAMPLE_RATE) -> float:
    """Single-bin DFT magnitude at freq_hz (normalized to sine peak amplitude)."""
    samples = _pcm_to_samples(pcm)
    n = len(samples)
    if n == 0:
        return 0.0
    step = 2.0 * math.pi * freq_hz / sample_rate
    re = sum(s * math.cos(step * i) for i, s in enumerate(samples))
    im = sum(s * math.sin(step * i) for i, s in enumerate(samples))
    return 2.0 * math.hypot(re, im) / n


@pytest.mark.parametrize("sample_rate", [8_000, 16_000, 44_100, 48_000])
async def test_full_replay_chunk_size_channel_split_and_resampling(tmp_path: Path, sample_rate: int) -> None:
    wav_path = _write_stereo_sine_wav(
        tmp_path / f"stereo_{sample_rate}.wav",
        sample_rate=sample_rate,
        duration_s=2.0,
        left_hz=440.0,
        right_hz=1000.0,
        amplitude=16_000,
    )
    clock = FakeClock()
    source = WavReplay(wav_path, clock=clock)

    chunks = [chunk async for chunk in source.chunks()]
    await source.close()

    agent_chunks = [c for c in chunks if c.channel == "agent"]
    customer_chunks = [c for c in chunks if c.channel == "customer"]

    assert len(agent_chunks) == 20
    assert len(customer_chunks) == 20
    assert all(isinstance(c, AudioChunk) for c in chunks)
    assert all(len(c.pcm) == CHUNK_BYTES for c in chunks)
    assert [c.t_ms for c in agent_chunks] == [i * CHUNK_MS for i in range(20)]
    assert [c.t_ms for c in customer_chunks] == [i * CHUNK_MS for i in range(20)]

    agent_pcm = b"".join(c.pcm for c in agent_chunks)
    customer_pcm = b"".join(c.pcm for c in customer_chunks)

    # Left channel = agent (440 Hz), right channel = customer (1000 Hz)
    assert _tone_magnitude(agent_pcm, 440.0) > 14_500
    assert _tone_magnitude(agent_pcm, 1000.0) < 200
    assert _tone_magnitude(customer_pcm, 1000.0) > 14_500
    assert _tone_magnitude(customer_pcm, 440.0) < 200


async def test_full_replay_pacing_with_fake_clock_and_drift_correction(tmp_path: Path) -> None:
    wav_path = _write_stereo_sine_wav(tmp_path / "pacing.wav", sample_rate=48_000, duration_s=2.0)

    # Pure real-time pacing
    clock = FakeClock()
    source = WavReplay(wav_path, clock=clock)
    yield_times: list[tuple[str, int, float]] = []
    async for chunk in source.chunks():
        yield_times.append((chunk.channel, chunk.t_ms, clock.now()))

    assert len(clock.sleeps) == 19
    assert all(s == pytest.approx(0.1) for s in clock.sleeps)
    assert clock.now() == pytest.approx(1.9)
    for _, t_ms, observed_s in yield_times:
        assert observed_s == pytest.approx(t_ms / 1000.0)

    # Drift correction when consumer takes 25 ms per tick
    clock2 = FakeClock()
    source2 = WavReplay(wav_path, clock=clock2)
    last_t_ms = -1
    async for chunk in source2.chunks():
        assert clock2.now() == pytest.approx(chunk.t_ms / 1000.0)
        if chunk.channel == "customer" and chunk.t_ms < 1900:
            clock2.advance(0.025)
        last_t_ms = chunk.t_ms

    assert last_t_ms == 1900
    assert clock2.now() == pytest.approx(1.9)
    assert all(s == pytest.approx(0.075) for s in clock2.sleeps)


async def test_half_live_ordering_gates_each_customer_turn_on_agent_event(tmp_path: Path) -> None:
    # Build a 2-second 48 kHz stereo WAV:
    # - left (agent): continuous 440 Hz
    # - right (customer): 600 Hz in [300, 800) ms, 1200 Hz in [1200, 1700) ms
    sample_rate = 48_000
    n_frames = 2 * sample_rate
    interleaved = array("h")
    two_pi = 2.0 * math.pi
    for i in range(n_frames):
        t = i / sample_rate
        left = round(16_000 * math.sin(two_pi * 440.0 * t))
        if 0.3 <= t < 0.8:
            right = round(16_000 * math.sin(two_pi * 600.0 * t))
        elif 1.2 <= t < 1.7:
            right = round(16_000 * math.sin(two_pi * 1200.0 * t))
        else:
            right = 0
        interleaved.append(left)
        interleaved.append(right)
    if sys.byteorder != "little":
        interleaved.byteswap()

    wav_path = tmp_path / "half_live.wav"
    with wave.open(str(wav_path), "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(interleaved.tobytes())

    turns = [
        {"turn_id": "T1", "speaker": "agent", "start_ms": 0, "end_ms": 250},
        {"turn_id": "T2", "speaker": "customer", "start_ms": 300, "end_ms": 800},
        {"turn_id": "T3", "speaker": "agent", "start_ms": 850, "end_ms": 1150},
        {"turn_id": "T4", "speaker": "customer", "start_ms": 1200, "end_ms": 1700},
    ]

    agent_done = asyncio.Event()
    clock = FakeClock()
    source = HalfLiveReplay(wav_path, turns, agent_turn_ended=agent_done, clock=clock)

    received: list[AudioChunk] = []
    chunk_added = asyncio.Event()

    async def consume() -> None:
        async for chunk in source.chunks():
            received.append(chunk)
            chunk_added.set()

    async def wait_for_chunks(count: int) -> None:
        async def _wait() -> None:
            while len(received) < count:
                chunk_added.clear()
                await chunk_added.wait()

        await asyncio.wait_for(_wait(), timeout=1.0)

    task = asyncio.create_task(consume())

    # Nothing streams before the first agent turn ends.
    for _ in range(20):
        await asyncio.sleep(0)
    assert received == []

    # Agent finishes turn 1 at t = 0.25 s -> customer turn 1 (5 chunks) streams.
    clock.advance(0.25)
    agent_done.set()
    await wait_for_chunks(5)

    # Give extra loop ticks to confirm turn 2 stays blocked until the next event.
    for _ in range(50):
        await asyncio.sleep(0)

    assert len(received) == 5
    assert all(c.channel == "customer" for c in received)
    assert all(len(c.pcm) == CHUNK_BYTES for c in received)
    assert [c.t_ms for c in received] == [250, 350, 450, 550, 650]
    turn1_pcm = b"".join(c.pcm for c in received)
    assert _tone_magnitude(turn1_pcm, 600.0) > 14_500
    assert _tone_magnitude(turn1_pcm, 440.0) < 300
    assert _tone_magnitude(turn1_pcm, 1200.0) < 300

    # Agent finishes turn 2 at t = 1.15 s -> customer turn 2 (5 chunks) streams.
    clock.advance(1.15 - clock.now())
    agent_done.set()
    await task

    assert len(received) == 10
    turn2_chunks = received[5:]
    assert all(c.channel == "customer" for c in turn2_chunks)
    assert all(len(c.pcm) == CHUNK_BYTES for c in turn2_chunks)
    assert [c.t_ms for c in turn2_chunks] == [1150, 1250, 1350, 1450, 1550]
    turn2_pcm = b"".join(c.pcm for c in turn2_chunks)
    assert _tone_magnitude(turn2_pcm, 1200.0) > 14_500
    assert _tone_magnitude(turn2_pcm, 600.0) < 300
    assert _tone_magnitude(turn2_pcm, 440.0) < 300


async def test_half_live_demo_call_fixture_and_consecutive_customer_turns(tmp_path: Path) -> None:
    demo_turns = load_customer_turns(ROOT / "fixtures/demo_call.json")
    assert [t.turn_id for t in demo_turns] == [
        "T2", "T4", "T6", "T8", "T10", "T12", "T16", "T18", "T19", "T21",
    ]
    by_id = {t.turn_id: t for t in demo_turns}
    assert by_id["T2"].wait_for_agent is True
    assert by_id["T18"].wait_for_agent is True
    # T19 immediately follows customer turn T18 with a 5.5 s pause (no agent turn between them).
    assert by_id["T19"].wait_for_agent is False
    assert by_id["T19"].gap_ms == 5500
    assert by_id["T21"].wait_for_agent is True

    # Verify runtime behavior for consecutive customer turns on a 2-second WAV.
    wav_path = _write_stereo_sine_wav(tmp_path / "consecutive.wav", sample_rate=16_000, duration_s=2.0)
    turns = [
        {"turn_id": "T1", "speaker": "agent", "start_ms": 0, "end_ms": 200},
        {"turn_id": "T2", "speaker": "customer", "start_ms": 200, "end_ms": 500},
        {"turn_id": "T3", "speaker": "customer", "start_ms": 800, "end_ms": 1100},
        {"turn_id": "T4", "speaker": "agent", "start_ms": 1100, "end_ms": 1300},
        {"turn_id": "T5", "speaker": "customer", "start_ms": 1400, "end_ms": 1700},
    ]
    event = asyncio.Event()
    clock = FakeClock()
    source = HalfLiveReplay(wav_path, turns, agent_turn_ended=event, clock=clock)
    received: list[AudioChunk] = []
    chunk_added = asyncio.Event()

    async def consume() -> None:
        async for chunk in source.chunks():
            received.append(chunk)
            chunk_added.set()

    task = asyncio.create_task(consume())
    for _ in range(20):
        await asyncio.sleep(0)
    assert received == []

    # First agent turn ends -> T2 (3 chunks) + 300 ms gap + T3 (3 chunks) stream without a second event.
    event.set()

    async def wait_for_six() -> None:
        while len(received) < 6:
            chunk_added.clear()
            await chunk_added.wait()

    await asyncio.wait_for(wait_for_six(), timeout=1.0)
    for _ in range(50):
        await asyncio.sleep(0)

    assert len(received) == 6
    assert [c.t_ms for c in received] == [0, 100, 200, 600, 700, 800]

    # Second agent turn ends -> T5 (3 chunks) streams.
    event.set()
    await task
    assert len(received) == 9
    assert [c.t_ms for c in received[6:]] == [900, 1000, 1100]


async def test_close_stops_full_and_half_live_cleanly(tmp_path: Path) -> None:
    wav_path = _write_stereo_sine_wav(tmp_path / "close.wav", sample_rate=16_000, duration_s=2.0)

    # Full replay stops when closed mid-stream.
    full = WavReplay(wav_path, clock=FakeClock())
    seen = 0
    async for _ in full.chunks():
        seen += 1
        if seen == 3:
            await full.close()
    assert seen == 3

    # Half-live unblocks cleanly when closed while waiting on agent_turn_ended.
    turns = [{"turn_id": "T1", "speaker": "agent", "start_ms": 0, "end_ms": 500},
             {"turn_id": "T2", "speaker": "customer", "start_ms": 500, "end_ms": 1000}]
    half = HalfLiveReplay(wav_path, turns, agent_turn_ended=asyncio.Event(), clock=FakeClock())
    received: list[AudioChunk] = []
    task = asyncio.create_task(_collect(half, received))
    await asyncio.sleep(0)
    await half.close()
    await asyncio.wait_for(task, timeout=1.0)
    assert received == []


async def test_validation_and_partial_chunk_zero_padding(tmp_path: Path) -> None:
    # Mono WAV should be rejected.
    mono_path = tmp_path / "mono.wav"
    with wave.open(str(mono_path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16_000)
        wav.writeframes(b"\x00\x00" * 1600)
    with pytest.raises(ValueError, match="stereo"):
        WavReplay(mono_path)

    # 250 ms stereo WAV -> 3 chunks per channel, final chunk zero-padded to 3,200 bytes.
    short_path = _write_stereo_sine_wav(tmp_path / "short.wav", sample_rate=16_000, duration_s=0.25)
    source = WavReplay(short_path, clock=FakeClock())
    chunks = [c async for c in source.chunks()]
    agent_chunks = [c for c in chunks if c.channel == "agent"]
    assert len(agent_chunks) == 3
    assert all(len(c.pcm) == CHUNK_BYTES for c in agent_chunks)
    # Second half (last 50 ms = 800 samples = 1,600 bytes) of chunk 2 must be zero-padded.
    assert agent_chunks[2].pcm[1600:] == b"\x00" * 1600


async def _collect(source: HalfLiveReplay, out: list[AudioChunk]) -> None:
    async for chunk in source.chunks():
        out.append(chunk)
