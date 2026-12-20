"""Runtime regressions established by the four November 17 demo calls."""

import asyncio
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    TextFrame,
    UserStartedSpeakingFrame,
    UserStoppedSpeakingFrame,
    VADUserStartedSpeakingFrame,
)

from tests.unit.test_identifier_capture_runtime import capture_for, frame_in, make_brain, stub_turn_handler, transcript
from voice_runtime.recording import SessionRecorder
from voice_runtime.stt_recovery import STTFinalMissingFrame, STTFinalMissingRevisedFrame
from voice_runtime.turn_metrics import TurnLatencyTracker



async def settle() -> None:
    """A realtime recovery is spoken once the loop has taken in what was already received."""
    for _ in range(40):
        await asyncio.sleep(0)

ALPHANUMERIC = {
    "dataType": "identifier", "preserveAlphanumeric": True,
    "regexPattern": r"(?<![A-Za-z0-9])\d{7,8}[A-Z]?(?![A-Za-z0-9])",
}


@pytest.mark.asyncio
async def test_smart_turn_does_not_cut_a_valid_numeric_prefix_before_suffix():
    brain = make_brain()
    handled = stub_turn_handler(brain)
    capture_for(brain, ALPHANUMERIC, window=0.18)
    await frame_in(brain, transcript("one one three two nine eight six"))
    timer = brain._finalize_task
    brain._turn_active = True
    brain._latency.endpoint_by = "smart_turn"
    brain._latency.smart_turn_complete = True
    brain._latency.smart_turn_probability = 0.99
    brain._latency.verdict_at = time.monotonic()
    await frame_in(brain, UserStoppedSpeakingFrame())
    assert brain._finalize_task is timer
    await asyncio.sleep(0.08)
    assert handled == []
    await frame_in(brain, transcript("A for alpha"))
    await asyncio.sleep(0.03)
    assert handled == ["one one three two nine eight six A for alpha"]
    await brain.cleanup()


@pytest.mark.asyncio
async def test_smart_turn_preserves_incomplete_identifier_window():
    brain = make_brain()
    handled = stub_turn_handler(brain)
    capture_for(brain, ALPHANUMERIC, window=0.12)
    await frame_in(brain, transcript("one two three four"))
    timer = brain._finalize_task
    await brain._smart_turn_short_circuit()
    assert brain._finalize_task is timer
    await asyncio.sleep(0.05)
    assert handled == []
    await brain.cleanup()


def test_numeric_prefix_wait_uses_configured_suffix_window():
    brain = make_brain()
    capture = capture_for(brain, ALPHANUMERIC, window=3.0)
    assert capture.hold_delay("1132986") == 3.0
    assert capture.hold_delay("1132986A") == 0.0


@pytest.mark.asyncio
@pytest.mark.parametrize("confirmation", [False, True])
async def test_spelling_cannot_switch_language_but_real_request_can(confirmation):
    brain = make_brain()
    brain._config.languages = ["hi-IN", "en-IN"]
    if confirmation:
        brain._pending_identifier_confirmation = True
    else:
        capture_for(brain, ALPHANUMERIC)
    for text in ["1132986 A for Apple", "and B, B for Boy", "4166725 M for Mango"]:
        await brain._maybe_switch_language(text, "en-IN")
        assert brain._conversation_language == "hi-IN"
    await brain._maybe_switch_language("Can we speak in English please?", "en-IN")
    assert brain._conversation_language == "en-IN"
    await brain.cleanup()


@pytest.mark.asyncio
@pytest.mark.parametrize("confirmation", [False, True])
async def test_garbled_spelling_or_partial_digits_cannot_switch_language(confirmation):
    """DEMO cv_d0e7a288dfa3 (2026-11-17): "A for Apple" was transcribed as
    "A for S one" / "One is for Apple"; neither validated as dictation, the
    call flipped to English and the Hindi caller was re-prompted in English."""
    brain = make_brain()
    brain._config.languages = ["hi-IN", "en-IN"]
    if confirmation:
        brain._pending_identifier_confirmation = True
    else:
        capture_for(brain, ALPHANUMERIC)
    for text in ["A for S one", "Yes 0701014 One is for Apple", "Size Zero Seven Double Nine One Seven"]:
        await brain._maybe_switch_language(text, "en-IN")
        assert brain._conversation_language == "hi-IN", text
    assert {e["reason"] for e in brain._recorder.events_of("language_switch_blocked")} == {"identifier_attempt"}
    await brain._maybe_switch_language("Can we speak in English please?", "en-IN")
    assert brain._conversation_language == "en-IN"
    await brain.cleanup()


@pytest.mark.asyncio
async def test_spelling_marker_outside_identifier_collection_does_not_block_a_switch():
    brain = make_brain()
    brain._config.languages = ["hi-IN", "en-IN"]
    await brain._maybe_switch_language("I am calling for a paper roll request", "en-IN")
    assert brain._conversation_language == "en-IN"
    await brain.cleanup()


@pytest.mark.asyncio
async def test_clear_identifier_confirmation_never_spends_a_classifier_call():
    brain = make_brain(workflow_engine=object())
    brain._active_workflow = "wf-1"
    brain._pending_identifier_confirmation = True
    brain._pending_workflow_question = "Is that ID correct?"
    brain._classify_turn = AsyncMock(side_effect=AssertionError("unnecessary classifier"))
    brain._take_decision = AsyncMock(side_effect=AssertionError("unnecessary decision"))
    brain._handle_workflow = AsyncMock()
    brain._intent_pipeline._enabled = True
    for text in ["Okay yes, it's correct", "It's correct", "No, this is wrong", "and B, B for Boy"]:
        brain._pending_segments = [text]
        brain._start_decision_prefetch()
        assert brain._classify_prefetch is None
        brain._pending_segments.clear()
        await brain._handle_turn(text)
    assert brain._handle_workflow.await_count == 4
    brain._classify_turn.assert_not_awaited()
    brain._take_decision.assert_not_awaited()
    await brain.cleanup()


@pytest.mark.asyncio
async def test_cleanup_cannot_rearm_silence_from_generation_done_callback():
    brain = make_brain()
    brain._turn_active = False
    brain._generation = asyncio.create_task(asyncio.sleep(20))
    brain._generation.add_done_callback(lambda _: brain._arm_silence_timer())
    await brain.cleanup()
    await asyncio.sleep(0)
    assert brain._closing is True
    assert brain._silence_task is None
    await brain._schedule_finalize(0)
    assert brain._finalize_task is None


@pytest.mark.asyncio
async def test_transport_shutdown_is_immediate_and_preserves_controlled_end_state():
    brain = make_brain()
    brain._arm_silence_timer()
    assert brain.begin_shutdown() is True
    assert brain._closing
    assert brain.begin_shutdown() is False
    await brain._recover_missing_stt_final(1)
    await brain._arm_latency_filler("wait")
    assert brain._recorder.turns == []
    await brain.cleanup()
    assert brain._silence_task is None


