"""Synthetic post-goodbye turns through the brain and the playback fence."""
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock

import pytest
from pipecat.frames.frames import BotStartedSpeakingFrame, BotStoppedSpeakingFrame, UserStartedSpeakingFrame

from shared.orchestration.decision_schema import ConversationDecision
from shared.orchestration.phrases import canned
from shared.orchestration.router import RouteDecision, RouteKind
from tests.closing_playback import finish_playback
from tests.unit.test_brain_workflow_routing import consumed_result
from tests.unit.test_caller_request_runtime import request
from tests.unit.test_closing_lifecycle import (
    QUESTION, REASONS, WORKFLOW, begin_with_audio, call, events, finish_turn, interrupt, spoken,
)
from tests.unit.test_workflow_closing import DOWN, UP, cleanup, endings, fence, played, short_close_grace  # noqa: F401


GOODBYE_RULE = (
    "Choose end_call when the words acknowledge, thank, say goodbye, or are not addressed "
    "to the bot (talk to someone else, background speech). Choose another action when the "
    "caller speaks to the bot to go on: calls for attention, hesitates or starts a thought "
    "without finishing it, asks to wait or not to disconnect, asks a question, objects, "
    "corrects something, raises a concern that is not resolved or gives information for "
    "this call. When the caller only calls for attention, or starts a thought and stops "
    "before saying it, add floor_request true; never when the turn already holds the "
    "question, objection, correction or information itself."
)
FAREWELL_RULE = (
    "The bot has said goodbye. Choose end_call when the words only acknowledge, thank, say "
    "goodbye, or are not addressed to the bot (talk to someone else, background speech). "
    "Choose another action when the caller speaks to the bot to go on: calls for "
    "attention, asks to wait, asks a question, objects, corrects something, raises a "
    "concern that is not resolved or gives information for this call."
)
FAREWELL = "The copper sample is archived. Goodbye from the workshop."
BACKGROUND = "लाल डिब्बे में नीली चॉक रख दो, मीना।"
ACKNOWLEDGEMENT = "I have noted the archive label and the tray number."
WRONG_NUMBER = "You reached the kite maker. The copper archivist has a different number."
ASK = "तांब्याच्या नमुन्यावर कोणती खूण आहे?"
FOLLOWUPS = pytest.mark.parametrize("limit", [None, 2], ids=["plain", "bounded"])


@asynccontextmanager
async def goodbye(kind, language="hi-IN"):
    brain, flow, llm = call()
    brain._conversation_language = language
    try:
        await begin_with_audio(brain, kind)
        yield brain, flow, llm, len(spoken(brain))
    finally:
        await cleanup(brain)


@asynccontextmanager
async def completed(limit):
    brain, flow, llm = call()
    brain._pending_hub_options = [{"id": "file"}, {"id": "return"}]
    flow.result = {**consumed_result(FAREWELL, done=True), "answeredOption": "file"}
    if limit is not None:
        flow.result["closingFollowups"] = limit
    try:
        await brain._handle_workflow(
            RouteDecision(kind=RouteKind.WORKFLOW, action=WORKFLOW), "File the copper sample in tray six.", 0,
        )
        assert brain._workflow_farewell_active and brain._closing_followup_limit == limit
        yield brain, flow, llm, len(spoken(brain))
    finally:
        await cleanup(brain)


async def check_invitation(brain, text, before, old_token):
    assert spoken(brain)[before:] == [canned("invite_speak", brain._conversation_language)]
    assert [(t.text, t.route) for t in brain._recorder.turns if t.role == "user"] == [(text, "call_control")]
    assert not brain._pending_workflow_close and not brain._close_intent
    brain._take_decision.assert_not_called()
    await played(brain, old_token)
    assert not endings(brain) and brain._workflow_close_task is None
    await brain.process_frame(BotStartedSpeakingFrame(), UP)
    await brain.process_frame(BotStoppedSpeakingFrame(), UP)
    assert brain._silence_task is not None and not brain._silence_task.done()


@pytest.mark.parametrize("kind", ["hangup", "decision"])
@pytest.mark.parametrize("language,text", [
    ("te-IN", "వినండి"), ("mr-IN", "ऐका"), ("ta-IN", "கேளுங்க"),
    ("hi-IN", "सुनिए"), ("en-IN", "Hello?"),
])
async def test_attention_opens_the_line_without_answering_or_reasking(kind, language, text):
    async with goodbye(kind, language) as (brain, flow, llm, before):
        token = fence(brain).token
        probe = brain._hearing_probe_pending
        await brain._handle_turn(text)
        await check_invitation(brain, text, before, token)
        assert events(brain, "closing_reopened") == [{"close": kind, "by": "attention"}]
        assert not events(brain, "closing_retained")
        assert brain._pending_ask().question == QUESTION and brain._hearing_probe_pending is probe
        assert not flow.calls and not llm.systems
        if kind == "hangup":
            assert probe["question"] == QUESTION


