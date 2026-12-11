"""Synthetic finals around the first audio of a reply to an answered turn."""
import asyncio
import time
from types import SimpleNamespace

import pytest
from pipecat.frames.frames import BotStartedSpeakingFrame, BotStoppedSpeakingFrame, UserStoppedSpeakingFrame
from pipecat.processors.frame_processor import FrameDirection

from tests.unit.test_late_final_and_episode_close import _Gate
from tests.unit.test_smart_turn_short_circuit import _dispatched, _speech, _vad_stop, _verdict, make_brain
from tests.unit.test_turn_endpointing import transcript
from voice_runtime import brain as brain_module, turn_recovery
from voice_runtime.endpointing import utterance_looks_complete


DOWN = FrameDirection.DOWNSTREAM


async def _final(brain, text):
    brain._audio_gate.last = time.monotonic()
    await brain.process_frame(transcript(text), DOWN)


def _holds(brain):
    return [data for kind, data in brain._recorder.events if kind == "stt_segment_held_during_bot_audio"]


@pytest.fixture
async def answered():
    brain, tracker, dispatched = make_brain()
    brain._audio_gate = _Gate()
    brain._finalize_grace = 0.025
    try:
        await _speech(brain, tracker)
        await _vad_stop(brain, tracker)
        await _final(brain, "मुझे बुना हुआ कपड़ा दिखाइए।")
        _verdict(tracker, 0.97)
        await brain.process_frame(UserStoppedSpeakingFrame(), DOWN)
        assert await _dispatched(dispatched)
        await brain._generation
        assert not brain._generation_in_flight()
        dispatched.clear()
        brain._turn_reply_queued = True
        brain._open_turn.completed_at = time.monotonic()
        yield brain, tracker, dispatched
    finally:
        brain._audio_gate = None
        await brain.cleanup()


@pytest.mark.parametrize("debounce_before_audio", [False, True])
@pytest.mark.parametrize(("text", "complete"), [("मखमल", False), ("रेशमी।", True)])
async def test_short_final_is_held_when_queued_reply_becomes_audible(answered, debounce_before_audio, text, complete):
    brain, _, dispatched = answered
    assert utterance_looks_complete(text) is complete
    await _final(brain, text)
    if debounce_before_audio:
        await brain._finalize_task
        assert dispatched == [] and brain._finalize_pending()
        assert _holds(brain) == []
    await brain.process_frame(BotStartedSpeakingFrame(), DOWN)
    await brain._finalize_task
    assert dispatched == []
    assert brain._pending_segments == [text]
    assert _holds(brain) == [{"reason": "reply_pending", "text": text}]
    assert not brain._finalize_pending()


async def test_no_audio_releases_the_word_after_the_due_window(answered, monkeypatch):
    brain, _, dispatched = answered
    monkeypatch.setattr(turn_recovery, "REPLY_AUDIO_DUE_S", 0.5)
    queued_at = brain._open_turn.completed_at
    await _final(brain, "रेशमी")
    await brain._finalize_task
    assert dispatched == [] and brain._finalize_pending()
    assert await _dispatched(dispatched)
    assert [text for text, _ in dispatched] == ["रेशमी"]
    assert dispatched[0][1] - queued_at >= 0.5
    assert _holds(brain) == []


def test_reply_audio_recheck_delay_caps_at_the_deadline(answered, monkeypatch):
    brain, _, _ = answered
    now = 64.0
    monkeypatch.setattr(turn_recovery, "time", SimpleNamespace(monotonic=lambda: now))
    brain._open_turn.completed_at = now
    now += turn_recovery.REPLY_AUDIO_DUE_S - 0.25
    assert turn_recovery.reply_audio_recheck_delay(brain, debounce=10.0) == 0.25
    assert turn_recovery.reply_audio_recheck_delay(brain, debounce=0.125) == 0.125
    now += 0.5
    assert turn_recovery.reply_audio_recheck_delay(brain, debounce=10.0) == 0.0


@pytest.mark.parametrize("guard", [False, True])
async def test_old_pre_audio_word_is_dropped_at_reply_end(answered, monkeypatch, guard):
    brain, _, dispatched = answered
    brain._held_segment_guard = guard
    monkeypatch.setattr(brain_module, "_HELD_SHORT_MAX_AGE_S", 0.001)
    await _final(brain, "मखमल")
    await brain.process_frame(BotStartedSpeakingFrame(), DOWN)
    await brain._finalize_task
    assert _holds(brain) == [{"reason": "reply_pending", "text": "मखमल"}]
    await brain.process_frame(BotStoppedSpeakingFrame(), DOWN)
    assert brain._recorder.event("stale_held_short_dropped")["text"] == "मखमल"
    assert not brain._pending_segments and not brain._finalize_pending()
    assert dispatched == []