@pytest.mark.asyncio
async def test_missing_final_asks_repeat_without_inventing_user_turn_or_advancing():
    brain = make_brain()
    brain._active_workflow = "wf-1"
    brain._pending_workflow_question = "Which option?"
    for generation in [1, 1, 2, 3]:
        await frame_in(brain, STTFinalMissingFrame(generation=generation))
    spoken = [f.text for f in brain._pushed if isinstance(f, TextFrame)]
    assert len(spoken) == 2
    assert all(turn.role == "bot" for turn in brain._recorder.turns)
    assert brain._active_workflow == "wf-1"
    assert brain._pending_workflow_question == "Which option?"
    await brain.cleanup()
    await frame_in(brain, STTFinalMissingFrame(generation=4))
    assert len([f for f in brain._pushed if isinstance(f, TextFrame)]) == 2


@pytest.mark.asyncio
async def test_missing_final_does_not_interrupt_new_speech_or_buffered_digits():
    brain = make_brain()
    brain._physical_speech_active = True
    await brain._recover_missing_stt_final(1)
    brain._physical_speech_active = False
    brain._pending_segments = ["one two three"]
    await brain._recover_missing_stt_final(2)
    assert brain._recorder.turns == []
    await brain.cleanup()


@pytest.mark.asyncio
async def test_missing_final_before_stop_is_deferred_then_recovered_once():
    brain = make_brain()
    brain._turn_active = True
    await frame_in(brain, STTFinalMissingFrame(generation=1))
    assert brain._recorder.turns == []
    assert brain._pending_missing_stt_generation == 1
    await frame_in(brain, UserStoppedSpeakingFrame())
    assert brain._stt_repeat_prompts == 1
    await frame_in(brain, STTFinalMissingFrame(generation=1))
    await frame_in(brain, UserStoppedSpeakingFrame())
    assert brain._stt_repeat_prompts == 1
    await brain.cleanup()


@pytest.mark.asyncio
async def test_missing_final_while_reply_keeps_playing_never_replaces_the_question():
    """DEMO cv_c337303f00bb (2026-11-17): a no-transcript episode 1.3 s into
    the Terminal ID prompt, the ID readback and the bank confirmation made the
    bot say "tell me a bit more about what you need" the moment each finished."""
    brain = make_brain()
    brain._active_workflow = "wf-1"
    brain._pending_workflow_question = "क्या यह सही है?"
    brain._bot_speaking = True
    await frame_in(brain, STTFinalMissingFrame(generation=1))
    assert brain._pending_missing_stt_generation is None
    await frame_in(brain, BotStoppedSpeakingFrame())
    assert brain._stt_repeat_prompts == 0
    assert [f.text for f in brain._pushed if isinstance(f, TextFrame)] == []
    assert brain._recorder.events_of("stt_final_missing_ignored") == [
        {"generation": 1, "reason": "reply_still_playing"}]
    await brain.cleanup()


@pytest.mark.asyncio
@pytest.mark.parametrize("case,ignored", [
    ("wordless", True),             # sound under a reply that played through
    ("contact", True),              # ... or only a contact check was heard
    ("heard_words", False),         # the recogniser heard words, then lost them
    ("cut", False),                 # the reply was cut, with no text saved yet
    ("legacy", False),              # the legacy adapter never sets the field
])
async def test_missing_final_under_a_reply_that_played_through(case, ignored):
    """The realtime adapter reports wordless speech that began and ended under
    a reply. Whether that report lands a moment before or after the reply's
    last sample must not decide between nothing and a repeat request; a cut
    reply and heard-then-lost words are still owed a recovery."""
    brain = make_brain()
    if case == "cut":
        brain._caller_cut_reply = True
    frame = STTFinalMissingFrame(generation=1, during_reply=case != "legacy")
    if case == "contact":
        frame.heard = "hello?"
    elif case == "heard_words":
        frame.heard = "cover the glass"
    await frame_in(brain, frame)
    events = brain._recorder.events_of("stt_final_missing_ignored")
    assert events == ([{"generation": 1, "reason": "reply_played_through"}] if ignored else [])
    assert brain._stt_repeat_prompts == (0 if ignored else 1)
    await brain.cleanup()


@pytest.mark.asyncio
@pytest.mark.parametrize("case,waits", [
    ("cut", True),                  # the reply was cut; its audio is still running
    ("heard_words", True),          # words were heard and lost
    ("wordless", False),            # nothing owed: the reply plays on
    ("contact", False),
    ("legacy_cut", False),          # the legacy adapter keeps its behaviour
])
async def test_missing_final_while_audio_still_runs_waits_for_quiet(case, waits):
    """The other side of the same edge: the report lands while audio is still
    running. A recovery that is owed waits for the line to fall quiet; it is
    never spoken over the audio and never dropped for arriving early."""
    brain = make_brain()
    brain._bot_speaking = True
    if case in ("cut", "legacy_cut"):
        brain._caller_cut_reply = True
    frame = STTFinalMissingFrame(generation=1, during_reply=True, recover_when_quiet=case != "legacy_cut")
    if case == "contact":
        frame.heard = "hello?"
    elif case == "heard_words":
        frame.heard = "cover the glass"
    await frame_in(brain, frame)
    assert brain._stt_repeat_prompts == 0                        # nothing over the audio
    assert brain._pending_missing_stt_generation == (1 if waits else None)
    ignored = brain._recorder.events_of("stt_final_missing_ignored")
    assert ignored == ([] if waits else [{"generation": 1, "reason": "reply_still_playing"}])
    brain._bot_speaking = False
    await brain._resume_missing_stt_final()
    await settle()
    assert brain._stt_repeat_prompts == (1 if waits else 0)
    await brain.cleanup()


@pytest.mark.asyncio
async def test_a_repeated_bot_start_does_not_forget_that_the_reply_was_cut():
    brain = make_brain()
    brain._bot_speaking = True
    brain._caller_cut_reply = True
    brain._interrupted_reply = "Select a bronze handle from the list."
    await frame_in(brain, BotStartedSpeakingFrame())             # the same audio, still running
    assert brain._caller_cut_reply is True
    assert brain._interrupted_reply == "Select a bronze handle from the list."
    await frame_in(brain, BotStoppedSpeakingFrame())
    await frame_in(brain, BotStartedSpeakingFrame())             # something new is being said
    assert brain._caller_cut_reply is False and brain._interrupted_reply is None
    await brain.cleanup()


@pytest.mark.asyncio
@pytest.mark.parametrize("stream,audible,resumable", [
    ("open", True, False),          # the reply being cut has no complete text yet
    ("open", False, True),          # its audio has not started: the previous reply is what is heard
    ("saved", True, True),          # its text was saved, the task is still tidying up
    ("done", True, True),
    (None, False, True),
])
async def test_a_cut_unfinished_stream_never_resumes_the_previous_answer(stream, audible, resumable):
    brain = make_brain()
    brain._last_bot_reply = "Select a bronze handle from the list."
    brain._bot_speaking = True
    task = None
    if stream is not None:
        async def streaming():
            if stream != "done":
                await asyncio.Event().wait()
        task = asyncio.get_running_loop().create_task(streaming())
        await asyncio.sleep(0)
        brain._unsaved_stream, brain._unsaved_stream_audible = (task, brain._reply_saves), audible
        if stream == "saved":
            brain._reply_saves += 1          # its text was saved (it may equal the one before)
    await frame_in(brain, UserStartedSpeakingFrame())
    assert brain._recorder.events_of("barge_in")
    assert brain._interrupted_reply == (brain._last_bot_reply if resumable else None)
    assert brain._caller_cut_reply is True
    if task is not None:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    await brain.cleanup()


