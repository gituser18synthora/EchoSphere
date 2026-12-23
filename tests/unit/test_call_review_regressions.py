"""Regression cases of the 2026-12-23 call review that span several guards.

Each guard has its own test module (reply bound, unheard greeting, automated
lines, unfinished sentences, transfer outcome, city answers, language
requests). These cases check the guards together on the ordinary turns they
must leave alone, and that nothing is said twice or lost. Wording is
synthetic."""

import asyncio
from unittest.mock import AsyncMock

import pytest
from pipecat.frames.frames import (
    BotStartedSpeakingFrame, BotStoppedSpeakingFrame,
    UserStartedSpeakingFrame, UserStoppedSpeakingFrame,
    VADUserStartedSpeakingFrame, VADUserStoppedSpeakingFrame,
)

from tests.unit.test_brain_turn_taking import make_brain, settle, stub_turn_handler, transcript
from tests.unit.test_pickup_greeting_recovery import DOWN, GREETING, greet, spoken
from tests.unit.test_reply_guard import cancels, dispatch, resume
from tests.unit.test_workflow_closing import cleanup
from voice_runtime import automated_line
from voice_runtime.frames import GreetingPlayedFrame

GUARD_EVENTS = {
    "automated_line_detected", "network_hold_announcement", "unfinished_utterance_wait",
    "unfinished_utterance_prompted", "language_request_unavailable", "late_merge_bound_reached",
    "no_progress_bound_reached", "stuck_speech_dispatch", "opening_greeting_recovered",
}
GUARD_ROUTES = {"language_unsupported", "unfinished_utterance", "pickup_greeting"}


@pytest.fixture
async def brain():
    instance = make_brain()
    instance._config.greeting = GREETING
    instance._take_decision = AsyncMock(return_value=None)
    yield instance
    await cleanup(instance)


async def heard_greeting(brain):
    marker = await greet(brain)
    await brain.process_frame(BotStartedSpeakingFrame(), DOWN)
    await brain.process_frame(BotStoppedSpeakingFrame(), DOWN)
    await brain.process_frame(GreetingPlayedFrame(marker=marker), DOWN)
    assert brain._opening_greeting["heard"]


async def turn(brain, text):
    before = len(brain._recorder.turns)
    await brain.process_frame(UserStartedSpeakingFrame(), DOWN)
    await brain.process_frame(transcript(text), DOWN)
    await brain.process_frame(UserStoppedSpeakingFrame(), DOWN)
    for _ in range(150):
        await asyncio.sleep(0.02)
        if len(brain._recorder.turns) > before and not brain._pending_segments:
            break
    generation = brain._generation
    if generation is not None:
        await asyncio.wait({generation}, timeout=5)


SHORT_ANSWERS = [
    "हाँ", "हाँ जी।", "नहीं।", "जी", "ठीक है", "haan", "nahi", "ji haan", "yes", "no", "ok",
    "Yes.", "No.", "हो", "नाही", "बिल्कुल", "sahi hai",
]
# Short answers in the other scripts, on bots of those languages:
# tests/unit/test_multilingual_short_answers.py.


@pytest.mark.parametrize("answer", SHORT_ANSWERS)
async def test_a_short_answer_right_after_the_greeting_is_an_ordinary_turn(brain, answer):
    await heard_greeting(brain)
    await turn(brain, answer)
    user_turns = [t for t in brain._recorder.turns if t.role == "user"]
    assert [t.text for t in user_turns] == [answer]
    assert user_turns[0].route not in GUARD_ROUTES
    assert not GUARD_EVENTS & set(brain._recorder.event_kinds())
    assert spoken(brain).count(GREETING) == 1          # the greeting is not said again
    assert brain._close_intent is None and not brain._transfer_requested


@pytest.mark.parametrize("text", [
    "मैं दिल्ली से बात कर रहा हूँ", "Pune", "जी हाँ बिल्कुल सही है", "mujhe appointment chahiye",
    "नहीं मुझे इसकी ज़रूरत नहीं है", "I am not interested", "kal subah call karna",
])
async def test_a_complete_sentence_is_read_at_once_by_every_guard(brain, text):
    await heard_greeting(brain)
    await turn(brain, text)
    assert [t.text for t in brain._recorder.turns if t.role == "user"] == [text]
    assert not GUARD_EVENTS & set(brain._recorder.event_kinds())


