"""The native filler pack's brain checks, question exclusions and the
cue-selection validation of saved values (synthetic text only)."""
import random

import pytest

from shared.orchestration.lang import lines
from shared.orchestration.naturalness import (
    SpeechNaturalnessPlanner,
    native_filler_check,
    validate_human_speech,
)


def _planner(native: bool) -> SpeechNaturalnessPlanner:
    return SpeechNaturalnessPlanner({"native_acknowledgements": native}, rng=random.Random(1))


QUESTION = {"te": "మీరు ఎప్పుడు వస్తారు", "kn": "ನೀವು ಯಾವಾಗ ಬರ್ತೀರಾ", "ml": "നിങ്ങൾ എപ്പോ വരും",
            "ta": "அது என்ன", "gu": "તમે ક્યારે આવશો"}


@pytest.mark.parametrize("lang", sorted(QUESTION))
def test_legacy_false_cannot_disable_safety(lang):
    legacy = _planner(False)
    assert native_filler_check(legacy, "question", lang, QUESTION[lang]) is True
    assert native_filler_check(legacy, "withhold", lang, "2500", exact_pending=True) is True
    assert native_filler_check(legacy, "stale", lang, "hi") is True
    assert native_filler_check(object(), "question", lang, QUESTION[lang]) is False


@pytest.mark.parametrize("lang", sorted(QUESTION))
def test_a_bot_reads_a_native_question_even_at_the_end_of_the_turn(lang):
    assert native_filler_check(_planner(True), "question", lang, QUESTION[lang]) is True


@pytest.mark.parametrize("lang,text", [
    ("kn", "ನಾನು ಯಾವಾಗಲೂ ಮನೆಯಲ್ಲೇ ಇರ್ತೀನಿ"),
    ("kn", "ಯಾಕೆಂದ್ರೆ ನಾನು ಊರಲ್ಲಿಲ್ಲ"),
    ("gu", "હું ઘરે નથી કેમ કે બહાર છું"),
    ("gu", "મને ક્યારેય call નથી આવ્યો"),
    ("te", "ఎలాగైనా రేపు రండి"),
])
def test_a_statement_that_only_contains_a_question_word_is_not_a_question(lang, text):
    assert native_filler_check(_planner(True), "question", lang, text) is False


def test_withhold_follows_critical_content_and_a_pending_exact_value():
    on = _planner(True)
    assert native_filler_check(on, "withhold", "te", "నా అకౌంట్ నంబర్ చెప్తాను") is True
    assert native_filler_check(on, "withhold", "te", "సరే అండి", exact_pending=False) is False
    assert native_filler_check(on, "withhold", "te", "సరే అండి", exact_pending=True) is True
    assert native_filler_check(on, "withhold", "hi", "ठीक है", exact_pending=True) is False


def test_a_preface_planned_for_another_language_is_stale():
    on = _planner(True)
    assert native_filler_check(on, "stale", "te-IN", "hi") is True
    assert native_filler_check(on, "stale", "te-IN", None) is True
    assert native_filler_check(on, "stale", "te-IN", "te") is False


def test_the_exclusion_lists_only_name_pack_languages_with_question_terms():
    assert set(lines.FILLER_QUESTION_EXCLUDES) <= set(lines.FILLER_QUESTIONS)


def test_a_saved_cue_selection_keeps_saving_while_a_new_unknown_one_is_refused():
    saved = {"latency_filler_cue_selection": {"te": {"primary": "gone_cue", "alternates": []}}}
    assert validate_human_speech(saved, existing=saved) == []
    assert validate_human_speech(saved, existing={})
    fresh = {"latency_filler_cue_selection": {"te": {"primary": "positive_ack", "alternates": ["hmm"]}}}
    assert validate_human_speech(fresh, existing={}) == []


def test_old_selection_does_not_block_edits_to_another_language():
    key = "latency_filler_cue_selection"
    saved = {key: {"te": {"primary": 12}}}
    updated = {key: {**saved[key], "ml": {"primary": "confirm"}}}
    assert not validate_human_speech(updated, existing=saved)
    assert validate_human_speech(updated, existing={})


@pytest.mark.parametrize("code", lines.NATIVE_ACKS)
def test_native_letter_names_need_word_boundaries(code):
    planner = SpeechNaturalnessPlanner()
    for word in lines.FILLER_INITIALS[code][-2:]:
        assert planner.native_filler_context(code, ". - ".join(word)) == "critical"
        assert planner.native_filler_context(code, "x" + word) == "ordinary"
        assert planner.native_filler_context(code, word + "x") == "ordinary"


async def test_classification_shared_with_rearm_and_preface_but_not_next_turn(monkeypatch):
    from tests.unit.test_multilingual_platform_review_r3 import native_delay, tool_preface
    from tests.unit.test_multilingual_platform_review_r2 import BLUE

    brain, stub = native_delay()
    brain._conversation_language = "te-IN"
    text = BLUE["te"]
    calls = []
    original = brain._naturalness.native_filler_context

    def classify(language, utterance):
        calls.append((language, utterance))
        return original(language, utterance)

    monkeypatch.setattr(brain._naturalness, "native_filler_context", classify)
    try:
        for turn in (1, 2):
            brain._turn_counter = turn
            await brain._arm_latency_filler(text)
            await brain._arm_latency_filler(text, resume=True)
            tool_preface(brain, text)
            assert len(stub.arms) == 2 * turn
            assert calls == [("te", text)] * turn
        brain._pending_ask_shape = {"kind": "address"}
        await brain._arm_latency_filler(text, resume=True)
        assert len(stub.arms) == 4
        assert not tool_preface(brain, text)
    finally:
        await brain.cleanup()


async def test_pending_script_guard_only_reads_configured_terms():
    from tests.unit.test_latency_filler import make_brain, _FillerStub
    from tests.unit.test_multilingual_platform_review_r2 import ADDRESS

    for languages, critical in [(["te"], False), (["te", "kn"], True)]:
        brain = make_brain(_FillerStub(), languages=languages, language="te-IN")
        try:
            result = brain._naturalness.native_filler_context("te", ADDRESS["kn"])
            assert (result == "critical") is critical
        finally:
            await brain.cleanup()
