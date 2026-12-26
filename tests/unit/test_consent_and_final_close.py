"""Consent before a transfer and closings that end the call, on the real
brain and the real flow engine (2026-12-26).

The flow is the one bot that declares both rules; a second, plain flow shows
that nothing changes without the declarations."""

import asyncio
import importlib.util
from pathlib import Path

import pytest
from langgraph.checkpoint.memory import MemorySaver
from pipecat.frames.frames import (
    BotStartedSpeakingFrame, BotStoppedSpeakingFrame, UserStoppedSpeakingFrame,
)
from pipecat.processors.frame_processor import FrameDirection

import shared.orchestration.workflow_engine as wfe
from shared.orchestration.decision_schema import ConversationDecision
from tests.unit.test_brain_workflow_routing import _LLMStub, make_brain, transcript
from tests.unit.test_transfer_lifecycle import cut_announcement
from voice_runtime import brain as runtime
from voice_runtime import consent_evidence, final_close
from voice_runtime.frames import WorkflowClosingFrame, WorkflowClosingPlayedFrame

UP, DOWN = FrameDirection.UPSTREAM, FrameDirection.DOWNSTREAM
WF = "wf_consent"
_spec = importlib.util.spec_from_file_location(
    "consent_flow", Path(__file__).resolve().parents[2] / "pristyn/direct_transfer_clone/flow_config.py")
flow = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(flow)


def _plain(definition: dict) -> dict:
    """The same flow without the two declarations."""
    nodes = []
    for node in definition["nodes"]:
        config = {key: value for key, value in (node.get("config") or {}).items()
                  if key not in ("consent", "finalClose")}
        nodes.append({**node, "config": config})
    return {**definition, "nodes": nodes}


@pytest.fixture
def stack(monkeypatch):
    """brain(declared=True) -> a brain inside the flow, its decisions scripted."""
    made = []

    def build(declared: bool = True):
        definition = {"id": WF, "version": 1, **flow.workflow()}
        if not declared:
            definition = _plain(definition)
        monkeypatch.setattr(wfe, "load_workflow_definition", lambda *a, **k: definition)
        engine, saver = wfe.WorkflowEngine(), MemorySaver()

        async def memory():
            return saver

        engine._get_checkpointer, engine._checkpointer = memory, saver
        brain = make_brain(workflow_engine=engine, llm=_LLMStub(reply="जी।"))
        brain._recorder.call_state = {}
        brain._active_workflow = WF
        brain.decision = None
        brain.decisions_read = 0

        async def take(*args, **kwargs):
            brain.decisions_read += 1
            return brain.decision or ConversationDecision(
                next_action="continue_workflow", scope="in_scope", confidence=0.5, source="fallback")

        brain._take_decision = take
        made.append(brain)
        return brain

    yield build
    for brain in made:
        task = (vars(brain).get("_final_close") or {}).get("task")
        if task is not None:
            task.cancel()


def read_as(brain, option=None, signal=None, confidence=0.95):
    brain.decision = ConversationDecision(
        next_action="continue_workflow", scope="in_scope", confidence=confidence, option=option, signal=signal)


async def say(brain, text, **decision):
    read_as(brain, **decision) if decision else setattr(brain, "decision", None)
    brain._seen_finals.clear()
    await brain.process_frame(transcript(text), DOWN)
    await brain.process_frame(UserStoppedSpeakingFrame(), DOWN)
    if brain._pending_segments:
        await brain._consume_pending_turn()
    if brain._generation is not None:
        try:
            await brain._generation
        except asyncio.CancelledError:
            pass


async def played(brain):
    """The line just spoken plays to its end."""
    await brain.process_frame(BotStartedSpeakingFrame(), UP)
    brain._reply_tts_complete = True
    await brain.process_frame(BotStoppedSpeakingFrame(), UP)


async def cut(brain):
    """The caller speaks over the line: the barge-in is confirmed, then the audio stops."""
    await brain.process_frame(BotStartedSpeakingFrame(), UP)
    brain._caller_cut_reply = True
    brain._on_reply_interrupted()
    await brain.process_frame(BotStoppedSpeakingFrame(), UP)


def events(brain, kind):
    return [data for name, data in brain._recorder.events if name == kind]


def at(brain):
    return getattr(brain._pending_hub_edges, "node", None)


def transfer_asked(brain) -> bool:
    return brain._transfer is not None


