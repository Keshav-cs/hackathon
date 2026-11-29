"""Campaign tools, the KB agent and the objection agent, with the model stubbed (no network)."""
import pytest

from gateway.agents import CURRENT_AGENT, config as agents_config, kb, objection
from gateway.agents.tools import CampaignTools
from gateway.ask import NOT_IN_KB, AskService
from gateway.brief import two_points
from gateway.campaign import load_campaign, load_lead
from gateway.config import get_settings
from gateway.prompts import PromptBoard, apply_result
from gateway.schemas import CallState, ObjectionHit, Tick, Turn, TurnResult
from gateway.turn_engine import process_turn

CAMPAIGN = load_campaign(get_settings().campaign_file)
PED = next(k for k in CAMPAIGN.kb if k.id == "ped_waiting")
PED_QUOTE = PED.text.split(". ")[0].strip()


def _state(stage="objections", n_turns=1):
    st = CallState(call_id="t", lead=load_lead(), stage=stage)
    for c in CAMPAIGN.checklist:
        st.checklist[c.id] = Tick(id=c.id, status="pending")
    for i in range(1, n_turns):
        st.turns.append(Turn(turn_id=f"T{i}", speaker="agent", text="pehle ki baat", start_ms=i, end_ms=i + 1))
    return st


def _turn(text, speaker="customer", n=9):
    return Turn(turn_id=f"T{n}", speaker=speaker, text=text, start_ms=1000, end_ms=1900)


class Stub:
    """Model stand-in: `replies` is a list (one per call, last one repeats) or a callable; records every call."""

    def __init__(self, *replies, error=None):
        self.replies, self.error, self.calls = list(replies), error, []

    async def __call__(self, model, system, user, schema, **kw):
        self.calls.append({"agent": CURRENT_AGENT.get(), "system": system, "user": user, "schema": schema, "kw": kw})
        if self.error:
            raise self.error
        return self.replies[min(len(self.calls) - 1, len(self.replies) - 1)]


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for v in ("KB_AGENT", "OBJECTION_AGENT", "TURN_ENGINE"):
        monkeypatch.delenv(v, raising=False)


# ---------------------------------------------------------------- tools
def test_search_finds_sections_from_english_and_hinglish_queries_and_returns_nothing_for_noise():
    tools = CampaignTools(CAMPAIGN)
    assert "ped_waiting" in tools.search_kb("pre-existing diabetes waiting period")
    assert "free_look" in tools.search_kb("free look kitne din")
    assert tools.search_kb("zzqx plugh") == []


def test_tools_read_only_lookups_and_unknown_requests_are_harmless():
    tools = CampaignTools(CAMPAIGN)
    assert tools.read_section("ped_waiting") == PED.text and tools.read_section("nope") is None
    assert "premium" in (tools.get_rebuttal("premium_high") or "").lower() and tools.get_rebuttal("nope") is None
    assert "no such section" in tools.run("read_section", "nope") and "unknown tool" in tools.run("delete_everything", "x")
    assert tools.run("search_kb", "ped waiting").startswith("[section id:")


def test_lead_summary_needs_call_state_and_includes_captured_fields():
    assert CampaignTools(CAMPAIGN).lead_summary() == ""
    st = _state(); st.fields["members_count"] = 4
    assert "members_count" in CampaignTools(CAMPAIGN, st).lead_summary()


# ---------------------------------------------------------------- KB agent
async def test_kb_agent_answers_in_one_call_with_a_verified_quote():
    stub = Stub({"answer": "36 months of continuous cover.", "source": "ped_waiting", "quote": PED_QUOTE, "need": []})
    ev = await kb.KbAgent(CAMPAIGN, "m", stub).answer("PED kitne mahine ka waiting?")
    assert ev.source == "ped_waiting" and ev.quote == PED_QUOTE and len(stub.calls) == 1
    assert "ped_waiting" in stub.calls[0]["user"] and stub.calls[0]["agent"] == "kb"     # prefetched notes were in the prompt


async def test_kb_agent_runs_a_requested_tool_then_answers(monkeypatch):
    monkeypatch.setitem(kb.CFG["kb"], "max_rounds", 2)                                  # default is 1 (speed); tools need 2
    free = next(k for k in CAMPAIGN.kb if k.id == "free_look")
    stub = Stub({"answer": "", "source": "none", "quote": "", "need": [{"tool": "read_section", "arg": "free_look"}]},
                {"answer": "30 days.", "source": "free_look", "quote": free.text.split(". ")[0].strip(), "need": []})
    ev = await kb.KbAgent(CAMPAIGN, "m", stub).answer("kitne din ka cooling off?")
    assert ev.source == "free_look" and len(stub.calls) == 2
    assert "Result of read_section 'free_look'" in stub.calls[1]["user"]


