"""Voicemail, call screening, carrier and network-hold notices on the caller's
leg are never a caller turn. Notice wordings are the generic ones carriers and
handset assistants play; nothing here is a customer's speech."""

import asyncio
from types import SimpleNamespace

import pytest
from pipecat.frames.frames import EndWorkerFrame, TextFrame, UserStartedSpeakingFrame, UserStoppedSpeakingFrame

from tests.unit.test_brain_turn_taking import make_brain, settle, settle_turn, stub_turn_handler, transcript
from tests.unit.test_pickup_greeting_recovery import DOWN
from tests.unit.test_workflow_closing import cleanup
from voice_runtime import automated_line
from voice_runtime.automated_line import (
    CALL_SCREENING, HOLD, REPEATED, UNREACHABLE, VOICEMAIL,
    AutomatedLinePolicy, AutomatedLineTracker, classify, fragment_of, hints, person_speaking,
)

NOTICES = [
    (VOICEMAIL, "Your call has been forwarded to voicemail."),
    (VOICEMAIL, "Your call has been forwarded to an automated voice messaging system."),
    (VOICEMAIL, "Please record your message."),
    (VOICEMAIL, "When you have finished recording, you may hang up."),
    (VOICEMAIL, "Please leave your message after the beep."),
    (VOICEMAIL, "At the tone, please record your message."),
    (VOICEMAIL, "I cannot pick up the call right now. This is my Truecaller voicemail."),
    (VOICEMAIL, "बीप के बाद अपना संदेश रिकॉर्ड करें।"),
    (CALL_SCREENING, "Hi, if you record your name and reason for calling, I'll see if this person is available."),
    (CALL_SCREENING, "Your name and reason for calling. I'll see if this person is available."),
    (CALL_SCREENING, "Hi, if you record your name."),
    (CALL_SCREENING, "Enter your name and reason for calling, I'll see if the."),
    (CALL_SCREENING, "The person you're calling is using a screening service."),
    (UNREACHABLE, "The person you're trying to reach is not available."),
    (UNREACHABLE, "The person you're calling is busy now."),
    (UNREACHABLE, "The number you have dialed is currently switched off."),
    (UNREACHABLE, "I'm sorry, this person is not available."),
    (UNREACHABLE, "आपके द्वारा डायल किया गया नंबर अभी व्यस्त है।"),
    (UNREACHABLE, "कृपया कुछ समय पश्चात प्रयास करें।"),
    (HOLD, "The person you are speaking with has put your call on hold. Please stay on the line."),
    (HOLD, "आप जिस व्यक्ति से बात कर रहे हैं, उन्होंने आपके कॉल को होल्ड पर रखा है।"),
    (HOLD, "Your approximate hold time is less than 2 minutes."),
]
PEOPLE = [
    "please hold on", "stay on the line please", "ek minute hold kijiye", "एक मिनट रुको",
    "I am not available right now, call later", "main abhi available nahi hoon",
    "leave me a message on WhatsApp", "voicemail pe chala gaya tha", "हाँ बोलिए",
    "it said the number is not available", "my phone is switched off most of the time",
    "he said the person you are trying to reach is not available", "नंबर गलत है",
    "can you record my complaint", "मेरा कॉल होल्ड मत कीजिए", "not interested", "",
    # Wording an assistant uses too, said by a person: speech, every one.
    "Can you please state your name and reason for calling?",
    "Your call was forwarded to me. How can I help?",
    "I'm her brother. I'll pass on your message. Please call tomorrow.",
    "I'll let them know you called.", "I'll pass on your message.",
    "His phone is switched off, I am his wife.", "it's going to voicemail every time",
    "whenever I call your helpline I get the number you have dialed is busy",
    "jab bhi call karta hoon to bolta hai dial kiya gaya number vyast hai",
    "कृपया थोड़ी देर बाद कॉल कीजिए", "kripya thodi der baad call karein",
    "Have you finished recording my complaint?",
]
# (hint kind, what was said): never enough alone.
HINTS = [
    (VOICEMAIL, "Your call has been forwarded."),
    (CALL_SCREENING, "Please state your name and reason for calling."),
    (CALL_SCREENING, "I will pass on what you said to her."),
    (CALL_SCREENING, "I'll let them know you called."),
    (UNREACHABLE, "Their phone is unreachable right now."),
    (UNREACHABLE, "कृपया थोड़ी देर बाद कॉल करें"),
]
# A person talking to us, in the words of the three languages the wording
# lists cover.
LIVE = [
    "Can you please state your name and reason for calling?",
    "Your call was forwarded to me. How can I help?",
    "I'm her brother. I'll pass on your message. Please call tomorrow.",
    "This is her husband, who is calling?", "She is my mother, call back after six",
    "main unka beta bol raha hoon, kal call karna", "kaun bol raha hai?", "haan boliye kya kaam hai",
    "मैं उनकी बेटी बोल रही हूँ", "कौन बोल रहा है?", "शाम को कॉल कर लेना", "मुझे अभी बात नहीं करनी",
]


