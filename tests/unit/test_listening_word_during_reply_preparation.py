"""Short orphan finals on either side of a reply being queued, using synthetic caller turns."""
import asyncio
import time
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from pipecat.frames import frames

from shared.orchestration.deterministic_answers import yes_no_polarity
from tests.unit.test_final_after_reply_queued import DOWN, _final
from tests.unit.test_late_final_and_episode_close import _Gate
from tests.unit.test_smart_turn_short_circuit import _speech, _vad_stop, _verdict, make_brain
from voice_runtime import turn_recovery


LONG_HI = "नीली चादर तह करो"
LONG_EN = "Fold the striped blanket"
YES_THEN_STOP = "ok. बस"
WAIT = "listening_word_waits_for_reply"
HELD = "stt_segment_held_during_bot_audio"


@pytest.mark.parametrize(("turn", "text", "expected"), [
    ("लाल पट्टी", "जी बोलिए", True), ("red stripe", "hello", True),
    ("नहीं", "हेलो", True), ("no", "hello", True),
    (LONG_HI, "हम्म", True), (LONG_EN, "hmm", True),
    (LONG_HI, "जी हाँ", True), (LONG_EN, "yes", True),
    ("नीली चादर लाओ", "हाँ", True), ("fold blue linen", "yes", True),
    ("हाँ", "बिलकुल", True), ("yes", "okay", True),
    (LONG_HI, "कल", False), (LONG_EN, "tomorrow", False),
    (LONG_HI, "सात", False), (LONG_EN, "seven", False),
    (LONG_HI, "कहाँ", False), (LONG_EN, "where", False),
    (LONG_HI, "नहीं", False), (LONG_EN, "no", False),
    ("लाल पट्टी", "हाँ", False), ("red stripe", "yes", False),
    ("बोलिए जी बोलिए", "हाँ", False), ("hmm hmm hmm", "yes", False),
    ("नहीं", "जी", False), ("no", "yes", False),
    ("नीली २ पट्टी", "हाँ", False), ("fold 2 sheets", "yes", False),
    ("नीली २ चादर लाओ", "हाँ", True), ("fold 2 blue sheets", "yes", True),
    (LONG_HI, "हेलो ३", False), (LONG_EN, "hello 3", False),
    (LONG_HI, "रुकिए", False), (LONG_EN, "stop", False),
    (None, "जी बोलिए", False), ("", "hello", False), ("  ", "hmm", False),
    (LONG_HI, "", False), (LONG_EN, "", False),
])
def test_adds_nothing_to_turn(turn, text, expected):
    assert turn_recovery.adds_nothing_to_turn(turn, text) is expected


@asynccontextmanager
async def preparing(first=LONG_HI, *, queue_reply=False):
    brain, tracker, _ = make_brain()
    brain._audio_gate = _Gate()
    brain._finalize_grace = 0.02
    finish = asyncio.Event()
    dispatched = asyncio.Queue()

    async def prepare(text):
        dispatched.put_nowait(text)
        await finish.wait()
        if queue_reply:
            brain._turn_reply_queued = True
            brain._open_turn.completed_at = time.monotonic()

    brain._handle_turn = prepare
    try:
        await _speech(brain, tracker)
        await _vad_stop(brain, tracker)
        await _final(brain, first)
        _verdict(tracker, 0.97)
        await brain.process_frame(frames.UserStoppedSpeakingFrame(), DOWN)
        assert await asyncio.wait_for(dispatched.get(), 2) == first
        assert not brain._turn_active and not brain._turn_reply_queued
        yield SimpleNamespace(brain=brain, tracker=tracker, generation=brain._generation,
                              finish=finish, dispatched=dispatched)
    finally:
        brain._audio_gate = None
        await brain.cleanup()


def events(brain, kind):
    return [data for name, data in brain._recorder.events if name == kind]


async def recheck(brain):
    assert brain._finalize_pending()
    await asyncio.wait_for(brain._finalize_task, 2)


