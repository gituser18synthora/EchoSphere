"""Boundary cases for synthetic waiting menus and completed answers."""
import pytest

from shared.orchestration.workflow_engine import _specific_answer_token, _waiting_answer
from tests.unit.test_language_bot_independent_review import PaperSession, paper
from tests.unit.test_multilingual_platform_review_r3 import authored_choices


@pytest.mark.parametrize("token", ["a4", "7", "xy", "on"])
def test_short_code_only_matches_a_whole_waiting_answer(token):
    assert _waiting_answer(token, f"choose ({token})")
    assert not _waiting_answer(token, token + "0")
    assert not _waiting_answer(token, "x" + token)
    assert not _specific_answer_token(token)


@pytest.mark.parametrize("token", ["no", "ok"])
def test_short_generic_reply_is_not_a_code(token):
    assert not _waiting_answer(token, token)


async def test_a_new_answer_can_reopen_even_with_an_ambiguous_original_alias(monkeypatch):
    labels = ["amber", "blue", "navy"]
    cfg = authored_choices(labels)
    first, second, _ = cfg["answerOptions"]
    first["id"], second["id"] = second["id"], first["id"]
    second["to"] = "p0"
    flow = paper(*labels, "else", config=cfg)
    flow["edges"][2]["to"] = "p0"
    session = PaperSession(monkeypatch, flow, "en-IN")
    try:
        await session.turn("Start the printing project")
        original = await session.turn("amber", option=None)
        assert original["answered_option"] is None
        assert tuple(original["answered_literal"]) == ("amber", "p0")
        updated = await session.turn("navy", option="b2")
        assert updated["trace"][-1] == "p2"
    finally:
        await session.finish()


async def test_unconfigured_initial_locale_does_not_create_choices(monkeypatch):
    session = PaperSession(monkeypatch, paper("blue", "red", "else"), "ta-IN")
    session.brain._config.languages = ["en-IN"]
    try:
        await session.turn("Start the printing project")
        assert not session.brain._pending_hub_options
    finally:
        await session.finish()


async def test_earlier_mention_does_not_supply_the_requested_attribute():
    from tests.unit.test_language_bot_independent_review import answer
    from tests.unit.test_multilingual_platform_review_r2 import correction, THICK
    from tests.unit.test_multilingual_platform_review_r4 import BLUE, PAPER, WANT

    code = "ta"
    flow = paper("yes", "no", "correction", "else", config=correction(code))
    text = f"Earlier {THICK[code]}. {BLUE[code]} {PAPER[code]} {WANT[code]}"
    state = await answer(flow, "ta-IN", text, option=None)
    assert "style" not in state["slots"]