async def test_one_utterance_recognised_twice_is_one_turn():
    brain = make_brain()
    try:
        handled, _ = stub_turn_handler(brain)
        await brain.process_frame(UserStartedSpeakingFrame(), DOWN)
        await brain.process_frame(transcript("मुझे अपॉइंटमेंट चाहिए।"), DOWN)
        await brain.process_frame(transcript("मुझे अपॉइंटमेंट चाहिए।"), DOWN)
        await brain.process_frame(UserStoppedSpeakingFrame(), DOWN)
        for _ in range(100):
            await asyncio.sleep(0.02)
            if handled:
                break
        await asyncio.sleep(0.3)
        assert handled == ["मुझे अपॉइंटमेंट चाहिए।"]
        assert "stt_duplicate_final_dropped" in brain._recorder.event_kinds()
    finally:
        await cleanup(brain)


async def test_many_hellos_while_the_reply_is_prepared_leave_one_reply_in_flight():
    """Late finals after a new generation began: past the bound they neither
    cancel it nor start a second one."""
    brain = make_brain()
    brain._complete_endpoint = 0.3
    try:
        handled, started = stub_turn_handler(brain, block=True)
        await dispatch(brain, "मुझे कुछ सुनाई नहीं दे रहा।", started)
        for word in ("हेलो।", "हेलो जी।"):
            await resume(brain, word, started)
            await asyncio.wait_for(started.wait(), 2)
        generation = brain._generation
        for word in ("हलो?", "हेलो हेलो।", "जी हलो।", "हेलो?"):
            await brain.process_frame(VADUserStartedSpeakingFrame(), DOWN)
            await settle()
            await brain.process_frame(VADUserStoppedSpeakingFrame(), DOWN)
            await brain.process_frame(transcript(word), DOWN)
            await asyncio.sleep(0.45)
        assert brain._generation is generation and not generation.done()
        assert len(handled) == 3 and len(cancels(brain)) == 2
        assert brain._pending_segments == []
        bounds = [d for k, d in brain._recorder.events if k == "late_merge_bound_reached"]
        assert len(bounds) <= 2                           # reported once per path, not per hello
    finally:
        await cleanup(brain)


async def test_an_answer_that_arrives_past_every_allowance_is_kept_for_after_the_reply():
    brain = make_brain()
    brain._complete_endpoint = 0.3
    try:
        handled, started = stub_turn_handler(brain, block=True)
        await dispatch(brain, "मुझे एक बात पूछनी थी।", started)
        for word in ("हेलो।", "हेलो जी।"):
            await resume(brain, word, started)
            await asyncio.wait_for(started.wait(), 2)
        for words in ("अपॉइंटमेंट कब मिलेगा।", "कल का समय चाहिए।"):
            started.clear()
            await brain.process_frame(transcript(words), DOWN)
            await asyncio.wait_for(started.wait(), 2)
        assert brain._reply_guard.content_cap_reached
        generation, count = brain._generation, len(cancels(brain))
        await brain.process_frame(transcript("सुबह दस बजे।"), DOWN)
        await asyncio.sleep(0.8)
        # Not merged (the reply is left to be spoken) and not thrown away.
        assert brain._generation is generation and len(cancels(brain)) == count
        assert brain._pending_segments == ["सुबह दस बजे।"]
        assert not any("सुबह दस बजे" in text for text in handled)
    finally:
        await cleanup(brain)


async def test_nothing_of_the_call_is_left_running_after_it_ends():
    brain = make_brain()
    brain._complete_endpoint = 0.3
    handled, started = stub_turn_handler(brain, block=True)
    await dispatch(brain, "मुझे कुछ सुनाई नहीं दे रहा।", started)
    await brain.process_frame(VADUserStartedSpeakingFrame(), DOWN)   # stuck-speech watch armed
    assert await automated_line.on_segment(
        brain, "आप जिस व्यक्ति से बात कर रहे हैं, उन्होंने आपके कॉल को होल्ड पर रखा है।",
    )
    assert brain._automated_hold_task is not None
    await brain.cleanup()
    await asyncio.sleep(0.05)
    owned = [
        brain._generation, brain._automated_hold_task,
        getattr(brain._reply_guard, "_stuck_task", None), getattr(brain, "_finalize_task", None),
    ]
    assert all(task is None or task.done() for task in owned)
    # Nothing started by the guards is still pending in this loop (the
    # frame processor's own queue tasks end with the pipeline, not here).
    mine = ("automated_line", "reply_guard", "turn_guards")
    leftover = [
        task.get_coro().__qualname__ for task in asyncio.all_tasks()
        if not task.done() and getattr(task.get_coro(), "__module__", "")
        and any(name in (getattr(task.get_coro(), "__module__", "") or "") for name in mine)
    ]
    assert not leftover, leftover