async def assert_waiting(call, segments, wait_texts):
    brain = call.brain
    for _ in range(3):
        await recheck(brain)
        assert brain._generation is call.generation and not call.generation.done()
        assert brain._pending_segments == segments and brain._finalize_pending()
        assert call.dispatched.empty()
    assert events(brain, "generation_cancelled") == []
    assert brain._pending_newest_final_at is not None
    assert brain._listening_word_wait == brain._pending_newest_final_at
    assert events(brain, WAIT) == [{"text": text} for text in wait_texts]


async def assert_merged(call, merged):
    assert await asyncio.wait_for(call.dispatched.get(), 2) == merged
    assert call.generation.cancelled()
    call.finish.set()
    await call.brain._generation
    assert call.dispatched.empty()
    assert not call.brain._pending_segments and not call.brain._finalize_pending()
    assert len(events(call.brain, "turn_merged_late_final")) == 1
    assert len(events(call.brain, "generation_cancelled")) == 1


@pytest.mark.parametrize(("first", "word"), [
    ("लाल पट्टी", "हेलो"), (LONG_HI, "जी"), ("बिलकुल", "हाँ"),
])
async def test_orphan_listening_word_waits_without_restarting(first, word):
    async with preparing(first) as call:
        await _final(call.brain, word)
        await assert_waiting(call, [word], [word])


@pytest.mark.parametrize(("first", "word"), [
    (LONG_HI, "रेशमी"), (LONG_HI, "नहीं"), (LONG_HI, "सात"), (LONG_HI, "4"),
    ("नहीं", "हाँ"), ("हेलो", "जी"), ("लाल पट्टी", "हाँ"),
])
async def test_meaningful_final_merges_as_before(first, word):
    async with preparing(first) as call:
        await _final(call.brain, word)
        await assert_merged(call, first + " " + word)
        assert not events(call.brain, WAIT)


async def test_yes_followed_by_a_stop_sentence_merges_with_the_turn():
    assert yes_no_polarity(YES_THEN_STOP) == "yes"
    assert turn_recovery.adds_nothing_to_turn(LONG_HI, YES_THEN_STOP) is False
    async with preparing(LONG_HI) as call:
        await _final(call.brain, YES_THEN_STOP)
        await assert_merged(call, LONG_HI + " " + YES_THEN_STOP)
        assert not events(call.brain, WAIT)


def test_yes_after_a_turn_containing_a_stop_sentence_adds_information():
    assert yes_no_polarity(YES_THEN_STOP) == "yes"
    assert turn_recovery.adds_nothing_to_turn(YES_THEN_STOP, "हाँ") is False


async def test_third_listening_word_merges_all_buffered_finals():
    async with preparing() as call:
        words = ["हाँ", "जी", "बिलकुल"]
        for word in words:
            await _final(call.brain, word)
        assert call.brain._pending_segments == words
        await assert_merged(call, LONG_HI + " " + " ".join(words))
        assert not events(call.brain, WAIT)


async def test_queued_reply_holds_waiting_word_at_first_audio():
    async with preparing(queue_reply=True) as call:
        brain = call.brain
        await _final(brain, "हाँ")
        await assert_waiting(call, ["हाँ"], ["हाँ"])
        call.finish.set()
        await call.generation
        assert brain._turn_reply_queued and brain._open_turn.completed_at is not None
        await recheck(brain)
        assert brain._pending_segments == ["हाँ"] and brain._finalize_pending()
        await brain.process_frame(frames.BotStartedSpeakingFrame(), DOWN)
        await recheck(brain)
        assert events(brain, HELD) == [{"reason": "reply_pending", "text": "हाँ"}]
        assert events(brain, WAIT) == [{"text": "हाँ"}]
        assert call.dispatched.empty() and not brain._finalize_pending()
        assert brain._pending_segments == ["हाँ"]