@pytest.mark.asyncio
async def test_missing_final_that_cut_a_reply_resumes_that_reply():
    """DEMO cv_c337303f00bb 13:17:24Z: the docket confirmation was cut after
    1.15 s by speech that produced no transcript, then replaced by a generic
    clarification — the caller never heard that the docket had been raised."""
    brain = make_brain()
    brain._active_workflow = "wf-1"
    brain._pending_workflow_question = "क्या मैं आज आपकी किसी और चीज़ में मदद कर सकता हूँ?"
    brain._interrupted_reply = "सर, आपका service docket successfully raise हो गया है।"
    await frame_in(brain, STTFinalMissingFrame(generation=7))
    spoken = [f.text for f in brain._pushed if isinstance(f, TextFrame)]
    assert spoken == ["सर, आपका service docket successfully raise हो गया है।"]
    assert brain._interrupted_reply is None
    assert brain._stt_repeat_prompts == 1
    await brain.cleanup()


@pytest.mark.asyncio
@pytest.mark.parametrize("language,workflow,question,expected", [
    ("hi-IN", "wf-1", "क्या आपके bank का नाम INDIAN BANK है?",
     "माफ़ कीजिए, समझ नहीं आया। क्या आपके bank का नाम INDIAN BANK है?"),
    ("en-IN", "wf-1", "Which option?", "Sorry, I didn't catch that. Which option?"),
    ("hi-IN", None, "", "कृपया दोबारा बोलिए?"),
])
async def test_missing_final_reasks_the_pending_question_not_a_generic_clarification(
        language, workflow, question, expected):
    brain = make_brain()
    brain._conversation_language = language
    brain._active_workflow = workflow
    brain._pending_workflow_question = question
    await frame_in(brain, STTFinalMissingFrame(generation=3))
    assert [f.text for f in brain._pushed if isinstance(f, TextFrame)] == [expected]
    await brain.cleanup()


@pytest.mark.asyncio
@pytest.mark.parametrize("superseded_by", ["fresh_speech", "accepted_text", "shutdown"])
async def test_deferred_missing_final_never_reprompts_for_superseded_speech(superseded_by):
    brain = make_brain()
    stub_turn_handler(brain)
    brain._turn_active = True
    await frame_in(brain, STTFinalMissingFrame(generation=1))
    assert brain._pending_missing_stt_generation == 1
    if superseded_by == "fresh_speech":
        await frame_in(brain, VADUserStartedSpeakingFrame())
        brain._physical_speech_active = False
    elif superseded_by == "accepted_text":
        await frame_in(brain, transcript("Please help with my machine"))
    else:
        brain.begin_shutdown()
    await frame_in(brain, UserStoppedSpeakingFrame())
    assert brain._stt_repeat_prompts == 0
    assert brain._pending_missing_stt_generation is None
    await brain.cleanup()


@pytest.mark.parametrize("transferred,hangup,disconnect,expected", [
    (False, None, "client_disconnected", "client_disconnected"),
    (True, None, "client_disconnected", "transferred"),
    (False, {"reason": "caller_hangup"}, "client_disconnected", "caller_hangup"),
    (False, {"reason": "unknown"}, "client_disconnected", "client_disconnected"),
    (False, None, None, "completed"),
])
def test_final_reason_preserves_transport_end_and_telephony_precedence(transferred, hangup, disconnect, expected):
    recorder = SimpleNamespace(transferred=transferred, hangup=hangup, disconnect_reason=disconnect)
    assert SessionRecorder.final_end_reason(recorder, "completed") == expected


def test_workflow_tool_span_populates_real_timing_instead_of_zero():
    tracker = TurnLatencyTracker("test")
    now = time.time() * 1000
    tracker.mark_tool_span(now - 90, now)
    assert tracker.tool_started_at is not None
    assert tracker.tool_done_at - tracker.tool_started_at == pytest.approx(0.09, abs=0.001)


@pytest.mark.asyncio
@pytest.mark.parametrize("case,withdrawn", [
    ("answered", True),             # the bot's own words came back after the report
    ("answered_cut", False),        # ... but the reply was cut: that is still owed
    ("heard_taken_back", True),     # what was heard was the bot's words after all
    ("heard_still", False),         # other words are still heard
    ("contact_left", True),         # only a contact check is left: it asks for nothing
    ("other_generation", False),
    ("answered_with_words", True),  # all of it was answered, whatever partial is still on record
])
async def test_later_evidence_revises_a_waiting_recovery(case, withdrawn):
    brain = make_brain()
    brain._bot_speaking = True
    await frame_in(brain, STTFinalMissingFrame(
        generation=1, during_reply=True, heard="cover the glass", recover_when_quiet=True,
    ))
    assert brain._pending_missing_stt_generation == 1
    if case == "answered_cut":
        brain._caller_cut_reply = True
    heard = {"heard_still": "cover the lid", "contact_left": "hello?", "answered_with_words": "cover the lid"}.get(case, "")
    await frame_in(brain, STTFinalMissingRevisedFrame(
        generation=2 if case == "other_generation" else 1, during_reply=True,
        heard=heard, answered=case.startswith("answered"),
    ))
    assert brain._pending_missing_stt_generation == (None if withdrawn else 1)
    reasons = [e["reason"] for e in brain._recorder.events_of("stt_final_missing_ignored")]
    expected = "answered_after_report" if case.startswith("answered") else "heard_withdrawn"
    assert reasons == ([expected] if withdrawn else [])
    brain._bot_speaking = False
    await brain._resume_missing_stt_final()
    await settle()
    assert brain._stt_repeat_prompts == (0 if withdrawn else 1)
    await brain.cleanup()


@pytest.mark.asyncio
async def test_quiet_speech_is_still_owed_when_its_words_are_taken_back():
    """Speech in quiet with no words is owed a repeat by itself: taking back
    what was heard in it does not withdraw that."""
    brain = make_brain()
    brain._turn_active = True                    # the turn is still open: it waits
    await frame_in(brain, STTFinalMissingFrame(
        generation=1, during_reply=False, heard="cover the glass", recover_when_quiet=True,
    ))
    await frame_in(brain, STTFinalMissingRevisedFrame(generation=1, heard=""))
    assert brain._pending_missing_stt_generation == 1
    brain._turn_active = False
    await brain._resume_missing_stt_final()
    await settle()
    assert brain._stt_repeat_prompts == 1
    await brain.cleanup()