@pytest.mark.parametrize("kind,text", NOTICES)
def test_notices_are_recognised_by_kind(kind, text):
    assert classify(text) == kind


@pytest.mark.parametrize("text", PEOPLE)
def test_people_are_not_notices(text):
    assert classify(text) is None
    assert AutomatedLineTracker().observe(text) is None


@pytest.mark.parametrize("kind,text", HINTS)
def test_wording_a_person_says_too_is_only_a_hint(kind, text):
    assert classify(text) is None
    assert [found for found, _ in hints(text)] == [kind]
    assert AutomatedLineTracker().observe(text) is None


@pytest.mark.parametrize("text", LIVE)
def test_a_person_talking_to_us_is_never_a_hint(text):
    assert person_speaking(text)
    tracker = AutomatedLineTracker()
    # Not alone, and not after a hint either.
    assert tracker.observe("I will pass on what you said.") is None
    assert tracker.observe(text) is None
    assert tracker.person_heard


def test_a_hint_counts_with_a_second_piece_of_evidence():
    # two different hints in one sentence
    assert AutomatedLineTracker().observe(
        "Their phone is unreachable right now, I will pass on what you said to her."
    ) == CALL_SCREENING
    # a hint, then another one
    tracker = AutomatedLineTracker()
    assert tracker.observe("Their phone is unreachable right now.", now=0.0) is None
    assert tracker.observe("I will pass on what you said to her.", now=4.0) == CALL_SCREENING
    # a hint, then a split-off piece of a notice
    tracker = AutomatedLineTracker()
    assert tracker.observe("Your call has been forwarded.", now=0.0) is None
    assert tracker.observe("To voicemail.", now=2.0) == VOICEMAIL
    # a hint after a full notice
    tracker = AutomatedLineTracker()
    assert tracker.observe("The person you're trying to reach is not available.") == UNREACHABLE
    assert tracker.observe("I'll let them know you called.") == CALL_SCREENING


def test_a_hint_does_not_count_twice_late_or_after_a_person():
    tracker = AutomatedLineTracker()
    assert tracker.observe("I'll pass on your message.", now=0.0) is None
    assert tracker.observe("I will pass on your message.", now=5.0) is None      # the same evidence again
    late = AutomatedLineTracker()
    assert late.observe("I'll pass on your message.", now=0.0) is None
    assert late.observe("I'll let them know you called.", now=120.0) is None      # long after
    person = AutomatedLineTracker()
    assert person.observe("I'm her brother, who is this?", now=0.0) is None
    assert person.observe("I'll pass on your message.", now=5.0) is None
    assert person.observe("I'll let them know you called.", now=9.0) is None
    assert person.observe("At the tone.", now=10.0) is None
    # Wording only a machine uses still counts on that call.
    assert person.observe("Please record your message after the tone.", now=20.0) == VOICEMAIL


