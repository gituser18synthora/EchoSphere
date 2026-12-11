"""Quiet speech starts while a reply is being decided. All utterances are synthetic."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from pipecat.frames import frames
from pipecat.pipeline.pipeline import Pipeline
from pipecat.turns.types import ProcessFrameResult
from pipecat.turns.user_turn_processor import UserTurnProcessor

from tests.unit.test_barge_in_background import final, verdict
from tests.unit.test_final_after_reply_queued import DOWN, _final
from tests.unit.test_late_final_and_episode_close import _Gate
from tests.unit.test_smart_turn_short_circuit import _speech, _vad_stop, _verdict, make_brain
from tests.unit.test_turn_shadow import build
from voice_runtime import barge_in, turn_recovery

CONTINUE = ProcessFrameResult.CONTINUE
STOP = ProcessFrameResult.STOP
START = frames.VADUserStartedSpeakingFrame
END = frames.VADUserStoppedSpeakingFrame


def audio():
    return frames.InputAudioRawFrame(audio=bytes(320), sample_rate=8000, num_channels=1)


class Episode:
    """Drive the real strategy with a clock scoped to the arbiter module."""

    def __init__(self, monkeypatch, **options):
        self.now_ms = 0
        monkeypatch.setattr(barge_in, "time", SimpleNamespace(monotonic=lambda: self.now_ms / 1000))
        self.preparing = True
        self.outcomes = []
        self.suppressed = Mock()
        options.setdefault("reply_in_preparation", lambda: self.preparing)
        options.setdefault("on_quiet_start", lambda *args: self.outcomes.append(args))
        self.strategy = barge_in.WordConfirmedBargeInStrategy(on_suppressed=self.suppressed, **options)
        self.started = AsyncMock()
        self.strategy.trigger_user_turn_started = self.started

    async def send(self, ms, frame):
        self.now_ms = ms
        return await self.strategy.process_frame(frame)


@pytest.fixture
def episode(monkeypatch):
    monkeypatch.setattr(barge_in, "_QUIET_START_S", 0.04)
    monkeypatch.setattr(barge_in, "_QUIET_START_FINAL_WAIT_S", 0.1)
    monkeypatch.setattr(barge_in, "_QUIET_START_SHORT_WORDS", 2)
    monkeypatch.setattr(barge_in, "_SUPPRESSION_RECHECK_S", 0.02)
    return lambda **options: Episode(monkeypatch, **options)


@pytest.mark.parametrize("predicate", [lambda: False, Mock(side_effect=ValueError)])
async def test_unavailable_or_false_preparation_opens_immediately(episode, predicate):
    call = episode(reply_in_preparation=predicate)
    assert await call.send(0, START()) == STOP
    call.started.assert_awaited_once()
    assert call.outcomes == []


async def test_sustained_speech_opens_at_the_window(episode):
    call = episode()
    assert await call.send(0, START()) == CONTINUE
    for ms in (10, 20, 39):
        assert await call.send(ms, audio()) == CONTINUE
    call.started.assert_not_awaited()
    assert call.outcomes == []
    assert await call.send(40, audio()) == STOP
    call.started.assert_awaited_once()
    assert call.outcomes == [("confirmed", "sustained speech", 0.04)]


async def test_short_sound_with_no_final_expires_after_its_stop(episode):
    call = episode()
    await call.send(0, START())
    await call.send(15, END())
    call.preparing = False
    assert await call.send(114, audio()) == CONTINUE
    assert call.outcomes == []
    assert await call.send(116, audio()) == CONTINUE
    assert call.outcomes == [("not_confirmed", "no_final", 0.116)]
    call.started.assert_not_awaited()
    assert await call.send(120, START()) == STOP
    call.started.assert_awaited_once()


async def test_short_final_only_ends_a_stopped_episode(episode):
    call = episode()
    await call.send(0, START())
    assert await call.send(7, final("azure")) == CONTINUE
    assert call.outcomes == []
    await call.send(10, END())
    assert await call.send(17, final("azure ... ribbon")) == CONTINUE
    call.started.assert_not_awaited()
    assert call.outcomes == [("not_confirmed", "short_final", 0.017)]


@pytest.mark.parametrize("stopped", [True, False])
async def test_three_meaningful_words_confirm_without_waiting(episode, stopped):
    call = episode()
    await call.send(0, START())
    if stopped:
        await call.send(12, END())
    assert await call.send(19, final("pack 3 spools")) == STOP
    call.started.assert_awaited_once()
    assert call.outcomes == [("confirmed", "transcript (3 words)", 0.019)]


async def test_preparation_ending_during_speech_opens_on_next_frame(episode):
    call = episode()
    await call.send(0, START())
    await call.send(5, audio())
    call.preparing = False
    assert await call.send(10, audio()) == STOP
    call.started.assert_awaited_once()
    assert call.outcomes == [("confirmed", "preparation moved on", 0.01)]


async def test_second_start_resets_the_episode_and_deadline(episode):
    call = episode()
    await call.send(0, START())
    await call.send(20, END())
    await call.send(30, START())
    assert await call.send(65, audio()) == CONTINUE
    call.started.assert_not_awaited()
    assert await call.send(71, audio()) == STOP
    assert call.outcomes == [("confirmed", "sustained speech", pytest.approx(0.041))]


async def test_enforced_background_survives_preparation_and_long_final(episode):
    classifier = Mock(return_value=verdict("background_suspect"))
    call = episode(speech_classifier=classifier)
    await call.send(0, START())
    assert await call.send(40, audio()) == CONTINUE
    call.preparing = False
    assert await call.send(49, audio()) == CONTINUE
    assert classifier.call_count == 1
    assert await call.send(62, audio()) == CONTINUE
    assert classifier.call_count == 2
    assert all(c.args[0] == "reply_in_preparation" and c.args[3] is True
               for c in call.suppressed.call_args_list)
    assert call.suppressed.call_count == 2
    assert await call.send(63, final("fold the blue map")) == CONTINUE
    assert not call.outcomes
    await call.send(67, END())
    assert await call.send(71, final("fold the blue map")) == CONTINUE
    call.started.assert_not_awaited()
    assert call.outcomes == [("not_confirmed", "background", 0.071)]


async def test_background_can_become_caller_speech(episode):
    classifier = Mock(side_effect=[verdict("background_suspect"), verdict("caller")])
    call = episode(speech_classifier=classifier)
    await call.send(0, START())
    assert await call.send(40, audio()) == CONTINUE
    assert await call.send(59, audio()) == CONTINUE
    assert await call.send(61, audio()) == STOP
    call.started.assert_awaited_once()


async def test_preparation_moving_on_early_still_checks_the_level(episode):
    call = episode(speech_classifier=lambda: verdict("background_suspect"))
    await call.send(0, START())
    call.preparing = False
    assert await call.send(12, audio()) == CONTINUE
    call.suppressed.assert_called_once()
    call.started.assert_not_awaited()


async def test_new_episode_drops_previous_background_evidence(episode):
    call = episode(speech_classifier=lambda: verdict("background_suspect"))
    await call.send(0, START())
    await call.send(40, audio())
    await call.send(42, END())
    await call.send(45, START())
    assert await call.send(49, final("rotate both spools")) == STOP
    call.started.assert_awaited_once()


async def test_new_episode_rechecks_level_before_previous_suppression_expires(episode, monkeypatch):
    monkeypatch.setattr(barge_in, "_SUPPRESSION_RECHECK_S", 0.1)
    classifier = Mock(side_effect=[verdict("background_suspect"), verdict("caller")])
    call = episode(speech_classifier=classifier)
    await call.send(0, START())
    assert await call.send(40, audio()) == CONTINUE
    call.suppressed.assert_called_once()
    await call.send(41, END())

    await call.send(45, START())
    assert await call.send(84, audio()) == CONTINUE
    classifier.assert_called_once_with()
    call.started.assert_not_awaited()
    assert await call.send(85, audio()) == STOP
    assert classifier.call_count == 2
    call.started.assert_awaited_once()
    assert call.outcomes == [("confirmed", "sustained speech", pytest.approx(0.04))]


async def test_observing_records_background_and_opens(episode):
    call = episode(speech_classifier=lambda: verdict("background_suspect"), enforce_background=False)
    await call.send(0, START())
    assert await call.send(41, audio()) == STOP
    call.suppressed.assert_called_once()
    arbiter, _, _, enforced = call.suppressed.call_args.args
    assert (arbiter, enforced) == ("reply_in_preparation", False)
    call.started.assert_awaited_once()


@pytest.mark.parametrize("classifier", [lambda: None, Mock(side_effect=RuntimeError)])
async def test_missing_level_verdict_allows_sustained_speech(episode, classifier):
    call = episode(speech_classifier=classifier)
    await call.send(0, START())
    assert await call.send(41, audio()) == STOP
    call.started.assert_awaited_once()


async def test_start_protection_without_a_reference_allows_quiet_start(episode):
    call = episode(start_protection=True, caller_reference_ready=lambda: False)
    await call.send(0, START())
    assert await call.send(41, audio()) == STOP
    call.started.assert_awaited_once()


async def test_audible_reply_uses_its_vad_window_even_if_preparation_is_true(episode):
    call = episode(reply_in_preparation=lambda: True, vad_fallback_secs=0.08)
    await call.send(0, frames.BotStartedSpeakingFrame())
    assert await call.send(20, START()) == CONTINUE
    assert call.strategy._vad_speech_since == 0.02
    assert await call.send(60, audio()) == CONTINUE
    assert await call.send(99, audio()) == CONTINUE
    call.started.assert_not_awaited()
    assert await call.send(100, audio()) == STOP
    call.started.assert_awaited_once()
    assert call.outcomes == []


@pytest.mark.parametrize("stopped", [False, True])
async def test_first_bot_audio_releases_to_the_audible_reply_rules(episode, stopped):
    call = episode(vad_fallback_secs=0.08)
    await call.send(0, START())
    if stopped:
        await call.send(10, END())
    assert await call.send(30, frames.BotStartedSpeakingFrame()) == CONTINUE
    assert call.outcomes == [("released", "bot_started_speaking", 0.03)]
    assert await call.send(79, audio()) == CONTINUE
    if stopped:
        assert call.strategy._vad_speech_since is None
        assert await call.send(81, audio()) == CONTINUE
        call.started.assert_not_awaited()
    else:
        assert await call.send(81, audio()) == STOP
        call.started.assert_awaited_once()


async def test_an_open_user_turn_disables_and_clears_the_hold(episode):
    call = episode()
    await call.send(0, START())
    await call.strategy.handle_user_turn_started()
    assert await call.send(10, START()) == STOP
    await call.strategy.handle_user_turn_stopped()
    assert await call.send(20, START()) == CONTINUE
    assert await call.send(50, audio()) == CONTINUE
    call.started.assert_awaited_once()
    assert call.outcomes == []


async def test_failing_evidence_hook_allows_confirmation(episode):
    hook = AsyncMock(side_effect=RuntimeError)
    call = episode(on_quiet_start=hook)
    await call.send(0, START())
    assert await call.send(40, audio()) == STOP
    hook.assert_awaited_once_with("confirmed", "sustained speech", 0.04)
    call.started.assert_awaited_once()


FIRST_REQUEST = "मेरे लिए नक्शा खोलिए।"


@pytest.fixture
async def deciding():
    brain, tracker, _ = make_brain()
    brain._audio_gate = _Gate()
    brain._finalize_grace = 0.02
    release = asyncio.Event()
    requests = asyncio.Queue()

    async def prepare(text):
        requests.put_nowait(text)
        await release.wait()

    brain._handle_turn = prepare
    try:
        await _speech(brain, tracker)
        await _vad_stop(brain, tracker)
        await _final(brain, FIRST_REQUEST)
        _verdict(tracker, 0.97)
        await brain.process_frame(frames.UserStoppedSpeakingFrame(), DOWN)
        assert await asyncio.wait_for(requests.get(), 2) == FIRST_REQUEST
        yield brain, tracker, release, requests
    finally:
        brain._audio_gate = None
        await brain.cleanup()


async def test_preparation_starts_at_dispatch_and_ends_with_generation(deciding):
    brain, _, release, _ = deciding
    assert turn_recovery.reply_in_preparation(brain)
    release.set()
    await brain._generation
    assert not turn_recovery.reply_in_preparation(brain)
    fresh, _, _ = make_brain()
    try:
        assert not turn_recovery.reply_in_preparation(fresh)
    finally:
        await fresh.cleanup()


@pytest.mark.parametrize(("field", "value"), [
    ("text", None), ("workflow", ("booking", None)),
    ("_turn_reply_queued", True), ("_reply_audio_started", True),
    ("_bot_speaking", True), ("_identifier_capture", object()),
])
async def test_preparation_excludes_each_later_stage(deciding, monkeypatch, field, value):
    brain, _, _, _ = deciding
    assert turn_recovery.reply_in_preparation(brain)
    target = brain._open_turn if field in ("text", "workflow") else brain
    with monkeypatch.context() as patch:
        patch.setattr(target, field, value)
        assert not turn_recovery.reply_in_preparation(brain)


async def test_vad_without_turn_start_preserves_generation(deciding):
    brain, tracker, _, requests = deciding
    original = brain._generation
    await brain.process_frame(START(), DOWN)
    await _vad_stop(brain, tracker)
    assert brain._generation is original and not original.done()
    assert not brain._turn_active and requests.empty()
    assert "generation_cancelled" not in brain._recorder.event_kinds()


@pytest.mark.parametrize(("open_after_stop", "tail"), [
    (False, "नीला"),
    (True, "दूसरी नदी भी दिखाइए"),
])
async def test_final_after_held_vad_merges_once(deciding, open_after_stop, tail):
    brain, tracker, release, requests = deciding
    original = brain._generation
    await brain.process_frame(START(), DOWN)
    await _vad_stop(brain, tracker)
    assert not original.done()
    if open_after_stop:
        await brain.process_frame(frames.UserStartedSpeakingFrame(), DOWN)
        assert original.cancelled()
    await _final(brain, tail)
    if open_after_stop:
        _verdict(tracker, 0.97)
        await brain.process_frame(frames.UserStoppedSpeakingFrame(), DOWN)
    assert await asyncio.wait_for(requests.get(), 2) == FIRST_REQUEST + " " + tail
    release.set()
    await brain._generation
    assert original.cancelled() and requests.empty()
    kinds = brain._recorder.event_kinds()
    assert kinds.count("turn_merged_late_final") == kinds.count("generation_cancelled") == 1
    assert not brain._pending_segments and not brain._finalize_pending()


async def test_pipeline_wires_preparation_and_records_quiet_start(monkeypatch):
    worker, brain, recorder, _ = build()
    try:
        inner, = (p for p in worker.pipeline.processors if isinstance(p, Pipeline))
        turns, = (p for p in inner.processors if isinstance(p, UserTurnProcessor))
        strategy, = turns._user_turn_controller.user_turn_strategies.start
        assert isinstance(strategy, barge_in.WordConfirmedBargeInStrategy)
        preparing = Mock(side_effect=[True, False])
        monkeypatch.setattr(turn_recovery, "reply_in_preparation", preparing)
        assert strategy._reply_in_preparation() is True
        assert strategy._reply_in_preparation() is False
        assert all(c.args == (brain,) for c in preparing.call_args_list)
        for outcome, reason in (("confirmed", "sustained speech"), ("not_confirmed", "no_final"),
                                ("released", "bot_started_speaking")):
            strategy._on_quiet_start(outcome, reason, 0.617)
            event = recorder.events[-1]
            assert (event["kind"], event["reason"], event["held_s"]) == (
                "speech_start_" + outcome, reason, 0.62,
            )
    finally:
        await worker.pipeline.cleanup()
