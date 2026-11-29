"""Fixtures must match the contract, or every lane builds against the wrong thing."""
import json
from pathlib import Path

from pydantic import TypeAdapter

from gateway.schemas import Lead, ServerEvent, Turn

ROOT = Path(__file__).resolve().parents[1]
CHECKLIST = {f"C{i}" for i in range(1, 8)}
STAGES = ["opening", "need_discovery", "members_health", "plan_premium", "objections", "payment", "wrap_up"]


def test_lead_matches_schema():
    Lead.model_validate_json((ROOT / "fixtures/lead_ankit.json").read_text(encoding="utf-8"))


def test_demo_call_turns_match_schema_and_cover_every_checklist_item():
    call = json.loads((ROOT / "fixtures/demo_call.json").read_text(encoding="utf-8"))
    ids, ticked, last_end, last_stage = [], set(), -1, 0
    for raw in call["turns"]:
        x = raw["expect"]
        turn = Turn.model_validate({k: v for k, v in raw.items() if k != "expect"})
        assert turn.start_ms > last_end, f"{turn.turn_id} overlaps the previous turn"
        last_end = turn.end_ms
        ids.append(turn.turn_id)
        stage_index = STAGES.index(x["stage"])
        assert stage_index >= last_stage, f"{turn.turn_id} moves the stage backwards"
        last_stage = stage_index
        ticked |= set(x.get("ticks", [])) | set(x.get("breaches", []))
    assert ids == [f"T{i}" for i in range(1, len(ids) + 1)]
    assert ticked == CHECKLIST


def test_events_file_is_current_and_valid():
    import scripts.make_fake_events as gen

    expected = gen.build()
    lines = (ROOT / "fixtures/events.jsonl").read_text(encoding="utf-8").splitlines()
    actual = [json.loads(line) for line in lines]
    assert actual == expected, "fixtures/events.jsonl is stale: run python scripts/make_fake_events.py"
    adapter = TypeAdapter(ServerEvent)
    for e in actual:
        adapter.validate_python(e)
    assert [e["t_ms"] for e in actual] == sorted(e["t_ms"] for e in actual)


def test_fake_events_expire_prompts_like_the_gateway():
    from gateway.prompts import TTL_TURNS

    events = [json.loads(l) for l in (ROOT / "fixtures/events.jsonl").read_text(encoding="utf-8").splitlines()]
    turn, shown = 0, {}  # prompt_id -> (kind, turn shown)
    for e in events:
        if e["type"] == "transcript" and e["final"]:
            turn += 1
        elif e["type"] == "prompt":
            shown[e["prompt_id"]] = (e["kind"], turn)
        elif e["type"] == "prompt_clear":
            shown.pop(e["prompt_id"], None)
        for pid, (kind, t0) in shown.items():
            ttl = TTL_TURNS.get(kind)
            assert ttl is None or turn - t0 <= ttl, f"{pid} ({kind}) still shown {turn - t0} turns later"
        kinds = [k for k, _ in shown.values()]
        assert len(kinds) == len(set(kinds)), f"two prompts of one kind at once: {kinds}"
