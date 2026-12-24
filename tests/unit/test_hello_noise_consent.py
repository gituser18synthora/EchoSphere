"""A lone hello, the guard against other voices, and answers before the question.

Production, 2026-12-24, two calls of one dialer run:

- A bot opened with "Hello, this is X calling." The caller said hello, heard
  the fixed word "Alright.", said hello again, and heard the reason for the
  call ten seconds into the call. They hung up half a second later.
- A second call was transferred to an advisor on "Hello? Theek hai doctor.
  Hello.": two loud hellos of the caller and, between them, three quiet words
  picked up 1.5 s into a ten-second line whose question had not been asked.
  The caller hung up during the transfer.
"""

import asyncio
import time

import numpy as np
import pytest
from pipecat.frames.frames import (
    BotStartedSpeakingFrame, BotStoppedSpeakingFrame, UserStartedSpeakingFrame,
)

from shared.orchestration.phrases import canned
from shared.orchestration.router import RouteKind, TurnRouter
from shared.turn_detection import TURN_DETECTION_DEFAULTS, TURN_DETECTION_RECOMMENDED
from tests.unit.test_brain_workflow_routing import make_brain as make_workflow_brain
from tests.unit.test_latency_filler import (
    DOWN, RATE, _AcknowledgementCueStub, _ShortLibrary, filler_audio, make_filler, tts_audio, wait,
)
from tests.unit.test_listening_word_during_reply_preparation import (
    WAIT, _final, events, preparing, recheck,
)
from tests.unit.test_midday_call_review_runtime import _cut, _events, _said
from tests.unit.test_pickup_greeting_recovery import INTRO, cut, greet, hello_turn, spoken
from tests.unit.test_workflow_closing import cleanup
from tests.unit.test_workflow_identity_coherence import QUESTION, brain_with_engine, engine  # noqa: F401
from voice_runtime import answer_evidence, hello_turns
from voice_runtime.caller_level import LABEL_BACKGROUND, LABEL_UNKNOWN, CallerLevelBaseline
from voice_runtime.frames import GreetingPlayedFrame, ReplyTTSInterruptedFrame

HELLOS = ["hello", "Hello!", "हेलो।", "हैलो?", "hello ji", "hello hello"]


async def heard_greeting(brain):
    marker = await greet(brain)
    await brain.process_frame(BotStartedSpeakingFrame(), DOWN)
    await brain.process_frame(BotStoppedSpeakingFrame(), DOWN)
    await brain.process_frame(GreetingPlayedFrame(marker=marker), DOWN)
    assert brain._opening_greeting["heard"]
    await brain.process_frame(UserStartedSpeakingFrame(), DOWN)


# ── 1. the first hello after a greeting that asks nothing ────────────────


@pytest.mark.parametrize("text", HELLOS)
async def test_hello_after_a_statement_greeting_starts_the_flow_without_the_model(engine, text):
    instance, _ = engine
    brain, llm = brain_with_engine(instance)
    brain._config.greeting = INTRO
    try:
        await heard_greeting(brain)
        await hello_turn(brain, text)
        assert spoken(brain) == [INTRO, QUESTION]                 # the flow's own first line
        assert canned("ack", "hi-IN") not in spoken(brain)
        assert llm.calls == []                                     # no decision request
        assert brain._workflow_ever_routed
        assert not brain._identity.confirmed                       # a hello is not a yes
        assert "identity_answer" not in brain._recorder.workflow_slots
        assert not _events(brain, "pickup_hello_answered")
        assert _events(brain, "deterministic_fast_path") == [{"rule": hello_turns.FAST_PATH}]
        user, = [turn for turn in brain._recorder.turns if turn.role == "user"]
        assert (user.text, user.route) == (text, "workflow")
    finally:
        await cleanup(brain)


async def test_hello_while_the_greeting_is_still_playing_changes_nothing(engine):
    instance, _ = engine
    brain, llm = brain_with_engine(instance)
    brain._config.greeting = INTRO
    try:
        await greet(brain)
        await brain.process_frame(BotStartedSpeakingFrame(), DOWN)
        await hello_turn(brain)
        assert spoken(brain) == [INTRO]
        assert llm.calls == [] and not brain._workflow_ever_routed
        assert not brain._router.hello_enters
        assert not _events(brain, "deterministic_fast_path")
    finally:
        await cleanup(brain)


async def test_statement_greeting_cut_in_its_first_moment_is_said_again_once(engine):
    instance, _ = engine
    brain, llm = brain_with_engine(instance)
    brain._config.greeting = INTRO
    try:
        await greet(brain)
        await cut(brain, played=0.3)
        await hello_turn(brain)
        assert spoken(brain) == [INTRO, INTRO]
        assert not brain._workflow_ever_routed
        # The caller says hello over the repeat as well: the call goes on.
        await cut(brain, played=0.3)
        await hello_turn(brain)
        assert spoken(brain) == [INTRO, INTRO, QUESTION]
        assert llm.calls == [] and not brain._identity.confirmed
    finally:
        await cleanup(brain)


async def test_greeting_that_ends_in_a_question_keeps_asking_it(engine):
    instance, _ = engine
    brain, llm = brain_with_engine(instance)
    brain._config.greeting = f"{INTRO} {QUESTION}"
    try:
        await heard_greeting(brain)
        await hello_turn(brain)
        assert spoken(brain) == [f"{INTRO} {QUESTION}", QUESTION]
        assert not brain._workflow_ever_routed and llm.calls == []
        assert not brain._router.hello_enters
    finally:
        await cleanup(brain)