def test_split_off_pieces_count_only_after_a_full_notice():
    tracker = AutomatedLineTracker()
    assert fragment_of("At the tone.") == VOICEMAIL
    assert tracker.observe("At the tone.") is None
    assert tracker.observe("Please stay on the line.") is None
    assert tracker.observe("Your call has been forwarded to voicemail.") == VOICEMAIL
    assert tracker.observe("At the tone.") == VOICEMAIL
    # A hold piece still needs a hold notice of its own.
    assert tracker.observe("Please stay on the line.") is None
    assert tracker.observe("The person you are speaking with has put your call on hold.") == HOLD
    assert tracker.observe("Please stay on the line.") == HOLD


def test_a_long_sentence_heard_three_times_word_for_word_is_a_recording():
    tracker = AutomatedLineTracker()
    line = "thank you for calling the front desk all our lines are busy"
    assert tracker.observe(line, now=0.0) is None
    assert tracker.observe(line, now=10.0) is None
    assert tracker.observe(line, now=20.0) == REPEATED
    assert tracker.hold_seconds(now=50.0) == 30.0
    short = AutomatedLineTracker()
    assert [short.observe("haan ji boliye") for _ in range(5)] == [None] * 5


REQUEST = "Can you please book an appointment for me tomorrow morning?"
PLAIN = "there is a problem with the order that was delivered to my house yesterday"


def test_a_person_repeating_a_request_is_not_a_recording():
    # a request that shows a person talking, however often
    tracker = AutomatedLineTracker()
    assert [tracker.observe(REQUEST, now=float(at)) for at in range(0, 50, 10)] == [None] * 5
    # a sentence with no such sign: other words in between make it theirs
    tracker = AutomatedLineTracker()
    heard = [tracker.observe(text, now=float(at)) for at, text in enumerate(
        [PLAIN, "yes", PLAIN, "hello", PLAIN, "are you there", PLAIN])]
    assert heard == [None] * 7


def test_repeats_far_apart_are_not_one_loop():
    tracker = AutomatedLineTracker()
    assert tracker.observe(PLAIN, now=0.0) is None
    assert tracker.observe(PLAIN, now=200.0) is None
    assert tracker.observe(PLAIN, now=400.0) is None
    assert tracker.observe(PLAIN, now=410.0) is None
    assert tracker.observe(PLAIN, now=420.0) == REPEATED


def test_a_recording_of_several_sentences_on_a_loop_is_still_found():
    tracker = AutomatedLineTracker()
    loop = ["thank you for calling the front desk all our lines are busy", "please wait", "your call is important to us"]
    heard = [tracker.observe(text, now=float(at)) for at, text in enumerate(loop * 3)]
    assert heard[:6] == [None] * 6 and heard[6] == REPEATED
    # One pass garbled by the recognizer only delays it.
    tracker = AutomatedLineTracker()
    heard = [tracker.observe(text, now=float(at)) for at, text in enumerate(
        loop + [loop[0], "pleas weight", loop[2]] + loop * 3)]
    assert REPEATED in heard[6:] and heard[:6] == [None] * 6


def test_a_short_sentence_said_again_and_again_is_a_person():
    # Indic vowel signs are not word characters: counted letter by letter,
    # this five-word sentence would pass for a long one.
    tracker = AutomatedLineTracker()
    for _ in range(5):
        assert tracker.observe("गार्ड को सौंप दिया था।") is None
        assert tracker.observe("haan ji bol rahi hoon") is None


def test_a_person_speaking_ends_the_hold_run():
    tracker = AutomatedLineTracker()
    tracker.observe("The person you are speaking with has put your call on hold.", now=0.0)
    assert tracker.hold_seconds(now=40.0) == 40.0
    tracker.caller_spoke()
    assert tracker.hold_seconds(now=41.0) == 0.0


def test_policy_from_settings():
    policy = AutomatedLinePolicy.from_settings(SimpleNamespace(
        automated_line_detection_enabled=False, automated_hold_max_seconds="1",
    ))
    assert not policy.enabled and policy.hold_max_seconds == 10.0
    assert AutomatedLinePolicy.from_settings(SimpleNamespace()) == AutomatedLinePolicy()