async def test_no_queued_reply_leaves_a_gate_seen_final_alone(answered):
    brain, _, dispatched = answered
    brain._turn_reply_queued = False
    await _final(brain, "बैंगनी")
    await brain._finalize_task
    assert not brain._finalize_pending()
    assert [text for text, _ in dispatched] == ["बैंगनी"]
    assert _holds(brain) == []


async def test_reply_ends_before_the_orphan_timer_fires(answered):
    brain, _, dispatched = answered
    await _final(brain, "कत्थई")
    timer = brain._finalize_task
    await brain.process_frame(BotStartedSpeakingFrame(), DOWN)
    await brain.process_frame(BotStoppedSpeakingFrame(), DOWN)
    assert brain._finalize_task is timer and not timer.done()
    assert dispatched == []
    await timer
    assert [text for text, _ in dispatched] == ["कत्थई"]
    assert _holds(brain) == []
    assert brain._pending_segments == [] and not brain._finalize_pending()


@pytest.mark.parametrize("start_audio", [False, True])
async def test_long_orphan_dispatches_on_original_timer(answered, start_audio):
    brain, _, dispatched = answered
    await _final(brain, "गहरा गुलाबी कपड़ा")
    if start_audio:
        await brain.process_frame(BotStartedSpeakingFrame(), DOWN)
    await brain._finalize_task
    assert not brain._finalize_pending()
    assert await _dispatched(dispatched)
    assert dispatched[0][0] == "गहरा गुलाबी कपड़ा" and _holds(brain) == []


@pytest.mark.parametrize("exemption", ["identifier_capture", "generation_in_flight"])
async def test_existing_turn_owners_keep_the_buffer(answered, exemption, monkeypatch):
    brain, _, _ = answered
    await _final(brain, "चौदह")
    assert brain._pending_segments == ["चौदह"]
    with monkeypatch.context() as patch:
        if exemption == "identifier_capture":
            patch.setattr(brain, "_identifier_capture", object())
        else:
            patch.setattr(brain, "_generation", asyncio.get_running_loop().create_future())
        assert turn_recovery.short_final_after_reply_queued(brain) is None


async def test_later_playback_does_not_reopen_the_first_audio_window(answered):
    brain, _, dispatched = answered
    await brain.process_frame(BotStartedSpeakingFrame(), DOWN)
    await brain.process_frame(BotStoppedSpeakingFrame(), DOWN)
    await _final(brain, "बैंगनी")
    await brain.process_frame(BotStartedSpeakingFrame(), DOWN)
    await brain._finalize_task
    assert await _dispatched(dispatched)
    assert dispatched[0][0] == "बैंगनी" and _holds(brain) == []


async def test_confirmed_barge_in_dispatches_its_own_short_final(answered):
    brain, tracker, dispatched = answered
    await brain.process_frame(BotStartedSpeakingFrame(), DOWN)
    await _speech(brain, tracker)
    await _vad_stop(brain, tracker)
    await _final(brain, "सुनहरा")
    _verdict(tracker, 0.97)
    await brain.process_frame(UserStoppedSpeakingFrame(), DOWN)
    assert await _dispatched(dispatched)
    assert dispatched[0][0] == "सुनहरा" and _holds(brain) == []


@pytest.mark.parametrize("second, held", [("पीला", True), ("पीला कपड़ा", False)])
async def test_second_final_changes_the_buffer_while_waiting(answered, second, held):
    brain, _, dispatched = answered
    await _final(brain, "हल्का")
    await brain._finalize_task
    assert not dispatched and brain._finalize_pending()
    await _final(brain, second)
    await brain.process_frame(BotStartedSpeakingFrame(), DOWN)
    await brain._finalize_task
    assert not brain._finalize_pending()
    if held:
        assert dispatched == [] and brain._pending_segments == ["हल्का", second]
        assert _holds(brain) == [{"reason": "reply_pending", "text": "हल्का पीला"}]
    else:
        assert await _dispatched(dispatched)
        assert [text for text, _ in dispatched] == ["हल्का पीला कपड़ा"]
        assert _holds(brain) == []


async def test_newer_final_under_audio_restores_the_existing_reply_end_rule(answered, monkeypatch):
    brain, _, dispatched = answered
    brain._held_segment_guard = False
    monkeypatch.setattr(brain_module, "_HELD_SHORT_MAX_AGE_S", 0.001)
    await _final(brain, "गहरा")
    await brain.process_frame(BotStartedSpeakingFrame(), DOWN)
    await brain._finalize_task
    assert turn_recovery.held_before_reply(brain)
    await _final(brain, "बैंगनी")
    assert not turn_recovery.held_before_reply(brain)
    await brain.process_frame(BotStoppedSpeakingFrame(), DOWN)
    assert await _dispatched(dispatched)
    assert [text for text, _ in dispatched] == ["गहरा बैंगनी"]
    assert "stale_held_short_dropped" not in brain._recorder.event_kinds()
