"""The word and duration arbiters share one decision for an overlap episode."""
from types import SimpleNamespace

import pytest
from pipecat.frames.frames import Frame, VADUserStartedSpeakingFrame, VADUserStoppedSpeakingFrame
from pipecat.turns.types import ProcessFrameResult

from tests.unit.test_barge_in_short_finals import final, interim, make, overlap
from voice_runtime import barge_in


@pytest.fixture
def elapsed(monkeypatch):
    seconds = [0.0]
    # Only the strategy's clock advances. The asyncio event loop keeps its own.
    monkeypatch.setattr(barge_in, "time", SimpleNamespace(monotonic=lambda: 100 + seconds[0]))
    return seconds


WORDS = ["हाँ जी", "okay okay", "சரி சரி", "ശരി ശരി"]


@pytest.mark.parametrize("word", WORDS)
@pytest.mark.parametrize("frame", [interim, final])
async def test_listener_words_suppress_count_stability_and_duration(elapsed, word, frame):
    strategy = make()
    await overlap(strategy)
    elapsed[0] = .4
    assert await strategy.process_frame(frame(word)) == ProcessFrameResult.CONTINUE
    assert await strategy.process_frame(frame(word)) == ProcessFrameResult.CONTINUE
    elapsed[0] = 2
    assert await strategy.process_frame(Frame()) == ProcessFrameResult.CONTINUE
    strategy.trigger_user_turn_started.assert_not_awaited()


@pytest.mark.parametrize("word", WORDS)
@pytest.mark.parametrize("require_transcript", [False, True])
async def test_answer_needs_final_context_and_admission_by_existing_policy(elapsed, word, require_transcript):
    strategy = make(short_final_context=lambda _: "answer", require_transcript=require_transcript)
    await overlap(strategy)
    assert await strategy.process_frame(interim(word)) == ProcessFrameResult.CONTINUE
    result = await strategy.process_frame(final(word))
    if require_transcript:
        assert result == ProcessFrameResult.CONTINUE
        assert await strategy.process_frame(final("send a paper copy")) == ProcessFrameResult.STOP
    else:
        assert result == ProcessFrameResult.STOP
    strategy.trigger_user_turn_started.assert_awaited_once()


async def test_a_background_suspect_answer_waits(elapsed):
    strategy = make(short_final_context=lambda _: "answer")
    await overlap(strategy)
    strategy._speech_classifier = lambda: SimpleNamespace(suspect=True, label="background_suspect")
    assert await strategy.process_frame(final("no no")) == ProcessFrameResult.CONTINUE
    strategy.trigger_user_turn_started.assert_not_awaited()


@pytest.mark.parametrize("lead", [None, "theek hai"])
async def test_content_keeps_ordinary_word_confirmation_in_the_same_breath(elapsed, lead):
    strategy = make()
    await overlap(strategy)
    if lead:
        assert await strategy.process_frame(interim(lead)) == ProcessFrameResult.CONTINUE
    text = f"{lead}, change the delivery day" if lead else "change the delivery day"
    assert await strategy.process_frame(final(text)) == ProcessFrameResult.STOP
    strategy.trigger_user_turn_started.assert_awaited_once()


@pytest.mark.parametrize("preceding_episode", [False, True])
async def test_duration_still_works_when_the_current_episode_has_no_text(elapsed, preceding_episode):
    strategy = make()
    await overlap(strategy)
    if preceding_episode:
        assert await strategy.process_frame(final("yes yes")) == ProcessFrameResult.CONTINUE
        await strategy.process_frame(VADUserStoppedSpeakingFrame())
        await strategy.process_frame(VADUserStartedSpeakingFrame())
    elapsed[0] = 1.1
    assert await strategy.process_frame(Frame()) == ProcessFrameResult.STOP
    strategy.trigger_user_turn_started.assert_awaited_once()