# ── consent ─────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_a_yes_after_the_offer_played_is_transferred_without_another_question(stack):
    brain = stack()
    await say(brain, "हाँ बोलिए")
    assert at(brain) == "n_hub_context"
    await played(brain)
    await say(brain, "हाँ जी", option="interested", signal="affirm")
    assert transfer_asked(brain)
    assert events(brain, "consent_gate")[-1]["reason"] == "plain_yes"
    assert events(brain, "consent_evidence")[-1]["heard"] is True


@pytest.mark.asyncio
async def test_a_yes_before_the_offer_was_heard_gets_one_short_question(stack):
    brain = stack()
    await say(brain, "हाँ बोलिए")
    await say(brain, "हाँ", option="interested", signal="affirm")      # the reason never played
    assert not transfer_asked(brain) and at(brain) == "n_hub_confirm"
    assert brain._last_bot_reply == flow.CONFIRM_HI
    assert events(brain, "consent_gate")[-1] == {
        "node": "n_hub_context", "clear": False, "reason": "offer_not_heard", "to": "n_hub_confirm"}
    await played(brain)
    await say(brain, "हाँ", option="interested", signal="affirm")
    assert transfer_asked(brain)


@pytest.mark.asyncio
async def test_a_question_asked_again_counts_as_heard_only_when_it_plays_out(stack):
    """After a "hello?" the flow asks its waiting question once more: a line
    that names no step of its own, so the ordinary record never has it."""
    brain = stack()
    await say(brain, "हाँ बोलिए")                  # the flow declares its consent rule
    again = {"consentGate": True, "reply": "Q?", "hubNode": "n_hub_interest", "nodePrompt": "Q?",
             "spokenNodes": []}
    consent_evidence.declared(brain, again)
    await cut(brain)
    assert not events(brain, "consent_question_heard")
    assert not consent_evidence._heard(brain, "n_hub_interest")
    consent_evidence.declared(brain, again)
    await played(brain)
    assert events(brain, "consent_question_heard") == [{"node": "n_hub_interest"}]
    assert consent_evidence._heard(brain, "n_hub_interest") and not consent_evidence._heard(brain, "n_hub_connect")
    # A line of the flow that does name its step is left to the ordinary record.
    consent_evidence.declared(brain, {**again, "hubNode": "n_hub_connect", "spokenNodes": ["n_hub_connect"]})
    assert "_consent_resumed" not in vars(brain)


@pytest.mark.asyncio
async def test_the_bots_own_sentence_coming_back_is_nobodys_consent(stack):
    brain = stack()
    await say(brain, "हाँ बोलिए")
    await say(brain, "हाँ", option="interested", signal="affirm")
    assert brain._last_bot_reply == flow.CONFIRM_HI
    await played(brain)
    assert consent_evidence._own_voice(brain, flow.CONFIRM_HI) is False
    assert consent_evidence._own_voice(brain, "हाँ जी") is True
    await say(brain, "तो क्या मैं आपकी डॉक्टर से बात करवा दूँ", option="interested", signal="affirm")
    assert not transfer_asked(brain)


@pytest.mark.asyncio
async def test_what_the_model_called_interested_closes_when_the_words_say_already_done(stack):
    brain = stack()
    await say(brain, "हाँ बोलिए")
    await played(brain)
    await say(brain, "मैं करा चुका हूँ", option="interested", signal="affirm", confidence=0.98)
    assert not transfer_asked(brain) and brain._completed_workflow == WF
    assert brain._last_bot_reply == flow.POLITE_HI
    assert events(brain, "consent_gate")[-1]["reason"] == "other_answer"


@pytest.mark.asyncio
async def test_a_flow_without_the_declarations_is_read_as_before(stack):
    brain = stack(declared=False)
    await say(brain, "हाँ बोलिए")
    await say(brain, "हाँ", option="interested", signal="affirm")      # unheard, and still transferred
    assert transfer_asked(brain)
    assert not events(brain, "consent_gate") and not events(brain, "consent_evidence")
    assert "_consent_gate" not in vars(brain) and "_final_close" not in vars(brain)


# ── closings that end the call ──────────────────────────────────────────────

async def closed(brain):
    await say(brain, "हाँ बोलिए")
    await played(brain)
    await say(brain, "नहीं चाहिए", option="not_interested", signal="refusal")
    assert brain._completed_workflow == WF and brain._last_bot_reply == flow.POLITE_HI
    return brain