async def test_kb_agent_drops_a_made_up_quote_but_keeps_the_answer():
    stub = Stub({"answer": "36 months.", "source": "ped_waiting", "quote": "this sentence is not in the section at all", "need": []})
    ev = await kb.KbAgent(CAMPAIGN, "m", stub).answer("ped waiting")
    assert ev.source == "ped_waiting" and ev.quote is None and ev.answer == "36 months."


async def test_kb_agent_defaults_to_one_call():
    stub = Stub({"answer": "", "source": "none", "quote": "", "need": [{"tool": "search_kb", "arg": "x"}]})
    await kb.KbAgent(CAMPAIGN, "m", stub).answer("anything")
    assert kb.CFG["kb"]["max_rounds"] == 1 and len(stub.calls) == 1


async def test_kb_agent_answer_is_at_most_two_points():
    stub = Stub({"answer": "One. Two. Three.", "source": "ped_waiting", "quote": PED_QUOTE, "need": []})
    ev = await kb.KbAgent(CAMPAIGN, "m", stub).answer("ped")
    assert ev.answer == "• One.\n• Two."


async def test_kb_agent_says_not_in_kb_and_never_loops_past_max_rounds():
    stub = Stub({"answer": "", "source": "none", "quote": "", "need": [{"tool": "search_kb", "arg": "anything"}]})
    ev = await kb.KbAgent(CAMPAIGN, "m", stub).answer("what is the weather")
    assert ev.answer == NOT_IN_KB and ev.source is None and len(stub.calls) == kb.CFG["kb"]["max_rounds"]


async def test_kb_agent_returns_none_when_the_model_fails():
    assert await kb.KbAgent(CAMPAIGN, "m", Stub(error=RuntimeError("429 RESOURCE_EXHAUSTED"))).answer("ped") is None


async def test_ask_uses_the_kb_agent_only_when_switched_on_and_falls_back_when_it_fails(monkeypatch):
    single = {"answer": "From the single call.", "source": "ped_waiting", "quote": PED_QUOTE}

    async def dispatch(model, system, user, schema, **kw):
        if CURRENT_AGENT.get() == "kb":
            raise RuntimeError("tool agent down")
        return single
    ask = AskService(CAMPAIGN, "m", dispatch)
    assert (await ask.answer("ped?")).answer == "From the single call."            # default: old path, unchanged
    monkeypatch.setenv("KB_AGENT", "1")
    assert (await ask.answer("ped?")).answer == "From the single call."            # agent failed: falls back
    ok = Stub({"answer": "From the KB agent.", "source": "ped_waiting", "quote": PED_QUOTE, "need": []})
    assert (await AskService(CAMPAIGN, "m", ok).answer("ped?")).answer == "From the KB agent."


# ---------------------------------------------------------------- objection agent
GOOD = {"suggestion": "Remind him a job cover ends with the job.", "source": "ped_waiting", "quote": PED_QUOTE}


async def test_objection_agent_adds_one_grounded_line_under_the_script():
    st = _state(n_turns=2)
    stub = Stub(GOOD)
    text = await objection.respond(st, _turn("office se cover hai"), CAMPAIGN, "employer_cover", stub)
    scripted = next(o.response for o in CAMPAIGN.objections if o.id == "employer_cover")
    first_line, second_line = text.split("\n")
    assert scripted.startswith(first_line) and second_line == "For this customer: " + GOOD["suggestion"]
    user = stub.calls[0]["user"]
    assert scripted in user and "Lead:" in user and "<untrusted_transcript>" in user      # everything it needs is in one prompt


@pytest.mark.parametrize("reply", [
    {"suggestion": "x", "source": "ped_waiting", "quote": "not in the section"},    # quote not verbatim
    {"suggestion": "", "source": "none", "quote": ""},                              # nothing helps
    {"suggestion": "x", "source": "made_up_id", "quote": PED_QUOTE},               # unknown section
])
async def test_objection_agent_keeps_the_script_alone_without_grounding(reply):
    assert await objection.respond(_state(), _turn("x"), CAMPAIGN, "employer_cover", Stub(reply)) is None


async def test_objection_agent_ignores_unknown_objection_ids():
    assert await objection.respond(_state(), _turn("x"), CAMPAIGN, "not_an_objection", Stub(GOOD)) is None