async def test_hearing_reply_after_attention_gets_the_pending_question_once():
    async with goodbye("hangup") as (brain, flow, llm, before):
        token = fence(brain).token
        await interrupt(brain, "grace")
        await finish_turn(brain, "हेलो")
        await check_invitation(brain, "हेलो", before, token)
        await brain.process_frame(UserStartedSpeakingFrame(), DOWN)
        await finish_turn(brain, "हाँ जी, अब बोलिए।")
        assert spoken(brain)[before + 1:] == [f"{canned('ack', brain._conversation_language)} {QUESTION}"]
        assert events(brain, "presence_check_answered") and brain._hearing_probe_pending is None
        brain._take_decision.assert_not_called()
        assert not flow.calls and not llm.systems


async def test_policy_attention_uses_the_normal_reopened_turn():
    async with goodbye("policy") as (brain, flow, _, _):
        await brain._handle_turn("கேளுங்க")
        assert events(brain, "closing_reopened") == [{"close": "policy"}]
        assert not brain._close_intent and not brain._pending_workflow_close
        brain._take_decision.assert_awaited_once_with("கேளுங்க")
        assert [c["user_text"] for c in flow.calls] == ["கேளுங்க"]


@pytest.mark.parametrize("kind,text", [
    ("do_not_call", "వినండి"), ("decision", "సరే చెప్పండి"), ("hangup", "सांगा"),
    ("decision", "hmm"), ("hangup", "வணக்கம்"), ("policy", "हम्म"),
])
async def test_reactions_still_keep_the_close(kind, text):
    async with goodbye(kind) as (brain, flow, llm, before):
        token = fence(brain).token
        await brain._handle_turn(text)
        if kind == "do_not_call":
            # The contact check takes precedence over a farewell reaction.
            await check_invitation(brain, text, before, token)
            assert events(brain, "closing_reopened") == [{"close": kind, "by": "attention"}]
            assert not events(brain, "closing_retained") and not flow.calls and not llm.systems
            return
        assert events(brain, "closing_retained") == [{"close": kind, "by": "reaction"}]
        assert not events(brain, "closing_reopened") and not flow.calls and not llm.systems
        brain._take_decision.assert_not_called()
        assert len(spoken(brain)) == before
        await finish_playback(brain)
        assert [end.reason for end in endings(brain)] == [REASONS[kind]]


@pytest.mark.parametrize("kind", ["hangup", "decision", "do_not_call"])
async def test_goodbye_state_keeps_the_question_and_exact_reading(kind):
    async with goodbye(kind) as (brain, _, _, _):
        who = "The bot ended the conversation" if kind == "decision" else "The caller asked to end the call"
        state = brain._orchestration_state()
        assert state["call_connected"] and state["closing_interrupted"]
        assert state["pending_question"] == (
            f"{who} and the bot has said goodbye; the line is still open. {GOODBYE_RULE} "
            f"The question pending before the goodbye: {QUESTION}"
        )


@pytest.mark.parametrize("signal,text", [(None, BACKGROUND), ("affirm", ACKNOWLEDGEMENT)], ids=["null", "affirm"])
@pytest.mark.parametrize("confidence", [.6, .98])
async def test_confident_end_after_bot_goodbye_is_silent(confidence, signal, text):
    async with goodbye("decision") as (brain, flow, llm, before):
        brain._take_decision.return_value = ConversationDecision(
            next_action="end_call", confidence=confidence, signal=signal,
        )
        await interrupt(brain, "grace")
        await finish_turn(brain, text)
        brain._take_decision.assert_awaited_once_with(text)
        assert events(brain, "closing_retained") == [{"close": "decision", "by": "decision"}]
        assert not llm.systems and not flow.calls and len(spoken(brain)) == before
        await finish_playback(brain)
        assert [end.reason for end in endings(brain)] == [REASONS["decision"]]


async def test_wrong_person_after_bot_goodbye_still_gets_a_restricted_reply():
    async with goodbye("decision") as (brain, flow, llm, before):
        brain._take_decision.return_value = ConversationDecision(
            next_action="end_call", signal="wrong_person", confidence=.95,
        )
        await interrupt(brain, "grace")
        await finish_turn(brain, WRONG_NUMBER)
        brain._take_decision.assert_awaited_once_with(WRONG_NUMBER)
        assert not flow.calls and len(llm.systems) == 1 and "# Ending the call" in llm.systems[0]
        assert spoken(brain)[before:] == [llm.reply]
        await finish_playback(brain)
        assert [end.reason for end in endings(brain)] == [REASONS["decision"]]