# ── in the call ─────────────────────────────────────────────────────────────


@pytest.fixture
async def brain():
    instance = make_brain(language="en-IN", languages=("en-IN", "hi-IN"))
    yield instance
    await instance.cleanup()


def ends(brain):
    return [frame.reason for frame in brain._pushed if isinstance(frame, EndWorkerFrame)]


def said(brain):
    return [frame.text for frame in brain._pushed if isinstance(frame, TextFrame)]


async def hear(brain, text, language="en-IN"):
    await brain.process_frame(UserStartedSpeakingFrame(), DOWN)
    await brain.process_frame(transcript(text, language=language), DOWN)
    await brain.process_frame(UserStoppedSpeakingFrame(), DOWN)
    await settle_turn()


@pytest.mark.parametrize("kind,text,disposition", [
    (VOICEMAIL, "Your call has been forwarded to voicemail.", "voicemail"),
    (CALL_SCREENING, "Hi, if you record your name and reason for calling, I'll see if this person is available.", "call_screening"),
    (UNREACHABLE, "The person you're trying to reach is not available.", "unreachable"),
])
async def test_a_machine_ends_the_call_without_a_turn(brain, kind, text, disposition):
    handled, _ = stub_turn_handler(brain)
    await hear(brain, text)
    assert handled == [] and said(brain) == []
    assert ends(brain) == ["automated_line:" + kind]
    assert brain._recorder.disposition == disposition
    assert brain._recorder.call_state["automated_line"] == kind
    assert ("automated_line_detected", {"notice": kind, "source": "segment"}) in brain._recorder.events
    assert brain._closing and brain._pending_segments == []


async def test_a_notice_delivered_in_pieces_ends_the_call_as_one_turn(brain):
    """An assistant's report, split by the recognizer into sentences that
    are ordinary words on their own."""
    brain._take_decision = None
    for piece in ("Asha's phone is.", "Unreachable right now.", "I will pass on.", "What you said to her?"):
        await brain.process_frame(transcript(piece, language="en-IN"), DOWN)
    await settle_turn()
    await asyncio.sleep(0.3)
    if brain._generation is not None:
        await brain._generation
    assert ends(brain) and ends(brain)[0].startswith("automated_line:")
    assert said(brain) == [] and not brain._transfer_requested
    assert [turn.route for turn in brain._recorder.turns] == ["automated_line"]


async def test_a_hold_notice_is_waited_through_in_silence(brain):
    handled, _ = stub_turn_handler(brain)
    notice = "The person you are speaking with has put your call on hold. Please stay on the line."
    await hear(brain, notice)
    await hear(brain, "Please stay on the line.")
    assert handled == [] and said(brain) == [] and ends(brain) == []
    assert brain._recorder.event_kinds().count("network_hold_announcement") == 2
    assert automated_line.hold_in_progress(brain)
    # No "can you hear me?" into the hold: the silence ladder stands down.
    await brain._on_silence_timeout()
    assert said(brain) == [] and brain._silence_prompts == 0


async def test_the_person_coming_back_resumes_the_call(brain):
    handled, _ = stub_turn_handler(brain)
    await hear(brain, "The person you are speaking with has put your call on hold.")
    task = brain._automated_hold_task
    assert task is not None
    await hear(brain, "haan boliye, main aa gaya", language="hi-IN")
    await settle()
    assert handled == ["haan boliye, main aa gaya"]
    assert not automated_line.hold_in_progress(brain)
    assert brain._automated_hold_task is None and (task.cancelled() or task.done())
    assert ends(brain) == []


async def test_a_hold_that_outlasts_its_limit_ends_the_call(brain):
    brain._automated_line_policy = AutomatedLinePolicy(hold_max_seconds=0.15)
    handled, _ = stub_turn_handler(brain)
    await hear(brain, "The person you are speaking with has put your call on hold.")
    await asyncio.sleep(0.4)
    assert ends(brain) == ["automated_line:hold"]
    assert brain._recorder.disposition == "on_hold"
    assert "automated_hold_timeout" in brain._recorder.event_kinds()
    assert handled == [] and said(brain) == []


