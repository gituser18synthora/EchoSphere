"""Contact-only transcripts while the bot holds the floor."""

import time
from unittest.mock import Mock, call

import pytest
from pipecat.frames.frames import (
    BotStartedSpeakingFrame, BotStoppedSpeakingFrame, Frame,
    VADUserStartedSpeakingFrame, VADUserStoppedSpeakingFrame,
)
from pipecat.turns.types import ProcessFrameResult
from pipecat.turns.user_turn_processor import UserTurnProcessor

from tests.unit.test_barge_in_short_finals import clock, final, interim, make, overlap
from tests.unit.test_brain_collection_policy import turn
from tests.unit.test_brain_turn_taking import transcript
from tests.unit.test_pickup_greeting_recovery import DOWN, INTRO, greet, spoken
from tests.unit.test_sarvam_native_vad_admission import _admitted_call
from tests.unit.test_turn_admission_settings import _config
from tests.unit.test_turn_contact_rule import StubBrain
from tests.unit.test_workflow_closing import cleanup
from tests.unit.test_workflow_identity_coherence import CONTACT, QUESTION, brain_with_engine, engine
from voice_runtime.barge_in import WordConfirmedBargeInStrategy
from voice_runtime.frames import GreetingPlayedFrame


@pytest.mark.parametrize("text", [
    "Hello.", "hello hello", "हेलो हेलो", "हैलो?", "सुनिए", "suniye",
    "hello ji", "hello sir", "हाँ, हेलो", "hi", "hey",
])
@pytest.mark.parametrize("frame", [interim, final])
async def test_contact_held_per_occurrence_even_with_sustained_speech(clock, text, frame):
    held, confirmed, context = Mock(), Mock(), Mock(return_value="attention")
    strategy = make(on_contact_check=held, on_confirmed=confirmed, short_final_context=context)
    await overlap(strategy)
    clock[0] += .4
    for _ in range(2):
        assert await strategy.process_frame(frame(text)) == ProcessFrameResult.CONTINUE
    clock[0] += 1.1
    assert await strategy.process_frame(Frame()) == ProcessFrameResult.CONTINUE
    assert held.call_args_list == [call(), call()]
    context.assert_not_called()
    confirmed.assert_not_called()
    strategy.trigger_user_turn_started.assert_not_awaited()


@pytest.mark.parametrize(("text", "reason"), [
    *((word, "contextual short final (attention)") for word in ("rukiye", "ruko", "stop", "wait", "बस")),
    ("haan", "contextual short final (answer)"),
    ("hello, mera bill galat hai", "transcript (5 words >= 2)"),
])
async def test_content_still_confirms_at_its_original_arbiter(text, reason):
    held, confirmed = Mock(), Mock()
    strategy = make(short_final_context=StubBrain(ask="yes_no")._short_barge_in_context,
                    on_contact_check=held, on_confirmed=confirmed)
    await overlap(strategy)
    assert await strategy.process_frame(final(text)) == ProcessFrameResult.STOP
    confirmed.assert_called_once()
    assert confirmed.call_args.args[0] == reason
    held.assert_not_called()
    strategy.trigger_user_turn_started.assert_awaited_once()


async def test_hum_suppresses_duration_without_a_contact_event(clock):
    held = Mock()
    strategy = make(on_contact_check=held)
    await overlap(strategy)
    assert await strategy.process_frame(final("hmm")) == ProcessFrameResult.CONTINUE
    clock[0] += 1.1
    assert await strategy.process_frame(Frame()) == ProcessFrameResult.CONTINUE
    held.assert_not_called()
    strategy.trigger_user_turn_started.assert_not_awaited()


async def test_real_final_after_contact_in_same_episode_confirms():
    held = Mock()
    strategy = make(on_contact_check=held)
    await overlap(strategy)
    assert await strategy.process_frame(interim("hello")) == ProcessFrameResult.CONTINUE
    assert await strategy.process_frame(final("hello, mera bill galat hai")) == ProcessFrameResult.STOP
    held.assert_called_once_with()
    strategy.trigger_user_turn_started.assert_awaited_once()


@pytest.mark.parametrize("frame", [interim, final])
async def test_contact_resets_interim_stability_then_content_can_confirm(clock, frame):
    strategy = make()
    await overlap(strategy)
    clock[0] += .4
    content = "mera bill galat hai"
    assert await strategy.process_frame(interim(content)) == ProcessFrameResult.CONTINUE
    assert await strategy.process_frame(frame("hello")) == ProcessFrameResult.CONTINUE
    assert await strategy.process_frame(interim(content)) == ProcessFrameResult.CONTINUE
    assert await strategy.process_frame(interim(content)) == ProcessFrameResult.STOP
    strategy.trigger_user_turn_started.assert_awaited_once()