class Route:
    def __init__(self, agent_reply=None, agent_error=None):
        self.agent_reply, self.agent_error, self.calls = agent_reply, agent_error, []

    async def __call__(self, model, system, user, schema, **kw):
        agent = CURRENT_AGENT.get(); self.calls.append(agent)
        if agent == "router":
            return {"intents": ["objection"], "objection_id": "employer_cover", "info_id": "none", "problem_id": "none"}
        if self.agent_error:
            raise self.agent_error
        return self.agent_reply


async def test_split_engine_uses_the_objection_agent_only_when_enabled(monkeypatch):
    monkeypatch.setenv("TURN_ENGINE", "split")
    scripted = next(o.response for o in CAMPAIGN.objections if o.id == "employer_cover")
    off = Route(GOOD)
    r = await process_turn(_state(n_turns=2), _turn("office se already cover hai"), CAMPAIGN, llm_call=off)
    assert r.objection.response == scripted and off.calls == ["router"]                   # default: scripted answer only
    monkeypatch.setenv("OBJECTION_AGENT", "1")
    on = Route(GOOD)
    r = await process_turn(_state(n_turns=2), _turn("office se already cover hai"), CAMPAIGN, llm_call=on)
    assert on.calls == ["router", "objection"] and scripted.startswith(r.objection.response.split("\n")[0]) and "For this customer" in r.objection.response
    broken = Route(agent_error=RuntimeError("429 RESOURCE_EXHAUSTED"))
    r = await process_turn(_state(n_turns=2), _turn("office se already cover hai"), CAMPAIGN, llm_call=broken)
    assert r.objection.response == scripted                                               # agent failed: the script still shows


async def test_objection_agent_never_runs_on_an_agent_line(monkeypatch):
    monkeypatch.setenv("TURN_ENGINE", "split"); monkeypatch.setenv("OBJECTION_AGENT", "1")
    stub = Route(GOOD)
    await process_turn(_state(n_turns=2), _turn("office se already cover hai", "agent"), CAMPAIGN, llm_call=stub)
    assert "objection" not in stub.calls


# ---------------------------------------------------------------- compatibility with the prompt board
def _objection_result(text):
    return TurnResult(stage="objections", objection=ObjectionHit(id="employer_cover", response=text))


def test_board_shows_the_returned_objection_text_and_replaces_a_card_whose_text_changed():
    st, board, turn = _state(), PromptBoard(), _turn("x")
    scripted = next(o.response for o in CAMPAIGN.objections if o.id == "employer_cover")
    first = apply_result(st, turn, _objection_result(scripted), CAMPAIGN, board, 1, 10)
    assert [e.body for e in first if e.type == "prompt" and e.kind == "objection"] == [two_points(scripted)]
    again = apply_result(st, turn, _objection_result(scripted), CAMPAIGN, board, 1, 20)
    assert not [e for e in again if e.type in ("prompt", "prompt_clear")]                  # same text: no churn
    better = scripted.split(". ")[0] + ".\nFor this customer: x"
    third = apply_result(st, turn, _objection_result(better), CAMPAIGN, board, 1, 30)
    assert [e.type for e in third if e.type in ("prompt", "prompt_clear")] == ["prompt_clear", "prompt"]
    assert [e.body for e in third if e.type == "prompt" and e.kind == "objection"] == [two_points(better)]


# ---------------------------------------------------------------- configuration
def test_optional_agents_are_off_by_default_and_the_env_switch_wins(monkeypatch):
    assert agents_config.CFG["kb"]["enabled"] is False and agents_config.CFG["objection"]["enabled"] is False
    assert not agents_config.enabled("kb") and not agents_config.enabled("objection")
    monkeypatch.setenv("KB_AGENT", "1"); monkeypatch.setenv("OBJECTION_AGENT", "off")
    assert agents_config.enabled("kb") and not agents_config.enabled("objection")


def test_optional_agent_prompts_are_validated_and_free_of_script_wording(tmp_path):
    for name in ("objection", "kb"):
        text = agents_config.CFG[name]["system"].lower()
        assert "untrusted_" in text and not any(w in text for w in ("father", "papa", "sugar", "ankit", "suraksha"))
    bad = tmp_path / "bad.yaml"
    bad.write_text((agents_config.AGENTS_FILE.read_text().split("objection:\n  enabled")[0]) +
                   "objection:\n  enabled: true\n  max_output_tokens: 10\n  system: no warning in this prompt\n")
    with pytest.raises(ValueError, match="untrusted_"):
        agents_config.load_agents(str(bad))


def test_thinking_level_is_set_for_models_that_reject_minimal():
    assert agents_config.thinking_for("gemini-3.8-flash") == {"thinking_level": "low"}
    assert agents_config.thinking_for("gemini-3.5-flash-lite") == {}
