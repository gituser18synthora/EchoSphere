"""Synthetic boundary cases beyond the independent review."""
import pytest

from shared.orchestration.decision_schema import parse_decision
from tests.unit.test_language_bot_independent_review import PaperSession, answer, offered, paper
from voice_runtime.reread_check import same_sounds, skeleton


@pytest.mark.parametrize("a,b", [
    ("-18", "18"), ("0018", "18"), ("18 92", "1892"), ("18.2", "182"),
    ("18", ""), ("", "18"), ("AB18", "AP18"), ("18 92", "92 18"),
    ("4 am", "4 pm"), ("18 April", "18 August"), ("one", "two"),
])
def test_facts_survive_english_rescue(a, b):
    assert not same_sounds("paper " + a, "paper " + b, english=True)


def test_normalized_code_and_consonants():
    assert same_sounds("പാർസൽ ൦൧൮", "पार्सल 018")
    assert skeleton("ൾ") == "l"
    assert skeleton("फ़र्ज़") == skeleton("farz")
    assert skeleton("ड़") == "r"


def test_overlong_response_is_never_an_existing_id():
    decision = parse_decision({"option": "q" * 65, "confidence": .99,
                               "next_action": "continue_workflow"})
    assert decision.option_stated and decision.option is None


def test_offers_are_complete_or_use_literal_fallback():
    assert not offered(paper("red/blue", "blue/red", "else"), "kn-IN")
    labels = [f"paper{i}" for i in range(17)]
    assert len(offered(paper(*labels[:16], "else"), "kn-IN")) == 16
    assert not offered(paper(*labels, "else"), "kn-IN")
    assert not offered(paper("red", "blue", "else"), "hi-IN")


async def test_large_hub_last_literal_is_reachable():
    saved = await answer(paper(*(f"paper{i}" for i in range(17)), "else"), "kn-IN", "paper16")
    assert saved["trace"][-1] == "p16"


async def test_bare_ambiguous_refusal_ignores_even_a_named_guess():
    saved = await answer(paper("yes", "no", "no/other", "else"), "kn-IN",
                         "ಇಲ್ಲ", signal="refusal", option="b1", repeats=3)
    assert saved["awaiting"] == "slot"


async def test_short_answer_script_refreshes_without_a_voice_switch(monkeypatch):
    session = PaperSession(monkeypatch, paper("red", "blue", "else"), "hi-IN")
    try:
        await session.turn("Start the art lesson")
        assert not session.brain._pending_hub_options
        saved = await session.turn("ನೀಲಿ", option="b1")
        assert saved["answered_option"] == "b1"
        assert session.brain._conversation_language == "hi-IN"
    finally:
        await session.finish()


async def test_specific_literal_survives_a_null_reading():
    saved = await answer(paper("red card", "blue card", "else"), "kn-IN",
                         "please send the blue card")
    assert saved["trace"][-1] == "p1"
    assert saved["answered_option"] == "b1"