@pytest.mark.asyncio
async def test_quiet_speech_answered_after_the_report_is_not_asked_again():
    brain = make_brain()
    brain._turn_active = True
    await frame_in(brain, STTFinalMissingFrame(
        generation=1, during_reply=False, heard="cover the glass", recover_when_quiet=True,
    ))
    await frame_in(brain, STTFinalMissingRevisedFrame(generation=1, heard="", answered=True))
    assert brain._pending_missing_stt_generation is None
    await brain.cleanup()


@pytest.mark.asyncio
@pytest.mark.parametrize("dispatched", ["before_the_speech", "after_the_speech", "legacy"])
async def test_the_reply_being_produced_is_waited_for_not_taken_for_a_replacement(dispatched):
    brain = make_brain()
    release = asyncio.Event()

    async def producing():
        await release.wait()

    brain._open_turn.vad_episode = brain._vad_episode
    if dispatched != "after_the_speech":
        brain._vad_episode += 1                  # the lost speech began after the reply was dispatched
    brain._generation = asyncio.get_running_loop().create_task(producing())
    await asyncio.sleep(0)
    brain._bot_speaking = True
    await frame_in(brain, STTFinalMissingFrame(
        generation=1, during_reply=True, heard="cover the glass",
        recover_when_quiet=dispatched != "legacy",
    ))
    waits = dispatched == "before_the_speech"
    brain._bot_speaking = False                  # a gap: the reply is still being produced
    await brain._resume_missing_stt_final()
    await settle()
    assert brain._stt_repeat_prompts == 0
    assert brain._pending_missing_stt_generation == (1 if waits else None)
    release.set()
    await settle()                               # the reply ended with nothing more to say
    assert brain._stt_repeat_prompts == (1 if waits else 0)
    await brain.cleanup()


@pytest.mark.asyncio
async def test_a_reply_saved_as_the_very_same_text_counts_as_saved():
    brain = make_brain()
    previous = "Select a bronze handle from the list."
    await brain._record_bot_text(previous)

    async def streaming():
        await asyncio.Event().wait()

    task = asyncio.get_running_loop().create_task(streaming())
    await asyncio.sleep(0)
    brain._unsaved_stream, brain._unsaved_stream_audible = (task, brain._reply_saves), True
    await brain._record_bot_text(previous)       # the same string object, saved again
    brain._bot_speaking = True
    await frame_in(brain, UserStartedSpeakingFrame())
    assert brain._interrupted_reply is previous
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    await brain.cleanup()


@pytest.mark.asyncio
@pytest.mark.parametrize("later,asks", [
    ("words", True),                # words come after the report: owed now
    ("contact", False),             # a contact check asks for nothing
    ("answered", False),            # the bot's own words came back
])
async def test_a_report_let_go_waits_again_when_words_come_after_it(later, asks):
    """The report found nothing owed (no words yet, the reply still playing):
    words heard a moment later make it owed after all — the same report, no
    second charge."""
    brain = make_brain()
    brain._bot_speaking = True
    await frame_in(brain, STTFinalMissingFrame(generation=1, during_reply=True, recover_when_quiet=True))
    assert brain._pending_missing_stt_generation is None
    heard = {"words": "cover the glass", "contact": "hello?"}.get(later, "")
    await frame_in(brain, STTFinalMissingRevisedFrame(
        generation=1, during_reply=True, heard=heard, answered=later == "answered",
    ))
    assert brain._pending_missing_stt_generation == (1 if asks else None)
    assert bool(brain._recorder.events_of("stt_final_missing_rearmed")) is asks
    brain._bot_speaking = False
    await brain._resume_missing_stt_final()
    await settle()
    assert brain._stt_repeat_prompts == (1 if asks else 0)
    await brain.cleanup()


@pytest.mark.asyncio
async def test_a_legacy_report_let_go_is_not_kept():
    brain = make_brain()
    brain._bot_speaking = True
    await frame_in(brain, STTFinalMissingFrame(generation=1, during_reply=True))
    assert brain._missing_stt_parked is None
    await brain.cleanup()


@pytest.mark.asyncio
@pytest.mark.parametrize("restore,asks", [(False, False), (True, True)])
async def test_fresh_speech_sets_the_recovery_aside_until_it_proves_silent(restore, asks):
    brain = make_brain()
    brain._bot_speaking = True
    await frame_in(brain, STTFinalMissingFrame(
        generation=1, during_reply=True, heard="cover the glass", recover_when_quiet=True,
    ))
    assert brain._pending_missing_stt_generation == 1
    await frame_in(brain, VADUserStartedSpeakingFrame())
    assert brain._pending_missing_stt_generation is None and brain._missing_stt_parked["suspended"]
    brain._physical_speech_active = False
    # Words for the earlier speech while it is set aside change nothing ...
    await frame_in(brain, STTFinalMissingRevisedFrame(generation=1, during_reply=True, heard="cover the lid"))
    assert brain._pending_missing_stt_generation is None
    # ... only the word that the new start had no sound at all brings it back.
    await frame_in(brain, STTFinalMissingRevisedFrame(
        generation=1, during_reply=True, heard="cover the glass", restore=restore,
    ))
    assert brain._pending_missing_stt_generation == (1 if asks else None)
    brain._bot_speaking = False
    await brain._resume_missing_stt_final()
    await settle()
    assert brain._stt_repeat_prompts == (1 if asks else 0)
    await brain.cleanup()


@pytest.mark.asyncio
async def test_a_recovery_spent_cannot_come_back():
    brain = make_brain()
    await frame_in(brain, STTFinalMissingFrame(
        generation=1, during_reply=False, heard="cover the glass", recover_when_quiet=True,
    ))
    await settle()
    assert brain._stt_repeat_prompts == 1 and brain._missing_stt_parked is None
    await frame_in(brain, STTFinalMissingRevisedFrame(generation=1, heard="cover the lid"))
    assert brain._pending_missing_stt_generation is None and brain._stt_repeat_prompts == 1
    await brain.cleanup()


@pytest.mark.asyncio
async def test_words_taken_back_and_heard_again_bring_the_recovery_back():
    brain = make_brain()
    brain._bot_speaking = True
    await frame_in(brain, STTFinalMissingFrame(
        generation=1, during_reply=True, heard="cover the glass", recover_when_quiet=True,
    ))
    await frame_in(brain, STTFinalMissingRevisedFrame(generation=1, during_reply=True, heard=""))
    assert brain._pending_missing_stt_generation is None
    await frame_in(brain, STTFinalMissingRevisedFrame(generation=1, during_reply=True, heard="cover the lid"))
    assert brain._pending_missing_stt_generation == 1
    await brain.cleanup()


@pytest.mark.asyncio
async def test_a_revision_queued_behind_its_report_is_taken_in_before_speaking():
    """The line is quiet when the report arrives; the evidence that answers
    it is already queued right behind it. It is weighed before anything is
    said."""
    brain = make_brain()
    await frame_in(brain, STTFinalMissingFrame(
        generation=1, during_reply=False, heard="cover the glass", recover_when_quiet=True,
    ))
    await frame_in(brain, STTFinalMissingRevisedFrame(generation=1, heard="", answered=True))
    await settle()
    assert brain._stt_repeat_prompts == 0 and brain._pending_missing_stt_generation is None
    await brain.cleanup()