async def test_generation_ending_without_a_reply_dispatches_waiting_word_alone():
    async with preparing() as call:
        await _final(call.brain, "हाँ")
        await assert_waiting(call, ["हाँ"], ["हाँ"])
        call.finish.set()
        await call.generation
        assert not call.brain._turn_reply_queued
        assert await asyncio.wait_for(call.dispatched.get(), 2) == "हाँ"
        await call.brain._generation
        assert not call.brain._pending_segments and not call.brain._finalize_pending()
        assert call.dispatched.empty() and not events(call.brain, "turn_merged_late_final")


@pytest.mark.parametrize("queued", [False, True])
async def test_first_audio_while_generation_streams_holds_word(queued):
    async with preparing() as call:
        brain = call.brain
        await _final(brain, "जी")
        await assert_waiting(call, ["जी"], ["जी"])
        brain._turn_reply_queued = queued
        await recheck(brain)
        assert brain._finalize_pending()
        await brain.process_frame(frames.BotStartedSpeakingFrame(), DOWN)
        await recheck(brain)
        assert brain._generation is call.generation and not call.generation.done()
        assert call.dispatched.empty() and not brain._finalize_pending()
        assert brain._pending_segments == ["जी"]
        assert events(brain, HELD) == [{"reason": "reply_pending", "text": "जी"}]
        assert events(brain, WAIT) == [{"text": "जी"}]
        assert not events(brain, "generation_cancelled")


async def test_second_content_final_merges_the_waiting_word_in_order():
    async with preparing() as call:
        await _final(call.brain, "हाँ")
        await assert_waiting(call, ["हाँ"], ["हाँ"])
        await _final(call.brain, "सफेद")
        await assert_merged(call, LONG_HI + " हाँ सफेद")
        assert events(call.brain, WAIT) == [{"text": "हाँ"}]


async def test_second_listening_final_gets_its_own_wait_event():
    async with preparing() as call:
        await _final(call.brain, "हाँ")
        await assert_waiting(call, ["हाँ"], ["हाँ"])
        await _final(call.brain, "जी")
        await assert_waiting(call, ["हाँ", "जी"], ["हाँ", "हाँ जी"])


async def test_wait_event_limits_its_text_and_preserves_the_buffer():
    async with preparing() as call:
        word = "हाँ" + "!" * 205
        await _final(call.brain, word)
        await assert_waiting(call, [word], [word[:200]])


async def test_caller_speaking_on_reclaims_waiting_word():
    async with preparing() as call:
        brain = call.brain
        await _final(brain, "हाँ")
        await assert_waiting(call, ["हाँ"], ["हाँ"])
        await brain.process_frame(frames.UserStartedSpeakingFrame(), DOWN)
        await _final(brain, "किनारा भी मोड़ देना")
        await brain.process_frame(frames.UserStoppedSpeakingFrame(), DOWN)
        await assert_merged(call, LONG_HI + " हाँ किनारा भी मोड़ देना")
        assert events(brain, WAIT) == [{"text": "हाँ"}]


async def test_identifier_capture_keeps_the_waiting_final(monkeypatch):
    async with preparing() as call:
        await _final(call.brain, "जी")
        assert turn_recovery.short_final_after_reply_queued(call.brain) == "wait"
        with monkeypatch.context() as patch:
            patch.setattr(call.brain, "_identifier_capture", object())
            assert turn_recovery.short_final_after_reply_queued(call.brain) is None


async def test_vad_episode_without_a_turn_leaves_generation_running_after_listening_final():
    async with preparing() as call:
        await call.brain.process_frame(frames.VADUserStartedSpeakingFrame(), DOWN)
        await _vad_stop(call.brain, call.tracker)
        assert not call.brain._turn_active and not call.generation.done()
        await _final(call.brain, "हाँ")
        await assert_waiting(call, ["हाँ"], ["हाँ"])


async def test_recheck_before_reply_is_queued_uses_debounce():
    async with preparing() as call:
        assert call.brain._open_turn.completed_at is None
        assert turn_recovery.reply_audio_recheck_delay(call.brain, debounce=0.125) == 0.125
