"""A transfer leaves only while the decision behind it stands, after its
announcement has played out, and never because the caller spoke.

Found on the production calls of 2026-12-25 (1,434 transfer requests of one
lead bot): 414 of them left at the very moment the caller spoke again, before
the announcement had finished. In 109 of those the turn that decided the
transfer had already been rewound or replaced; the other 305 were a caller
talking over the announcement, whose words nobody read. The transfer control
was queued once and sent by whichever came first: the bot falling quiet, any
caller speech start, or the end of the call.

The rules here are those of ``voice_runtime.transfer_lifecycle``. They are
platform rules: every case below runs on a neutral flow and on the
router-level handoff that needs no flow at all.
"""

import asyncio
from unittest.mock import AsyncMock

import pytest
from pipecat.frames.frames import (
    BotStartedSpeakingFrame, BotStoppedSpeakingFrame, EndWorkerFrame, InterruptionFrame, TextFrame,
    UserStartedSpeakingFrame, UserStoppedSpeakingFrame, VADUserStartedSpeakingFrame,
)
from pipecat.processors.frame_processor import FrameDirection

from shared.orchestration.decision_schema import ConversationDecision
from shared.orchestration.phrases import canned
from shared.orchestration.router import RouteDecision, RouteKind
from tests.closing_playback import finish_transfer_announcement, transfer_fences
from tests.unit.test_brain_workflow_routing import _LLMStub, make_brain, transcript
from voice_runtime import transfer_lifecycle
from voice_runtime.frames import WorkflowClosingPlayedFrame

UP, DOWN = FrameDirection.UPSTREAM, FrameDirection.DOWNSTREAM
FLOW = "desk_flow"
OFFER = "Shall I connect you to the desk?"
ANNOUNCEMENT = "Connecting you to the desk now, please stay on the line."
GOODBYE = "No problem. Thank you, goodbye."
CONFIRM = canned("transfer_confirm", "hi-IN")


def step(reply, status="collecting", **extra):
    return {
        "reply": reply, "done": status != "collecting", "status": status, "source": "definition",
        "workflowId": "wf_1", "trace": ["n"], "slots": {}, "offScript": False, "signal": None,
        "handoffQueue": "desk" if status == "handoff" else None,
        "nodePrompt": reply if status == "collecting" else None, **extra,
    }


HANDOVER = step(ANNOUNCEMENT, "handoff")


class Flow:
    """A scripted engine: one result per turn (the last one repeats)."""

    def __init__(self, *results):
        self.results, self.heard, self.rollbacks = list(results), [], []

    async def handle_turn_detailed(self, **kwargs):
        self.heard.append(kwargs["user_text"])
        return self.results.pop(0) if len(self.results) > 1 else self.results[0]

    async def rollback_last_turn(self, **kwargs):
        self.rollbacks.append(kwargs["user_text"])
        return True


def call(*results):
    flow = Flow(*(results or (HANDOVER,)))
    brain = make_brain(workflow_engine=flow, llm=_LLMStub())
    brain._recorder.call_state = {}
    brain._active_workflow = FLOW
    brain._pending_workflow_question = OFFER
    brain._take_decision = AsyncMock(return_value=ConversationDecision(
        next_action="continue_workflow", scope="in_scope", confidence=1,
    ))
    return brain, flow


@pytest.fixture(autouse=True)
def short_waits(monkeypatch):
    monkeypatch.setattr(transfer_lifecycle, "_QUIET_AFTER_CUT_S", 0.1)


async def turn(brain, text):
    """One caller utterance through the real segment and dispatch path."""
    await brain.process_frame(transcript(text), DOWN)
    await brain.process_frame(UserStoppedSpeakingFrame(), DOWN)
    if brain._pending_segments:
        await brain._consume_pending_turn()
    if brain._generation is not None:
        try:
            await brain._generation
        except asyncio.CancelledError:
            pass


async def speech_starts(brain):
    await brain.process_frame(UserStartedSpeakingFrame(), DOWN)
    await brain.process_frame(InterruptionFrame(), DOWN)