@pytest.mark.parametrize("text", ["ek minute hold kijiye", "please hold on", "stay on the line please"])
async def test_a_person_asking_to_wait_is_still_a_caller_turn(brain, text):
    handled, _ = stub_turn_handler(brain)
    await hear(brain, text, language="hi-IN")
    assert handled == [text] and ends(brain) == []
    assert not automated_line.hold_in_progress(brain)


async def test_no_hold_task_survives_the_call():
    brain = make_brain(language="en-IN", languages=("en-IN",))
    stub_turn_handler(brain)
    await hear(brain, "The person you are speaking with has put your call on hold.")
    task = brain._automated_hold_task
    assert task is not None and not task.done()
    await brain.cleanup()
    await settle()
    assert task.cancelled() and brain._automated_hold_task is None


async def test_detection_can_be_switched_off():
    brain = make_brain(language="en-IN", languages=("en-IN",))
    brain._automated_line = None
    try:
        handled, _ = stub_turn_handler(brain)
        await hear(brain, "The person you're trying to reach is not available.")
        for _ in range(100):
            if handled:
                break
            await asyncio.sleep(0.02)
        assert handled == ["The person you're trying to reach is not available."]
        assert ends(brain) == []
    finally:
        await cleanup(brain)


# ── a person on the line is never taken for a machine ───────────────────────


@pytest.mark.parametrize("text", LIVE[:6])
async def test_a_live_caller_is_answered_not_disconnected(brain, text):
    handled, _ = stub_turn_handler(brain)
    await hear(brain, text)
    for _ in range(150):
        if handled:
            break
        await asyncio.sleep(0.02)
    assert ends(brain) == [] and handled == [text]
    assert "automated_line" not in (getattr(brain._recorder, "call_state", None) or {})


@pytest.mark.parametrize("text", [
    "Hi, if you record your name and reason for calling, I'll see if this person is available.",
    "The person you're calling is using a screening service.",
    "Your call has been forwarded to an automated voice messaging system.",
    "The number you have dialed is currently switched off.",
])
async def test_a_real_notice_still_ends_the_call(brain, text):
    handled, _ = stub_turn_handler(brain)
    await hear(brain, text)
    assert handled == [] and len(ends(brain)) == 1


async def test_two_hints_from_an_assistant_end_the_call_between_them(brain):
    handled, _ = stub_turn_handler(brain)
    await hear(brain, "Their phone is unreachable right now.")
    await settle()
    assert ends(brain) == []                       # alone it is answered like speech
    await hear(brain, "I will pass on what you said to her.")
    assert ends(brain) == ["automated_line:call_screening"]


# ── a request not to be called again ────────────────────────────────────────

OPT_OUTS = [
    "Do not call me again, I'll pass on your message.",
    "Please don't call me again, his phone is switched off.",
    "mujhe dobara call mat karna, I'll let them know you called",
    "मुझे दोबारा कॉल मत करना",
]


@pytest.mark.parametrize("text", OPT_OUTS)
async def test_an_opt_out_is_recorded_whatever_else_the_sentence_holds(brain, text):
    from shared.orchestration.router import detect_do_not_call

    assert detect_do_not_call(text)
    await hear(brain, text, language="hi-IN")
    assert brain._dnc and brain._recorder.disposition == "do_not_call"
    assert brain._recorder.call_state["last_disposition"] == "do_not_call"
    assert "automated_line" not in brain._recorder.call_state
    assert not any(reason.startswith("automated_line") for reason in ends(brain))