def test_hello_is_a_route_into_the_flow_only_after_the_runtime_says_so():
    intents = [{"name": "go_ahead", "samples": ["haan", "yes"], "route": "workflow:wf_a",
                "confidence_threshold": 0.6}]
    router = TurnRouter(intents=intents, workflows=["wf_a"])
    assert router.decide("hello").reason != "hello_entry_workflow"
    router.hello_enters = True
    decision = router.decide("hello")
    assert (decision.kind, decision.action, decision.reason, decision.signal) == (
        RouteKind.WORKFLOW, "wf_a", "hello_entry_workflow", None)
    # Not once a flow has run on the call, and never for a sentence.
    assert router.decide("hello", allow_affirm_entry=False).reason != "hello_entry_workflow"
    sentence = router.decide("Hello, mujhe doctor se baat karni hai")
    assert sentence.reason != "hello_entry_workflow"


# ── 2. hello again while the reply is on its way ─────────────────────────


class _Filler:
    def __init__(self, ready=True):
        self.ready, self.played, self.prepared = ready, [], []

    def prepare_contact_ack(self, **kwargs):
        self.prepared.append(kwargs)

    async def play_contact_ack(self, **kwargs):
        if self.ready:
            self.played.append(kwargs)
        return self.ready

    async def arm(self, **kwargs):
        return None

    async def cancel(self, reason="cancelled"):
        return None


@pytest.mark.parametrize(("gender", "line"), [
    ("male", "हेलो, हाँ जी, मैं सुन रहा हूँ।"), ("female", "हेलो, हाँ जी, मैं सुन रही हूँ।"),
])
async def test_second_hello_while_the_reply_is_prepared_is_acknowledged_once(gender, line):
    async with preparing("हेलो") as call:
        brain = call.brain
        brain._latency_filler = filler = _Filler()
        brain._config.tts = {"provider": "sarvam", "voice": "x", "voice_gender": gender}
        await _final(brain, "हेलो")
        await recheck(brain)
        assert [played["text"] for played in filler.played] == [line]
        assert brain._pending_segments == [] and call.dispatched.empty()
        assert brain._generation is call.generation and not call.generation.done()
        event, = events(brain, "hello_while_waiting")
        assert event["acknowledged"] is True and event["line"] == line
        # A third hello a moment later: no second acknowledgement, no new turn.
        await _final(brain, "हेलो")
        await recheck(brain)
        assert len(filler.played) == 1 and call.dispatched.empty()
        assert not events(brain, "generation_cancelled")


async def test_hello_after_words_spoken_under_the_bots_line_joins_the_turn_instead(monkeypatch):
    # LOCAL audio run: "Hello. He doctor." (quiet words under the question)
    # was on its way to a transfer when the caller said "Hello?". Told "I am
    # listening", they were transferred all the same. The hello now joins the
    # turn, which is judged again with it.
    async with preparing("Hello. हे डॉक्टर।") as call:
        brain = call.brain
        brain._latency_filler = filler = _Filler()
        monkeypatch.setattr(answer_evidence, "hello_ends_turn", lambda _brain: True)
        await _final(brain, "हेलो")
        await recheck(brain)
        assert filler.played == [] and not events(brain, "hello_while_waiting")
        assert events(brain, "generation_cancelled")[-1]["reason"] == "late_transcript_merge"
        assert await asyncio.wait_for(call.dispatched.get(), 2) == "Hello. हे डॉक्टर। हेलो"


async def test_only_words_under_a_question_make_a_later_hello_end_the_turn(offer_call):
    brain = offer_call
    brain._pending_segments = ["Hello."]
    assert answer_evidence.hello_ends_turn(brain) is False          # nothing was said under the line
    spoke_under_the_line(brain, "हे डॉक्टर।", 6.0, line_playing_for=6.84)
    cut_at(brain, 6.84)
    dispatched(brain)                                               # "Hello. He doctor." is on its way
    assert brain._unheard_reply is None
    brain._pending_newest_spoken_at = time.monotonic()
    answer_evidence.segment_spoken(brain, "Hello.")
    assert answer_evidence.hello_ends_turn(brain) is True
    brain._pending_segments = ["हाँ जी"]
    assert answer_evidence.hello_ends_turn(brain) is False          # only a hello does this


@pytest.mark.parametrize("language", ["en-IN", "ta-IN", "te-IN", "mr-IN", "gu-IN", "bn-IN", "kn-IN", "ml-IN", "pa-IN"])
def test_the_line_exists_in_every_language_of_the_platform(language):
    line = canned("hello_listening", language)
    assert line and line != canned("hello_listening", "hi-IN")


async def test_a_clip_that_is_not_ready_leaves_the_old_waiting_behaviour():
    async with preparing("हेलो") as call:
        brain = call.brain
        brain._latency_filler = _Filler(ready=False)
        await _final(brain, "हेलो")
        await recheck(brain)
        assert brain._pending_segments == ["हेलो"] and brain._finalize_pending()
        assert events(brain, WAIT) == [{"text": "हेलो"}]
        assert events(brain, "hello_while_waiting")[0]["acknowledged"] is False


@pytest.mark.parametrize(("first", "word"), [("नीली चादर तह करो", "जी"), ("बिलकुल", "हाँ")])
async def test_other_listening_words_are_not_acknowledged(first, word):
    async with preparing(first) as call:
        brain = call.brain
        brain._latency_filler = filler = _Filler()
        await _final(brain, word)
        await recheck(brain)
        assert filler.played == [] and brain._pending_segments == [word]