@pytest.mark.parametrize("action,confidence,scope", [
    ("end_call", .42, "in_scope"), ("end_call", .599, "in_scope"), ("redirect_to_goal", .97, "out_of_scope"),
])
async def test_doubt_or_a_non_end_redirect_still_gets_a_restricted_reply(action, confidence, scope):
    async with goodbye("decision") as (brain, flow, llm, before):
        brain._take_decision.return_value = ConversationDecision(
            next_action=action, confidence=confidence, scope=scope,
        )
        await brain._handle_turn(BACKGROUND)
        brain._take_decision.assert_awaited_once_with(BACKGROUND)
        assert not flow.calls and len(llm.systems) == 1 and "# Ending the call" in llm.systems[0]
        assert spoken(brain)[before:] == [llm.reply]
        await finish_playback(brain)


async def test_doubt_after_requested_hangup_still_asks_the_check():
    async with goodbye("hangup") as (brain, flow, llm, before):
        brain._take_decision.return_value = ConversationDecision(next_action="end_call", confidence=.42)
        await brain._handle_turn(BACKGROUND)
        assert spoken(brain)[before:] == [canned("closing_check", brain._conversation_language)]
        assert not brain._close_intent and not brain._pending_workflow_close
        assert not flow.calls and not llm.systems


@FOLLOWUPS
@pytest.mark.parametrize("frames", [False, True], ids=["direct", "frames"])
async def test_contact_precedes_the_acknowledgement_on_both_paths(limit, frames):
    text = "हेलो" if limit else "Hello"
    async with completed(limit) as (brain, flow, llm, before):
        old_token = fence(brain).token
        brain._goal_engine._enabled = True
        brain._goal_engine.decide = AsyncMock(return_value=None)
        brain._start_decision_prefetch(text)
        assert brain._decision_prefetch is None
        if frames:
            await interrupt(brain, "audio")
            await finish_turn(brain, text)
        else:
            await brain._handle_turn(text)
        await check_invitation(brain, text, before, old_token)
        brain._goal_engine.decide.assert_not_called()
        assert not llm.systems and len(flow.calls) == 1
        assert not brain._workflow_farewell_active and brain._closing_followups == 1
        assert not events(brain, "workflow_closing_acknowledgement")
        assert events(brain, "workflow_closing_followup") == [
            {"workflow": WORKFLOW, "count": 1, "closes": False, "by": "attention"},
        ]


async def test_attention_counts_towards_the_followup_limit():
    async with completed(1) as (brain, flow, llm, before):
        await brain._handle_turn("ऐका")
        assert not brain._pending_workflow_close and brain._closing_followups == 1
        brain._take_decision.return_value = ConversationDecision(
            next_action="clarify", needs_clarification=True, confidence=.9,
        )
        await brain._handle_turn("मला त्या तांब्याच्या पेटीबद्दल थोडं विचारायचं होतं")
        assert brain._closing_followups == 2 and events(brain, "workflow_closing_followup")[-1]["closes"]
        assert len(flow.calls) == 1 and len(llm.systems) == 1
        assert spoken(brain)[before + 1] == llm.reply
        await finish_playback(brain)


@FOLLOWUPS
@pytest.mark.parametrize("confidence", [.6, .94])
@pytest.mark.parametrize("signal,text", [(None, BACKGROUND), ("affirm", ACKNOWLEDGEMENT)], ids=["null", "affirm"])
@pytest.mark.parametrize("action,scope", [
    ("end_call", "in_scope"), ("answer", "out_of_scope"), ("redirect_to_goal", "injection_attempt"),
])
async def test_completed_flow_keeps_a_decided_close_without_answering(limit, action, scope, signal, text, confidence):
    async with completed(limit) as (brain, flow, llm, before):
        brain._take_decision.return_value = ConversationDecision(
            next_action=action, confidence=confidence, scope=scope, signal=signal,
        )
        old_token = fence(brain).token
        await interrupt(brain, "grace")
        await finish_turn(brain, text)
        brain._take_decision.assert_awaited_once_with(text)
        assert not llm.systems and len(flow.calls) == 1 and len(spoken(brain)) == before
        assert brain._closing_followups == 0 and not events(brain, "workflow_closing_followup")
        assert events(brain, "workflow_closing_kept") == [{"workflow": WORKFLOW, "by": "decision"}]
        assert events(brain, "workflow_closing_acknowledgement")
        assert [t.route for t in brain._recorder.turns if t.role == "user"] == ["closing_acknowledgement"]
        assert fence(brain).token != old_token
        await played(brain, old_token)
        assert brain._workflow_close_task is None
        await finish_playback(brain)
        assert [end.reason for end in endings(brain)] == ["workflow_completed"]