@pytest.mark.parametrize("text", [
    "मला पुन्हा कॉल करू नका",              # Marathi
    "என்னை மீண்டும் அழைக்க வேண்டாம்",       # Tamil
    "నాకు మళ్ళీ కాల్ చేయవద్దు",              # Telugu
    "ನನಗೆ ಮತ್ತೆ ಕರೆ ಮಾಡಬೇಡಿ",              # Kannada
    "আমাকে আর ফোন করবেন না",              # Bengali
    "મને ફરી ફોન ના કરશો",                  # Gujarati
    "എന്നെ വീണ്ടും വിളിക്കരുത്",               # Malayalam
    "ਮੈਨੂੰ ਦੁਬਾਰਾ ਕਾਲ ਨਾ ਕਰੋ",               # Punjabi
])
async def test_an_opt_out_in_a_regional_language_reaches_the_turn(text):
    """These are decided by the model, not by a word list: what matters here
    is that the machine filter passes them on, however often they are said."""
    brain = make_brain(language="hi-IN", languages=("hi-IN", "en-IN"))
    try:
        for _ in range(4):
            assert not await automated_line.on_segment(brain, text)
        assert ends(brain) == [] and not automated_line.hold_in_progress(brain)
    finally:
        await cleanup(brain)


async def test_an_opt_out_from_a_background_voice_is_still_held(brain):
    """The caller gate keeps its say: the machine filter only passes the
    sentence on, it does not record the request itself."""
    from unittest.mock import AsyncMock

    brain._apply_caller_level = AsyncMock(return_value="held")
    await hear(brain, OPT_OUTS[0])
    assert not brain._dnc and ends(brain) == []
    assert brain._recorder.turns == []


async def test_a_recording_that_holds_opt_out_words_is_not_an_opt_out(brain):
    await hear(brain, "You have reached the voicemail of the sales desk. Do not call me again about "
                      "offers. Please leave your message after the beep.")
    assert not brain._dnc
    assert ends(brain) == ["automated_line:voicemail"]
    assert brain._recorder.disposition == "voicemail"


@pytest.mark.parametrize("text", [
    "he said do not call me again and put the phone down",
    "the last agent told my wife never to call her again",
])
async def test_a_quoted_or_unrelated_sentence_is_not_an_opt_out(brain, text):
    handled, _ = stub_turn_handler(brain)
    await hear(brain, text)
    await settle()
    assert not brain._dnc and ends(brain) == []


async def test_an_opt_out_already_recorded_survives_a_machine_afterwards(brain):
    brain._dnc = True
    brain._recorder.disposition = "do_not_call"
    brain._recorder.call_state = {"last_disposition": "do_not_call"}
    await automated_line.close(brain, VOICEMAIL, "Please record your message.", None, source="segment")
    assert brain._recorder.disposition == "do_not_call"
    assert brain._recorder.call_state["last_disposition"] == "do_not_call"
    assert brain._recorder.call_state["automated_line"] == VOICEMAIL
    assert ends(brain) == ["automated_line:voicemail"]


# ── a person repeating themselves ───────────────────────────────────────────


async def test_a_repeated_request_with_talk_in_between_is_never_a_hold(brain):
    handled, _ = stub_turn_handler(brain)
    for text in [REQUEST, "Yes", REQUEST, "Hello", REQUEST, PLAIN, "ok", PLAIN, "hello", PLAIN]:
        assert not await automated_line.on_segment(brain, text)
    assert brain._automated_hold_task is None and not automated_line.hold_in_progress(brain)
    assert "network_hold_announcement" not in brain._recorder.event_kinds()


async def test_a_recording_on_a_loop_is_waited_through(brain):
    line = "thank you for calling the front desk all our lines are busy"
    assert [await automated_line.on_segment(brain, line) for _ in range(3)] == [False, False, True]
    assert automated_line.hold_in_progress(brain) and brain._automated_hold_task is not None


# ── a notice in the middle of a conversation ────────────────────────────────
#
# The detector that existed before 2026-12-23 read a machine only at the
# opening of a call (golden cases machine_after_verified_identity,
# machine_in_active_workflow, machine_after_workflow). The first version of
# this module ended any call on one such sentence, also after a person had
# confirmed who they are. A wrong ending costs a conversation; answering a
# recording once more costs seconds.

NOTICE = "Please leave a message after the beep."
ANOTHER = "The person you are calling is not available. Please record your message after the tone."