async def test_no_acknowledgement_once_the_reply_is_on_its_way_to_the_speaker():
    async with preparing("हेलो") as call:
        brain = call.brain
        brain._latency_filler = filler = _Filler()
        brain._turn_reply_queued = True
        await _final(brain, "हेलो")
        await recheck(brain)
        assert filler.played == [] and not events(brain, "hello_while_waiting")


class _ContactCues(_AcknowledgementCueStub):
    def contact_clip(self, engine, language, text, sample_rate):
        self.ack_requests.append((engine, language, text, sample_rate))
        if not self.ready:
            return b""
        return np.full(int(sample_rate * self.clip_ms / 1000), 9000, dtype="<i2").tobytes()


def contact_filler(*, ready=True, clip_ms=300):
    return make_filler(delay_ms=5000, library=_ShortLibrary(clip_ms=600),
                       cue_library=_ContactCues(ready=ready, clip_ms=clip_ms))


async def test_the_reply_waits_for_the_end_of_the_line_and_follows_it():
    filler = contact_filler()
    assert await filler.play_contact_ack(turn_id=4, gender="female", text="Hello, yes.")
    await wait(.05)
    reply = tts_audio()
    started = time.monotonic()
    await asyncio.wait_for(filler.process_frame(reply, DOWN), 2)
    assert time.monotonic() - started > .3                       # the rest of the line, then the gap
    pcm = b"".join(frame.audio for frame in filler_audio(filler))
    word = int(RATE * .3)
    assert np.all(np.frombuffer(pcm[:word * 2], dtype="<i2") == 9000)   # the whole line, uncut
    assert filler.pushed[-1][0] is reply
    assert filler._recorder.data("contact_ack_played") and filler._recorder.data("contact_ack_completed")
    assert not filler._recorder.data("latency_filler_cut")


async def test_caller_speech_cuts_the_line_like_any_other_sound():
    filler = contact_filler(clip_ms=600)
    assert await filler.play_contact_ack(turn_id=4, gender="male", text="Hello, yes.")
    await wait(.1)
    await filler.process_frame(UserStartedSpeakingFrame(), DOWN)
    sent = len(filler_audio(filler))
    await wait(.2)
    assert len(filler_audio(filler)) == sent
    assert filler._recorder.data("latency_filler_cut")[0]["reason"] == "caller_speech"
    assert not filler._recorder.data("contact_ack_completed")


async def test_a_breath_gives_way_to_the_line():
    filler = make_filler(delay_ms=20, library=_ShortLibrary(clip_ms=600), cue_library=_ContactCues(clip_ms=200))
    await filler.arm(turn_id=2, gender="female")
    await wait(.1)
    assert filler._armed.playing_since is not None and filler._armed.rung_kind == "breath"
    assert await filler.play_contact_ack(turn_id=2, gender="female", text="Hello, yes.")
    await wait(.5)
    assert filler._recorder.data("latency_filler_cut")[0]["reason"] == "contact_ack"
    assert filler._recorder.data("contact_ack_completed")
    await filler.cancel("test_complete")


async def test_nothing_is_played_when_the_clip_is_missing_or_the_reply_has_arrived():
    missing = contact_filler(ready=False)
    assert not await missing.play_contact_ack(turn_id=1, gender="male", text="Hello, yes.")
    arrived = contact_filler()
    await arrived.arm(turn_id=1, gender="male")
    arrived._notice_reply_audio()
    assert not await arrived.play_contact_ack(turn_id=1, gender="male", text="Hello, yes.")
    speaking = contact_filler()
    await speaking.process_frame(BotStartedSpeakingFrame(), DOWN)
    assert not await speaking.play_contact_ack(turn_id=1, gender="male", text="Hello, yes.")
    for filler in (missing, arrived, speaking):
        assert not filler_audio(filler)
        await filler.cancel("test_complete")


# ── 3. an answer before the question was asked ───────────────────────────

OFFER = ("Pichli baar jab aapne is baare mein humse baat ki thi, tab aap shehar se bahar the, "
         "kya ab aap hamare advisor se baat karna chahenge?")
TRANSFER = "Theek hai, main aapki call advisor ko transfer kar rahi hoon."
DECLINED = "Koi baat nahi, dhanyavaad."
OFFER_FLOW = {
    "id": "wf_offer", "version": 1,
    "nodes": [
        {"id": "start", "kind": "start"},
        {"id": "n_offer", "kind": "intent", "config": {"prompt": OFFER, "responseMode": "fixed"}},
        {"id": "n_transfer", "kind": "end", "config": {"text": TRANSFER}},
        {"id": "n_declined", "kind": "end", "config": {"text": DECLINED}},
    ],
    "edges": [
        {"from": "start", "to": "n_offer"},
        {"from": "n_offer", "to": "n_transfer", "label": "yes/haan/हाँ/ठीक है/advisor/doctor/डॉक्टर"},
        {"from": "n_offer", "to": "n_declined", "label": "no/nahi/नहीं/नहीं चाहिए"},
    ],
}