@pytest.mark.asyncio
async def test_a_reply_given_since_the_report_answers_in_its_place():
    brain = make_brain()
    brain._bot_speaking = True
    await frame_in(brain, STTFinalMissingFrame(generation=1, during_reply=True, recover_when_quiet=True))
    brain._bot_speaking = False

    async def another_reply():
        await brain._record_bot_text("Choose another package.")

    await asyncio.get_running_loop().create_task(another_reply())
    await frame_in(brain, STTFinalMissingRevisedFrame(generation=1, during_reply=True, heard="violet hinge"))
    await settle()
    assert brain._stt_repeat_prompts == 0 and brain._missing_stt_parked is None
    await brain.cleanup()


@pytest.mark.asyncio
async def test_a_report_during_new_speech_stands_aside_for_it():
    brain = make_brain()
    brain._physical_speech_active = True
    await frame_in(brain, STTFinalMissingFrame(
        generation=1, during_reply=False, heard="cover the glass", recover_when_quiet=True,
    ))
    assert brain._pending_missing_stt_generation is None and brain._missing_stt_parked["suspended"]
    brain._physical_speech_active = False
    await frame_in(brain, STTFinalMissingRevisedFrame(generation=1, heard="cover the glass", restore=True))
    await settle()
    assert brain._stt_repeat_prompts == 1
    await brain.cleanup()



@pytest.mark.asyncio
async def test_evidence_still_on_its_way_is_taken_in_before_speaking():
    """The answering revision is a few loop turns behind the report (the
    adapter's reader, the pipeline's queues): it still wins."""
    brain = make_brain()

    async def behind():
        for _ in range(5):
            await asyncio.sleep(0)
        await frame_in(brain, STTFinalMissingRevisedFrame(generation=1, heard="", answered=True))

    later = asyncio.get_running_loop().create_task(behind())
    await frame_in(brain, STTFinalMissingFrame(
        generation=1, during_reply=False, heard="cover the glass", recover_when_quiet=True,
    ))
    await later
    await settle()
    assert brain._stt_repeat_prompts == 0
    await brain.cleanup()


@pytest.mark.asyncio
async def test_the_reply_waited_for_may_save_its_own_text():
    brain = make_brain()
    release = asyncio.Event()

    async def producing():
        await release.wait()
        await brain._record_bot_text("The blue dial is on the upper shelf.")

    brain._open_turn.vad_episode = brain._vad_episode
    brain._vad_episode += 1
    brain._generation = asyncio.get_running_loop().create_task(producing())
    await asyncio.sleep(0)
    brain._bot_speaking = True
    await frame_in(brain, STTFinalMissingFrame(
        generation=1, during_reply=True, heard="cover the glass", recover_when_quiet=True,
    ))
    brain._bot_speaking = False
    release.set()
    await settle()
    assert brain._stt_repeat_prompts == 1
    await brain.cleanup()


@pytest.mark.asyncio
@pytest.mark.parametrize("bot_speaking", [False, True])
async def test_a_wait_meets_new_speech_and_stands_aside(bot_speaking):
    brain = make_brain()
    brain._turn_active = not bot_speaking
    brain._bot_speaking = bot_speaking
    if bot_speaking:
        brain._physical_speech_active = True              # reported while the caller already speaks again
    await frame_in(brain, STTFinalMissingFrame(
        generation=1, during_reply=bot_speaking, heard="cover the glass", recover_when_quiet=True,
    ))
    if bot_speaking:
        # It never waited: the speech going on stands in its way at once.
        assert brain._pending_missing_stt_generation is None and brain._missing_stt_parked["suspended"]
    brain._turn_active = False
    brain._bot_speaking = False
    brain._physical_speech_active = True
    await brain._resume_missing_stt_final()
    brain._physical_speech_active = False
    assert brain._pending_missing_stt_generation is None and brain._missing_stt_parked["suspended"]
    await brain._resume_missing_stt_final()
    await settle()
    assert brain._stt_repeat_prompts == 0                 # the new speech had sound: superseded
    await frame_in(brain, STTFinalMissingRevisedFrame(
        generation=1, during_reply=bot_speaking, heard="cover the glass", restore=True,
    ))
    await settle()
    assert brain._stt_repeat_prompts == 1                 # ... or it had none: it stands again
    await brain.cleanup()


@pytest.mark.asyncio
async def test_a_recovery_waits_for_a_final_being_re_read():
    brain = make_brain()
    brain._segments_settling = 1                          # a final is being re-read
    await frame_in(brain, STTFinalMissingFrame(
        generation=1, during_reply=False, heard="cover the glass", recover_when_quiet=True,
    ))
    await settle()
    assert brain._stt_repeat_prompts == 0 and brain._pending_missing_stt_generation == 1
    brain._segments_settling = 0
    from voice_runtime import turn_recovery
    await turn_recovery.after_segment_settled(brain)      # it was not those words
    await settle()
    assert brain._stt_repeat_prompts == 1
    await brain.cleanup()


@pytest.mark.asyncio
async def test_a_let_go_report_during_new_speech_stands_aside_too():
    brain = make_brain()
    brain._bot_speaking = True
    brain._physical_speech_active = True
    await frame_in(brain, STTFinalMissingFrame(generation=1, during_reply=True, recover_when_quiet=True))
    assert brain._missing_stt_parked["suspended"] and brain._missing_stt_parked["dormant"]
    await frame_in(brain, STTFinalMissingRevisedFrame(generation=1, during_reply=True, heard="violet hinge"))
    assert brain._pending_missing_stt_generation is None      # words for it while set aside change nothing
    await brain.cleanup()


@pytest.mark.asyncio
async def test_a_played_close_waits_for_an_answer_being_re_read(monkeypatch):
    import voice_runtime.brain as brain_module
    from voice_runtime import closing_lifecycle

    committed = []

    async def commit(brain, pending):
        committed.append(pending)

    monkeypatch.setattr(brain_module, "_WORKFLOW_CLOSE_GRACE_S", 0.0)
    monkeypatch.setattr(closing_lifecycle, "commit", commit)
    brain = make_brain()
    pending = (1, "goodbye")
    brain._pending_workflow_close = pending
    brain._segments_settling = 1                          # the caller's answer is still being re-read
    task = asyncio.ensure_future(brain._finish_workflow_close(pending))
    await asyncio.sleep(0.12)
    assert committed == [] and not brain._closing
    brain._segments_settling = 0
    await asyncio.sleep(0.12)
    assert committed == [pending] and brain._closing
    await task
    await brain.cleanup()


