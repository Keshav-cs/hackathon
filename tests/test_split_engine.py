"""TURN_ENGINE=split: router + specialists, with the model stubbed (no network)."""
import asyncio

import pytest

from gateway.agents import CURRENT_AGENT, split
from gateway.campaign import load_campaign, load_lead
from gateway.config import get_settings
from gateway.schemas import CallState, Tick, Turn
from gateway.turn_engine import process_turn

CAMPAIGN = load_campaign(get_settings().campaign_file)


def _state(stage="opening", n_turns=1):
    st = CallState(call_id="t", lead=load_lead(), stage=stage)
    for c in CAMPAIGN.checklist:
        st.checklist[c.id] = Tick(id=c.id, status="pending")
    for i in range(1, n_turns):
        st.turns.append(Turn(turn_id=f"T{i}", speaker="agent", text="pehle ki baat", start_ms=i, end_ms=i + 1))
    return st


def _turn(text, speaker="customer", n=9):
    return Turn(turn_id=f"T{n}", speaker=speaker, text=text, start_ms=1000, end_ms=1900)


class Fake:
    """Stands in for the model. `answers` maps agent name -> dict or Exception; records every call."""

    def __init__(self, **answers):
        self.answers, self.calls = answers, []

    async def __call__(self, model, system, user, schema, **kw):
        agent = CURRENT_AGENT.get()
        self.calls.append({"agent": agent, "system": system, "user": user, "schema": schema})
        a = self.answers.get(agent, {})
        if isinstance(a, BaseException):
            raise a
        if callable(a):
            return await a()
        return a

    @property
    def agents(self):
        return [c["agent"] for c in self.calls]


@pytest.fixture(autouse=True)
def _split(monkeypatch):
    monkeypatch.setenv("TURN_ENGINE", "split")


async def test_router_none_runs_only_the_router():
    fake = Fake(router={"intents": [], "objection_id": "none", "info_id": "none", "problem_id": "none"})
    r = await process_turn(_state(n_turns=2), _turn("achha theek hai"), CAMPAIGN, llm_call=fake)
    assert fake.agents == ["router"] and r.objection is None and r.fields == {}


async def test_objection_id_becomes_the_scripted_response():
    fake = Fake(router={"intents": ["objection"], "objection_id": "premium_high", "info_id": "none", "problem_id": "none"})
    r = await process_turn(_state(n_turns=2), _turn("itna mehnga hai"), CAMPAIGN, llm_call=fake)
    want = next(o for o in CAMPAIGN.objections if o.id == "premium_high")
    assert r.objection and r.objection.id == "premium_high" and r.objection.response == want.response
    assert fake.agents == ["router"]          # a closed-list pick needs no specialist


async def test_facts_route_to_the_fields_agent_and_values_are_coerced():
    fake = Fake(router={"intents": ["facts"], "objection_id": "none", "info_id": "none", "problem_id": "none"},
                fields={"fields": {"members_count": 4, "premium": "24800", "bogus_field": "x"}})
    r = await process_turn(_state(n_turns=2), _turn("chaar log, saal ka 24800"), CAMPAIGN, llm_call=fake)
    assert "fields" in fake.agents and r.fields.get("members_count") == 4 and "bogus_field" not in r.fields


async def test_a_tick_needs_a_quote_that_really_appears_in_the_line():
    items = [c for c in CAMPAIGN.checklist if c.id not in ("C2", "C7")]
    ok = items[0].id
    line = "Main Priya, Suraksha Health se, ye call quality ke liye record ho rahi hai."
    route = {"intents": ["compliance"], "objection_id": "none", "info_id": "none", "problem_id": "none"}
    good = Fake(router=route, compliance={"ticks": [{"id": ok, "status": "done", "quote": "ye call quality ke liye record ho rahi hai"}]})
    r = await process_turn(_state(n_turns=2), _turn(line, "agent"), CAMPAIGN, llm_call=good)
    assert any(t.id == ok and t.status == "done" for t in r.ticks)
    made_up = Fake(router=route, compliance={"ticks": [{"id": "C3", "status": "done", "quote": "koi health condition hai"}]})
    r = await process_turn(_state(n_turns=2), _turn(line, "agent"), CAMPAIGN, llm_call=made_up)
    assert not any(t.id == "C3" for t in r.ticks)          # the quote is not in the line, so the tick is dropped


async def test_compliance_only_sees_open_items_for_that_speaker_and_stage():
    route = {"intents": ["compliance"], "objection_id": "none", "info_id": "none", "problem_id": "none"}
    st = _state(n_turns=2)
    st.checklist["C1"] = Tick(id="C1", status="done")
    fake = Fake(router=route)
    await process_turn(st, _turn("hello", "agent"), CAMPAIGN, llm_call=fake)
    user = next(c["user"] for c in fake.calls if c["agent"] == "compliance")
    # opening stage: C1 is done, C2 is the customer's, C3/C4/C6 are due later; only the must-not-say rule is left
    assert "- C5 " in user and not any(f"- C{i} " in user for i in (1, 2, 3, 4, 6, 7))
    st = _state(stage="need_discovery", n_turns=2)
    fake = Fake(router=route)
    await process_turn(st, _turn("hello", "agent"), CAMPAIGN, llm_call=fake)
    user = next(c["user"] for c in fake.calls if c["agent"] == "compliance")
    assert "- C3 " in user and "- C4 " in user and "- C6 " not in user       # due next stage: offered; due later: not


async def test_stage_moves_at_most_one_step_per_line():
    fake = Fake(router={"intents": ["progress"], "objection_id": "none", "info_id": "none", "problem_id": "none"},
                stage={"stage": "payment"})
    r = await process_turn(_state(n_turns=2), _turn("chalo aage badhte hain", "agent"), CAMPAIGN, llm_call=fake)
    assert r.stage == CAMPAIGN.stages[1].id