@pytest.fixture
async def offer_call(monkeypatch):
    from langgraph.checkpoint.memory import MemorySaver
    import shared.orchestration.workflow_engine as module

    monkeypatch.setattr(module, "load_workflow_definition", lambda *args: OFFER_FLOW)
    instance = module.WorkflowEngine()

    async def memory():
        if instance._checkpointer is None:
            instance._checkpointer = MemorySaver()
        return instance._checkpointer

    monkeypatch.setattr(instance, "_get_checkpointer", memory)
    brain = make_workflow_brain(workflow_engine=instance)
    brain._unheard_reply_guard = True
    brain._active_workflow = "wf_offer"
    await brain._handle_turn("hello")
    assert _said(brain) == [OFFER] and brain._reply_nodes == ["n_offer"]
    yield brain
    await brain.cleanup()


def cut_at(brain, played_s, *, delivered_s=0.0):
    """The caller's speech stops the one-sentence offer ``played_s`` into it."""
    marker = brain._reply_marker
    if brain._reply_audio_started_at is None:
        _cut(brain, played_s)
    else:                                     # the line is already playing: cut it where it is
        brain._bot_speaking = True
        brain._on_reply_interrupted()
        brain._bot_speaking = False
    brain._on_reply_tts_interrupted(ReplyTTSInterruptedFrame(
        marker=marker, sentences=[(len(OFFER), delivered_s)], texts=[OFFER]))


@pytest.mark.parametrize(("text", "starts"), [
    (OFFER, True),
    ("Sir, kya aapka order deliver ho gaya?", True),
    ("Kya aap abhi baat kar sakte hain?", True),
    ("Aapka order kal deliver ho jayega.", False),
    ("", False),
])
def test_only_a_sentence_that_asks_has_a_question_start(text, starts):
    assert (answer_evidence.question_starts_at(text) is not None) is starts


def test_the_question_of_a_long_line_starts_at_its_last_clause():
    at = answer_evidence.question_starts_at(OFFER)
    whole = len(OFFER) / 20
    assert 0.5 * whole < at < 0.75 * whole
    # A synthesis that reports a longer line moves the start with it, never earlier.
    assert answer_evidence.question_starts_at(OFFER, delivered_s=2 * whole) == pytest.approx(2 * at)
    # No clause of its own: half of the question.
    plain = "Kya aap abhi baat kar sakte hain?"
    assert answer_evidence.question_starts_at(plain) == pytest.approx(len(plain) / 40)


async def test_production_call_three_quiet_words_before_the_question_do_not_transfer(offer_call):
    brain = offer_call
    cut_at(brain, 2.24)
    record = brain._unheard_reply
    assert record["reason"] == "question_not_started" and record["text"] == OFFER
    measured = _events(brain, "reply_cut_measured")[-1]
    assert measured["question_heard"] is False and measured["question_at_s"] > 4

    await brain._handle_turn("हेलो? ठीक है डॉक्टर। हलो।")
    assert _said(brain) == [OFFER, OFFER]                          # asked again, not transferred
    assert TRANSFER not in _said(brain) and brain._active_workflow == "wf_offer"
    event = _events(brain, "unheard_reply_not_answered")[-1]
    assert (event["nodes"], event["reason"]) == (["n_offer"], "question_not_started")

    # Heard to the end this time: the same words are now an answer.
    brain._reply_heard = True
    await brain._handle_turn("ठीक है")
    assert _said(brain)[-1] == TRANSFER


@pytest.mark.parametrize("text", [
    "हेलो", "hello hello", "हाँ", "ठीक है", "ok doctor", "हाँ, करवा।", "जी हाँ बोलिए",
    "हेलो? ठीक है डॉक्टर। हलो।",
])
async def test_reactions_before_the_question_never_answer_it(offer_call, text):
    brain = offer_call
    cut_at(brain, 2.5)
    await brain._handle_turn(text)
    assert _said(brain) == [OFFER, OFFER]
    assert TRANSFER not in _said(brain) and DECLINED not in _said(brain)


@pytest.mark.parametrize("text", [
    "हाँ advisor से बात करा दीजिए", "haan doctor se baat karni hai mujhe",
])
async def test_a_caller_who_says_what_they_want_is_not_made_to_wait(offer_call, text):
    brain = offer_call
    cut_at(brain, 2.5)
    await brain._handle_turn(text)
    assert _said(brain)[-1] == TRANSFER
    assert not _events(brain, "unheard_reply_not_answered")


async def test_an_answer_after_the_question_has_started_is_an_answer(offer_call):
    brain = offer_call
    cut_at(brain, len(OFFER) / 20 * 0.9)
    assert brain._unheard_reply is None
    assert _events(brain, "reply_cut_measured")[-1]["question_heard"] is True
    await brain._handle_turn("ठीक है")
    assert _said(brain)[-1] == TRANSFER


async def test_the_question_is_asked_again_once_so_the_call_cannot_loop(offer_call):
    brain = offer_call
    cut_at(brain, 2.5)
    await brain._handle_turn("ठीक है")
    assert _said(brain) == [OFFER, OFFER]
    cut_at(brain, 2.5)
    await brain._handle_turn("ठीक है")
    assert _said(brain)[-1] == TRANSFER


def spoke_under_the_line(brain, text, at_s, *, line_playing_for=9.0):
    """The caller's words, spoken ``at_s`` seconds into the line being played."""
    if brain._reply_audio_started_at is None:
        brain._reply_audio_started_at = time.monotonic() - line_playing_for
    brain._pending_newest_spoken_at = brain._reply_audio_started_at + at_s
    answer_evidence.segment_spoken(brain, text)