async def cut_announcement(brain):
    """The caller talks over the audible announcement: the audio is cut and
    the fence queued behind it is discarded with it."""
    await brain.process_frame(BotStartedSpeakingFrame(), UP)
    await speech_starts(brain)
    await brain.process_frame(BotStoppedSpeakingFrame(), UP)


async def receipt(brain, token=None):
    token = transfer_fences(brain)[-1].token if token is None else token
    await brain.process_frame(WorkflowClosingPlayedFrame(token=token), UP)


async def wait_for(condition, seconds=1.5):
    async with asyncio.timeout(seconds):
        while not condition():
            await asyncio.sleep(0.01)


def sent(brain):
    return [n for n in brain._notified if n.get("type") == "telephony_control"]


def events(brain, name):
    return [data for kind, data in brain._recorder.events if kind == name]


def spoken(brain):
    return [f.text for f in brain._pushed if type(f) is TextFrame]


def nothing_pending(brain):
    return brain._transfer is None and brain._pending_controls == [] and not brain._transfer_requested


# ── the ordinary transfer ────────────────────────────────────────────────────

async def test_transfer_leaves_once_when_the_announcement_played_out():
    brain, _ = call()
    try:
        await turn(brain, "yes please")
        assert brain._transfer_requested and spoken(brain) == [ANNOUNCEMENT]
        await brain.process_frame(BotStartedSpeakingFrame(), UP)
        # A pause in the audio is not the end of the announcement.
        await brain.process_frame(BotStoppedSpeakingFrame(), UP)
        await asyncio.sleep(0.2)
        assert sent(brain) == []
        await finish_transfer_announcement(brain)
        assert sent(brain) == [{
            "type": "telephony_control", "event": "transfer",
            "reason": "workflow_handover", "transfer_queue": "desk",
        }]
        assert brain._transfer is None and brain._transfer_requested       # the switch owns the call now
        # The same receipt again, bot audio events and later speech send nothing more.
        await receipt(brain)
        await brain.process_frame(BotStoppedSpeakingFrame(), UP)
        await speech_starts(brain)
        await asyncio.sleep(0.2)
        assert len(sent(brain)) == 1
    finally:
        await brain.cleanup()


async def test_a_flow_that_announces_nothing_still_transfers():
    brain, _ = call(step("", "handoff"))
    try:
        await turn(brain, "yes please")
        assert spoken(brain) == [] and brain._transfer.line == ""
        assert sent(brain) == []
        await finish_transfer_announcement(brain)           # the fence has nothing to wait behind
        assert len(sent(brain)) == 1
    finally:
        await brain.cleanup()


async def test_a_missing_receipt_does_not_lose_the_transfer(monkeypatch):
    # Speech synthesis failed: no audio, no fence. A call that is still up
    # and quiet gets its transfer after the time the line would have taken.
    monkeypatch.setattr(transfer_lifecycle, "_RECEIPT_MARGIN_S", 0.15)
    monkeypatch.setattr(transfer_lifecycle, "_CHARS_PER_SECOND", 1000.0)
    brain, _ = call()
    try:
        await turn(brain, "yes please")
        await wait_for(lambda: sent(brain))
        assert len(sent(brain)) == 1 and events(brain, "transfer_playback_receipt_missing")
    finally:
        await brain.cleanup()


# ── the decision no longer stands ────────────────────────────────────────────

async def test_a_rewound_turn_takes_its_transfer_with_it():
    # Production 3fef7d8c, dcd8f8f8 (2026-12-25): the caller went on speaking
    # 90 ms after the handover was decided, before a sound of the announcement.
    # The turn was rewound to be read again with the new words — and the
    # transfer it had queued was sent one millisecond later.
    brain, flow = call(HANDOVER, step(OFFER))
    try:
        await turn(brain, "yes please")
        token = transfer_fences(brain)[-1].token
        await speech_starts(brain)
        assert events(brain, "workflow_turn_rolled_back") and flow.rollbacks == ["yes please"]
        assert events(brain, "transfer_withdrawn") == [{"reason": "turn_rewound"}]
        assert nothing_pending(brain)
        # Neither the receipt that was already on its way, nor the bot
        # falling quiet, nor the end of the call sends it after all.
        await receipt(brain, token)
        await brain.process_frame(BotStoppedSpeakingFrame(), UP)
        await asyncio.sleep(0.3)
        assert sent(brain) == []
        # The whole utterance is read again as one turn, at the question.
        await turn(brain, "but not today, I am travelling")
        assert flow.heard[-1] == "yes please but not today, I am travelling"
        assert sent(brain) == [] and nothing_pending(brain)
    finally:
        await brain.cleanup()
    assert sent(brain) == []


