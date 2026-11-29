"""Audio replay sources implementing the AudioSource protocol from gateway.schemas.

Supports:
- Full stereo replay (`WavReplay`): left = agent, right = customer, resampled to 16 kHz mono
  and yielded in 100 ms (3,200-byte) chunks per channel at real-time pace.
- Half-live replay (`HalfLiveReplay`): only the customer (right) channel streams from the WAV,
  split into turns by start_ms/end_ms from a call script (e.g. fixtures/demo_call.json); each
  customer turn preceded by an agent turn waits for the gateway's `agent_turn_ended` event.
"""
from __future__ import annotations

import asyncio
import json
import sys
import time
import wave
from array import array
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from gateway.schemas import AudioChunk, Speaker, Turn

TARGET_SAMPLE_RATE = 16_000
CHUNK_MS = 100
CHUNK_SAMPLES = TARGET_SAMPLE_RATE * CHUNK_MS // 1000  # 1,600 samples
SAMPLE_WIDTH = 2  # 16-bit signed PCM
CHUNK_BYTES = CHUNK_SAMPLES * SAMPLE_WIDTH  # 3,200 bytes
STEREO_CHANNELS = 2

_CHANNEL_SPEAKERS: tuple[tuple[int, Speaker], ...] = (
    (0, "agent"),
    (1, "customer"),
)


class Clock(Protocol):
    """Injectable monotonic clock + async sleep so tests run without real wall-clock waits."""

    def now(self) -> float: ...
    async def sleep(self, seconds: float) -> None: ...


class SystemClock:
    """Default real-time clock backed by time.monotonic and asyncio.sleep."""

    def now(self) -> float:
        return time.monotonic()

    async def sleep(self, seconds: float) -> None:
        if seconds > 0:
            await asyncio.sleep(seconds)


@dataclass(frozen=True)
class CustomerTurn:
    """A single customer speech window within a WAV file for half-live replay."""

    start_ms: int
    end_ms: int
    turn_id: str | None = None
    wait_for_agent: bool = True
    gap_ms: int = 0

    def __post_init__(self) -> None:
        if self.start_ms < 0 or self.end_ms < self.start_ms:
            raise ValueError(f"Invalid turn window: [{self.start_ms}, {self.end_ms})")
        if self.gap_ms < 0:
            raise ValueError(f"gap_ms must be non-negative, got {self.gap_ms}")


def load_customer_turns(
    source: str | Path | Sequence[Turn | Mapping[str, Any] | CustomerTurn],
) -> list[CustomerTurn]:
    """Extract customer turn windows from a call JSON file (like fixtures/demo_call.json) or turn list.

    When the script contains agent turns (as in demo_call.json):
    - A customer turn preceded by an agent turn waits on `agent_turn_ended`.
    - A consecutive customer turn (no intervening agent turn, e.g. T18 -> T19) waits its
      inter-turn gap (`start_ms - prev_end_ms`) on the clock instead of deadlocking.
    - A customer turn at the very start of the call starts immediately.

    When given only customer turns (no agent turns in the input), every customer turn waits
    on `agent_turn_ended` unless explicit `CustomerTurn` instances specify otherwise.
    """
    raw_items: Sequence[Any]
    if isinstance(source, (str, Path)):
        data = json.loads(Path(source).read_text(encoding="utf-8"))
        raw_items = data["turns"] if isinstance(data, dict) else data
    else:
        raw_items = source

    if raw_items and all(isinstance(item, CustomerTurn) for item in raw_items):
        return list(raw_items)

    parsed: list[tuple[str, int, int, str | None]] = []
    for item in raw_items:
        if isinstance(item, CustomerTurn):
            parsed.append(("customer", item.start_ms, item.end_ms, item.turn_id))
        elif isinstance(item, Turn):
            parsed.append((item.speaker, item.start_ms, item.end_ms, item.turn_id))
        elif isinstance(item, Mapping):
            parsed.append(
                (
                    str(item["speaker"]),
                    int(item["start_ms"]),
                    int(item["end_ms"]),
                    str(item["turn_id"]) if item.get("turn_id") is not None else None,
                )
            )
        else:
            raise TypeError(f"Unsupported turn entry: {type(item).__name__}")

    has_agent_turns = any(speaker == "agent" for speaker, _, _, _ in parsed)

    customer_turns: list[CustomerTurn] = []
    prev_speaker: str | None = None
    prev_end_ms = 0

    for speaker, start_ms, end_ms, turn_id in parsed:
        if speaker == "customer":
            if not has_agent_turns:
                wait_for_agent = True
                gap_ms = 0
            elif prev_speaker == "agent":
                wait_for_agent = True
                gap_ms = 0
            elif prev_speaker == "customer":
                wait_for_agent = False
                gap_ms = max(0, start_ms - prev_end_ms)
            else:
                wait_for_agent = False
                gap_ms = 0

            customer_turns.append(
                CustomerTurn(
                    start_ms=start_ms,
                    end_ms=end_ms,
                    turn_id=turn_id,
                    wait_for_agent=wait_for_agent,
                    gap_ms=gap_ms,
                )
            )
        prev_speaker = speaker
        prev_end_ms = end_ms

    return customer_turns