def dispatched(brain):
    """The caller's turn is dispatched, as ``_consume_pending_turn`` does it."""
    answer_evidence.spoken_before_question(brain)
    brain._begin_reply_tracking()


async def test_what_counts_is_when_the_words_were_spoken_not_when_the_line_was_cut(offer_call):
    # LOCAL audio run of the production call: the quiet words came 1.3 s into
    # the line and were held under it; the caller's "hello?" cut the line at
    # 5.0 s, after the question had begun. Nobody had answered it.
    brain = offer_call
    spoke_under_the_line(brain, "ठीक है डॉक्टर", 1.3, line_playing_for=5.0)
    spoke_under_the_line(brain, "Hello.", 4.9)
    cut_at(brain, 5.0)
    measured = _events(brain, "reply_cut_measured")[-1]
    assert measured["question_at_s"] < measured["played_s"] and measured["answer_spoken_s"] == pytest.approx(1.3, abs=0.05)
    assert measured["question_heard"] is False
    await brain._handle_turn("Hello. ठीक है डॉक्टर। Hello.")
    assert _said(brain) == [OFFER, OFFER] and TRANSFER not in _said(brain)


async def test_words_held_under_a_line_that_played_to_its_end_are_judged_the_same_way(offer_call):
    brain = offer_call
    brain._reply_heard = True
    spoke_under_the_line(brain, "ठीक है डॉक्टर", 1.3)
    dispatched(brain)
    event = _events(brain, "answer_spoken_before_question")[-1]
    assert event["nodes"] == ["n_offer"] and event["spoken_s"] == pytest.approx(1.3, abs=0.05)
    await brain._handle_turn("ठीक है डॉक्टर")
    assert _said(brain) == [OFFER, OFFER] and TRANSFER not in _said(brain)


@pytest.mark.parametrize(("spoken", "at_s"), [
    (["ठीक है"], 30.0),                    # after the line, the normal case
    (["ठीक है"], 5.5),                     # over the question itself
    (["ठीक है", "हाँ जी"], None),          # early, and again after the question
])
async def test_an_answer_spoken_once_the_question_was_being_asked_is_an_answer(offer_call, spoken, at_s):
    brain = offer_call
    brain._reply_heard = True
    if at_s is None:
        spoke_under_the_line(brain, spoken[0], 1.3)
        spoke_under_the_line(brain, spoken[1], 8.0)
    else:
        spoke_under_the_line(brain, spoken[0], at_s, line_playing_for=max(9.0, at_s + 1))
    dispatched(brain)
    assert brain._unheard_reply is None and not _events(brain, "answer_spoken_before_question")
    await brain._handle_turn(" ".join(spoken))
    assert _said(brain)[-1] == TRANSFER


@pytest.mark.parametrize("cut_line", [True, False])
async def test_words_under_the_question_followed_by_hello_are_not_an_answer(offer_call, cut_line):
    # The same production call with the quiet words landing a few seconds
    # later, while the question itself was being asked (LOCAL audio run).
    brain = offer_call
    brain._reply_heard = not cut_line
    spoke_under_the_line(brain, "Hello.", 0.2, line_playing_for=7.7)
    spoke_under_the_line(brain, "ठीक है डॉक्टर।", 5.6, line_playing_for=7.7)
    spoke_under_the_line(brain, "Hello.", 7.2, line_playing_for=7.7)
    if cut_line:
        cut_at(brain, 7.69)
        assert _events(brain, "reply_cut_measured")[-1]["question_heard"] is True
    dispatched(brain)
    event = _events(brain, "answer_spoken_before_question")[-1]
    assert event["reason"] == "contact_check"
    await brain._handle_turn("Hello. ठीक है डॉक्टर। Hello.")
    assert _said(brain) == [OFFER, OFFER] and TRANSFER not in _said(brain)
    # Asked again and heard out: now the same words answer it.
    brain._reply_heard = True
    await brain._handle_turn("ठीक है")
    assert _said(brain)[-1] == TRANSFER


@pytest.mark.parametrize("cut_line", [True, False])
async def test_the_line_is_judged_as_it_was_spoken_not_as_the_flow_wrote_it(offer_call, cut_line):
    # LOCAL audio run: the flow's own text of the line was "Ji, [contextLine]".
    # It asks nothing, so the question was never found and the call was
    # transferred. The line as spoken comes from speech synthesis.
    from voice_runtime.frames import ReplyTTSCompleteFrame

    brain = offer_call
    brain._reply_text = "Ji, [contextLine]"
    if cut_line:
        spoke_under_the_line(brain, "ठीक है डॉक्टर।", 5.6, line_playing_for=7.7)
        spoke_under_the_line(brain, "Hello.", 7.2)
        cut_at(brain, 7.69)
    else:
        brain._bot_speaking = True
        brain._on_reply_tts_complete(ReplyTTSCompleteFrame(
            marker=brain._reply_marker, sentences=[(len(OFFER), 9.4)], texts=[OFFER]))
        brain._bot_speaking = False
        brain._reply_heard = True
        spoke_under_the_line(brain, "ठीक है डॉक्टर।", 7.0, line_playing_for=9.5)
        spoke_under_the_line(brain, "Hello.", 9.0)
    brain._last_bot_reply = "something said since"
    dispatched(brain)
    assert _events(brain, "answer_spoken_before_question")[-1]["reason"] == "contact_check"
    await brain._handle_turn("ठीक है डॉक्टर। Hello.")
    assert _said(brain) == [OFFER, OFFER] and TRANSFER not in _said(brain)