@pytest.mark.parametrize("after", ["हेलो", "हाँ", "हाँ जी", "जी", "अच्छा", "ठीक है", "क्या?", "करवा।"])
@pytest.mark.asyncio
async def test_nothing_said_after_a_closing_brings_the_call_back(stack, after):
    brain = await closed(stack())
    read = brain.decisions_read
    await say(brain, after, option="interested", signal="affirm", confidence=0.99)
    assert brain._completed_workflow == WF and brain._active_workflow is None and not transfer_asked(brain)
    assert brain.decisions_read == read                         # no model is asked about it
    assert events(brain, "workflow_closing_kept")[-1]["by"] == "final"
    assert not events(brain, "workflow_reopened_after_closing")
    assert brain._recorder.turns[-1].route == final_close.ROUTE
    # The call still ends behind the closing line.
    fences = [frame for frame in brain._pushed if isinstance(frame, WorkflowClosingFrame)]
    await brain.process_frame(WorkflowClosingPlayedFrame(token=fences[-1].token), UP)
    await asyncio.sleep(runtime._WORKFLOW_CLOSE_GRACE_S + 0.2)
    assert brain._closing is True


@pytest.mark.asyncio
async def test_a_request_in_the_callers_own_words_brings_it_back_once_and_is_confirmed_first(stack):
    brain = await closed(stack())
    await say(brain, "मुझे डॉक्टर से बात करनी है", option="interested", signal="affirm", confidence=0.98)
    assert events(brain, "workflow_closing_request_heard")
    assert not transfer_asked(brain) and at(brain) == "n_hub_confirm"
    assert brain._last_bot_reply == flow.CONFIRM_HI
    assert events(brain, "consent_gate")[-1]["reason"] == "after_closing"
    await played(brain)
    await say(brain, "हाँ", option="interested", signal="affirm")
    assert transfer_asked(brain)


@pytest.mark.asyncio
async def test_a_second_closing_cannot_be_reopened_again(stack):
    brain = await closed(stack())
    await say(brain, "मुझे डॉक्टर से बात करनी है", option="interested", signal="affirm", confidence=0.98)
    await played(brain)
    await say(brain, "नहीं", option="not_interested", signal="refusal")
    assert brain._completed_workflow == WF
    await say(brain, "डॉक्टर से बात करनी है", option="interested", signal="affirm", confidence=0.98)
    assert brain._completed_workflow == WF and not transfer_asked(brain)
    assert len(events(brain, "workflow_closing_request_heard")) == 1


@pytest.mark.asyncio
async def test_a_closing_that_keeps_being_talked_over_still_ends_the_call(stack, monkeypatch):
    monkeypatch.setattr(final_close, "_MARGIN_S", 0.2)
    monkeypatch.setattr(final_close, "_CHARS_PER_SECOND", 1000.0)
    monkeypatch.setattr(final_close, "_POLL_S", 0.02)
    brain = await closed(stack())
    for _ in range(3):
        await say(brain, "हेलो")
        assert brain._closing is False                       # its playback receipt never arrives
    await asyncio.sleep(0.5)
    assert events(brain, "workflow_closing_forced") == [{"workflow": WF}]
    assert brain._closing is True


@pytest.mark.asyncio
async def test_without_the_declaration_a_closing_is_answered_as_before(stack):
    brain = stack(declared=False)
    await closed(brain)
    await say(brain, "हेलो")
    assert not events(brain, "workflow_closing_kept") or events(brain, "workflow_closing_kept")[-1].get("by") != "final"
    assert brain._recorder.turns[-1].route != final_close.ROUTE


# ── with the transfer lifecycle ─────────────────────────────────────────────

async def announced(brain):
    await say(brain, "हाँ बोलिए")
    await played(brain)
    await say(brain, "हाँ जी", option="interested", signal="affirm")
    assert transfer_asked(brain)
    await cut_announcement(brain)                            # the caller speaks over the announcement
    return brain


def sent(brain):
    return [note for note in brain._notified if note.get("type") == "telephony_control"]


@pytest.mark.asyncio
async def test_a_refusal_over_the_announcement_ends_the_call_and_nothing_reopens_it(stack):
    """The three rules together: the transfer is taken back, the flow closes
    on the refusal, and the closing stands."""
    brain = await announced(stack())
    await say(brain, "नहीं नहीं", option="not_interested", signal="refusal")
    assert events(brain, "transfer_withdrawn") == [{"reason": "caller_refused"}] and not transfer_asked(brain)
    assert brain._completed_workflow == WF and brain._last_bot_reply == flow.POLITE_HI
    await say(brain, "हाँ", option="interested", signal="affirm", confidence=0.99)
    assert events(brain, "workflow_closing_kept")[-1]["by"] == "final"
    assert not transfer_asked(brain) and sent(brain) == []