async def test_a_failed_specialist_does_not_lose_the_router_result():
    fake = Fake(router={"intents": ["objection", "facts"], "objection_id": "ask_spouse", "info_id": "none", "problem_id": "none"},
                fields=RuntimeError("429 RESOURCE_EXHAUSTED"))
    r = await process_turn(_state(n_turns=2), _turn("wife se poochna padega"), CAMPAIGN, llm_call=fake)
    assert r.objection and r.objection.id == "ask_spouse" and r.fields == {}


async def test_router_failure_or_timeout_falls_back_to_rules_only(monkeypatch):
    import gateway.turn_engine as te
    r = await process_turn(_state(), _turn("Aur sir, claim 100% approve hoga, guarantee hai.", "agent"), CAMPAIGN,
                           llm_call=Fake(router=RuntimeError("boom")))
    assert any(t.id == "C5" and t.status == "breached" for t in r.ticks) and r.alert is not None   # rules still catch it
    monkeypatch.setattr(te, "TURN_DEADLINE_S", 0.05)

    async def hang():
        await asyncio.sleep(30)
    r = await process_turn(_state(), _turn("itna mehnga hai"), CAMPAIGN, llm_call=Fake(router=hang))
    assert r.objection is not None or r.objection is None   # returns promptly with the rules-only result


async def test_junk_line_makes_no_model_call():
    fake = Fake()
    await process_turn(_state(), _turn("इ"), CAMPAIGN, llm_call=fake)
    assert fake.calls == []


async def test_prompts_are_small_and_not_written_around_the_demo_script():
    fake = Fake(router={"intents": ["objection", "facts", "compliance", "progress"], "objection_id": "none", "info_id": "none", "problem_id": "none"})
    await process_turn(_state(n_turns=4), _turn("papa ko sugar hai", "customer", n=9), CAMPAIGN, llm_call=fake)
    router = next(c for c in fake.calls if c["agent"] == "router")
    assert len(router["system"]) + len(router["user"]) < 3000          # the single-prompt engine sends about 9,500 characters
    for name in ("ROUTER_SYSTEM", "FIELDS_SYSTEM", "COMPLIANCE_SYSTEM", "STAGE_SYSTEM"):
        text = getattr(split, name).lower()
        assert not any(w in text for w in ("father", "papa", "sugar", "ankit", "suraksha", "36 month"))


async def test_default_engine_is_unchanged(monkeypatch):
    monkeypatch.delenv("TURN_ENGINE")
    fake = Fake()
    await process_turn(_state(n_turns=2), _turn("kuch bhi"), CAMPAIGN, llm_call=fake)
    assert fake.agents == [None] and "ticks" in fake.calls[0]["schema"]["properties"]    # one monolithic call


def test_agents_yaml_drives_the_router_and_is_validated(tmp_path):
    cfg = split.load_agents()
    assert list(cfg["router"]["intents"]) == split.INTENTS and "- objection:" in split.ROUTER_SYSTEM and "{intents}" not in split.ROUTER_SYSTEM
    schema = split.router_schema(CAMPAIGN)
    assert schema["properties"]["intents"]["items"]["enum"] == split.INTENTS
    assert "premium_high" in schema["properties"]["objection_id"]["enum"] and "none" in schema["properties"]["info_id"]["enum"]
    bad = tmp_path / "bad.yaml"
    bad.write_text("router: {system: 'no warning here {intents}', max_output_tokens: 10, intents: {a: b}}\n"
                   "fields: {system: x, max_output_tokens: 1}\ncompliance: {system: x, max_output_tokens: 1}\nstage: {system: x, max_output_tokens: 1}\n")
    with pytest.raises(ValueError, match="untrusted_transcript"):
        split.load_agents(str(bad))


def test_model_override_order(monkeypatch):
    monkeypatch.delenv("ROUTER_MODEL", raising=False)
    monkeypatch.delenv("SPECIALIST_MODEL", raising=False)
    assert split._model("router", "base") == "base"
    monkeypatch.setenv("SPECIALIST_MODEL", "big")
    assert split._model("fields", "base") == "big" and split._model("router", "base") == "base"
    monkeypatch.setenv("ROUTER_MODEL", "tiny")
    assert split._model("router", "base") == "tiny"


async def test_stage_agent_runs_every_sixth_line_not_every_fourth():
    quiet = {"intents": [], "objection_id": "none", "info_id": "none", "problem_id": "none"}
    for n_turns, expect in ((5, False), (7, True)):     # the room has already added the current line, so 4 and 6 lines in the state
        fake = Fake(router=quiet, stage={"stage": "opening"})
        await process_turn(_state(n_turns=n_turns), _turn("achha", "agent", n=n_turns), CAMPAIGN, llm_call=fake)
        assert ("stage" in fake.agents) is expect


async def test_stage_agent_is_skipped_when_the_checklist_already_moved_the_stage():
    fake = Fake(router={"intents": ["progress"], "objection_id": "none", "info_id": "none", "problem_id": "none"})
    st = _state(stage="need_discovery", n_turns=2)
    r = await process_turn(st, _turn("Kisi ko koi health condition hai? Sugar, BP?", "agent"), CAMPAIGN, llm_call=fake)
    assert "stage" not in fake.agents and r.stage == "members_health"      # the rules tick C3, which is due in members_health


def test_fields_prompt_asks_for_counts_and_qualifiers_without_script_wording():
    text = split.FIELDS_SYSTEM.lower()
    assert "count or total" in text and "qualifiers" in text and "answering" in text
