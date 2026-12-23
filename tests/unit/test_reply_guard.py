"""A reply that is never spoken: the bounds on taking an unheard reply back.

Timelines follow production calls of 2026-12-23 (all wording synthetic):
a greeting cut at connect, then every "hello?" of the waiting caller taking
back the reply being prepared for the previous one, until the caller hung up
having heard nothing.
"""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from pipecat.frames import frames
from pipecat.frames.frames import (
    BotStartedSpeakingFrame, UserStartedSpeakingFrame,
    VADUserStartedSpeakingFrame, VADUserStoppedSpeakingFrame,
)
from pipecat.processors.frame_processor import FrameDirection
from pipecat.turns.types import ProcessFrameResult

from tests.unit.test_barge_in_background import final
from tests.unit.test_brain_turn_taking import (
    make_brain, settle, settle_turn, stub_turn_handler, transcript,
)
from tests.unit.test_workflow_closing import cleanup
from voice_runtime import barge_in, reply_guard
from voice_runtime.reply_guard import ReplyGuard, ReplyGuardPolicy

DOWN = FrameDirection.DOWNSTREAM
CONTINUE = ProcessFrameResult.CONTINUE
STOP = ProcessFrameResult.STOP


@pytest.fixture
async def brain():
    instance = make_brain()
    instance._complete_endpoint = 0.3
    yield instance
    await cleanup(instance)


async def dispatch(brain, text, started):
    """One caller utterance, endpointed early while its turn is still open
    and handed to the (blocked) handler: a reply is now in preparation."""
    started.clear()
    await brain.process_frame(VADUserStartedSpeakingFrame(), DOWN)
    await brain.process_frame(UserStartedSpeakingFrame(), DOWN)
    await brain.process_frame(VADUserStoppedSpeakingFrame(), DOWN)
    await brain.process_frame(transcript(text), DOWN)
    await asyncio.wait_for(started.wait(), 2)


async def resume(brain, text, started):
    """The caller is heard again before any reply audio: VAD, then the words."""
    started.clear()
    await brain.process_frame(VADUserStartedSpeakingFrame(), DOWN)
    await settle()
    await brain.process_frame(VADUserStoppedSpeakingFrame(), DOWN)
    await brain.process_frame(transcript(text), DOWN)


def cancels(brain):
    return [data for kind, data in brain._recorder.events
            if kind == "generation_cancelled" and data.get("reason") == "late_transcript_merge"]


def test_policy_reads_platform_settings_and_floors_bad_values():
    settings = SimpleNamespace(
        voice_late_merge_max_rewinds="3", voice_stuck_speech_dispatch_seconds=-4,
    )
    policy = ReplyGuardPolicy.from_settings(settings)
    assert policy.late_merge_max_rewinds == 3
    assert policy.stuck_speech_dispatch_seconds == 0.0
    assert ReplyGuardPolicy.from_settings(SimpleNamespace()) == ReplyGuardPolicy()


def test_zero_keeps_the_unbounded_behaviour():
    guard = ReplyGuard(ReplyGuardPolicy(late_merge_max_rewinds=0))
    for _ in range(50):
        guard.note_rewind()
    assert not guard.cap_reached and not guard.content_cap_reached


async def test_repeated_hellos_stop_taking_the_reply_back(brain):
    handled, started = stub_turn_handler(brain, block=True)
    await dispatch(brain, "मुझे कुछ सुनाई नहीं दे रहा।", started)
    for word in ("हेलो।", "हेलो जी।"):
        await resume(brain, word, started)
        await asyncio.wait_for(started.wait(), 2)
    assert len(cancels(brain)) == 2 and brain._reply_guard.cap_reached
    generation = brain._generation
    # The third "hello?": the reply in preparation is left alone ...
    await brain.process_frame(VADUserStartedSpeakingFrame(), DOWN)
    await settle()
    assert len(cancels(brain)) == 2 and brain._generation is generation
    assert not generation.done()
    assert ("late_merge_bound_reached", {"path": "speech_resumed", "rewinds": 2}) in brain._recorder.events
    # ... and the word itself is answered by that reply, not by a new one.
    await brain.process_frame(VADUserStoppedSpeakingFrame(), DOWN)
    await brain.process_frame(transcript("हलो?"), DOWN)
    await settle_turn()
    await asyncio.sleep(0.5)
    assert brain._generation is generation and not generation.done()
    assert len(handled) == 3 and len(cancels(brain)) == 2
    assert "contact_check_answered_by_pending_reply" in brain._recorder.event_kinds()
    assert brain._pending_segments == []


