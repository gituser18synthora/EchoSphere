"""Time an interrupted opening's question from its completed synthesis."""

import pytest
from pipecat.processors.frame_processor import FrameDirection

from tests.unit.test_pickup_greeting_recovery import GREETING, INTRO, QUESTION, brain, cut, greet, hello_turn, spoken
from voice_runtime.brain import ConversationBrain
from voice_runtime.frames import ReplyTTSCompleteFrame, ReplyTTSInterruptedFrame


AUDIO_S = len(GREETING) / 20
LATE_CUT_S = AUDIO_S - 0.1


def sentences():
    intro_s = len(INTRO) / 20
    return [(len(INTRO), intro_s), (len(QUESTION), AUDIO_S - intro_s)]


async def greet_with_completed_audio(brain):
    marker = await greet(brain)
    await brain.process_frame(ReplyTTSCompleteFrame(marker=marker, sentences=sentences()), FrameDirection.UPSTREAM)


def test_estimate_without_a_length_keeps_the_original_rate():
    estimate = ConversationBrain._greeting_question_heard_after
    expected = GREETING.index(QUESTION) / 14 + min(1.5, len(QUESTION) / 28)
    assert estimate(GREETING) == expected
    assert estimate(GREETING, 0.0) == expected


def test_estimate_uses_the_rate_of_the_rendered_greeting():
    estimate = ConversationBrain._greeting_question_heard_after
    assert estimate(GREETING, len(GREETING) / 14) == estimate(GREETING)
    at_twenty = estimate("  " + GREETING + "  ", AUDIO_S)
    assert at_twenty == pytest.approx(GREETING.index(QUESTION) / 20 + min(1.5, len(QUESTION) / 40))
    assert at_twenty < LATE_CUT_S < estimate(GREETING)


@pytest.mark.parametrize("salutation", ["hello", "हेलो।"])
async def test_salutation_after_question_repeats_only_question(brain, salutation):
    await greet_with_completed_audio(brain)
    opening = brain._opening_greeting
    await cut(brain, played=LATE_CUT_S)
    await hello_turn(brain, salutation)
    assert spoken(brain) == [GREETING, QUESTION]
    assert opening["audio_s"] == pytest.approx(AUDIO_S)
    assert "opening_greeting_recovered" not in brain._recorder.event_kinds()
    event, = [data for kind, data in brain._recorder.events if kind == "pickup_hello_answered"]
    assert event["opening_heard"] is False
    assert not brain._identity.confirmed
    brain._take_decision.assert_not_called()


async def test_salutation_over_intro_replays_the_full_greeting_once(brain):
    await greet_with_completed_audio(brain)
    await cut(brain, played=1.0)
    await hello_turn(brain)
    assert spoken(brain) == [GREETING, GREETING]
    assert brain._recorder.event_kinds().count("opening_greeting_recovered") == 1


@pytest.mark.parametrize("answer", ["yes", "haan", "हाँ जी"])
async def test_answer_contract_accepts_yes_after_question(brain, answer):
    brain._flow_answer_contract = True
    await greet_with_completed_audio(brain)
    await cut(brain, played=LATE_CUT_S)
    assert not brain._pickup_response_before_question(answer)
    assert not brain._pickup_hello_pending(answer)


async def test_answer_contract_keeps_yes_over_intro_pending(brain):
    brain._flow_answer_contract = True
    await greet_with_completed_audio(brain)
    await cut(brain, played=1.0)
    assert brain._pickup_response_before_question("yes")
    assert brain._pickup_hello_pending("yes")


@pytest.mark.parametrize("report", ["none", "interrupted", "stale_marker", "failed"])
async def test_without_completed_length_the_same_cut_still_replays(brain, report):
    marker = await greet(brain)
    if report == "interrupted":
        await brain.process_frame(ReplyTTSInterruptedFrame(marker=marker, sentences=sentences()), FrameDirection.UPSTREAM)
    elif report != "none":
        frame = ReplyTTSCompleteFrame(marker=marker - 1 if report == "stale_marker" else marker,
                                      failed=report == "failed", sentences=sentences())
        await brain.process_frame(frame, FrameDirection.UPSTREAM)
    await cut(brain, played=LATE_CUT_S)
    assert "audio_s" not in brain._opening_greeting
    await hello_turn(brain)
    assert spoken(brain) == [GREETING, GREETING]
    assert brain._recorder.event_kinds().count("opening_greeting_recovered") == 1