@pytest.mark.asyncio
async def test_a_transfer_that_was_taken_back_is_confirmed_before_it_is_tried_again(stack):
    brain = await announced(stack())
    await say(brain, "एक मिनट, क्या बोला आपने")
    assert events(brain, "transfer_confirmation_asked") and sent(brain) == []
    await say(brain, "करवा।", option="interested", signal="affirm", confidence=0.98)
    assert events(brain, "transfer_withdrawn") == [{"reason": "not_confirmed"}]
    # Back at the flow's question, what the model calls a yes is not enough.
    assert not transfer_asked(brain) and sent(brain) == []
    assert events(brain, "consent_evidence")[-1]["reopened"] is True
    assert events(brain, "consent_gate")[-1]["reason"] == "after_closing" and at(brain) == "n_hub_confirm"


# ── 2026-12-26: the caller's own request while the transfer waits ────────────

@pytest.mark.asyncio
@pytest.mark.parametrize("words", ["बात करें जोड़िए।", "जोड़िए।", "हाँ करवा दीजिए", "करो।"])
async def test_the_callers_request_to_the_last_question_keeps_the_transfer(stack, words):
    """cv ...c65d02edd88f: "बात करें जोड़िए।" to "shall I put you through
    now?" took the transfer back, twice in one call."""
    from voice_runtime import transfer_lifecycle

    brain = stack()
    await say(brain, "हाँ बोलिए")
    await played(brain)
    await say(brain, "हाँ जी", option="interested", signal="affirm")
    assert transfer_asked(brain)
    assert transfer_lifecycle._read(words, brain) == "yes"
    assert transfer_lifecycle._read(words) != "yes"                 # the flow's words, not a general reading


@pytest.mark.asyncio
@pytest.mark.parametrize("words", ["मत करो", "बाद में करो", "जोड़िए मत", "नहीं, मत जोड़िए", "किससे जोड़िए?",
                                   "व्हाट्सएप करो", "अभी नहीं बाद में बात करें"])
async def test_a_request_with_anything_else_in_it_is_not_that(stack, words):
    from voice_runtime import transfer_lifecycle

    brain = stack()
    await say(brain, "हाँ बोलिए")
    assert transfer_lifecycle._read(words, brain) != "yes"


@pytest.mark.asyncio
async def test_the_go_ahead_of_the_confirming_question_brings_nobody_back_after_a_goodbye(stack):
    """"करो" answers "shall I put you through?". After a closing line it is
    part of any sentence ("बाद में कॉल करो") and reopens nothing."""
    brain = stack()
    await say(brain, "हाँ बोलिए")
    state = vars(brain)["_final_close"]
    assert "करो" in vars(brain)["_consent_words"] and "करो" not in state["words"]
    assert "जोड़िए" in state["words"]
    assert not final_close._asks_to_come_back(state, "ठीक है, बाद में कॉल करो")



# ── 2026-12-26: brought back to the confirming question itself ───────────────

@pytest.mark.asyncio
async def test_a_call_closed_from_the_confirming_question_is_confirmed_again_when_it_comes_back(stack):
    """The caller said no to "shall I connect you now?", heard the goodbye
    and then asked for the doctor. The flow comes back to the confirming
    question: the words that brought it back do not also answer it."""
    brain = stack()
    await say(brain, "हाँ बोलिए")
    await played(brain)
    await say(brain, "मुझे डॉक्टर से बात करनी है", confidence=0.5)       # unsure: confirmed first
    assert at(brain) == "n_hub_confirm" and not transfer_asked(brain)
    await played(brain)
    await say(brain, "नहीं चाहिए", option="not_interested", signal="refusal")
    assert brain._completed_workflow == WF
    await say(brain, "मुझे डॉक्टर से बात करनी है", option="interested", signal="agent_request", confidence=0.98)
    assert events(brain, "workflow_closing_request_heard")
    assert events(brain, "consent_evidence")[-1].get("came_back") is True
    assert events(brain, "consent_gate")[-1]["reason"] == "after_closing"
    assert not transfer_asked(brain) and at(brain) == "n_hub_confirm" and brain._last_bot_reply == flow.CONFIRM_HI
    await played(brain)
    await say(brain, "हाँ", option="interested", signal="affirm")
    assert "came_back" not in events(brain, "consent_evidence")[-1]
    assert transfer_asked(brain)