async def test_reply_audio_ends_the_streak(brain):
    handled, started = stub_turn_handler(brain, block=True)
    await dispatch(brain, "मुझे कुछ सुनाई नहीं दे रहा।", started)
    for word in ("हेलो।", "हेलो जी।"):
        await resume(brain, word, started)
        await asyncio.wait_for(started.wait(), 2)
    assert brain._reply_guard.cap_reached
    await brain.process_frame(BotStartedSpeakingFrame(), DOWN)
    assert brain._reply_guard.rewinds == 0 and not brain._reply_guard.cap_reached
    assert not reply_guard.reply_protected(brain)


async def test_new_words_may_still_rewind_until_their_own_allowance_is_spent(brain):
    handled, started = stub_turn_handler(brain, block=True)
    await dispatch(brain, "मुझे एक बात पूछनी थी।", started)
    for word in ("हेलो।", "हेलो जी।"):
        await resume(brain, word, started)
        await asyncio.wait_for(started.wait(), 2)
    # A straggler final with content, the caller silent: still merged.
    started.clear()
    await brain.process_frame(transcript("अपॉइंटमेंट कब मिलेगा।"), DOWN)
    await asyncio.wait_for(started.wait(), 2)
    assert handled[-1].endswith("अपॉइंटमेंट कब मिलेगा।")
    assert len(cancels(brain)) == 3


async def test_unbounded_setting_rewinds_every_time():
    brain = make_brain()
    brain._complete_endpoint = 0.3
    brain._reply_guard = ReplyGuard(ReplyGuardPolicy(late_merge_max_rewinds=0))
    try:
        handled, started = stub_turn_handler(brain, block=True)
        await dispatch(brain, "मुझे कुछ सुनाई नहीं दे रहा।", started)
        for word in ("हेलो।", "हेलो जी।", "हलो।", "जी हेलो।"):
            await resume(brain, word, started)
            await asyncio.wait_for(started.wait(), 2)
        assert len(cancels(brain)) == 4
        assert "late_merge_bound_reached" not in brain._recorder.event_kinds()
    finally:
        await cleanup(brain)


async def test_protected_only_while_a_reply_is_on_its_way(brain):
    assert not reply_guard.reply_protected(brain)
    brain._reply_guard.rewinds = 2
    assert not reply_guard.reply_protected(brain)       # nothing in preparation
    handled, started = stub_turn_handler(brain, block=True)
    await dispatch(brain, "मुझे कुछ सुनाई नहीं दे रहा।", started)
    brain._reply_guard.rewinds = 2
    assert reply_guard.reply_protected(brain)
    brain._closing = True
    assert not reply_guard.reply_protected(brain)
    brain._closing = False


# ── stuck voice activity ────────────────────────────────────────────────────


async def test_recognised_words_are_answered_when_voice_activity_never_ends():
    brain = make_brain()
    brain._reply_guard = ReplyGuard(ReplyGuardPolicy(stuck_speech_dispatch_seconds=0.2))
    try:
        handled, started = stub_turn_handler(brain)
        await brain.process_frame(VADUserStartedSpeakingFrame(), DOWN)
        await brain.process_frame(UserStartedSpeakingFrame(), DOWN)
        await brain.process_frame(transcript("mujhe appointment chahiye"), DOWN)
        await settle()
        assert handled == []                      # the line still sounds busy
        await asyncio.wait_for(started.wait(), 2)
        assert handled == ["mujhe appointment chahiye"]
        assert "stuck_speech_dispatch" in brain._recorder.event_kinds()
    finally:
        await cleanup(brain)


async def test_normal_speech_end_cancels_the_watch():
    brain = make_brain()
    brain._reply_guard = ReplyGuard(ReplyGuardPolicy(stuck_speech_dispatch_seconds=0.2))
    try:
        handled, _ = stub_turn_handler(brain)
        await brain.process_frame(VADUserStartedSpeakingFrame(), DOWN)
        watch = brain._reply_guard._stuck_task
        assert watch is not None
        await brain.process_frame(VADUserStoppedSpeakingFrame(), DOWN)
        await settle()
        assert brain._reply_guard._stuck_task is None and watch.cancelled()
        assert "stuck_speech_dispatch" not in brain._recorder.event_kinds()
    finally:
        await cleanup(brain)