def _inspect_stereo_wav(wav_path: Path) -> tuple[int, int]:
    """Validate that wav_path is an uncompressed stereo 16-bit PCM WAV; return (framerate, nframes)."""
    with wave.open(str(wav_path), "rb") as wav:
        if wav.getcomptype() != "NONE":
            raise ValueError(f"Unsupported WAV compression {wav.getcomptype()!r}; expected uncompressed PCM")
        if wav.getnchannels() != STEREO_CHANNELS:
            raise ValueError(f"Expected stereo WAV (2 channels), got {wav.getnchannels()}")
        if wav.getsampwidth() != SAMPLE_WIDTH:
            raise ValueError(f"Expected 16-bit WAV (2 bytes/sample), got {wav.getsampwidth() * 8}-bit")
        framerate = wav.getframerate()
        if framerate <= 0:
            raise ValueError(f"Invalid WAV sample rate: {framerate}")
        return framerate, wav.getnframes()


def _extract_resampled_chunk(
    wav: wave.Wave_read,
    *,
    src_rate: int,
    base_frame: int,
    seg_frames: int,
    out_start: int,
    out_end: int,
    channel_indices: tuple[int, ...],
) -> dict[int, bytes]:
    """Read and resample [out_start, out_end) at 16 kHz mono for the requested channel(s), zero-padded to 100 ms."""
    n_out = out_end - out_start
    result: dict[int, bytes] = {}

    if src_rate == TARGET_SAMPLE_RATE:
        wav.setpos(base_frame + out_start)
        raw = wav.readframes(n_out)
        interleaved = array("h")
        interleaved.frombytes(raw)
        if sys.byteorder != "little":
            interleaved.byteswap()

        for ch in channel_indices:
            mono = interleaved[ch::STEREO_CHANNELS]
            if len(mono) < CHUNK_SAMPLES:
                mono.extend([0] * (CHUNK_SAMPLES - len(mono)))
            if sys.byteorder != "little":
                mono.byteswap()
            result[ch] = mono.tobytes()
        return result

    ratio = src_rate / TARGET_SAMPLE_RATE
    src_lo = min(int(out_start * ratio), seg_frames - 1)
    src_hi = min(int((out_end - 1) * ratio) + 1, seg_frames - 1)
    wav.setpos(base_frame + src_lo)
    raw = wav.readframes(src_hi - src_lo + 1)

    interleaved = array("h")
    interleaved.frombytes(raw)
    if sys.byteorder != "little":
        interleaved.byteswap()

    last_idx = seg_frames - 1
    for ch in channel_indices:
        src = interleaved[ch::STEREO_CHANNELS]
        out = array("h", [0]) * CHUNK_SAMPLES
        for i in range(n_out):
            pos = (out_start + i) * ratio
            idx = int(pos)
            if idx >= last_idx:
                sample = src[last_idx - src_lo]
            else:
                rel = idx - src_lo
                frac = pos - idx
                s0 = src[rel]
                sample = round(s0 + frac * (src[rel + 1] - s0))
                if sample > 32767:
                    sample = 32767
                elif sample < -32768:
                    sample = -32768
            out[i] = sample
        if sys.byteorder != "little":
            out.byteswap()
        result[ch] = out.tobytes()

    return result


class _BaseReplay:
    """Shared WAV metadata, real-time pacing, and cancellation support for replay sources."""

    def __init__(
        self,
        wav_path: str | Path,
        *,
        clock: Clock | None = None,
        speed: float = 1.0,
    ) -> None:
        if speed <= 0:
            raise ValueError(f"speed must be positive, got {speed}")
        self._wav_path = Path(wav_path)
        self._src_rate, self._total_frames = _inspect_stereo_wav(self._wav_path)
        self._clock: Clock = clock if clock is not None else SystemClock()
        self._speed = speed
        self._closed = False
        self._closed_event = asyncio.Event()

    async def _sleep_until(self, target: float) -> bool:
        if self._closed:
            return False
        delay = target - self._clock.now()
        if delay <= 0:
            return not self._closed
        sleep_task = asyncio.create_task(self._clock.sleep(delay))
        close_task = asyncio.create_task(self._closed_event.wait())
        try:
            _, pending = await asyncio.wait(
                {sleep_task, close_task},
                return_when=asyncio.FIRST_COMPLETED,
            )
            for task in pending:
                task.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
        except asyncio.CancelledError:
            sleep_task.cancel()
            close_task.cancel()
            await asyncio.gather(sleep_task, close_task, return_exceptions=True)
            raise
        return not self._closed

    async def close(self) -> None:
        self._closed = True
        self._closed_event.set()


