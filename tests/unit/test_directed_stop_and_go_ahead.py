"""Directed stops and go-aheads while a reply is audible."""

import time
from unittest.mock import AsyncMock, Mock

import pytest
from pipecat.frames.frames import (
    BotStartedSpeakingFrame, BotStoppedSpeakingFrame, VADUserStartedSpeakingFrame, VADUserStoppedSpeakingFrame,
)
from pipecat.turns.types import ProcessFrameResult

from shared.orchestration.deterministic_answers import directed_stop_only
from tests.unit.test_barge_in_contact_checks import finish_opening_with_held_final, opening_brain
from tests.unit.test_barge_in_short_finals import clock, final, interim, overlap
from tests.unit.test_brain_collection_policy import turn
from tests.unit.test_brain_turn_taking import transcript
from tests.unit.test_pickup_greeting_recovery import DOWN, greet, spoken
from tests.unit.test_turn_contact_rule import StubBrain
from tests.unit.test_workflow_identity_coherence import CONTACT, engine
from voice_runtime import brain as brain_module
from voice_runtime.barge_in import WordConfirmedBargeInStrategy
from voice_runtime.caller_level import LevelVerdict
from voice_runtime.frames import GreetingPlayedFrame


STOPS = (
    "रुकिए।", "rukiye", "रुको, रुको।", "अरे रुको, रुको, रुको।", "वेट करो।", "wait karo", "ruk jaiye",
    "बस बस", "bas", "stop please", "please wait", "wait a second", "ek minute ruko", "hello ruko",
    "रुकिए जी", "stop,",
)
GO_AHEADS = ("हाँ बोलो।", "हाँ तो बोलो।", "ji boliye", "haan haan bolo")
PROFILES = [
    pytest.param(True, 2, id="transcript-floor-3"),
    pytest.param(False, 2, id="min-words-2"),
    pytest.param(False, 3, id="min-words-3"),
]


@pytest.mark.parametrize("text", STOPS)
def test_directed_stop(text):
    assert directed_stop_only(text)


@pytest.mark.parametrize("text", [
    "ruko mat", "bas itna hi", "bas ho gaya", "ek minute", "hello", "हाँ", "stopping", "nonstop", "",
    "wait, I have a question", "रुकिए, मुझे कुछ पूछना है", "stop " * 7,
])
def test_not_a_directed_stop(text):
    assert not directed_stop_only(text)


def arbiter(require_transcript=True, min_words=2, **options):
    strategy = WordConfirmedBargeInStrategy(
        short_final_context=StubBrain(ask="yes_no")._short_barge_in_context,
        require_transcript=require_transcript, meaningful_words=3, min_words=min_words, **options,
    )
    strategy.trigger_user_turn_started = AsyncMock()
    return strategy


@pytest.mark.parametrize(("require_transcript", "min_words"), PROFILES)
@pytest.mark.parametrize("text", STOPS)
async def test_stop_final_confirms_at_expected_arbiter(text, require_transcript, min_words):
    held, confirmed = Mock(), Mock()
    strategy = arbiter(require_transcript, min_words, on_contact_check=held, on_confirmed=confirmed)
    await overlap(strategy)
    assert await strategy.process_frame(final(text)) == ProcessFrameResult.STOP
    threshold = 3 if require_transcript else min_words
    words = len(text.split())
    expected = f"transcript ({words} words >= {threshold})" if words >= threshold else "contextual short final (attention)"
    confirmed.assert_called_once()
    assert confirmed.call_args.args[0] == expected
    strategy.trigger_user_turn_started.assert_awaited_once()
    held.assert_not_called()


@pytest.mark.parametrize(("require_transcript", "min_words"), PROFILES)
@pytest.mark.parametrize("text", GO_AHEADS)
async def test_go_ahead_final_is_held_once(text, require_transcript, min_words):
    held, confirmed = Mock(), Mock()
    strategy = arbiter(require_transcript, min_words, on_contact_check=held, on_confirmed=confirmed)
    await overlap(strategy)
    assert await strategy.process_frame(final(text)) == ProcessFrameResult.CONTINUE
    held.assert_called_once_with()
    strategy.trigger_user_turn_started.assert_not_awaited()
    confirmed.assert_not_called()


@pytest.mark.parametrize("text", ["हाँ", "नहीं", "ruko mat"])
async def test_floor_still_applies_to_other_short_finals(text):
    held, confirmed = Mock(), Mock()
    strategy = arbiter(on_contact_check=held, on_confirmed=confirmed)
    await overlap(strategy)
    assert await strategy.process_frame(final(text)) == ProcessFrameResult.CONTINUE
    held.assert_not_called()
    confirmed.assert_not_called()
    strategy.trigger_user_turn_started.assert_not_awaited()