async def test_a_request_followed_by_hello_is_still_a_request(offer_call):
    brain = offer_call
    brain._reply_heard = True
    spoke_under_the_line(brain, "हाँ advisor से बात करा दीजिए", 5.6, line_playing_for=7.7)
    spoke_under_the_line(brain, "Hello.", 7.2, line_playing_for=7.7)
    dispatched(brain)
    await brain._handle_turn("हाँ advisor से बात करा दीजिए। Hello.")
    assert _said(brain)[-1] == TRANSFER


async def test_a_yes_after_the_line_followed_by_hello_is_a_yes(offer_call):
    brain = offer_call
    brain._reply_heard = True
    spoke_under_the_line(brain, "हाँ ठीक है", 11.0, line_playing_for=13.0)
    spoke_under_the_line(brain, "Hello.", 12.5, line_playing_for=13.0)
    dispatched(brain)
    assert brain._unheard_reply is None
    await brain._handle_turn("हाँ ठीक है। Hello.")
    assert _said(brain)[-1] == TRANSFER


async def test_an_answer_after_the_line_played_out_is_an_answer_whatever_its_estimated_length(offer_call):
    # The estimate of where the question starts comes from the length of the
    # text. A line that plays faster than that (or instantly, in a test) and
    # has ENDED was heard to its end.
    brain = offer_call
    await brain.process_frame(BotStartedSpeakingFrame(), FrameDirection.DOWNSTREAM)
    await brain.process_frame(BotStoppedSpeakingFrame(), FrameDirection.DOWNSTREAM)
    brain._pending_newest_spoken_at = time.monotonic()
    answer_evidence.segment_spoken(brain, "ठीक है")
    answer_evidence.segment_spoken(brain, "Hello.")
    dispatched(brain)
    assert brain._unheard_reply is None and not _events(brain, "answer_spoken_before_question")
    await brain._handle_turn("ठीक है")
    assert _said(brain)[-1] == TRANSFER


async def test_words_spoken_under_an_earlier_line_say_nothing_about_this_one(offer_call):
    brain = offer_call
    brain._reply_heard = True
    spoke_under_the_line(brain, "ठीक है डॉक्टर", 1.3)
    brain._reply_audio_started_at = time.monotonic() - 3.0         # another reply has started since
    spoke_under_the_line(brain, "ठीक है", 8.0, line_playing_for=9.0)
    dispatched(brain)
    assert brain._unheard_reply is None


async def test_a_turn_dispatched_again_with_one_more_word_is_judged_on_all_of_it(offer_call):
    # LOCAL audio run: "Hello. Theek hai doctor." was dispatched, the reply
    # being prepared was cancelled by the caller's next "Hello.", and the
    # merged turn was dispatched again. The first dispatch had used up the
    # evidence, and the second one transferred the call.
    brain = offer_call
    spoke_under_the_line(brain, "Hello.", 0.2, line_playing_for=6.2)
    spoke_under_the_line(brain, "ठीक है डॉक्टर।", 5.42, line_playing_for=6.2)
    cut_at(brain, 6.18)
    dispatched(brain)                                              # first attempt: no hello after it yet
    assert brain._unheard_reply is None
    brain._pending_newest_spoken_at = time.monotonic()             # the caller: "Hello."
    answer_evidence.segment_spoken(brain, "Hello.")
    dispatched(brain)                                              # the merged turn
    assert _events(brain, "answer_spoken_before_question")[-1]["reason"] == "contact_check"
    await brain._handle_turn("Hello. ठीक है डॉक्टर। Hello.")
    assert _said(brain) == [OFFER, OFFER] and TRANSFER not in _said(brain)


@pytest.mark.parametrize(("text", "kept"), [
    ("Hello hello. हो।", "Hello hello."),          # LOCAL audio run: read as a yes, transferred
    ("हेलो। हूँ।", "हेलो।"), ("Hello. Ho.", "Hello."),
    # A yes, a no, a number, a question, or a word long enough to be an answer is the caller's.
    ("हेलो। हाँ।", None), ("Hello. नहीं।", None), ("Hello. कौन?", None), ("Hello. 4.", None),
    ("Hello. दो।", None), ("Hello. Delhi.", None), ("हेलो। पुणे।", None), ("हेलो। करवा।", None),
    ("Hello. ठीक है डॉक्टर। Hello.", None), ("hello", None), ("Hello, mujhe doctor se baat karni hai", None),
    ("करवा।", None),
])
def test_a_sliver_of_a_word_next_to_a_hello_is_still_a_hello(engine, text, kept):
    brain, _ = brain_with_engine(engine)
    assert hello_turns.without_scrap(brain, text) == (kept or text)
    assert bool(events(brain, "hello_stray_word_dropped")) is (kept is not None)


def test_both_protections_are_on_for_every_tenant_that_has_not_chosen():
    for profile in (TURN_DETECTION_DEFAULTS, TURN_DETECTION_RECOMMENDED):
        for transport in ("browser", "telephony"):
            assert profile[transport]["unheard_reply_guard_enabled"] == 1.0
            assert profile[transport]["background_speech_guard"] == 1.0
            # Holding everything said over the bot before the caller is known
            # would also hold a real early interruption: it stays a choice.
            assert profile[transport]["background_start_protection"] == 0.0


# ── 4. the guard against other voices ────────────────────────────────────


def guard():
    return CallerLevelBaseline(margin_db=12.0, bot_audio_allowance_db=12.0, min_segments=3, enforce=True)