@pytest.mark.asyncio
async def test_a_confirmed_start_leaves_a_realtime_recovery_to_its_own_final():
    from pipecat.frames.frames import UserStartedSpeakingFrame

    brain = make_brain()
    brain._missing_stt_parked = {"generation": 1, "realtime": True, "suspended": False}
    brain._pending_missing_stt_generation = 1
    await frame_in(brain, UserStartedSpeakingFrame())     # confirmed by that speech's own late final
    assert brain._pending_missing_stt_generation == 1 and not brain._missing_stt_parked["suspended"]
    from voice_runtime import turn_recovery
    turn_recovery.suspend_missing_stt_final(brain)        # physical speech still sets it aside
    assert brain._pending_missing_stt_generation is None and brain._missing_stt_parked["suspended"]
    brain._missing_stt_parked = {"generation": 2, "realtime": False}
    brain._pending_missing_stt_generation = 2
    turn_recovery.suspend_missing_stt_final(brain, logical=True)   # a legacy recovery stands aside
    assert brain._pending_missing_stt_generation is None
    await brain.cleanup()


@pytest.mark.asyncio
async def test_finals_are_taken_in_the_order_they_arrived():
    brain = make_brain()
    stub_turn_handler(brain)
    older = asyncio.get_running_loop().create_future()
    brain._settle_chain = older                           # an earlier final is still being re-read
    task = asyncio.ensure_future(brain._on_transcription(transcript("violet door instead")))
    await settle()
    assert brain._pending_segments == [] and brain._segments_settling == 1
    brain._pending_segments.append("open the other hatch")   # the earlier one settles first
    older.set_result(None)
    await task
    assert brain._pending_segments == ["open the other hatch", "violet door instead"]
    assert brain._segments_settling == 0 and brain._settle_chain.done()
    await brain.cleanup()


@pytest.mark.asyncio
async def test_a_report_is_weighed_after_a_final_that_arrived_before_it():
    brain = make_brain()
    older = asyncio.get_running_loop().create_future()
    brain._settle_chain = older
    await frame_in(brain, STTFinalMissingFrame(
        generation=1, during_reply=False, heard="cover the glass", recover_when_quiet=True,
    ))
    await settle()
    assert brain._missing_stt_parked is None and brain._segments_settling == 1
    older.set_result(None)
    await settle()
    assert brain._segments_settling == 0
    assert brain._stt_repeat_prompts == 1                 # the older final did not answer it
    await brain.cleanup()


@pytest.mark.asyncio
async def test_older_words_in_hand_are_answered_before_the_recovery():
    from voice_runtime import turn_recovery

    brain = make_brain()
    brain._pending_segments = ["open the other hatch"]   # arrived before the report
    await frame_in(brain, STTFinalMissingFrame(
        generation=1, during_reply=False, heard="", recover_when_quiet=True,
    ))
    await settle()
    parked = brain._missing_stt_parked
    assert parked["older_text"] and brain._pending_missing_stt_generation == 1
    assert brain._stt_repeat_prompts == 0                 # they are answered first
    brain._pending_segments = []                          # their turn was dispatched
    release = asyncio.Event()

    async def answer():
        await release.wait()
        brain._reply_saves, brain._reply_saved_by = brain._reply_saves + 1, asyncio.current_task()

    brain._generation = asyncio.ensure_future(answer())
    turn_recovery.reply_started(brain)
    assert parked["older_reply"] is brain._generation and parked["wait_for"] is None
    assert await turn_recovery.resume_missing_stt_final(brain) is False   # producing that answer
    assert brain._pending_missing_stt_generation == 1
    release.set()
    await brain._generation
    await settle()
    assert brain._stt_repeat_prompts == 1                 # then the lost words are asked for
    await brain.cleanup()


@pytest.mark.asyncio
async def test_only_the_answer_to_the_older_words_is_excused():
    from voice_runtime import turn_recovery

    brain = make_brain()
    brain._pending_segments = ["open the other hatch"]
    await frame_in(brain, STTFinalMissingFrame(
        generation=1, during_reply=False, heard="", recover_when_quiet=True,
    ))
    parked = brain._missing_stt_parked
    farewell = object()
    brain._reply_saves, brain._reply_saved_by = brain._reply_saves + 1, farewell   # an unrelated reply
    assert turn_recovery._replaced_by_reply(brain, parked)
    answer = object()
    parked["older_reply"] = answer
    brain._reply_saved_by = answer                       # the older words' own answer
    assert not turn_recovery._replaced_by_reply(brain, parked)
    await brain.cleanup()


@pytest.mark.asyncio
async def test_the_turn_for_older_words_is_the_reply_the_recovery_waits_for():
    brain = make_brain()
    handled = stub_turn_handler(brain)
    brain._pending_segments = ["open the other hatch"]
    await frame_in(brain, STTFinalMissingFrame(
        generation=1, during_reply=False, heard="", recover_when_quiet=True,
    ))
    parked = brain._missing_stt_parked
    assert parked["older_text"] and parked["wait_for"] is None
    await brain._consume_pending_turn()
    await asyncio.sleep(0)
    assert handled == ["open the other hatch"]
    assert parked["older_reply"] is brain._generation       # the recovery waits for this answer
    assert brain._missing_stt_parked is parked
    await brain.cleanup()


@pytest.mark.asyncio
async def test_a_final_being_re_read_also_waits_for_an_earlier_one():
    brain = make_brain()
    stub_turn_handler(brain)
    older = asyncio.get_running_loop().create_future()
    brain._settle_chain = older

    async def reread():
        return None                                       # the second pass found nothing better

    brain._plan_short_mislabel_reread = lambda text, quality: reread()
    task = asyncio.ensure_future(brain._on_transcription(transcript("violet door instead")))
    await settle()
    assert brain._pending_segments == [] and brain._segments_settling == 1
    brain._pending_segments.append("open the other hatch")
    older.set_result(None)
    await task
    assert brain._pending_segments == ["open the other hatch", "violet door instead"]
    await brain.cleanup()


@pytest.mark.asyncio
async def test_older_words_let_go_unanswered_excuse_nothing():
    from voice_runtime import turn_recovery

    brain = make_brain()
    brain._pending_segments = ["hmm"]
    await frame_in(brain, STTFinalMissingFrame(
        generation=1, during_reply=False, heard="", recover_when_quiet=True,
    ))
    parked = brain._missing_stt_parked
    assert parked["older_text"] and brain._stt_repeat_prompts == 0
    brain._pending_segments.clear()                       # dropped as filler, never dispatched
    await turn_recovery.after_held_words_dropped(brain)
    await settle()
    assert not parked["older_text"]
    assert brain._stt_repeat_prompts == 1                 # asked now, not after the silence ladder
    await brain.cleanup()


@pytest.mark.asyncio
async def test_dropped_held_filler_weighs_the_waiting_recovery():
    from voice_runtime import turn_recovery

    brain = make_brain()
    calls = []

    async def weigh(b):
        calls.append(list(b._pending_segments))

    brain._pending_segments = ["hmm"]
    brain._bot_speaking = True
    original = turn_recovery.after_held_words_dropped
    turn_recovery.after_held_words_dropped = weigh
    try:
        from pipecat.frames.frames import BotStoppedSpeakingFrame
        await frame_in(brain, BotStoppedSpeakingFrame())
    finally:
        turn_recovery.after_held_words_dropped = original
    assert calls == [[]]                                  # the filler went, the recovery was weighed
    await brain.cleanup()


