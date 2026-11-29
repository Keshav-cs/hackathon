"""Generate fixtures/events.jsonl, the fake server event stream the agent screen plays with ?fake=1.

Built from fixtures/demo_call.json and fixtures/lead_ankit.json so the UI, tests and eval harness
all follow the same script. Every event is validated against gateway.schemas before it is written.

    python scripts/make_fake_events.py
    python scripts/make_fake_events.py fixtures/supported/demo_call.json fixtures/supported/events.jsonl
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from pydantic import TypeAdapter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from gateway.brief import two_points  # noqa: E402
from gateway.prompts import TTL_TURNS  # noqa: E402
from gateway.schemas import Lead, ServerEvent  # noqa: E402

PRE_CALL_MS = 3000   # lead card is shown this long before the call connects
STT_MS = 350         # fake delay: speech end -> final transcript
LLM_MS = 900         # fake delay: final transcript -> turn result

CHECKLIST_LABELS = {
    "C1": "Name, company and recording disclosure",
    "C2": "Customer agrees to continue",
    "C3": "Ask health conditions for members",
    "C4": "Disclose pre-existing disease waiting period (36 months)",
    "C5": "Never promise claim approval",
    "C6": "State the free-look period (30 days)",
    "C7": "Ask permission before sending the payment link",
}
INFO = {
    "ped_waiting": ("Pre-existing diseases", "Diabetes and other pre-existing diseases are covered after 36 months of continuous cover. Declare them now; non-disclosure can void claims."),
}
OBJECTIONS = {
    "employer_cover": ("Objection: employer cover is enough",
                       "Office ka cover job ke saath khatam ho jata hai, aur 3 lakh family aur papa ke liye kam padta hai. Ye policy aapke saath rehti hai, aur Section 80D mein tax benefit bhi milta hai."),
}
TROUBLESHOOT = {
    "otp_not_received": ("OTP not received",
                         "1. Ask if DND is on or the SIM is in another phone. 2. Resend after 30 seconds. 3. Offer UPI on the same link, which needs no OTP."),
}
ALERTS = {
    "claim_promise": "Don't promise claim approval. Say: claims are approved as per policy terms.",
}
NEXT_QUESTION = "Ask about health conditions (sugar, BP, past surgery) for each member."


def build(call_path: Path | None = None) -> list[dict]:
    call = json.loads((call_path or ROOT / "fixtures/demo_call.json").read_text(encoding="utf-8"))
    lead = Lead.model_validate_json((ROOT / "fixtures/lead_ankit.json").read_text(encoding="utf-8"))

    ev: list[dict] = []

    def add(t: int, **e) -> None:
        if e.get("type") == "prompt":
            e["body"] = two_points(e["body"])  # same 2-point limit as the live gateway
        ev.append({"t_ms": t, **e})

    add(0, type="call_status", status="waiting")
    add(0, type="lead", lead=lead.model_dump())
    add(0, type="checklist", items=[{"id": c, "status": "pending", "evidence_turn": None} for c in CHECKLIST_LABELS])
    add(PRE_CALL_MS, type="call_status", status="connected")

    status = {c: "pending" for c in CHECKLIST_LABELS}
    stage = None
    open_prompts: dict[str, tuple[str, str, int]] = {}  # prompt_id -> (kind, checklist id it waits for or "", turn shown)
    n = 0
    turn_no = 0

    def show(t: int, pid: str, kind: str, waits: str = "", **fields) -> None:
        # Same kind replaces the one on screen, as in the live gateway.
        for old, (k, _, _) in list(open_prompts.items()):
            if k == kind:
                add(t, type="prompt_clear", prompt_id=old)
                del open_prompts[old]
        open_prompts[pid] = (kind, waits, turn_no)
        add(t, type="prompt", prompt_id=pid, kind=kind, **fields)

    for turn in call["turns"]:
        tid, x = turn["turn_id"], turn["expect"]
        turn_no += 1
        start, end = turn["start_ms"] + PRE_CALL_MS, turn["end_ms"] + PRE_CALL_MS
        words = turn["text"].split()
        add(start + (end - start) // 2, type="transcript", turn_id=tid, speaker=turn["speaker"],
            text=" ".join(words[: max(1, len(words) // 2)]), final=False)
        t_final = end + STT_MS
        add(t_final, type="transcript", turn_id=tid, speaker=turn["speaker"], text=turn["text"], final=True)
        t = t_final + LLM_MS

        # Prompts expire after their TTL in turns, like the live gateway.
        for pid, (kind, _, shown_at) in list(open_prompts.items()):
            ttl = TTL_TURNS.get(kind)
            if ttl is not None and turn_no - shown_at >= ttl:
                add(t, type="prompt_clear", prompt_id=pid)
                del open_prompts[pid]

        if x.get("stage") and x["stage"] != stage:
            stage = x["stage"]
            add(t, type="stage", stage=stage)

        changed = False
        for c in x.get("due", []):
            if status[c] == "pending":
                status[c] = "due"
                changed = True
                n += 1
                pid = f"p-comp-{n}"
                show(t, pid, "compliance", c, title=f"Say now: {CHECKLIST_LABELS[c]}",
                    body=CHECKLIST_LABELS[c], source=f"checklist:{c}", evidence_turn=tid)
        for c in x.get("ticks", []):
            status[c] = "done"
            changed = True
            for pid, (_, waits, _) in list(open_prompts.items()):
                if waits == c:
                    add(t, type="prompt_clear", prompt_id=pid)
                    del open_prompts[pid]
        for c in x.get("breaches", []):
            status[c] = "breached"
            changed = True
        if changed:
            add(t, type="checklist", items=[{"id": c, "status": s, "evidence_turn": tid if s != "pending" else None}
                                            for c, s in status.items()])

        if x.get("alert"):
            n += 1
            pid = f"p-alert-{n}"
            show(t, pid, "alert", title="Compliance alert",
                body=ALERTS[x["alert"]], source="checklist:C5", evidence_turn=tid)
        if x.get("objection"):
            n += 1
            title, body = OBJECTIONS[x["objection"]]
            show(t, f"p-obj-{n}", "objection", title=title, body=body,
                source=f"objection:{x['objection']}", evidence_turn=tid)
        if x.get("next_question"):
            n += 1
            show(t, f"p-nq-{n}", "next_question", title="Ask next",
                body=NEXT_QUESTION, source=None, evidence_turn=tid)
        for kb in x.get("info", []):
            n += 1
            title, body = INFO[kb]
            show(t, f"p-info-{n}", "info", title=title, body=body,
                source=f"kb:{kb}", evidence_turn=tid)
        if x.get("troubleshoot"):
            n += 1
            title, body = TROUBLESHOOT[x["troubleshoot"]]
            show(t, f"p-ts-{n}", "troubleshoot", title=title, body=body,
                source=f"kb:{x['troubleshoot']}", evidence_turn=tid)
        if x.get("fields"):
            add(t, type="fields", fields=x["fields"], source_turns=[tid])
        add(t, type="latency", turn_id=tid, stt_ms=STT_MS, llm_ms=LLM_MS, total_ms=STT_MS + LLM_MS)

        # The agent uses the ask box just before T17 (free-look reminder is showing).
        if tid == "T16":
            add(t + 2500, type="ask_answer", question="free look kitne din?",
                answer="30 days from the date the customer receives the policy. They can cancel for a refund minus stamp duty and medical test costs.",
                source="free_look")

    last = call["turns"][-1]["end_ms"] + PRE_CALL_MS
    add(last + 1500, type="call_status", status="ended")
    w = call["expected_wrapup"]
    add(last + 4000, type="wrapup", fields=w["fields"], disposition=w["disposition"], summary=w["summary"])

    ev.sort(key=lambda e: e["t_ms"])  # stable: keeps insertion order within the same ms
    adapter = TypeAdapter(ServerEvent)
    for e in ev:
        adapter.validate_python(e)
    return ev


def main() -> None:
    # Optional: python scripts/make_fake_events.py <call.json> <events.jsonl>, for another recorded scenario.
    call_path = (ROOT / sys.argv[1]) if len(sys.argv) > 1 else None
    events = build(call_path)
    out = (ROOT / sys.argv[2]) if len(sys.argv) > 2 else ROOT / "fixtures/events.jsonl"
    out.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in events), encoding="utf-8")
    print(f"wrote {len(events)} events to {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