def test_before_the_caller_has_spoken_nothing_is_judged():
    verdict = guard().classify(-45.0, during_bot_audio=True)
    assert verdict.label == LABEL_UNKNOWN and not verdict.provisional


def test_one_hello_gives_a_reference_from_the_first_word():
    baseline = guard()
    baseline.observe_quiet(-22.0, 420)
    assert baseline.provisional() == (-22.0, 1)
    assert not baseline.established and baseline.baseline_dbfs is None
    # One sample: 6 dB more is asked for than with two that agree.
    assert baseline.classify(-39.0).label == LABEL_UNKNOWN            # 17 dB below
    far = baseline.classify(-41.0)                                     # 19 dB below
    assert far.label == LABEL_BACKGROUND and far.provisional and far.as_event()["provisional"] is True
    baseline.observe_quiet(-23.0, 500)
    assert baseline.classify(-36.0).label == LABEL_BACKGROUND          # 13.5 dB below two samples


def test_a_soft_spoken_caller_is_measured_against_their_own_voice():
    baseline = guard()
    for level in (-38.0, -37.0, -39.0):
        baseline.observe_quiet(level, 500)
        assert baseline.classify(level).label == LABEL_UNKNOWN
    assert baseline.classify(-40.0).label == LABEL_UNKNOWN
    assert baseline.classify(-44.0, during_bot_audio=True).label == LABEL_UNKNOWN


def test_speech_over_the_bot_keeps_its_wider_allowance():
    baseline = guard()
    baseline.observe_quiet(-22.0, 500)
    baseline.observe_quiet(-21.0, 500)
    # A real interruption measures up to ~15 dB quieter than the same caller.
    assert baseline.classify(-37.0, during_bot_audio=True).label == LABEL_UNKNOWN
    assert baseline.classify(-47.0, during_bot_audio=True).label == LABEL_BACKGROUND


def test_the_loudest_voice_is_the_reference_not_the_first_one():
    baseline = guard()
    baseline.observe_quiet(-40.0, 500)        # a voice in the room is heard first
    baseline.observe_quiet(-21.0, 500)        # then the caller
    baseline.observe_quiet(-22.0, 500)
    assert baseline.provisional() == (-21.5, 2)
    assert baseline.classify(-40.0).label == LABEL_BACKGROUND


def test_a_baseline_learnt_from_a_quiet_voice_gives_way_to_the_louder_one():
    # LOCAL audio run: the flow advanced on a room voice at -37 dBFS, the
    # baseline trusted it, and the caller's -21 dBFS hello measured "+16 dB".
    baseline = guard()
    baseline.rebase(-37.0)
    assert baseline.classify(-38.0).label != LABEL_BACKGROUND
    baseline.observe_quiet(-21.0, 500)
    assert baseline.classify(-38.0).label != LABEL_BACKGROUND         # one sample: 18 dB needed
    baseline.observe_quiet(-22.0, 500)
    verdict = baseline.classify(-38.0)
    assert verdict.label == LABEL_BACKGROUND and verdict.provisional and verdict.baseline_dbfs == -21.5
    # A baseline near the loudest voice is left alone.
    near = guard()
    near.rebase(-26.0)
    near.observe_quiet(-21.0, 500)
    near.observe_quiet(-22.0, 500)
    assert not near.classify(-30.0).provisional


def test_a_burst_too_short_to_measure_is_no_reference():
    baseline = guard()
    baseline.observe_quiet(-10.0, 80)
    baseline.observe_quiet(None, 500)
    assert baseline.provisional() == (None, 0)


def test_a_caller_who_insists_becomes_the_reference():
    baseline = guard()
    baseline.observe_quiet(-12.0, 500)
    baseline.observe_quiet(-13.0, 500)
    assert baseline.classify(-30.0).label == LABEL_BACKGROUND
    baseline.insisted(-30.0)
    assert baseline.provisional() == (-30.0, 1)
    assert baseline.classify(-31.0).label == LABEL_UNKNOWN


def test_the_provisional_reference_never_calls_anything_the_caller_or_trains_the_baseline():
    baseline = guard()
    baseline.observe_quiet(-22.0, 500)
    assert baseline.classify(-22.0).label == LABEL_UNKNOWN
    assert baseline.segments == 0 and not baseline.vouched
    # Once the call has vouched for the caller, the trusted baseline decides.
    baseline.rebase(-30.0)
    verdict = baseline.classify(-33.0)
    assert not verdict.provisional and verdict.baseline_dbfs == -30.0


BOT_LINE = ("जी, Aapne is baare mein enquiry ki thi, kya aap hamare advisor se free consultation "
            "ke liye baat karna chahenge?")


@pytest.mark.parametrize(("heard", "share", "echo"), [
    ("आपने इस बारे में इंक्वायरी की थी", 0.6, True),
    ("एडवाइज़र से फ्री कंसल्टेशन", 1.0, True),                       # three words in a row
    ("इस बारे में इन्क्वारी", 1.0, True),                            # one of four heard wrong
    # The bot's words picked from all over the sentence are a request.
    ("एडवाइज़र से बात करनी है", 1.0, False), ("मुझे फ्री कंसल्टेशन चाहिए", 1.0, False),
    ("क्या आप हमारे एडवाइज़र से फ्री कंसल्टेशन के लिए बात करना चाहेंगे", 1.0, True),
    # Words the bot had not reached yet cannot have come back.
    ("क्या आप हमारे एडवाइज़र से फ्री कंसल्टेशन के लिए बात करना चाहेंगे", 0.3, False),
    ("हाँ जी एडवाइज़र से बात करा दीजिए", 1.0, False),
    ("नहीं मुझे कोई कंसल्टेशन नहीं चाहिए", 1.0, False),
    ("ठीक है", 1.0, False), ("हेलो", 1.0, False), ("हाँ", 1.0, False),
    ("kaun si enquiry ki thi maine", 1.0, False),
])
def test_the_bots_own_sentence_is_recognised_by_its_words(heard, share, echo):
    assert (answer_evidence.echo_share(heard, BOT_LINE, share) >= answer_evidence.ECHO_MIN_SHARE) is echo


