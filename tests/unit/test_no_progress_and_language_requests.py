"""Loops that had no end: the same question asked again and again, and a
caller asking again and again for a language the bot does not speak.
All wording is synthetic."""

import asyncio
from unittest.mock import AsyncMock

import pytest
from pipecat.frames.frames import (
    BotStartedSpeakingFrame, BotStoppedSpeakingFrame, TextFrame,
    UserStartedSpeakingFrame, UserStoppedSpeakingFrame,
)

from shared.orchestration.phrases import canned
from shared.orchestration.voice_identity import VoiceIdentity, adapt_authored_speaker_grammar
from tests.unit.test_brain_turn_taking import make_brain, transcript
from tests.unit.test_pickup_greeting_recovery import DOWN
from tests.unit.test_workflow_closing import cleanup
from voice_runtime import turn_guards
from voice_runtime.language_follow import named_language_request


@pytest.mark.parametrize("text,code", [
    ("हेलो, कन्नडा", "kn"), ("हेलो, कन्नडा कन्नडा कन्नडा", "kn"), ("हिंदी नहीं, कन्नडा", "kn"),
    ("Kannada please", "kn"), ("tamil mein bolo", "ta"), ("कन्नड़ में बात करो", "kn"),
    ("मुझे हिंदी नहीं आती", "hi"), ("kannada nahi hindi", "hi"), ("English", "en"),
    ("telugu", "te"), ("தமிழ்", "ta"), ("मराठी में बोलिए", "mr"),
])
def test_a_language_asked_for_by_name(text, code):
    assert named_language_request(text) == code


@pytest.mark.parametrize("text", [
    "मैं कन्नड़ टीचर हूँ", "Bangalore", "हाँ", "", "my english teacher told me about this clinic",
    "tamil nadu se hoon", "नहीं", "hello",
])
def test_other_turns_are_not_language_requests(text):
    assert named_language_request(text) is None


@pytest.fixture
async def brain():
    instance = make_brain(language="hi-IN", languages=("hi-IN", "en-IN"))
    instance._take_decision = AsyncMock(return_value=None)
    yield instance
    await cleanup(instance)


def said(brain):
    return [frame.text for frame in brain._pushed if isinstance(frame, TextFrame)]


async def say(brain, text):
    before = len(brain._recorder.turns)
    await brain.process_frame(UserStartedSpeakingFrame(), DOWN)
    await brain.process_frame(transcript(text), DOWN)
    await brain.process_frame(UserStoppedSpeakingFrame(), DOWN)
    for _ in range(150):
        await asyncio.sleep(0.02)
        if len(brain._recorder.turns) > before and not brain._pending_segments:
            break
    if brain._generation is not None:
        await brain._generation
    # The reply is heard in full before the caller speaks again.
    await brain.process_frame(BotStartedSpeakingFrame(), DOWN)
    await brain.process_frame(BotStoppedSpeakingFrame(), DOWN)


async def test_each_named_request_is_answered_with_the_notice_and_nothing_else(brain):
    await say(brain, "हेलो, कन्नडा")
    first = said(brain)
    assert len(first) == 1 and "{languages}" not in first[0]
    assert first[0].startswith(canned("language_unsupported", "hi").split("{languages}")[0][:12])
    await say(brain, "हिंदी नहीं, कन्नडा")
    assert said(brain) == [first[0], first[0]]          # said again, not skipped
    brain._take_decision.assert_not_awaited()
    assert [t.route for t in brain._recorder.turns if t.role == "user"] == ["language_unsupported"] * 2
    assert brain._close_intent is None and not brain._closing


async def test_a_caller_who_keeps_asking_is_closed_politely(brain):
    for text in ("हेलो, कन्नडा", "कन्नडा", "kannada please"):
        await say(brain, text)
    assert "language_unsupported_close" in brain._recorder.event_kinds()
    assert brain._close_intent is not None and brain._close_intent.reason == "language_unsupported"
    assert said(brain)[-1] == canned("silence_close", "hi")
    assert not brain._transfer_requested
    brain._take_decision.assert_not_awaited()


async def test_zero_never_closes_on_language_requests(brain):
    brain._unsupported_language_max_requests = 0
    for text in ("कन्नडा", "kannada", "कन्नड़ में बात करो", "kannada please"):
        await say(brain, text)
    assert brain._close_intent is None
    assert len(said(brain)) == 4


