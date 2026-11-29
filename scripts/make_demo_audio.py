"""Synthesize fixtures/demo_call.wav (left = agent, right = customer) from fixtures/demo_call.json with Gemini TTS.

Lets the scripted call run end to end through the gateway's real STT with no one reading lines:
    python scripts/make_demo_audio.py            # needs GEMINI_API_KEY; TTS_MODEL overrides the model
Each turn is placed at its scripted start_ms (pushed later if the previous line ran long). The actual
placement is written to fixtures/demo_call_audio.json.
"""
from __future__ import annotations

import asyncio
import io
import json
import os
import sys
import wave
from array import array
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from gateway.config import get_settings  # noqa: E402  (loads .env)

RATE = 16000
VOICES = {"agent": os.environ.get("TTS_AGENT_VOICE", "Kore"), "customer": os.environ.get("TTS_CUSTOMER_VOICE", "Charon")}
STYLE = {"agent": "Say in a polite, clear Indian-English tele-sales voice, Hinglish words pronounced naturally: ",
         "customer": "Say casually, like an Indian customer on a phone call, Hinglish pronounced naturally: "}


def resample(pcm: bytes, src: int) -> array:
    a = array("h")
    a.frombytes(pcm)
    if src == RATE:
        return a
    ratio = src / RATE
    n = int(len(a) / ratio)
    out = array("h", bytes(n * 2))
    for i in range(n):
        p = i * ratio
        j = int(p)
        f = p - j
        nxt = a[j + 1] if j + 1 < len(a) else a[j]
        out[i] = int(a[j] * (1 - f) + nxt * f)
    return out


async def tts(client, model: str, text: str, speaker: str) -> tuple[bytes, int]:
    from google.genai import types

    resp = await client.aio.models.generate_content(
        model=model,
        contents=text,
        config=types.GenerateContentConfig(
            response_modalities=["AUDIO"],
            speech_config=types.SpeechConfig(voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=VOICES[speaker]))),
        ),
    )
    part = resp.candidates[0].content.parts[0].inline_data
    data = part.data
    if (part.mime_type or "").startswith("audio/wav") or data[:4] == b"RIFF":
        with wave.open(io.BytesIO(data), "rb") as w:
            return w.readframes(w.getnframes()), w.getframerate()
    rate = 24000
    for tok in (part.mime_type or "").split(";"):
        if tok.strip().startswith("rate="):
            rate = int(tok.split("=")[1])
    return data, rate


async def main() -> None:
    from gateway.llm import client

    model = os.environ.get("TTS_MODEL", "gemini-3.8-flash-tts")
    call = json.loads((ROOT / "fixtures/demo_call.json").read_text(encoding="utf-8"))
    c = client()
    sem = asyncio.Semaphore(4)

    async def one(t):
        async with sem:
            return await tts(c, model, t["text"], t["speaker"])

    clips = await asyncio.gather(*(one(t) for t in call["turns"]))
    tracks = {"agent": array("h"), "customer": array("h")}
    placed, cursor = [], 0
    for t, (pcm, rate) in zip(call["turns"], clips):
        audio = resample(pcm, rate)
        start = max(t["start_ms"], cursor + 400 if placed else t["start_ms"])
        end = start + len(audio) * 1000 // RATE
        for ch, tr in tracks.items():
            need = start * RATE // 1000 - len(tr)
            if need > 0:
                tr.extend(array("h", bytes(need * 2)))
        tracks[t["speaker"]].extend(audio)
        placed.append({"turn_id": t["turn_id"], "speaker": t["speaker"], "start_ms": start, "end_ms": end})
        cursor = end
        print(f"{t['turn_id']:>4} {t['speaker']:<8} {start:>6}-{end:<6} ms")
    n = max(len(tr) for tr in tracks.values()) + RATE  # 1 s tail of silence
    for tr in tracks.values():
        tr.extend(array("h", bytes((n - len(tr)) * 2)))
    inter = array("h", bytes(n * 4))
    inter[0::2] = tracks["agent"]
    inter[1::2] = tracks["customer"]
    out = ROOT / "fixtures/demo_call.wav"
    with wave.open(str(out), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(inter.tobytes())
    (ROOT / "fixtures/demo_call_audio.json").write_text(json.dumps({"model": model, "turns": placed}, indent=2), encoding="utf-8")
    print(f"wrote {out.relative_to(ROOT)} ({n / RATE:.1f} s) with {model}")


if __name__ == "__main__":
    if not get_settings().has_llm_credentials:
        sys.exit("Set GOOGLE_GENAI_USE_VERTEXAI=true + GCP_PROJECT (Vertex AI) or GEMINI_API_KEY")
    asyncio.run(main())