@pytest.mark.asyncio
async def test_a_waiting_report_stands_aside_for_speech_that_began_meanwhile():
    brain = make_brain()
    older = asyncio.get_running_loop().create_future()
    brain._settle_chain = older
    await frame_in(brain, STTFinalMissingFrame(
        generation=1, during_reply=False, heard="cover the glass", recover_when_quiet=True,
    ))
    brain._vad_episode += 1                               # newer physical speech, already over
    older.set_result(None)
    await settle()
    assert brain._missing_stt_parked["suspended"] and brain._pending_missing_stt_generation is None
    assert brain._stt_repeat_prompts == 0 and brain._report_after_speech is False
    await brain.cleanup()


@pytest.mark.asyncio
async def test_a_final_waiting_behind_a_re_read_is_judged_late_by_its_arrival(monkeypatch):
    import time as real
    import types

    import voice_runtime.brain as brain_module

    now = [100.0]
    clock = types.SimpleNamespace(
        monotonic=lambda: now[0], time=real.time, perf_counter=real.perf_counter, sleep=real.sleep,
    )
    monkeypatch.setattr(brain_module, "time", clock)
    brain = make_brain()
    stub_turn_handler(brain)
    older = asyncio.get_running_loop().create_future()
    brain._settle_chain = older
    brain._last_turn_closed_at = 99.0                     # it arrives 1 s after the turn closed: in time
    task = asyncio.ensure_future(brain._on_transcription(transcript("violet door instead")))
    await settle()
    now[0] = 104.0                                        # the re-read before it took 4 s
    older.set_result(None)
    await task
    assert brain._pending_segments == ["violet door instead"]
    await brain.cleanup()


@pytest.mark.asyncio
async def test_a_final_is_handled_as_interruptible_and_keeps_an_ingress_arrival(monkeypatch):
    brain = make_brain()
    stub_turn_handler(brain)
    frame = transcript("violet door instead")
    frame.interruptible, frame.arrived_at = False, 1.5
    older = asyncio.get_running_loop().create_future()
    brain._settle_chain = older                           # it has to wait: the slow path
    task = asyncio.ensure_future(brain._on_transcription(frame))
    await settle()
    assert frame.interruptible is True                    # its own handling may be cancelled
    assert frame.arrived_at == 1.5                        # the ingress time is kept
    older.set_result(None)
    await task
    await brain.cleanup()


@pytest.mark.asyncio
async def test_lateness_is_judged_by_evidence_up_to_the_arrival():
    brain = make_brain()
    brain._last_turn_closed_at = 10.0
    brain._turn_closes = [10.0]
    brain._vad_history = [[9.0, 9.5]]
    assert brain._final_is_late(11.0) is None             # within the window
    assert brain._final_is_late(11.6) == pytest.approx(1.6)
    brain._vad_history.append([12.0, 12.4])               # speech after it arrived ...
    assert brain._final_is_late(11.6) == pytest.approx(1.6)   # ... does not make it timely
    brain._vad_history = [[9.0, 9.5], [11.2, 11.4]]       # speech before it arrived does
    assert brain._final_is_late(11.6) is None
    brain._vad_history = [[11.5, None]]                   # the caller was speaking when it arrived
    assert brain._final_is_late(11.6) is None
    brain._vad_history = [[9.0, 9.5]]
    brain._last_turn_closed_at = 13.0                     # a newer turn closed after it arrived
    brain._turn_closes = [10.0, 13.0]
    assert brain._final_is_late(11.6) == pytest.approx(1.6)    # judged against the earlier close
    await brain.cleanup()


@pytest.mark.asyncio
async def test_a_final_older_than_the_open_turn_is_judged_late_as_it_arrived(monkeypatch):
    import time as real
    import types

    import voice_runtime.brain as brain_module

    now = [100.0]
    clock = types.SimpleNamespace(
        monotonic=lambda: now[0], time=real.time, perf_counter=real.perf_counter, sleep=real.sleep,
    )
    monkeypatch.setattr(brain_module, "time", clock)
    brain = make_brain()
    stub_turn_handler(brain)
    brain._last_turn_closed_at = 97.0
    brain._turn_closes = [97.0]
    brain._vad_history = [[96.0, 96.5], [100.5, None]]   # newer speech began after it arrived
    brain._turn_active = True
    frame = transcript("open the other hatch")
    frame.arrived_at = 98.6                               # 1.6 s after the turn closed
    now[0] = 101.0
    await brain._on_transcription(frame)
    assert brain._pending_segments == []                  # late at arrival: not the open turn's words
    await brain.cleanup()


@pytest.mark.asyncio
async def test_the_older_answer_binds_a_report_that_is_set_aside():
    from voice_runtime import turn_recovery

    brain = make_brain()
    brain._pending_segments = ["open the other hatch"]
    await frame_in(brain, STTFinalMissingFrame(
        generation=1, during_reply=False, heard="", recover_when_quiet=True,
    ))
    parked = brain._missing_stt_parked
    turn_recovery.suspend_missing_stt_final(brain)        # new speech set it aside
    assert brain._pending_missing_stt_generation is None
    brain._pending_segments = []

    async def answer():
        pass

    brain._generation = asyncio.ensure_future(answer())
    turn_recovery.reply_started(brain)
    assert parked["older_reply"] is brain._generation     # bound all the same
    await brain._generation
    await brain.cleanup()


@pytest.mark.asyncio
async def test_a_restore_that_waited_through_new_speech_is_ignored():
    from voice_runtime import turn_recovery

    brain = make_brain()
    brain._missing_stt_parked = {"generation": 1, "realtime": True, "suspended": True, "during_reply": False,
                                 "under_audio": False, "dormant": False}
    brain._report_after_speech = True
    await turn_recovery.revise_missing_stt_final(brain, STTFinalMissingRevisedFrame(
        generation=1, during_reply=False, heard="", restore=True,
    ))
    assert brain._missing_stt_parked["suspended"]          # newer speech came: no restore
    brain._report_after_speech = False
    await turn_recovery.revise_missing_stt_final(brain, STTFinalMissingRevisedFrame(
        generation=1, during_reply=False, heard="", restore=True,
    ))
    assert not brain._missing_stt_parked["suspended"]
    await brain.cleanup()


@pytest.mark.asyncio
async def test_turn_closes_are_remembered_and_gate_speech_after_arrival_does_not_count():
    from pipecat.frames.frames import UserStartedSpeakingFrame, UserStoppedSpeakingFrame

    brain = make_brain()
    await frame_in(brain, UserStartedSpeakingFrame())
    await frame_in(brain, UserStoppedSpeakingFrame())
    assert brain._turn_closes and brain._turn_closes[-1] == brain._last_turn_closed_at

    class Gate:
        seen = 0.0

        def last_speech_at(self):
            return self.seen

    saved = brain._audio_gate
    brain._audio_gate = Gate()
    brain._last_turn_closed_at, brain._turn_closes, brain._vad_history = 10.0, [10.0], []
    Gate.seen = 12.0                                      # caller audio after it arrived
    assert brain._final_is_late(11.6) == pytest.approx(1.6)
    Gate.seen = 11.0                                      # ... before it arrived
    assert brain._final_is_late(11.6) is None
    brain._audio_gate = saved
    await brain.cleanup()