async def test_a_reply_nobody_heard_that_a_new_turn_replaces_does_not_transfer():
    # Production 08fcb53d: the announcement was still being prepared 2.5 s
    # after the answer when the caller spoke again. The unheard reply was
    # dropped — and the transfer went out with the caller's first new sound.
    brain, _ = call()
    try:
        await turn(brain, "yes please")
        brain._gap_since_last_speech = lambda: 2.5               # a new utterance, not a continuation
        await speech_starts(brain)
        assert events(brain, "unheard_reply_superseded")
        assert sent(brain) == [] and brain._transfer.held
        assert events(brain, "transfer_held") == [{"reason": "caller_speech", "played": False}]
    finally:
        await brain.cleanup()


async def test_the_end_of_the_call_sends_nothing():
    brain, _ = call()
    await turn(brain, "yes please")
    await brain.process_frame(BotStartedSpeakingFrame(), UP)
    await brain.cleanup()                                       # the caller hung up mid-announcement
    await asyncio.sleep(0.2)
    assert sent(brain) == [] and brain._transfer is None
    assert events(brain, "transfer_not_sent") == [{"reason": "call_ended"}]


async def test_a_receipt_for_an_older_announcement_sends_nothing():
    brain, _ = call()
    try:
        await turn(brain, "yes please")
        old = transfer_fences(brain)[-1].token
        await cut_announcement(brain)
        await turn(brain, "okay")                               # the announcement is spoken again
        assert len(transfer_fences(brain)) == 2
        await receipt(brain, old)
        await asyncio.sleep(0.2)
        assert sent(brain) == []
        await finish_transfer_announcement(brain)
        assert len(sent(brain)) == 1
    finally:
        await brain.cleanup()


# ── the caller speaks over the announcement ──────────────────────────────────

@pytest.mark.parametrize("words", ["no no", "नहीं नहीं।", "no thank you", "wrong number", "call me later"])
async def test_a_refusal_over_the_announcement_takes_the_transfer_back(words):
    brain, flow = call(HANDOVER, step(GOODBYE, "done"))
    try:
        await turn(brain, "yes please")
        await cut_announcement(brain)
        assert sent(brain) == []                                # speech alone sends nothing
        await turn(brain, words)
        assert events(brain, "transfer_withdrawn") == [{"reason": "caller_refused"}]
        # The flow is back at the question the handover turn answered, and
        # the refusal is read there: the flow's own closing follows.
        assert flow.rollbacks == ["yes please"] and flow.heard == ["yes please", words]
        assert events(brain, "workflow_reopened_after_transfer_withdrawn") == [{"workflow": FLOW}]
        assert spoken(brain)[-1] == GOODBYE and nothing_pending(brain)
        await asyncio.sleep(0.3)
        assert sent(brain) == []
    finally:
        await brain.cleanup()
    assert sent(brain) == []


@pytest.mark.parametrize("words", ["हाँ मैडम।", "ठीक है", "okay", "yes yes", "हेलो?", "thank you"])
async def test_agreement_or_a_mere_reaction_over_the_announcement_keeps_the_transfer(words):
    brain, flow = call()
    try:
        await turn(brain, "yes please")
        await cut_announcement(brain)
        await turn(brain, words)
        assert events(brain, "transfer_withdrawn") == [] and flow.heard == ["yes please"]
        # The cut announcement is spoken again; only its receipt sends the transfer.
        assert spoken(brain) == [ANNOUNCEMENT, ANNOUNCEMENT] and sent(brain) == []
        await finish_transfer_announcement(brain)
        assert len(sent(brain)) == 1
        assert [t.text for t in brain._recorder.turns if t.role == "user"][-1] == words
    finally:
        await brain.cleanup()