async def _wait_for(handled, count=1):
    for _ in range(150):
        if len(handled) >= count:
            return
        await asyncio.sleep(0.02)


@pytest.mark.parametrize("said", [
    "I want to book a room for tomorrow.", "मुझे कमरा बुक करना है", "Who is this? Why are you calling me?",
    "haan main hi bol raha hoon", "Call me tomorrow evening, I am in a meeting.",
])
async def test_one_notice_does_not_end_a_call_a_person_is_on(brain, said):
    handled, _ = stub_turn_handler(brain)
    await hear(brain, said)
    await _wait_for(handled)
    await hear(brain, NOTICE)
    await _wait_for(handled, 2)
    assert ends(brain) == [] and handled == [said, NOTICE]      # answered as speech
    spared = [data for name, data in brain._recorder.events if name == "automated_line_spared"]
    assert spared and spared[0]["notice"] == VOICEMAIL and spared[0]["reason"] == "person_on_call"
    assert "automated_line" not in (getattr(brain._recorder, "call_state", None) or {})


async def test_a_second_notice_ends_it(brain):
    handled, _ = stub_turn_handler(brain)
    await hear(brain, "I want to book a room for tomorrow.")
    await _wait_for(handled)
    await hear(brain, NOTICE)
    await _wait_for(handled, 2)
    assert ends(brain) == []
    await hear(brain, ANOTHER)
    assert ends(brain) == ["automated_line:voicemail"]
    assert brain._recorder.disposition == "voicemail"


async def test_a_confirmed_identity_is_a_person_on_the_call(brain):
    handled, _ = stub_turn_handler(brain)
    brain._identity.confirmed = True
    await hear(brain, NOTICE)
    await _wait_for(handled)
    assert ends(brain) == [] and handled == [NOTICE]


@pytest.mark.parametrize("opening", [
    "Hello.", "हाँ जी।", "Hi.", "No, thank you.",                       # what a machine's first sounds are read as
    "Hi. I am an AI assistant.", "I'm an AI assistant.",              # an assistant saying what it is
    "Please tell me your name and reason for calling.",               # a question an assistant asks too
    "This call is being recorded for the person you are trying to reach.",
])
async def test_what_a_machine_says_first_does_not_make_it_a_person(brain, opening):
    handled, _ = stub_turn_handler(brain)
    await hear(brain, opening)
    await settle()
    await hear(brain, NOTICE)
    assert len(ends(brain)) == 1, brain._recorder.events
    assert not brain._automated_line.person_established


def test_an_assistant_describing_itself_is_not_a_person_speaking():
    for text in ("Hi, I am an AI assistant.", "I'm a virtual assistant for the person you are calling.",
                 "I am recording this call for him.", "This is a call screening service, tell me your name."):
        assert not person_speaking(text), text
    for text in ("I am his assistant, tell me.", "I'm her brother.", "Tell me, who is this?"):
        assert person_speaking(text), text


def test_a_person_is_established_only_by_words_an_assistant_does_not_say():
    tracker = AutomatedLineTracker()
    tracker.observe("Can you please state your name and reason for calling?")
    assert tracker.person_heard and not tracker.person_established      # a hint too: not proof of a person
    tracker.observe("I want to book a room for tomorrow.")
    assert tracker.person_established
    assert tracker.observe(NOTICE) == VOICEMAIL and tracker.ending_notices() == 1
    assert tracker.observe(ANOTHER) == VOICEMAIL and tracker.ending_notices() == 2


async def test_a_turn_and_its_segment_are_one_notice_not_two(brain):
    """The same words reach the tracker as a segment and again as the turn
    they make: that is one notice, and a person on the call keeps the call."""
    handled, _ = stub_turn_handler(brain)
    await hear(brain, "I want to book a room for tomorrow.")
    await _wait_for(handled)
    await hear(brain, NOTICE)
    await _wait_for(handled, 2)
    assert brain._automated_line.ending_notices() == 1 and ends(brain) == []
