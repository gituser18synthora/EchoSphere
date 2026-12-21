"""Synthetic second readings and in-memory waiting hubs."""
import unicodedata

import pytest

from shared.orchestration import lang
from shared.orchestration.lang.scripts import NAME_ENDINGS, STOP_WORDS
from tests.unit.test_language_bot_independent_review import (
    CALENDARS, CODES, LANGUAGES, NATIVE, answer, paper,
)
from voice_runtime.reread_check import names_a_language, same_sounds


@pytest.mark.parametrize("code", LANGUAGES)
def test_spaced_quantity_units_and_decimal_boundaries(code):
    prefix = CODES[code] + " "
    value = prefix + "− " + NATIVE[code] + " %"
    for candidate in ("+ 18 %", "- 18", "- 18 ‰"):
        assert not same_sounds(value, prefix + candidate, english=True)
    assert not same_sounds(prefix + "12 . 06", prefix + "12 / 06", english=True)


@pytest.mark.parametrize("code", CALENDARS)
def test_spoken_numerals_keep_order_with_digits(code):
    word = lang.get(code).calendar.numbers.split()[6]
    assert not same_sounds("08 " + word, word + " 08", english=True)


@pytest.mark.parametrize("stop", sorted(STOP_WORDS))
def test_stop_marker_survives_a_second_reading(stop):
    assert not same_sounds("registration " + stop, "registration", english=True)


@pytest.mark.parametrize("code", CALENDARS)
def test_decomposed_language_cases_at_punctuation(code):
    pack = lang.get(code)
    for name in pack.language_names:
        for ending in NAME_ENDINGS:
            if ord(name[0]) // 128 == ord(ending[0]) // 128:
                assert names_a_language("ink/" + unicodedata.normalize("NFD", name + ending))


@pytest.mark.parametrize("code", CALENDARS)
async def test_named_question_needs_consistent_evidence(code):
    f = paper("red", "blue", "else", config={"optionHub": True})
    for text in ("Use blue?", "Use red?", "Use a colour?"):
        state = await answer(f, code + "-IN", text, signal="question",
                             option="b1" if "red" in text else "b0")
        assert state["awaiting"] == "slot"


@pytest.mark.parametrize("code", CALENDARS)
async def test_literal_aliases_with_generated_ids_keep_their_identity(code):
    f = paper("lime", "plum", "else", ids=["null", "null", "fallback"])
    f["edges"][2]["to"] = "p0"
    state = await answer(f, code + "-IN", "plum")
    assert state["answered_option"] == "pick_1"


@pytest.mark.parametrize("code", CALENDARS)
def test_spelling_variants_cannot_change_value(code):
    calendar = lang.get(code).calendar
    for variant, n in calendar.number_variants:
        other = calendar.numbers.split()[n % 31]
        assert not same_sounds("registration " + variant, "registration " + other, english=True)


@pytest.mark.parametrize("code", CALENDARS)
async def test_new_version_reasks_without_spending_a_miss(monkeypatch, code):
    from shared.orchestration import workflow_engine
    from tests.unit.test_language_bot_independent_review import PaperSession

    session = PaperSession(monkeypatch, paper("lime", "plum", "else"), code + "-IN")
    try:
        await session.turn("Start the art lesson")
        revised = paper("ink", "charcoal", "else", config={"prompt": "Pick a pencil."})
        revised["version"] = 2
        monkeypatch.setattr(workflow_engine, "load_workflow_definition", lambda *a, **kw: revised)
        session.flow = revised
        state = await session.turn("charcoal", option="b1")
        assert state["awaiting"] == "slot"
        assert not state["node_retries"].get("slot")
        assert session.brain._pending_hub_edges.context["key"][0].endswith(":v2")
        assert (await session.turn("charcoal", option="b1"))["trace"][-1] == "p1"
    finally:
        await session.finish()