async def test_no_watch_task_survives_the_call():
    brain = make_brain()
    brain._reply_guard = ReplyGuard(ReplyGuardPolicy(stuck_speech_dispatch_seconds=30))
    await brain.process_frame(VADUserStartedSpeakingFrame(), DOWN)
    watch = brain._reply_guard._stuck_task
    await brain.cleanup()
    await settle()
    assert watch.cancelled() or watch.done()
    assert brain._reply_guard._stuck_task is None


async def test_disabled_watch_starts_no_task():
    brain = make_brain()
    brain._reply_guard = ReplyGuard(ReplyGuardPolicy(stuck_speech_dispatch_seconds=0))
    try:
        await brain.process_frame(VADUserStartedSpeakingFrame(), DOWN)
        assert brain._reply_guard._stuck_task is None
    finally:
        await cleanup(brain)


# ── the turn-start strategy holds sound while the reply is protected ────────


def audio():
    return frames.InputAudioRawFrame(audio=bytes(320), sample_rate=8000, num_channels=1)


class Episode:
    def __init__(self, monkeypatch, *, protected=True):
        self.now_ms = 0
        monkeypatch.setattr(barge_in, "time", SimpleNamespace(monotonic=lambda: self.now_ms / 1000))
        self.protected = protected
        self.outcomes = []
        self.strategy = barge_in.WordConfirmedBargeInStrategy(
            on_suppressed=Mock(),
            reply_in_preparation=lambda: True,
            reply_protected=lambda: self.protected,
            on_quiet_start=lambda *args: self.outcomes.append(args),
        )
        self.started = AsyncMock()
        self.strategy.trigger_user_turn_started = self.started

    async def send(self, ms, frame):
        self.now_ms = ms
        return await self.strategy.process_frame(frame)


@pytest.fixture
def episode(monkeypatch):
    monkeypatch.setattr(barge_in, "_QUIET_START_S", 0.04)
    monkeypatch.setattr(barge_in, "_QUIET_START_FINAL_WAIT_S", 0.1)
    monkeypatch.setattr(barge_in, "_SUPPRESSION_RECHECK_S", 0.02)
    return lambda **options: Episode(monkeypatch, **options)


async def test_sustained_sound_does_not_open_a_turn_over_a_protected_reply(episode):
    call = episode()
    assert await call.send(0, frames.VADUserStartedSpeakingFrame()) == CONTINUE
    for ms in (40, 400, 4000):
        assert await call.send(ms, audio()) == CONTINUE
    call.started.assert_not_awaited()
    assert call.outcomes == []


async def test_words_do_not_open_a_turn_over_a_protected_reply(episode):
    call = episode()
    await call.send(0, frames.VADUserStartedSpeakingFrame())
    assert await call.send(30, final("pack three blue spools")) == CONTINUE
    await call.send(60, frames.VADUserStoppedSpeakingFrame())
    assert await call.send(90, final("pack three blue spools")) == CONTINUE
    call.started.assert_not_awaited()
    assert call.outcomes == [("not_confirmed", "reply_protected", 0.09)]


async def test_protected_reply_is_released_at_its_first_audio_with_a_fresh_window(episode):
    call = episode()
    await call.send(0, frames.VADUserStartedSpeakingFrame())
    await call.send(3000, audio())
    await call.send(3100, frames.BotStartedSpeakingFrame())
    call.started.assert_not_awaited()
    assert call.outcomes == [("released", "bot_started_speaking", 3.1)]
    # The sound that was there before the reply does not count against it.
    assert call.strategy._vad_speech_since == 3.1


async def test_hold_lapses_with_the_protection(episode):
    call = episode()
    await call.send(0, frames.VADUserStartedSpeakingFrame())
    assert await call.send(500, audio()) == CONTINUE
    call.protected = False
    assert await call.send(520, audio()) == STOP
    call.started.assert_awaited_once()
    assert call.outcomes == [("confirmed", "sustained speech", 0.52)]


async def test_without_the_hook_nothing_changes(monkeypatch):
    monkeypatch.setattr(barge_in, "_QUIET_START_S", 0.04)
    clock = SimpleNamespace(now=0.0)
    monkeypatch.setattr(barge_in, "time", SimpleNamespace(monotonic=lambda: clock.now))
    strategy = barge_in.WordConfirmedBargeInStrategy(
        on_suppressed=Mock(), reply_in_preparation=lambda: True,
    )
    strategy.trigger_user_turn_started = AsyncMock()
    assert await strategy.process_frame(frames.VADUserStartedSpeakingFrame()) == CONTINUE
    clock.now = 0.05
    assert await strategy.process_frame(audio()) == STOP
    strategy.trigger_user_turn_started.assert_awaited_once()
