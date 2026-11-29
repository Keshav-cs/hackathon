"""One writer per WebSocket. JSON events keep their order and are never dropped; audio frames are droppable
(oldest first) so a slow client can't stall the call or delay prompts."""
from __future__ import annotations

import asyncio
import contextlib
from collections import deque


class Outbox:
    def __init__(self, ws, *, max_audio_frames: int = 5):
        self.ws = ws
        self.max_audio_frames = max_audio_frames
        self.dropped_audio = 0
        self.closed = False
        self._q: deque[tuple[str, object]] = deque()
        self._audio_queued = 0
        self._wake = asyncio.Event()
        self._task = asyncio.create_task(self._run(), name="outbox")

    def put_json(self, data: dict) -> None:
        if self.closed:
            return
        self._q.append(("json", data))
        self._wake.set()

    def put_audio(self, frame: bytes) -> None:
        if self.closed:
            return
        if self._audio_queued >= self.max_audio_frames:
            for i, (kind, _) in enumerate(self._q):
                if kind == "audio":
                    del self._q[i]
                    self._audio_queued -= 1
                    self.dropped_audio += 1
                    break
        self._q.append(("audio", frame))
        self._audio_queued += 1
        self._wake.set()

    async def _run(self) -> None:
        try:
            while True:
                while not self._q:
                    self._wake.clear()
                    await self._wake.wait()
                kind, payload = self._q.popleft()
                try:
                    if kind == "json":
                        await self._send_json(payload)
                    else:
                        self._audio_queued -= 1
                        await self._send_audio(payload)
                except Exception:  # noqa: BLE001 - dead socket
                    self.closed = True
                    self._q.clear()
                    self._audio_queued = 0
                    return
        except asyncio.CancelledError:
            raise

    async def _send_json(self, payload: dict) -> None:
        await self.ws.send_json(payload)

    async def _send_audio(self, frame: bytes) -> None:
        await self.ws.send_bytes(frame)

    async def close(self) -> None:
        self.closed = True
        self._task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await self._task