@pytest.mark.parametrize("guard", ["no-vad", "no-reference", "background"])
async def test_directed_stop_respects_evidence_guards(guard):
    suspect = LevelVerdict(label="background_suspect", level_dbfs=-50, baseline_dbfs=-30,
                           delta_db=-20, margin_db=10, baseline_segments=3)
    options = {
        "no-vad": {},
        "no-reference": {"start_protection": True, "caller_reference_ready": lambda: False},
        "background": {"speech_classifier": lambda: suspect},
    }
    confirmed = Mock()
    strategy = arbiter(on_confirmed=confirmed, **options[guard])
    if guard == "no-vad":
        await strategy.process_frame(BotStartedSpeakingFrame())
    else:
        await overlap(strategy)
    assert await strategy.process_frame(final("rukiye")) == ProcessFrameResult.CONTINUE
    confirmed.assert_not_called()
    strategy.trigger_user_turn_started.assert_not_awaited()


def test_closing_context_stays_closed_to_directed_stops():
    brain = StubBrain(ask="yes_no")
    brain._closing = True
    assert brain._short_barge_in_context("rukiye") is None


@pytest.mark.parametrize("confirming_frame", [interim, final])
async def test_go_ahead_interim_resets_stability_then_content_can_confirm(clock, confirming_frame):
    held = Mock()
    strategy = arbiter(on_contact_check=held)
    await overlap(strategy)
    clock[0] += .4
    content = "synthetic ticket status"
    assert await strategy.process_frame(interim(content)) == ProcessFrameResult.CONTINUE
    assert await strategy.process_frame(interim("haan haan bolo")) == ProcessFrameResult.CONTINUE
    held.assert_called_once_with()
    assert await strategy.process_frame(interim(content)) == ProcessFrameResult.CONTINUE
    strategy.trigger_user_turn_started.assert_not_awaited()
    assert await strategy.process_frame(confirming_frame(content)) == ProcessFrameResult.STOP
    strategy.trigger_user_turn_started.assert_awaited_once()


@pytest.mark.parametrize("guard", [True, False], ids=["guard-on", "guard-off"])
async def test_two_go_aheads_during_greeting_leave_next_identity_answer_intact(opening_brain, guard, monkeypatch):
    brain = opening_brain
    brain._held_segment_guard = guard
    held = Mock()
    strategy = WordConfirmedBargeInStrategy(
        require_transcript=True, meaningful_words=3, short_final_context=brain._short_barge_in_context,
        on_contact_check=held,
    )
    strategy.trigger_user_turn_started = AsyncMock()

    async def feed(frame):
        assert await strategy.process_frame(frame) == ProcessFrameResult.CONTINUE
        await brain.process_frame(frame, DOWN)

    # Advance only the brain's clock through the opening; asyncio keeps its own clock.
    end = time.monotonic()
    opening_clock = Mock(wraps=time)
    with monkeypatch.context() as patch:
        patch.setattr(brain_module, "time", opening_clock)
        opening_clock.monotonic.return_value = end - 7
        marker = await greet(brain)
        await feed(BotStartedSpeakingFrame())
        for age, text in [(6, "हाँ बोलो।"), (3, "हाँ तो बोलो।")]:
            opening_clock.monotonic.return_value = end - age
            await feed(VADUserStartedSpeakingFrame())
            await feed(transcript(text))
            await feed(VADUserStoppedSpeakingFrame())
        opening_clock.monotonic.return_value = end
        await feed(BotStoppedSpeakingFrame())
        await brain.process_frame(GreetingPlayedFrame(marker=marker), DOWN)
    if brain._finalize_task is not None:
        await brain._finalize_task
    if brain._generation is not None:
        await brain._generation

    assert held.call_count == 2
    strategy.trigger_user_turn_started.assert_not_awaited()
    assert brain._opening_greeting["heard"]
    assert spoken(brain) == [brain._config.greeting]
    assert not brain._identity.confirmed
    await turn(brain, "हाँ बोल रहा हूँ।")
    assert brain._identity.confirmed
    assert brain._recorder.workflow_slots["identity_answer"] == "yes"
    assert spoken(brain) == [brain._config.greeting, "This is the call introduction. " + CONTACT]
    kinds = brain._recorder.event_kinds()
    assert {"opening_greeting_interrupted", "opening_greeting_recovered", "pickup_hello_answered"}.isdisjoint(kinds)


async def test_recent_go_ahead_with_guard_off(opening_brain):
    brain = opening_brain
    await finish_opening_with_held_final(brain, "हाँ बोलो।", age_s=0.2)
    assert "stale_held_short_dropped" not in brain._recorder.event_kinds()
    assert spoken(brain) == [brain._config.greeting, "This is the call introduction. " + CONTACT]
