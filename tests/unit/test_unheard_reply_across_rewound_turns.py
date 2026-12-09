"""An unheard workflow reply stays pending through redispatch of the same caller turn."""
import asyncio

import pytest
from pipecat.frames.frames import UserStartedSpeakingFrame, UserStoppedSpeakingFrame
from pipecat.processors.frame_processor import FrameDirection

from tests.unit.test_brain_workflow_routing import transcript
from tests.unit.test_midday_call_review_runtime import GOODBYE, SMS_STEPS, _cut, _events, _said, _sms_call
from voice_runtime.brain import _HOLD_ACK_REPLY_WINDOW_S


DOWN = FrameDirection.DOWNSTREAM


@pytest.fixture
async def cut_call(monkeypatch):
    brain = await _sms_call(monkeypatch, guard=True)
    try:
        _cut(brain, 1.28)
        assert brain._unheard_reply["text"] == SMS_STEPS
        yield brain
    finally:
        await brain.cleanup()


async def merged_turn(brain, monkeypatch, segments):
    """Resume speech during understanding, letting only the final dispatch finish."""
    entered = asyncio.Event()
    release = asyncio.Event()

    def pause(method):
        async def paused(*args, **kwargs):
            entered.set()
            await release.wait()
            return await method(*args, **kwargs)
        return paused

    previous_turn = brain._turn_counter
    await brain.process_frame(UserStartedSpeakingFrame(), DOWN)
    with monkeypatch.context() as patch:
        patch.setattr(brain, "_take_decision", pause(brain._take_decision))
        patch.setattr(brain, "_classify_turn", pause(brain._classify_turn))
        for index, segment in enumerate(segments):
            last = index == len(segments) - 1
            if last:
                release.set()
            entered.clear()
            await brain.process_frame(transcript(segment), DOWN)
            await brain.process_frame(UserStoppedSpeakingFrame(), DOWN)
            if last:
                if brain._finalize_task is not None:
                    await asyncio.wait_for(brain._finalize_task, timeout=3)
                await asyncio.wait_for(brain._generation, timeout=3)
            else:
                await asyncio.wait_for(entered.wait(), timeout=3)
                assert brain._turn_counter == previous_turn + index + 1
                await brain.process_frame(UserStartedSpeakingFrame(), DOWN)
                assert len(_events(brain, "turn_merged_late_final")) == index + 1
    assert brain._turn_counter == previous_turn + len(segments)
    assert [t.text for t in brain._recorder.turns if t.role == "user"][-1] == " ".join(segments)


def assert_repeated_once(brain, before):
    assert _said(brain) == [*before, SMS_STEPS]
    event, = _events(brain, "unheard_reply_not_answered")
    assert event["nodes"] == ["n_sms"] and event["reason"] == "early_cut"
    assert brain._unheard_reply is None


@pytest.mark.parametrize("segments", [
    ["जी हाँ आप बोलिए"], ["जी हाँ", "आप बोलिए"], ["जी", "हाँ", "आप", "बोलिए"],
], ids=["zero-rewinds", "one-rewind", "three-rewinds"])
async def test_go_ahead_after_rewinds_repeats_the_cut_reply_once(cut_call, monkeypatch, segments):
    before = _said(cut_call)
    await merged_turn(cut_call, monkeypatch, segments)
    assert_repeated_once(cut_call, before)


async def test_wait_after_three_rewinds_preserves_the_reply_for_the_next_yes(cut_call, monkeypatch):
    original = cut_call._unheard_reply.copy()
    await merged_turn(cut_call, monkeypatch, ["कृपया", "एक", "मिनट", "रुकिए"])
    assert len(_events(cut_call, "hold_acknowledged")) == 1
    assert cut_call._unheard_reply == dict(original, turn=cut_call._turn_counter)
    assert not _events(cut_call, "unheard_reply_not_answered")
    # A yes after the wait falls outside the hold acknowledgement's own reply window.
    cut_call._hold_acknowledged_at -= _HOLD_ACK_REPLY_WINDOW_S + 1
    before = _said(cut_call)
    await cut_call._handle_turn("हाँ")
    assert_repeated_once(cut_call, before)


async def test_substantive_turn_consumes_the_unheard_record(cut_call, monkeypatch):
    before = _said(cut_call)
    await merged_turn(cut_call, monkeypatch, ["नहीं मुझे किसी और चीज़ में मदद नहीं चाहिए।"])
    assert _said(cut_call) == [*before, GOODBYE]
    assert cut_call._unheard_reply is None
    assert not _events(cut_call, "unheard_reply_not_answered")