@pytest.mark.parametrize("words", ["where is it?", "कहाँ है?", "करवा।", "tea shop wala ko", "रहने दो"])
async def test_other_words_over_the_announcement_get_one_question(words):
    brain, flow = call()
    try:
        await turn(brain, "yes please")
        await cut_announcement(brain)
        await turn(brain, words)
        assert spoken(brain)[-1] == CONFIRM and events(brain, "transfer_confirmation_asked")
        # Nothing is armed while the answer is awaited: an open call again.
        assert sent(brain) == [] and not brain._transfer_requested and brain._pending_controls == []
        assert flow.heard == ["yes please"]
        await brain.process_frame(BotStartedSpeakingFrame(), UP)
        await brain.process_frame(BotStoppedSpeakingFrame(), UP)
        await asyncio.sleep(0.3)
        assert sent(brain) == []
        assert brain._silence_task is not None                  # an unanswered question is not a yes
    finally:
        await brain.cleanup()


async def test_a_yes_to_the_question_transfers_after_the_announcement():
    brain, _ = call()
    try:
        await turn(brain, "yes please")
        await cut_announcement(brain)
        await turn(brain, "where is it?")
        await turn(brain, "हाँ जी")
        assert events(brain, "transfer_confirmed") and brain._transfer_requested
        assert spoken(brain) == [ANNOUNCEMENT, CONFIRM, ANNOUNCEMENT] and sent(brain) == []
        await finish_transfer_announcement(brain)
        assert len(sent(brain)) == 1
    finally:
        await brain.cleanup()


@pytest.mark.parametrize("answer, reason", [("नहीं", "caller_refused"), ("first tell me where it is", "not_confirmed")])
async def test_anything_but_a_yes_to_the_question_takes_the_transfer_back(answer, reason):
    brain, flow = call(HANDOVER, step(OFFER))
    try:
        await turn(brain, "yes please")
        await cut_announcement(brain)
        await turn(brain, "where is it?")
        await turn(brain, answer)
        assert events(brain, "transfer_withdrawn") == [{"reason": reason}]
        assert flow.rollbacks == ["yes please"] and flow.heard[-1] == answer    # read at the flow's question
        await asyncio.sleep(0.3)
        assert sent(brain) == [] and nothing_pending(brain)
    finally:
        await brain.cleanup()


async def test_a_yes_to_another_line_is_not_a_yes_to_the_question():
    brain, flow = call(HANDOVER, step(OFFER))
    try:
        await turn(brain, "yes please")
        await cut_announcement(brain)
        await turn(brain, "where is it?")
        await brain._say("Hello, can you hear me?")             # the silence ladder spoke in between
        await turn(brain, "हाँ")
        assert events(brain, "transfer_withdrawn") == [{"reason": "not_confirmed"}]
        assert flow.heard[-1] == "हाँ" and sent(brain) == []
    finally:
        await brain.cleanup()


async def test_words_after_a_confirmed_transfer_do_not_ask_again():
    brain, _ = call()
    try:
        await turn(brain, "yes please")
        await cut_announcement(brain)
        await turn(brain, "where is it?")
        await turn(brain, "yes")
        await cut_announcement(brain)
        await turn(brain, "how long will it take")
        assert spoken(brain).count(CONFIRM) == 1
        await wait_for(lambda: sent(brain))                     # announced twice already: it leaves
        assert len(sent(brain)) == 1
    finally:
        await brain.cleanup()


# ── noise ────────────────────────────────────────────────────────────────────

async def test_speech_that_leaves_no_words_does_not_cost_the_transfer():
    brain, flow = call()
    try:
        await turn(brain, "yes please")
        await cut_announcement(brain)
        await brain.process_frame(UserStoppedSpeakingFrame(), DOWN)             # no transcript follows
        await wait_for(lambda: len(transfer_fences(brain)) == 2)
        assert events(brain, "transfer_announcement_repeated") == [{"attempt": 2}]
        assert spoken(brain) == [ANNOUNCEMENT, ANNOUNCEMENT] and sent(brain) == []
        await finish_transfer_announcement(brain)
        assert len(sent(brain)) == 1 and flow.heard == ["yes please"]
    finally:
        await brain.cleanup()