@FOLLOWUPS
@pytest.mark.parametrize("signal", [None, "affirm"])
@pytest.mark.parametrize("action,scope", [("end_call", "in_scope"), ("redirect_to_goal", "out_of_scope")])
async def test_uncertain_farewell_decision_keeps_the_reply_path(limit, action, scope, signal):
    async with completed(limit) as (brain, flow, llm, before):
        text = "The varnish on my copper sample is still flaking."
        brain._take_decision.return_value = ConversationDecision(
            next_action=action, scope=scope, confidence=.59, signal=signal,
        )
        await interrupt(brain, "grace")
        await finish_turn(brain, text)
        brain._take_decision.assert_awaited_once_with(text)
        assert not events(brain, "workflow_closing_kept")
        assert len(flow.calls) == 1 and len(llm.systems) == 1
        assert spoken(brain)[before] == llm.reply
        if action == "end_call":
            assert events(brain, "workflow_closing_followup") and not events(brain, "scope_redirect")
            await finish_playback(brain)
        else:
            assert events(brain, "scope_redirect") and not brain._pending_workflow_close


@FOLLOWUPS
async def test_reanswer_reopens_the_last_question_despite_end_call(limit):
    async with completed(limit) as (brain, flow, llm, before):
        text = "I want the copper sample returned to my workshop."
        followup = "Which address should we use for the sample?"
        flow.rollback_last_turn = AsyncMock(return_value=True)
        flow.result = {**consumed_result(followup), "nodePrompt": followup, "answeredOption": "return"}
        brain._take_decision.return_value = ConversationDecision(
            next_action="end_call", signal=None, confidence=.98, option="return",
        )
        await interrupt(brain, "grace")
        await finish_turn(brain, text)
        brain._take_decision.assert_awaited_once_with(text)
        flow.rollback_last_turn.assert_awaited_once()
        assert len(flow.calls) == 2 and flow.calls[-1]["answer_option"] == "return"
        assert events(brain, "workflow_reopened_after_closing") == [{"workflow": WORKFLOW, "option_before": "file"}]
        assert not events(brain, "workflow_closing_kept") and not brain._pending_workflow_close
        assert brain._active_workflow == WORKFLOW and not endings(brain)
        assert spoken(brain)[before:] == [followup] and not llm.systems


@FOLLOWUPS
async def test_wrong_person_after_completed_flow_still_gets_the_followup_reply(limit):
    async with completed(limit) as (brain, flow, llm, before):
        brain._take_decision.return_value = ConversationDecision(
            next_action="end_call", signal="wrong_person", confidence=.95,
        )
        await interrupt(brain, "grace")
        await finish_turn(brain, WRONG_NUMBER)
        brain._take_decision.assert_awaited_once_with(WRONG_NUMBER)
        assert len(flow.calls) == 1 and len(llm.systems) == 1
        assert "# Caller continued before disconnect" in llm.systems[0]
        assert spoken(brain)[before:] == [llm.reply] + (["Goodbye from the workshop."] if limit else [])
        assert events(brain, "workflow_closing_followup") and not events(brain, "workflow_closing_kept")
        await finish_playback(brain)
        assert [end.reason for end in endings(brain)] == ["workflow_completed"]


@FOLLOWUPS
async def test_out_of_scope_question_after_completed_flow_still_gets_the_redirect(limit):
    async with completed(limit) as (brain, flow, llm, before):
        brain._take_decision.return_value = ConversationDecision(
            next_action="redirect_to_goal", scope="out_of_scope", signal="question", confidence=.95,
        )
        brain._cancel_workflow_close("caller_interruption")
        await brain._handle_turn("Which glue should I use to build a paper kite?")
        assert events(brain, "scope_redirect") and not events(brain, "workflow_closing_kept")
        assert len(flow.calls) == 1 and spoken(brain)[before:] == [llm.reply]


@FOLLOWUPS
async def test_decision_uses_the_existing_early_cut_replay_once_only_when_bounded(limit):
    async with completed(limit) as (brain, flow, llm, before):
        brain._take_decision.return_value = ConversationDecision(next_action="end_call", confidence=.97)
        for _ in range(2):
            brain._cancel_workflow_close("caller_interruption")
            brain._farewell_cut_played = .1
            await brain._handle_turn(BACKGROUND)
        assert spoken(brain)[before:] == ([FAREWELL] if limit else [])
        assert len(events(brain, "workflow_closing_kept")) == 2
        assert not llm.systems and len(flow.calls) == 1 and brain._closing_followups == 0
        await finish_playback(brain)