class WavReplay(_BaseReplay):
    """Full stereo WAV replay implementing AudioSource (left = agent, right = customer)."""

    async def chunks(self) -> AsyncIterator[AudioChunk]:
        if self._closed or self._total_frames == 0:
            return

        total_out = round(self._total_frames * TARGET_SAMPLE_RATE / self._src_rate)
        if total_out == 0:
            return

        chunk_step_s = (CHUNK_MS / 1000.0) / self._speed
        origin = self._clock.now()
        n_chunks = (total_out + CHUNK_SAMPLES - 1) // CHUNK_SAMPLES

        with wave.open(str(self._wav_path), "rb") as wav:
            for k in range(n_chunks):
                if k > 0 and not await self._sleep_until(origin + k * chunk_step_s):
                    return
                if self._closed:
                    return

                out_start = k * CHUNK_SAMPLES
                out_end = min(out_start + CHUNK_SAMPLES, total_out)
                channel_pcm = _extract_resampled_chunk(
                    wav,
                    src_rate=self._src_rate,
                    base_frame=0,
                    seg_frames=self._total_frames,
                    out_start=out_start,
                    out_end=out_end,
                    channel_indices=(0, 1),
                )
                t_ms = k * CHUNK_MS
                for ch_idx, speaker in _CHANNEL_SPEAKERS:
                    if self._closed:
                        return
                    yield AudioChunk(channel=speaker, pcm=channel_pcm[ch_idx], t_ms=t_ms)


class HalfLiveReplay(_BaseReplay):
    """Half-live WAV replay implementing AudioSource: streams only the customer (right) channel turn-by-turn.

    Each customer turn preceded by an agent turn waits until the gateway sets `agent_turn_ended`.
    """

    def __init__(
        self,
        wav_path: str | Path,
        turns: str | Path | Sequence[Turn | Mapping[str, Any] | CustomerTurn],
        *,
        agent_turn_ended: asyncio.Event | None = None,
        clock: Clock | None = None,
        speed: float = 1.0,
    ) -> None:
        super().__init__(wav_path, clock=clock, speed=speed)
        self.turns: list[CustomerTurn] = load_customer_turns(turns)
        self.agent_turn_ended: asyncio.Event = (
            agent_turn_ended if agent_turn_ended is not None else asyncio.Event()
        )

    async def _wait_for_agent_turn_end(self) -> bool:
        """Wait until agent_turn_ended is set or close() is called. Returns False if closed."""
        if self._closed:
            return False
        if self.agent_turn_ended.is_set():
            self.agent_turn_ended.clear()
            return True

        agent_task = asyncio.create_task(self.agent_turn_ended.wait())
        close_task = asyncio.create_task(self._closed_event.wait())
        try:
            _, pending = await asyncio.wait(
                {agent_task, close_task},
                return_when=asyncio.FIRST_COMPLETED,
            )
            for task in pending:
                task.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
        except asyncio.CancelledError:
            agent_task.cancel()
            close_task.cancel()
            await asyncio.gather(agent_task, close_task, return_exceptions=True)
            raise

        if self._closed:
            return False
        self.agent_turn_ended.clear()
        return True

    async def chunks(self) -> AsyncIterator[AudioChunk]:
        if self._closed or self._total_frames == 0 or not self.turns:
            return

        chunk_step_s = (CHUNK_MS / 1000.0) / self._speed
        call_origin = self._clock.now()

        with wave.open(str(self._wav_path), "rb") as wav:
            for turn_idx, turn in enumerate(self.turns):
                if self._closed:
                    return

                if turn.wait_for_agent:
                    if not await self._wait_for_agent_turn_end():
                        return
                elif turn.gap_ms > 0:
                    gap_s = (turn.gap_ms / 1000.0) / self._speed
                    if not await self._sleep_until(self._clock.now() + gap_s):
                        return

                start_frame = min(round(turn.start_ms * self._src_rate / 1000), self._total_frames)
                end_frame = min(round(turn.end_ms * self._src_rate / 1000), self._total_frames)
                seg_frames = max(0, end_frame - start_frame)
                total_out = round(seg_frames * TARGET_SAMPLE_RATE / self._src_rate)
                if total_out == 0:
                    continue

                turn_origin = self._clock.now()
                turn_t0_ms = round((turn_origin - call_origin) * 1000)
                n_chunks = (total_out + CHUNK_SAMPLES - 1) // CHUNK_SAMPLES

                for k in range(n_chunks):
                    if k > 0 and not await self._sleep_until(turn_origin + k * chunk_step_s):
                        return
                    if self._closed:
                        return

                    out_start = k * CHUNK_SAMPLES
                    out_end = min(out_start + CHUNK_SAMPLES, total_out)
                    channel_pcm = _extract_resampled_chunk(
                        wav,
                        src_rate=self._src_rate,
                        base_frame=start_frame,
                        seg_frames=seg_frames,
                        out_start=out_start,
                        out_end=out_end,
                        channel_indices=(1,),
                    )
                    yield AudioChunk(
                        channel="customer",
                        pcm=channel_pcm[1],
                        t_ms=turn_t0_ms + k * CHUNK_MS,
                    )

                # Finish the final 100 ms slot before moving to the next turn.
                if turn_idx + 1 < len(self.turns):
                    if not await self._sleep_until(turn_origin + n_chunks * chunk_step_s):
                        return