async def test_a_language_the_bot_speaks_is_not_handled_here(brain):
    assert brain._match_supported("en") is not None
    assert named_language_request("English please") == "en"
    await say(brain, "English please")
    assert "language_unsupported" not in [t.route for t in brain._recorder.turns]
    assert brain._unsupported_language_requests == 0


async def test_a_language_name_the_current_step_offers_is_the_answer_to_that_step(brain):
    from voice_runtime.language_follow import step_offers_language_name

    brain._pending_hub_edges = [{"label": "Maths/Science"}, {"label": "Kannada/Tamil/Sanskrit"}]
    assert step_offers_language_name(brain, "कन्नडा") is False      # another spelling: not offered
    assert step_offers_language_name(brain, "Kannada please") is True
    await say(brain, "Kannada")
    assert "language_unsupported" not in [t.route for t in brain._recorder.turns]
    assert brain._unsupported_language_requests == 0


# ── the same question, again and again ──────────────────────────────────────


async def test_the_same_question_may_be_re_asked_a_bounded_number_of_times(brain):
    question = "क्या आप उस शहर से बात कर रहे हैं?"
    assert [await turn_guards.reask_allowed(brain, question, "workflow_answer_ambiguous") for _ in range(3)] == [True] * 3
    assert brain._close_intent is None
    assert await turn_guards.reask_allowed(brain, question, "workflow_answer_ambiguous") is False
    assert ("no_progress_bound_reached", {"path": "workflow_answer_ambiguous", "reasks": 3}) in brain._recorder.events
    assert brain._close_intent is not None and brain._close_intent.reason == "no_progress"
    assert said(brain)[-1] == canned("silence_close", "hi")
    assert not brain._transfer_requested


async def test_a_different_question_starts_a_new_count(brain):
    for _ in range(3):
        assert await turn_guards.reask_allowed(brain, "पहला सवाल?", "workflow_answer_ambiguous")
    for _ in range(3):
        assert await turn_guards.reask_allowed(brain, "दूसरा सवाल?", "workflow_answer_ambiguous")
    assert brain._close_intent is None


async def test_the_same_question_met_again_later_in_the_call_starts_a_new_count(brain):
    question = "क्या आप उस शहर से बात कर रहे हैं?"
    for _ in range(3):
        brain._turn_counter += 1
        assert await turn_guards.reask_allowed(brain, question, "workflow_answer_ambiguous")
    brain._turn_counter += 4                              # the call moved on, then came back
    for _ in range(3):
        brain._turn_counter += 1
        assert await turn_guards.reask_allowed(brain, question, "workflow_answer_ambiguous")
    assert brain._close_intent is None
    brain._turn_counter += 2                              # one turn in between keeps the run
    assert await turn_guards.reask_allowed(brain, question, "workflow_answer_ambiguous") is False


async def test_zero_leaves_re_asks_unbounded(brain):
    brain._max_question_reasks = 0
    assert all([await turn_guards.reask_allowed(brain, "सवाल?", "entry_reprompt") for _ in range(12)])
    assert brain._close_intent is None


# ── the bot's own grammar in fixed lines ────────────────────────────────────

FEMALE, MALE = VoiceIdentity(name="a", gender="female"), VoiceIdentity(name="b", gender="male")


@pytest.mark.parametrize("key", ["entry_retry_prefix", "language_unsupported"])
def test_fixed_hindi_lines_agree_with_a_female_voice(key):
    line = canned(key, "hi")
    spoken = adapt_authored_speaker_grammar(line, FEMALE)
    assert "पाया" not in spoken and "पाई" in spoken
    assert "सकता" not in spoken
    assert adapt_authored_speaker_grammar(spoken, MALE) == line


def test_forms_that_agree_with_another_noun_are_left_alone():
    assert adapt_authored_speaker_grammar("क्या आप फॉर्म भर पाया?", FEMALE) == "क्या आप फॉर्म भर पाया?"
    line = "उसने जो पाया वह मैं देख लेता हूँ।"
    assert adapt_authored_speaker_grammar(line, FEMALE) == "उसने जो पाया वह मैं देख लेती हूँ।"
    neutral = VoiceIdentity(name="c", gender="neutral")
    assert adapt_authored_speaker_grammar(canned("entry_retry_prefix", "hi"), neutral) == canned("entry_retry_prefix", "hi")