async def test_pipeline_records_only_kind_and_timestamp_for_each_held_frame():
    async with _admitted_call(_config()) as (processors, recorder):
        turns, = [p for p in processors if isinstance(p, UserTurnProcessor)]
        strategy, = turns._user_turn_controller.user_turn_strategies.start
        assert isinstance(strategy, WordConfirmedBargeInStrategy)
        await strategy.process_frame(final("hello"))  # quiet bot
        await strategy.process_frame(BotStartedSpeakingFrame())
        await strategy.process_frame(interim("hello"))
        await strategy.process_frame(final("hello"))
        held = [event for event in recorder.events if event["kind"] == "barge_in_contact_check_held"]
        assert len(held) == 2
        assert all(set(event) == {"kind", "at"} for event in held)


@pytest.fixture
async def opening_brain(engine):
    workflow, _ = engine
    brain, _ = brain_with_engine(workflow)
    brain._config.greeting = f"{INTRO} {QUESTION}"
    assert brain._held_segment_guard is False
    try:
        yield brain
    finally:
        await cleanup(brain)


async def finish_opening_with_held_final(brain, text, *, age_s):
    strategy = make(short_final_context=brain._short_barge_in_context)
    marker = await greet(brain)
    for frame in (BotStartedSpeakingFrame(), VADUserStartedSpeakingFrame(), transcript(text),
                  VADUserStoppedSpeakingFrame()):
        assert await strategy.process_frame(frame) == ProcessFrameResult.CONTINUE
        await brain.process_frame(frame, DOWN)
    assert brain._pending_segments == [text]
    assert brain._active_workflow is None and not brain._workflow_ever_routed
    # Age the buffered final without making the test sleep through the greeting.
    brain._pending_newest_final_at = time.monotonic() - age_s
    stopped = BotStoppedSpeakingFrame()
    assert await strategy.process_frame(stopped) == ProcessFrameResult.CONTINUE
    await brain.process_frame(stopped, DOWN)
    await brain.process_frame(GreetingPlayedFrame(marker=marker), DOWN)
    strategy.trigger_user_turn_started.assert_not_awaited()
    if brain._finalize_task is not None:
        await brain._finalize_task
    if brain._generation is not None:
        await brain._generation


@pytest.mark.parametrize("guard_enabled", [True, False], ids=["guard-on", "guard-off"])
async def test_pickup_contact_leaves_greeting_intact_then_haan_answers_identity(opening_brain, guard_enabled):
    brain = opening_brain
    brain._held_segment_guard = guard_enabled
    await finish_opening_with_held_final(brain, "Hello.", age_s=5.0)
    assert spoken(brain) == [brain._config.greeting]
    kinds = brain._recorder.event_kinds()
    assert "opening_greeting_interrupted" not in kinds
    assert "opening_greeting_recovered" not in kinds
    assert "pickup_hello_answered" not in kinds
    assert kinds.count("stale_held_short_dropped") == 1
    assert brain._opening_greeting["heard"]
    assert not brain._pending_segments and not brain._finalize_pending()
    assert brain._generation is None
    assert not brain._identity.confirmed and not brain._workflow_ever_routed

    await turn(brain, "haan")
    assert brain._identity.confirmed
    assert brain._recorder.workflow_slots["identity_answer"] == "yes"
    assert "contact_answer" not in brain._recorder.workflow_slots
    assert spoken(brain)[-1].endswith(CONTACT)


async def test_recent_pickup_hello_keeps_question_only_reply_with_guard_off(opening_brain):
    brain = opening_brain
    await finish_opening_with_held_final(brain, "Hello.", age_s=0.2)
    kinds = brain._recorder.event_kinds()
    assert kinds.count("pickup_hello_answered") == 1
    assert "stale_held_short_dropped" not in kinds
    assert spoken(brain) == [brain._config.greeting, QUESTION]
    assert not brain._identity.confirmed and not brain._workflow_ever_routed


async def test_stale_held_haan_keeps_identity_answer_path_with_guard_off(opening_brain):
    brain = opening_brain
    await finish_opening_with_held_final(brain, "haan", age_s=5.0)
    kinds = brain._recorder.event_kinds()
    assert "stale_held_short_dropped" not in kinds
    assert "pickup_hello_answered" not in kinds
    assert brain._identity.confirmed
    assert brain._recorder.workflow_slots["identity_answer"] == "yes"
    assert "contact_answer" not in brain._recorder.workflow_slots
    assert spoken(brain) == [brain._config.greeting, "This is the call introduction. " + CONTACT]