@pytest.mark.asyncio
async def test_older_words_taken_in_after_a_report_leave_it_owed():
    from voice_runtime import turn_recovery

    brain = make_brain()
    await frame_in(brain, STTFinalMissingFrame(
        generation=3, during_reply=False, heard="", recover_when_quiet=True,
    ))
    parked = brain._missing_stt_parked
    brain._appending_generation = 2                       # the speech before the lost one
    brain._note_meaningful_input()
    assert brain._missing_stt_parked is parked and parked["older_text"]
    assert brain._appending_generation is None            # read once
    brain._appending_generation = 3                       # the lost speech's own words
    brain._note_meaningful_input()
    assert brain._missing_stt_parked is None
    await brain.cleanup()


@pytest.mark.asyncio
async def test_a_final_the_report_already_counted_or_a_partial_one_leaves_it_owed():
    import types

    from voice_runtime import turn_recovery

    brain = make_brain()
    await frame_in(brain, STTFinalMissingFrame(
        generation=3, during_reply=False, heard="", recover_when_quiet=True, last_final_seq=5,
    ))
    parked = brain._missing_stt_parked
    assert parked["last_final_seq"] == 5
    turn_recovery.note_appending(brain, types.SimpleNamespace(final_seq=5))     # passed on before the report
    brain._note_meaningful_input()
    assert brain._missing_stt_parked is parked
    turn_recovery.note_appending(brain, types.SimpleNamespace(final_seq=6, speech_generation=3, leaves_owed=True))
    brain._note_meaningful_input()
    assert brain._missing_stt_parked is parked                 # part of it; a gap still unheard
    turn_recovery.note_appending(brain, types.SimpleNamespace(final_seq=7, speech_generation=3, leaves_owed=False))
    brain._note_meaningful_input()
    assert brain._missing_stt_parked is None                   # it covers the loss
    await brain.cleanup()


@pytest.mark.asyncio
async def test_provider_only_sound_after_the_close_is_evidence_of_a_fresh_answer():
    brain = make_brain()
    brain._last_turn_closed_at, brain._turn_closes, brain._vad_history = 10.0, [10.0], []
    assert brain._final_is_late(12.1) == pytest.approx(2.1)
    assert brain._final_is_late(12.1, sound_at=11.9) is None   # its own audio was captured since
    assert brain._final_is_late(12.1, sound_at=9.0) == pytest.approx(2.1)   # older audio rescues nothing
    assert brain._final_is_late(12.1, sound_at=12.5) == pytest.approx(2.1)  # nor audio after it arrived
    await brain.cleanup()


@pytest.mark.asyncio
async def test_realtime_utterance_identity_decides_cumulative_finals():
    brain = make_brain()
    brain._last_buffered_final = {"connection": "", "turn_index": None, "serial": 1, "gate_serial": 1,
                                  "vad_episode": 1, "at": 10.0, "utterance": (0, 0)}
    other = {"connection": "", "turn_index": None, "serial": 1, "gate_serial": 1, "vad_episode": 1, "at": 10.1,
             "utterance": (1, 0)}
    assert not brain._proven_cumulative(other)                 # a new connection restarted the numbers
    assert brain._proven_cumulative(dict(other, utterance=(0, 0)))
    await brain.cleanup()


@pytest.mark.asyncio
async def test_distinct_provider_utterances_are_never_one_cumulative_final():
    brain = make_brain()
    brain._last_buffered_final = {"connection": "c1", "turn_index": 0, "serial": 1, "gate_serial": 1,
                                  "vad_episode": 1, "at": 10.0}
    same_time = {"connection": "c1", "turn_index": 1, "serial": 1, "gate_serial": 1, "vad_episode": 1, "at": 10.1}
    assert not brain._proven_cumulative(same_time)
    same_index = dict(same_time, turn_index=0)
    assert brain._proven_cumulative(same_index)
    await brain.cleanup()


@pytest.mark.asyncio
async def test_lateness_uses_the_gate_edges_up_to_the_arrival():
    brain = make_brain()

    class Gate:
        marks = [11.0, 12.0]                              # opened before it arrived, closed after

        def last_speech_at(self):
            return self.marks[-1]

        def speech_marked_between(self, start, end):
            return any(start < mark <= end for mark in self.marks)

    saved = brain._audio_gate
    brain._audio_gate = Gate()
    brain._last_turn_closed_at, brain._turn_closes, brain._vad_history = 10.0, [10.0], []
    assert brain._final_is_late(11.6) is None             # the earlier open still counts
    Gate.marks = [12.0]
    assert brain._final_is_late(11.6) == pytest.approx(1.6)
    brain._audio_gate = saved
    await brain.cleanup()


@pytest.mark.asyncio
async def test_an_older_final_taken_in_keeps_the_newer_report():
    brain = make_brain()
    stub_turn_handler(brain)
    await frame_in(brain, STTFinalMissingFrame(
        generation=3, during_reply=False, heard="", recover_when_quiet=True,
    ))
    parked = brain._missing_stt_parked
    frame = transcript("open the other hatch")
    frame.speech_generation = 2                           # the speech before the lost one
    await brain._on_transcription(frame)
    assert brain._pending_segments == ["open the other hatch"]
    assert brain._missing_stt_parked is parked and parked["older_text"]
    await brain.cleanup()


class TestClarifiedFragmentRewound:
    """R11B4: a fragment the bot asked to clarify, whose turn is rewound by
    the caller going on, is said once: the rewind already put it back."""

    @staticmethod
    def clarified(brain, fragment):
        import time as clock

        from voice_runtime.recording import TurnRecord

        user, bot = TurnRecord(role="user", text=fragment), TurnRecord(role="bot", text="sorry, say more?")
        brain._history.extend([{"role": "user", "content": fragment}, {"role": "assistant", "content": bot.text}])
        brain._recorder.turns.extend([user, bot])
        brain._clarify_rollback = (fragment, user, bot, clock.monotonic() + 30)
        return user

    async def test_the_rewound_fragment_is_not_merged_again(self):
        from tests.unit.test_brain_turn_taking import make_brain

        brain = make_brain()
        user = self.clarified(brain, "seven")
        await brain._rollback_open_turn(("seven", user, None))
        assert brain._pending_segments == ["seven"] and brain._clarify_rollback is None
        assert await brain._merge_clarified_fragment("seven five") == "seven five"

    async def test_another_turn_rewound_keeps_the_clarification(self):
        from tests.unit.test_brain_turn_taking import make_brain
        from voice_runtime.recording import TurnRecord

        brain = make_brain()
        self.clarified(brain, "seven")
        other = TurnRecord(role="user", text="hello")
        brain._history.append({"role": "user", "content": "hello"})
        brain._recorder.turns.append(other)
        await brain._rollback_open_turn(("hello", other, None))
        assert brain._clarify_rollback is not None
        assert await brain._merge_clarified_fragment("five") == "seven five"