# The same, through the brain, on a call that has only just begun.

from pipecat.processors.frame_processor import FrameDirection  # noqa: E402

from tests.unit.test_background_speech_guard import level_events, make_brain as guard_brain, say  # noqa: E402
from tests.unit.test_brain_turn_taking import settle_turn, stub_turn_handler  # noqa: E402

ROOM = "यहां पर ग्रीन कोऑर्डिनेट कर रहे हैं"


async def test_a_voice_in_the_room_is_held_from_the_callers_first_hello_on():
    brain, gate, baseline = guard_brain(margin=12.0, allowance=12.0)
    handled, _ = stub_turn_handler(brain)
    await say(brain, gate, "हेलो", -22.0, segment_ms=450.0)
    await settle_turn()
    assert handled == ["हेलो"] and not baseline.established
    await say(brain, gate, ROOM, -44.0)
    await settle_turn()
    event = level_events(brain)[-1]
    assert (event["action"], event["reason"], event["provisional"]) == ("held", "background_quiet", True)
    assert event["baseline_dbfs"] == -22.0 and event["baseline_trusted"] is False
    assert handled == ["हेलो"]                                   # never became a turn


async def test_a_soft_spoken_caller_is_never_held_by_their_own_level():
    brain, gate, _ = guard_brain(margin=12.0, allowance=12.0)
    handled, _ = stub_turn_handler(brain)
    for text, level in [("हेलो", -39.0), ("हाँ", -41.0), ("जी बताइए", -38.0), ("नहीं", -42.0)]:
        await say(brain, gate, text, level, segment_ms=420.0)
        await settle_turn()
    assert handled == ["हेलो", "हाँ", "जी बताइए", "नहीं"]
    assert [event["action"] for event in level_events(brain)] == ["accepted"] * 4


async def test_a_real_interruption_over_the_bot_is_not_held():
    brain, gate, _ = guard_brain(margin=12.0, allowance=12.0)
    handled, _ = stub_turn_handler(brain)
    await say(brain, gate, "हेलो", -22.0, segment_ms=450.0)
    await settle_turn()
    await brain.process_frame(BotStartedSpeakingFrame(), FrameDirection.DOWNSTREAM)
    await say(brain, gate, "एक मिनट मेरी बात सुनिए", -36.0, during_bot=True)     # 14 dB quieter
    event = level_events(brain)[-1]
    assert event["action"] == "accepted" and event["label"] == "unknown"
    await say(brain, gate, ROOM, -55.0, during_bot=True)                         # 33 dB quieter
    event = level_events(brain)[-1]
    assert (event["action"], event["reason"]) == ("held", "background_during_bot_audio")


@pytest.mark.parametrize("enforce", [True, False])
async def test_the_bots_own_words_heard_back_are_not_the_caller(enforce):
    brain, gate, _ = guard_brain(margin=12.0, allowance=12.0, enforce=enforce)
    handled, _ = stub_turn_handler(brain)
    brain._last_bot_reply = BOT_LINE
    await brain.process_frame(BotStartedSpeakingFrame(), FrameDirection.DOWNSTREAM)
    brain._reply_audio_started_at = time.monotonic() - 6.0
    await say(brain, gate, "आपने इस बारे में इंक्वायरी की थी", -30.0, during_bot=True)
    event = level_events(brain)[-1]
    if enforce:
        assert (event["action"], event["reason"]) == ("held", "bot_echo_text")
        assert brain._pending_segments == []
    else:
        assert (event["action"], event["reason"]) == ("accepted", "bot_echo_text_shadow")
    # The caller's own sentence at the same moment and level is theirs.
    await say(brain, gate, "नहीं मुझे कोई कंसल्टेशन नहीं चाहिए", -30.0, during_bot=True)
    assert level_events(brain)[-1]["action"] == "accepted"


async def test_the_bots_words_at_the_callers_own_level_are_the_caller_repeating_them():
    brain, gate, _ = guard_brain(margin=12.0, allowance=12.0)
    stub_turn_handler(brain)
    await say(brain, gate, "हेलो", -22.0, segment_ms=450.0)
    await settle_turn()
    brain._last_bot_reply = BOT_LINE
    await brain.process_frame(BotStartedSpeakingFrame(), FrameDirection.DOWNSTREAM)
    brain._reply_audio_started_at = time.monotonic() - 9.0
    await say(brain, gate, "फ्री कंसल्टेशन के लिए", -24.0, during_bot=True)
    assert level_events(brain)[-1]["action"] == "accepted"
    await say(brain, gate, "एडवाइज़र से फ्री कंसल्टेशन", -36.0, during_bot=True)
    assert (level_events(brain)[-1]["action"], level_events(brain)[-1]["reason"]) == ("held", "bot_echo_text")
