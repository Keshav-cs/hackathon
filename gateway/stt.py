"""One Gemini Transcribe Live session per channel.

- Audio: 16-bit LE mono PCM at 16 kHz, sent as it arrives (100 ms frames).
- interim_input_transcription -> partial text (replaces the current partial).
- input_transcription -> final text for one utterance (end-of-utterance from Gemini's VAD).
- A local energy VAD stamps speech start/end, used for turn times and the stt_ms latency.
- Reconnects when a session drops, on go_away, and before the 10-minute session limit.
"""
from __future__ import annotations

import asyncio
import contextlib
import time
from array import array
from typing import Awaitable, Callable

from gateway.obs import log

SAMPLE_RATE = 16_000
SESSION_ROTATE_S = 9 * 60 + 30   # rotate before the 10-minute cap, at a pause
SESSION_HARD_S = 9 * 60 + 50
VOICE_RMS = 600                  # int16 RMS above this counts as speech
HANGOVER_MS = 600                # silence after speech before local VAD calls end of speech
QUEUE_MAX = 600                  # 60 s of audio buffered while reconnecting

OnText = Callable[[str, str, int, int, int], Awaitable[None]]  # (channel, text, t_ms, speech_start, speech_end)


def rms(pcm: bytes) -> float:
    a = array("h")
    a.frombytes(pcm[: len(pcm) - len(pcm) % 2])
    if not a:
        return 0.0
    return (sum(x * x for x in a) / len(a)) ** 0.5


class EnergyVad:
    """Tracks the start and end (ms) of the current utterance on one channel."""

    def __init__(self) -> None:
        self.speech_start: int | None = None
        self.last_voice: int | None = None
        self.in_speech = False

    def feed(self, pcm: bytes, t_ms: int) -> str | None:
        """Returns 'start' or 'end' on transitions."""
        voiced = rms(pcm) >= VOICE_RMS
        if voiced:
            self.last_voice = t_ms + len(pcm) // 32
            if not self.in_speech:
                self.in_speech = True
                if self.speech_start is None:
                    self.speech_start = t_ms
                return "start"
        elif self.in_speech and self.last_voice is not None and t_ms - self.last_voice >= HANGOVER_MS:
            self.in_speech = False
            return "end"
        return None

    def take(self, now: int) -> tuple[int, int]:
        """Consume the utterance bounds for a final transcript."""
        start = self.speech_start if self.speech_start is not None else now
        end = self.last_voice if self.last_voice is not None else now
        self.speech_start = None if not self.in_speech else self.last_voice
        return start, max(start, end)


class SttChannel:
    def __init__(
        self,
        channel: str,
        model: str,
        vocabulary: list[str],
        on_partial: OnText,
        on_final: OnText,
        now_ms: Callable[[], int],
        *,
        language_codes: list[str] | None = None,
        hybrid_endpointing: bool = False,
        call_id: str = "",
        connect: Callable | None = None,
    ) -> None:
        self.channel = channel
        self.model = model
        self.vocabulary = vocabulary[:100]
        self.language_codes = language_codes or []
        self.on_partial = on_partial
        self.on_final = on_final
        self.now_ms = now_ms
        self.hybrid = hybrid_endpointing
        self.call_id = call_id
        self._connect = connect
        self.vad = EnergyVad()
        self.q: asyncio.Queue[tuple[str, bytes | None]] = asyncio.Queue(maxsize=QUEUE_MAX)
        self._task: asyncio.Task | None = None
        self._closed = False
        self._partial_open = False
        self.reconnects = 0

    # ------------------------------------------------------------------ input
    def push(self, pcm: bytes, t_ms: int) -> None:
        edge = self.vad.feed(pcm, t_ms)
        self._put(("audio", pcm))
        if edge == "end" and self.hybrid:
            self._put(("end", None))

    def _put(self, item) -> None:
        if self.q.full():
            with contextlib.suppress(asyncio.QueueEmpty):
                self.q.get_nowait()
        self.q.put_nowait(item)

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._run(), name=f"stt-{self.channel}")

    async def close(self) -> None:
        self._closed = True
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._task

    # ------------------------------------------------------------------ session loop
    def _config(self):
        from google.genai import types

        return types.LiveConnectConfig(
            response_modalities=["TEXT"],
            input_audio_transcription=types.AudioTranscriptionConfig(
                language_codes=self.language_codes, custom_vocabulary=self.vocabulary or None,
            ),
        )

    def _open(self):
        if self._connect:
            return self._connect(self.model, self._config())
        from gateway.config import get_settings
        from gateway.llm import client

        return client(get_settings().stt_location).aio.live.connect(model=self.model, config=self._config())

    async def _run(self) -> None:
        backoff = 0.5
        while not self._closed:
            started = time.monotonic()
            try:
                async with self._open() as session:
                    log("stt_session_open", call_id=self.call_id, channel=self.channel, reconnects=self.reconnects)
                    backoff = 0.5
                    sender = asyncio.create_task(self._send_loop(session, started))
                    try:
                        await self._recv_loop(session, started)
                    finally:
                        sender.cancel()
                        with contextlib.suppress(asyncio.CancelledError, Exception):
                            await sender
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001 - reconnect on any session failure
                log("stt_session_error", "WARNING", call_id=self.call_id, channel=self.channel,
                    error=f"{type(e).__name__}: {str(e)[:300]}")
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 5)
            if not self._closed:
                self.reconnects += 1
                log("stt_session_rotate", call_id=self.call_id, channel=self.channel,
                    age_s=round(time.monotonic() - started, 1))

    async def _send_loop(self, session, started: float) -> None:
        from google.genai import types

        while True:
            kind, pcm = await self.q.get()
            if kind == "end":
                await session.send_realtime_input(audio_stream_end=True)
                continue
            await session.send_realtime_input(audio=types.Blob(data=pcm, mime_type=f"audio/pcm;rate={SAMPLE_RATE}"))
            age = time.monotonic() - started
            if age > SESSION_HARD_S or (age > SESSION_ROTATE_S and not self._partial_open and not self.vad.in_speech):
                await session.close()  # receive loop ends -> _run reconnects
                return

    async def _recv_loop(self, session, started: float) -> None:
        while not self._closed:
            got_any = False
            async for msg in session.receive():
                got_any = True
                await self._handle(msg)
                if getattr(msg, "go_away", None):
                    log("stt_go_away", call_id=self.call_id, channel=self.channel)
                    return
            if not got_any:
                return  # socket closed

    async def _handle(self, msg) -> None:
        sc = getattr(msg, "server_content", None)
        if not sc:
            return
        interim = getattr(sc, "interim_input_transcription", None)
        if interim and interim.text and interim.text.strip():
            self._partial_open = True
            now = self.now_ms()
            start = self.vad.speech_start if self.vad.speech_start is not None else now
            await self.on_partial(self.channel, interim.text.strip(), now, start, now)
        final = getattr(sc, "input_transcription", None)
        if final and final.text and final.text.strip():
            self._partial_open = False
            now = self.now_ms()
            start, end = self.vad.take(now)
            await self.on_final(self.channel, final.text.strip(), now, start, end)