@FOLLOWUPS
@pytest.mark.parametrize("wait", [True, False], ids=["wait", "floor"])
async def test_accepted_request_beats_the_end_decision(limit, wait):
    async with completed(limit) as (brain, flow, llm, before):
        text = "पेटीचे झाकण उघडेपर्यंत जरा थांबा" if wait else "செப்புத் தகட்டைப் பற்றி ஒரு விஷயம் சொல்ல வேண்டும்"
        fields = {"caller_request": request("wait", text)} if wait else {"floor_request": True}
        brain._take_decision.return_value = ConversationDecision(next_action="end_call", confidence=.93, **fields)
        brain._cancel_workflow_close("caller_interruption")
        await brain._handle_turn(text)
        brain._take_decision.assert_awaited_once_with(text)
        assert events(brain, "caller_request" if wait else "floor_request")[-1]["accepted"]
        assert spoken(brain)[before:] == [canned("hold_ack" if wait else "invite_speak", brain._conversation_language)]
        assert not brain._pending_workflow_close and not events(brain, "workflow_closing_kept")
        assert not llm.systems and len(flow.calls) == 1


@FOLLOWUPS
@pytest.mark.parametrize("prefetch", [None, "ready", "queued"], ids=["dispatch", "ready", "queued"])
async def test_farewell_context_applies_only_to_the_first_decision(limit, prefetch):
    async with completed(limit) as (brain, flow, llm, before):
        del brain._take_decision  # Run normal prefetch selection and capture the actual decision input.
        brain._goal_engine._enabled = True
        brain._goal_engine.decide = AsyncMock(side_effect=[
            ConversationDecision(next_action="clarify", needs_clarification=True, confidence=.9),
            ConversationDecision(next_action="answer", signal="question", confidence=.98),
        ])
        brain._cancel_workflow_close("caller_interruption")
        first = "నమూనా పెట్టెకు వేసిన గుర్తు గురించి మరి"
        if prefetch:
            brain._start_decision_prefetch(first)
            assert brain._decision_prefetch is not None
            if prefetch == "ready":
                await brain._decision_prefetch[1]
            else:
                brain._goal_engine.decide.assert_not_called()
        await brain._handle_turn(first)
        assert not brain._workflow_farewell_active and not brain._pending_workflow_close
        await brain._handle_turn(ASK)
        earlier, later = brain._goal_engine.decide.await_args_list
        pending = earlier.kwargs["state"]["pending_question"]
        assert pending.startswith("The workflow is complete; the caller continued before disconnect.")
        assert QUESTION in pending and pending == later.kwargs["state"]["pending_question"] + " " + FAREWELL_RULE
        assert FAREWELL_RULE not in later.kwargs["state"]["pending_question"]
        assert len(llm.systems) == 2 and len(flow.calls) == 1
        assert spoken(brain)[before:before + 2] == [llm.reply, llm.reply]
        await finish_playback(brain)


@FOLLOWUPS
async def test_later_end_decision_is_answered_without_reusing_the_old_farewell(limit):
    async with completed(limit) as (brain, flow, llm, _):
        brain._cancel_workflow_close("caller_interruption")
        await brain._handle_turn("வணக்கம், கேளுங்க")
        assert brain._closing_followups == 1
        brain._take_decision.return_value = ConversationDecision(next_action="end_call", confidence=.99)
        await brain._handle_turn("I have found the copper strip in my display case.")
        assert len(llm.systems) == 1 and len(flow.calls) == 1
        assert not events(brain, "workflow_closing_kept")
        await finish_playback(brain)


@FOLLOWUPS
@pytest.mark.parametrize("enabled", [False, True], ids=["disabled", "timeout"])
async def test_no_decision_still_answers_the_followup(limit, enabled):
    async with completed(limit) as (brain, flow, llm, before):
        del brain._take_decision
        brain._goal_engine._enabled = enabled
        brain._goal_engine.last_fallback_reason = "timeout"
        brain._goal_engine.decide = AsyncMock(return_value=None)
        brain._cancel_workflow_close("caller_interruption")
        await brain._handle_turn(ASK)
        assert brain._goal_engine.decide.await_count == int(enabled)
        assert bool(events(brain, "orchestration_fallback")) is enabled
        assert len(llm.systems) == 1 and len(flow.calls) == 1 and spoken(brain)[before:] == [llm.reply]
        assert not brain._pending_workflow_close and not events(brain, "workflow_closing_kept")
