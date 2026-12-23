"""The greeting never reached the caller: their first words get it once more.

Production 2026-12-23: a caller already speaking at connect (to someone next
to them, or "hello?" into the handset) cut the greeting before its first
audio; the bot then answered whatever the recognizer made of those words, or
asked the greeting's question with no introduction. Wording here is synthetic.
"""

import time
from unittest.mock import AsyncMock

import pytest
from pipecat.frames.frames import (
    BotStartedSpeakingFrame, BotStoppedSpeakingFrame, UserStartedSpeakingFrame,
)

from tests.unit.test_brain_turn_taking import make_brain
from tests.unit.test_pickup_greeting_recovery import (
    DOWN, GREETING, cut, greet, hello_turn, spoken,
)
from tests.unit.test_workflow_closing import cleanup
from voice_runtime import turn_guards
from voice_runtime.frames import GreetingPlayedFrame


@pytest.fixture
async def brain():
    instance = make_brain()
    instance._config.greeting = GREETING
    instance._take_decision = AsyncMock(return_value=None)
    yield instance
    await cleanup(instance)


NO_REQUEST_OF_ITS_OWN = [
    "करवाना है।", "हाँ।", "नहीं।", "अच्छा ठीक है", "हाँ। हेलो।", "कहिए।",
    "मिलना ही था बस उनसे। हाँ, वहीं रहती है। हेलो।", "theek hai", "No.",
]
OWN_REQUEST = [
    "wrong number", "abhi busy hoon", "baad me call karna", "एक मिनट रुको",
    "kaun bol raha hai?", "I want to talk to an agent",
]


@pytest.mark.parametrize("text", NO_REQUEST_OF_ITS_OWN)
async def test_first_words_after_an_unplayed_greeting_get_the_greeting(brain, text):
    await greet(brain)
    await cut(brain, before_audio=True)
    assert brain._opening_greeting["played"] == 0.0
    await hello_turn(brain, text)
    assert spoken(brain) == [GREETING, GREETING]
    assert "opening_greeting_recovered" in brain._recorder.event_kinds()
    brain._take_decision.assert_not_awaited()
    users = [record for record in brain._recorder.turns if record.role == "user"]
    assert [record.text for record in users] == [text]
    assert users[0].route == "pickup_greeting"
    assert not brain._identity.confirmed


@pytest.mark.parametrize("text", OWN_REQUEST)
async def test_a_request_of_the_callers_own_is_answered_as_said(brain, text):
    await greet(brain)
    await cut(brain, before_audio=True)
    await hello_turn(brain, text)
    assert "opening_greeting_recovered" not in brain._recorder.event_kinds()
    assert brain._opening_greeting is None


async def test_the_greeting_is_recovered_once_only(brain):
    await greet(brain)
    await cut(brain, before_audio=True)
    await hello_turn(brain, "करवाना है।")
    # The recovered greeting plays in full this time.
    marker = brain._opening_greeting["marker"]
    await brain.process_frame(BotStartedSpeakingFrame(), DOWN)
    await brain.process_frame(BotStoppedSpeakingFrame(), DOWN)
    await brain.process_frame(GreetingPlayedFrame(marker=marker), DOWN)
    await hello_turn(brain, "अच्छा ठीक है")
    assert spoken(brain).count(GREETING) == 2
    assert brain._recorder.event_kinds().count("opening_greeting_recovered") == 1
    assert brain._opening_greeting is None


async def test_a_greeting_that_had_begun_to_play_keeps_its_old_rules(brain):
    await greet(brain)
    await cut(brain, played=0.8)
    await hello_turn(brain, "करवाना है।")
    assert "opening_greeting_recovered" not in brain._recorder.event_kinds()
    assert brain._opening_greeting is None


async def test_recovery_can_be_switched_off(brain):
    brain._unheard_opening_recovery = False
    await greet(brain)
    await cut(brain, before_audio=True)
    await hello_turn(brain, "करवाना है।")
    assert "opening_greeting_recovered" not in brain._recorder.event_kinds()
    # A bare hello is still the pickup hello it always was.
    other = make_brain()
    other._config.greeting = GREETING
    other._take_decision = AsyncMock(return_value=None)
    other._unheard_opening_recovery = False
    try:
        await greet(other)
        await cut(other, before_audio=True)
        await hello_turn(other, "hello")
        assert spoken(other) == [GREETING, GREETING]
    finally:
        await cleanup(other)


async def test_a_fully_played_greeting_is_not_measured_as_unplayed(brain):
    """A turn dispatched at the end of the greeting's audio restarts the reply
    clock before the delivery fence arrives. The greeting's own clock keeps
    what was played, so it is not taken for a greeting nobody heard."""
    await greet(brain)
    await brain.process_frame(BotStartedSpeakingFrame(), DOWN)
    brain._opening_greeting["audio_since"] = time.monotonic() - 9.0
    await brain.process_frame(BotStoppedSpeakingFrame(), DOWN)
    assert brain._opening_greeting["audio_played"] >= 9.0
    brain._begin_reply_tracking()                 # a held segment is dispatched
    assert brain._reply_played_seconds() == 0.0
    await brain.process_frame(UserStartedSpeakingFrame(), DOWN)
    opening = brain._opening_greeting
    assert opening["interrupted"] and opening["played"] >= 9.0
    assert not turn_guards.opening_never_played(brain, "करवाना है।")
    cuts = [data for kind, data in brain._recorder.events if kind == "opening_greeting_interrupted"]
    assert cuts and cuts[0]["played_s"] >= 9.0