async def test_noise_cannot_hold_a_transfer_for_ever():
    brain, _ = call()
    try:
        await turn(brain, "yes please")
        for _ in range(2):
            await cut_announcement(brain)
            await brain.process_frame(UserStoppedSpeakingFrame(), DOWN)
            await asyncio.sleep(0.3)
        # Announced twice, cut twice, nobody refused: it leaves on a quiet line.
        assert spoken(brain) == [ANNOUNCEMENT, ANNOUNCEMENT]
        assert len(sent(brain)) == 1
    finally:
        await brain.cleanup()


async def test_a_receipt_waits_while_the_caller_is_speaking():
    brain, flow = call(HANDOVER, step(GOODBYE, "done"))
    try:
        await turn(brain, "yes please")
        await brain.process_frame(BotStartedSpeakingFrame(), UP)
        # Speech that begins on the last word of the announcement cuts nothing:
        # the receipt arrives, but the caller is talking.
        await brain.process_frame(VADUserStartedSpeakingFrame(), DOWN)
        await brain.process_frame(BotStoppedSpeakingFrame(), UP)
        await receipt(brain)
        await asyncio.sleep(0.3)
        assert sent(brain) == [] and brain._transfer.played
        brain._physical_speech_active = False
        await turn(brain, "no no")
        assert events(brain, "transfer_withdrawn") == [{"reason": "caller_refused"}]
        await asyncio.sleep(0.2)
        assert sent(brain) == []
    finally:
        await brain.cleanup()


# ── what the caller asks for outranks a waiting transfer ─────────────────────

async def test_a_hang_up_request_drops_the_waiting_transfer():
    brain, _ = call()
    try:
        await turn(brain, "yes please")
        await cut_announcement(brain)
        await brain.process_frame(transcript("Please disconnect the call."), DOWN)
        await asyncio.sleep(0.3)
        assert sent(brain) == [] and brain._transfer is None and brain._closing
        assert any(isinstance(f, EndWorkerFrame) for f in brain._pushed)
    finally:
        await brain.cleanup()


# ── turns that cannot be taken back, and calls without a flow ────────────────

async def test_a_handover_turn_that_ran_a_tool_is_not_replayed():
    brain, flow = call(step(ANNOUNCEMENT, "handoff", toolEvents=[{"tool": "crm_note"}]), step(OFFER))
    try:
        await turn(brain, "yes please")
        assert brain._transfer.origin is None
        await cut_announcement(brain)
        await turn(brain, "no no")
        # The transfer is taken back; the tool is not run a second time by a rewind.
        assert events(brain, "transfer_withdrawn") == [{"reason": "caller_refused"}]
        assert flow.rollbacks == [] and sent(brain) == [] and nothing_pending(brain)
    finally:
        await brain.cleanup()


async def test_a_requested_agent_without_any_flow_follows_the_same_rules():
    brain = make_brain(llm=_LLMStub())
    handled = []

    async def handle(text):
        handled.append(text)

    try:
        await brain._handle_handoff(RouteDecision(kind=RouteKind.HANDOFF, reason="agent_request"))
        line = canned("handoff", "hi-IN")
        assert brain._transfer.origin is None and brain._transfer.line == spoken(brain)[-1]
        await cut_announcement(brain)
        assert sent(brain) == []
        await turn(brain, "कितना टाइम लगेगा?")                  # a question: one confirmation
        assert spoken(brain)[-1] == CONFIRM
        await turn(brain, "हाँ")
        await finish_transfer_announcement(brain)
        assert sent(brain) == [{"type": "telephony_control", "event": "transfer", "reason": "agent_request"}]
        assert line and spoken(brain).count(spoken(brain)[0]) == 2

        # A refusal instead: taken back, and the words go to the ordinary turn path.
        brain._transfer_requested = False
        brain._notified.clear()
        await brain._handle_handoff(RouteDecision(kind=RouteKind.HANDOFF, reason="agent_request"))
        await cut_announcement(brain)
        brain._handle_turn = handle
        await turn(brain, "no no")
        assert handled == ["no no"] and nothing_pending(brain)
        await asyncio.sleep(0.2)
        assert sent(brain) == []
    finally:
        await brain.cleanup()
