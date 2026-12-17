"""Words for which nobody was heard speaking do not cut the bot's reply.

A recognizer can return words for sound the line's own voice detection did
not take for speech. Strategy replays of that frame pattern; made-up lines.
"""

from unittest.mock import AsyncMock

import pytest
from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    InterimTranscriptionFrame,
    TranscriptionFrame,
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.turns.types import ProcessFrameResult

import voice_runtime.barge_in as module
from voice_runtime.barge_in import WordConfirmedBargeInStrategy

WORDS = "mera order kahan hai"


@pytest.fixture
def clock(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(module.time, "monotonic", lambda: now[0])
    return now


def final(text=WORDS):
    return TranscriptionFrame(text=text, user_id="caller", timestamp="t")


def make(**options):
    unheard = []
    strategy = WordConfirmedBargeInStrategy(
        min_words=2, on_unheard_transcript=lambda words, since: unheard.append((words, round(since, 1))),
        **options,
    )
    strategy.trigger_user_turn_started = AsyncMock()
    strategy.unheard = unheard
    return strategy


async def spoke_before_the_reply(strategy, clock, *, ago):
    await strategy.process_frame(VADUserStartedSpeakingFrame())
    strategy.trigger_user_turn_started.reset_mock()
    await strategy.process_frame(VADUserStoppedSpeakingFrame())
    await strategy.process_frame(BotStartedSpeakingFrame())
    clock[0] += ago


async def test_words_long_after_the_last_voice_activity_do_not_cut_the_reply(clock):
    s = make()
    await spoke_before_the_reply(s, clock, ago=4.0)
    assert await s.process_frame(final()) == ProcessFrameResult.CONTINUE
    s.trigger_user_turn_started.assert_not_awaited()
    assert s.unheard == [(4, 4.0)]


async def test_words_just_after_voice_activity_do(clock):
    s = make()
    await spoke_before_the_reply(s, clock, ago=1.5)
    assert await s.process_frame(final()) == ProcessFrameResult.STOP
    s.trigger_user_turn_started.assert_awaited_once()
    assert s.unheard == []


async def test_words_while_the_caller_is_heard_speaking_do(clock):
    s = make()
    await spoke_before_the_reply(s, clock, ago=10.0)
    await s.process_frame(VADUserStartedSpeakingFrame())
    clock[0] += 5.0
    assert await s.process_frame(final()) == ProcessFrameResult.STOP
    assert s.unheard == []


async def test_voice_activity_during_the_reply_counts_from_its_end(clock):
    s = make()
    await s.process_frame(BotStartedSpeakingFrame())
    await s.process_frame(VADUserStartedSpeakingFrame())
    clock[0] += 0.3
    await s.process_frame(VADUserStoppedSpeakingFrame())
    clock[0] += 2.5
    assert await s.process_frame(final()) == ProcessFrameResult.CONTINUE
    assert s.unheard == [(4, 2.5)]


async def test_a_call_that_never_reported_voice_activity_is_judged_on_words_alone(clock):
    s = make()
    await s.process_frame(BotStartedSpeakingFrame())
    clock[0] += 30.0
    assert await s.process_frame(final()) == ProcessFrameResult.STOP
    assert s.unheard == []


async def test_stable_interim_words_need_the_same(clock):
    s = make()
    await spoke_before_the_reply(s, clock, ago=4.0)
    results = []
    for text in ("mera order", "mera order kahan", "mera order kahan hai"):
        results.append(await s.process_frame(
            InterimTranscriptionFrame(text=text, user_id="caller", timestamp="t")
        ))
    assert ProcessFrameResult.STOP not in results
    s.trigger_user_turn_started.assert_not_awaited()
