"""An utterance that stops mid-sentence is not read as an answer.

Production 2026-12-23: "no, but. I." was read as a refusal and the flow said
its goodbye while the caller was still forming the sentence. Wording here is
synthetic."""

import asyncio
from unittest.mock import AsyncMock

import pytest
from pipecat.frames.frames import TextFrame, UserStartedSpeakingFrame, UserStoppedSpeakingFrame

from shared.orchestration.phrases import canned
from shared.orchestration.unfinished import trails_off
from tests.unit.test_brain_turn_taking import make_brain, stub_turn_handler, transcript
from tests.unit.test_pickup_greeting_recovery import DOWN
from tests.unit.test_workflow_closing import cleanup


@pytest.mark.parametrize("text", [
    "नहीं बट। मुझे।", "नहीं बट।", "nahi lekin", "haan but I", "No, but", "हाँ लेकिन मेरा",
    "नहीं पर", "nahi magar main", "but", "लेकिन", "ஆனால்", "కానీ", "ಆದರೆ", "പക്ഷേ", "কিন্তু",
])
def test_utterances_that_stop_where_the_sentence_was_turning(text):
    assert trails_off(text)


@pytest.mark.parametrize("text", [
    "नहीं।", "नहीं चाहिए मुझे", "नहीं, इंटरेस्ट नहीं है।", "nahi lekin baad mein", "I'm not interested",
    "but I want to know the price", "लेकिन मुझे अभी टाइम नहीं है", "मैं घर पर", "anything but that",
    "मला पण", "haan", "no", "not now, call me later", "", "नहीं नहीं नहीं",
    "मुझे नहीं करवाना है", "don't call me again",
])
def test_complete_utterances_and_refusals_are_left_alone(text):
    assert not trails_off(text)


@pytest.fixture
async def brain():
    instance = make_brain()
    instance._unfinished_wait_s = 0.2
    yield instance
    await cleanup(instance)


async def say(brain, text):
    await brain.process_frame(UserStartedSpeakingFrame(), DOWN)
    await brain.process_frame(transcript(text), DOWN)
    await brain.process_frame(UserStoppedSpeakingFrame(), DOWN)


def said(brain):
    return [frame.text for frame in brain._pushed if isinstance(frame, TextFrame)]


async def test_the_rest_of_the_sentence_is_waited_for_and_read_as_one(brain):
    handled, started = stub_turn_handler(brain)
    brain._unfinished_wait_s = 1.0
    await say(brain, "नहीं बट।")
    for _ in range(100):
        if "unfinished_utterance_wait" in brain._recorder.event_kinds():
            break
        await asyncio.sleep(0.02)
    assert "unfinished_utterance_wait" in brain._recorder.event_kinds()
    assert handled == []                          # the half is not dispatched
    await say(brain, "मुझे पहले कीमत जाननी है")
    await asyncio.wait_for(started.wait(), 2)
    assert handled == ["नहीं बट। मुझे पहले कीमत जाननी है"]
    assert "unfinished_utterance_prompted" not in brain._recorder.event_kinds()


async def test_a_caller_who_does_not_go_on_is_invited_to_and_nothing_is_decided(brain):
    brain._take_decision = AsyncMock(return_value=None)
    brain._route_turn = AsyncMock()
    await say(brain, "नहीं बट। मुझे।")
    for _ in range(100):
        await asyncio.sleep(0.02)
        if said(brain):
            break
    if brain._generation is not None:
        await brain._generation
    assert said(brain) == [canned("invite_speak", "hi")]
    brain._take_decision.assert_not_awaited()
    assert [turn.route for turn in brain._recorder.turns if turn.role == "user"] == ["unfinished_utterance"]
    assert not brain._closing and brain._close_intent is None


async def test_a_second_unfinished_turn_in_a_row_is_read_as_it_stands(brain):
    brain._unfinished_prompted = True
    handled, started = stub_turn_handler(brain)
    brain._unfinished_wait_s = 0.05
    await say(brain, "नहीं बट।")
    await asyncio.wait_for(started.wait(), 2)
    assert handled == ["नहीं बट।"]


@pytest.mark.parametrize("text", ["नहीं चाहिए मुझे", "नहीं, इंटरेस्ट नहीं है।", "nahi"])
async def test_a_genuine_refusal_is_dispatched_without_the_extra_wait(brain, text):
    brain._unfinished_wait_s = 5.0
    handled, started = stub_turn_handler(brain)
    await say(brain, text)
    await asyncio.wait_for(started.wait(), 2)
    assert handled == [text]
    assert "unfinished_utterance_wait" not in brain._recorder.event_kinds()


async def test_zero_disables_the_guard(brain):
    brain._unfinished_wait_s = 0.0
    handled, started = stub_turn_handler(brain)
    await say(brain, "नहीं बट।")
    await asyncio.wait_for(started.wait(), 2)
    assert handled == ["नहीं बट।"]
    assert "unfinished_utterance_wait" not in brain._recorder.event_kinds()
