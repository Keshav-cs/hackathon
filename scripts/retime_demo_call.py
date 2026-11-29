"""Make the 'supported' demo call: the recorded call with a few pauses added, so Wiser's prompt is on screen well
before the agent says the matching line. No model is called: it only inserts silence into fixtures/demo_call.wav.

    python scripts/retime_demo_call.py
    python scripts/make_fake_events.py fixtures/supported/demo_call.json fixtures/supported/events.jsonl

Writes fixtures/supported/{demo_call.json, demo_call.wav, demo_call_audio.json}. The originals are not touched.
Events are built from the real audio placement (fixtures/demo_call_audio.json), not the scripted one, so the
transcript and prompts line up with what is heard.
"""
from __future__ import annotations

import json
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "fixtures/supported"
# A prompt reaches the screen this long after the customer stops: STT_MS + LLM_MS in make_fake_events.py.
PIPELINE_MS = 350 + 900
# Pause before these agent turns: (the customer turn that raises the prompt, how long the prompt should be on screen
# before the agent starts the line, in ms). A few places only, with different leads on purpose: a real call is not
# evenly paced. The next-question prompt (T7) is left as recorded, so it still lands just after the agent starts.
PAUSE_BEFORE = {
    "T9": ("T8", 1800),    # waiting period disclosure + KB answer
    "T13": ("T12", 3100),  # employer-cover objection
    "T15": ("T14", 1400),  # the claim promise is flagged, then the agent corrects it ("Sorry sir...")
    "T17": ("T16", 2200),  # free-look and payment-link permission
    "T20": ("T19", 900),   # OTP problem: a tight one
}


def main() -> None:
    call = json.loads((ROOT / "fixtures/demo_call.json").read_text(encoding="utf-8"))
    placed = {t["turn_id"]: t for t in json.loads((ROOT / "fixtures/demo_call_audio.json").read_text(encoding="utf-8"))["turns"]}
    with wave.open(str(ROOT / "fixtures/demo_call.wav"), "rb") as w:
        params, frames = w.getparams(), w.readframes(w.getnframes())
    rate, width, chans = params.framerate, params.sampwidth, params.nchannels
    frame_bytes = width * chans

    # Silence to insert at each agent turn's real start, sized so its prompt leads the line by TARGET_LEAD_MS.
    inserts: list[tuple[int, int]] = []  # (audio ms, pause ms), in time order
    for agent_turn, (customer_turn, lead_ms) in PAUSE_BEFORE.items():
        gap = placed[agent_turn]["start_ms"] - placed[customer_turn]["end_ms"]
        pause = max(0, lead_ms + PIPELINE_MS - gap)
        inserts.append((placed[agent_turn]["start_ms"], pause))
    inserts.sort()

    chunks, cursor = [], 0
    for at_ms, pause_ms in inserts:
        at = int(at_ms * rate / 1000) * frame_bytes
        chunks.append(frames[cursor:at])
        chunks.append(bytes(int(pause_ms * rate / 1000) * frame_bytes))
        cursor = at
    chunks.append(frames[cursor:])

    def shift(ms: int, inclusive: bool) -> int:
        return ms + sum(p for at, p in inserts if (at <= ms if inclusive else at < ms))

    OUT.mkdir(parents=True, exist_ok=True)
    with wave.open(str(OUT / "demo_call.wav"), "wb") as w:
        w.setparams(params)
        w.writeframes(b"".join(chunks))

    turns_audio, turns_call = [], []
    for t in call["turns"]:
        p = placed[t["turn_id"]]
        start, end = shift(p["start_ms"], True), shift(p["end_ms"], True)
        turns_audio.append({"turn_id": t["turn_id"], "speaker": t["speaker"], "start_ms": start, "end_ms": end})
        turns_call.append({**t, "start_ms": start, "end_ms": end})
    (OUT / "demo_call_audio.json").write_text(json.dumps({"model": "retimed from fixtures/demo_call.wav", "turns": turns_audio}, indent=2), encoding="utf-8")
    (OUT / "demo_call.json").write_text(json.dumps({**call, "turns": turns_call}, indent=2, ensure_ascii=False), encoding="utf-8")
    print("pauses (ms):", {a: p for a, p in inserts}, "| new length s:", round(shift(placed["T22"]["end_ms"], True) / 1000, 1))


if __name__ == "__main__":
    main()
