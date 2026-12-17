"""Synthetic turns after the platform or a workflow recorded a do-not-call request."""
import asyncio
from hashlib import sha256
from unittest.mock import AsyncMock, Mock

import pytest
from pipecat.frames.frames import (
    BotStartedSpeakingFrame, BotStoppedSpeakingFrame, InterruptionFrame, UserStartedSpeakingFrame,
)

from shared.guardrails import guardrail_reply
from shared.guardrails.engine import InputCheck
from shared.orchestration.decision_schema import ConversationDecision
from shared.orchestration.phrases import canned
from shared.orchestration.router import RouteDecision, RouteKind, TurnRouter
from tests.closing_playback import finish_playback
from tests.unit.test_brain_collection_policy import make_brain as policy_brain, snapshot
from tests.unit.test_brain_workflow_routing import consumed_result, transcript
from tests.unit.test_caller_request_runtime import request as proposal
from tests.unit.test_closing_lifecycle import REASONS, WORKFLOW, call, events, finish_turn, interrupt, spoken
from tests.unit.test_workflow_closing import DOWN, UP, cleanup, endings, fence, played, short_close_grace  # noqa: F401


DNC = "do_not_call"
FLOW_LINE = "The sundial studio has marked your preference. Farewell."
CONTACT = "వినండి"
WAIT = "तांब्याच्या घड्याळाचा क्रमांक शोधेपर्यंत जरा थांबा"
ANNOUNCE = "வெயில் கடிகாரம் பற்றி ஒரு விஷயம் கேட்க நினைத்தேன்"
ASK = "வெயில் கடிகாரம் குறித்த அழைப்புகளை நிறுத்தும் கோரிக்கை பதிவானதா?"
DETAIL = "पीतल की धूपघड़ी का रंग नीला था।"
HANGUP = "Please disconnect this call because the kiln bell rang."
REPEAT = "Do not call me about the miniature sundial again."


def assert_recorded(brain):
    assert brain._dnc and brain._recorder.disposition == DNC
    assert brain._recorder.call_state["last_disposition"] == DNC


@pytest.fixture(params=["platform", "flow"])
async def recorded(request):
    brain, flow, llm = call()
    authored = request.param == "flow"
    brain._call_context["studio_item"] = "sundial"
    flow.call_control_target = AsyncMock(return_value="sundial_stop" if authored else None)
    flow.result = {
        **consumed_result(FLOW_LINE.replace("sundial", "{{studio_item}}"), done=True),
        "callControlHandled": DNC, "closingFollowups": 2,
        "slots": {"outcome": "studio_stop"}, "terminalSetSlots": ["outcome"],
    }
    llm.reply = "Your request is recorded at the studio. Goodbye."
    goodbye = FLOW_LINE if authored else canned("dnc_ack", brain._conversation_language)
    try:
        await brain._handle_turn("Please stop calling me about the brass sundials.")
        assert_recorded(brain)
        assert spoken(brain) == [goodbye] and not llm.systems
        assert [entry["call_control"] for entry in flow.calls] == ([DNC] if authored else [])
        assert brain._workflow_farewell_active is authored
        assert brain._pending_workflow_close
        initial = list(flow.calls)
        brain._call_context["studio_item"] = "hourglass"
        brain._take_decision.reset_mock()
        brain._generate_reply = AsyncMock(wraps=brain._generate_reply)
        brain._tools = Mock(execute=AsyncMock())
        yield brain, llm, goodbye
        assert_recorded(brain)
        assert flow.calls == initial
        if authored:
            assert brain._recorder.workflow_slots["outcome"] == "studio_stop"
        assert sum(e["action"] == DNC for e in events(brain, "call_control")) == 1
        assert not events(brain, "workflow_closing_followup")
        assert not events(brain, "presence_check_answered")
        brain._tools.execute.assert_not_called()
        assert brain._generate_reply.await_count == len(llm.systems)
    finally:
        await cleanup(brain)


async def finish_dnc(brain):
    assert not brain._workflow_farewell_active
    assert brain._close_intent.kind == DNC
    assert brain._pending_workflow_close == (fence(brain).token, DNC)
    assert not events(brain, "call_completed_by_workflow")
    await finish_playback(brain)
    authored = events(brain, "call_control")[0].get("closing") == "workflow"
    expected = [{"workflow": WORKFLOW, "disposition": DNC}] if authored else []
    assert events(brain, "call_completed_by_workflow") == expected
    assert [end.reason for end in endings(brain)] == ["workflow_completed" if authored else REASONS[DNC]]


def retained(brain, by):
    assert events(brain, "closing_retained") == [{"close": DNC, "by": by}]


def assert_invited(brain, text, *, attention=False, wait=False):
    event = {"close": DNC, "by": "attention"} if attention else {"close": DNC}
    assert events(brain, "closing_reopened") == [event]
    assert not brain._close_intent and not brain._pending_workflow_close
    assert not brain._workflow_farewell_active and not endings(brain)
    assert brain._hold_active() is wait
    assert spoken(brain)[1:] == [canned("hold_ack" if wait else "invite_speak", brain._conversation_language)]
    turn = [t for t in brain._recorder.turns if t.role == "user"][-1]
    assert (turn.text, turn.route) == (text, "call_control")
    assert_recorded(brain)


@pytest.mark.parametrize("text,by,repeat", [
    pytest.param("hmm", "reaction", False, id="filler"),
    pytest.param("धन्यवाद", "reaction", False, id="thanks"),
    pytest.param(HANGUP, "caller_request", False, id="hangup"),
    pytest.param(REPEAT, "recorded", True, id="repeat"),
])
async def test_controls_and_reactions_keep_the_request_without_a_decision(recorded, text, by, repeat):
    brain, llm, goodbye = recorded
    first = fence(brain).token
    await interrupt(brain, "grace")
    await finish_turn(brain, text)
    brain._take_decision.assert_not_called()
    retained(brain, by)
    assert not llm.systems and not events(brain, "closing_reopened")
    assert spoken(brain)[1:] == ([goodbye] if repeat else [])
    await played(brain, first)
    assert not brain._workflow_close_task
    await finish_dnc(brain)


async def test_early_cut_replays_the_same_goodbye_only_once(recorded):
    brain, llm, goodbye = recorded
    for text in ("Thanks!", "Bye!"):
        await interrupt(brain, "audio")
        await finish_turn(brain, text)
        assert spoken(brain) == [goodbye, goodbye]
    brain._take_decision.assert_not_called()
    assert not llm.systems
    await finish_dnc(brain)


async def test_played_receipt_without_local_audio_marks_prevents_an_early_cut_replay(recorded):
    brain, llm, goodbye = recorded
    await played(brain)
    await brain.process_frame(UserStartedSpeakingFrame(), DOWN)
    await finish_turn(brain, "Thanks!")
    retained(brain, "reaction")
    assert not llm.systems and spoken(brain) == [goodbye]
    await finish_dnc(brain)


async def test_goodbye_owed_after_contact_can_be_cut_and_replayed_once(recorded):
    brain, llm, goodbye = recorded
    await brain._handle_turn(CONTACT)
    await brain._handle_turn("Thanks!")
    assert spoken(brain)[2:] == [goodbye]
    for text in ("Bye!", "hmm"):
        await interrupt(brain, "audio")
        await finish_turn(brain, text)
        assert spoken(brain)[2:] == [goodbye, goodbye]
    assert not llm.systems
    await finish_dnc(brain)


async def test_contact_then_acknowledgement_pays_the_goodbye_and_skips_prefetch(recorded):
    brain, llm, goodbye = recorded
    original = fence(brain).token
    was_flow = brain._workflow_farewell_active
    brain._goal_engine = Mock(enabled=True)
    brain._start_decision_prefetch(text_override=DETAIL)
    assert brain._decision_prefetch is None
    await brain._handle_turn(CONTACT)
    assert_invited(brain, CONTACT, attention=True)
    assert events(brain, "closing_resumed") == ([{"close": DNC}] if was_flow else [])
    await played(brain, original)
    assert not brain._workflow_close_task
    brain._start_decision_prefetch(text_override=DETAIL)
    assert brain._decision_prefetch is None
    await brain._handle_turn("धन्यवाद")
    assert events(brain, "closing_resumed") == [{"close": DNC}] * (1 + was_flow)
    retained(brain, "reaction")
    brain._take_decision.assert_not_called()
    assert spoken(brain)[2:] == [goodbye] and not llm.systems
    await finish_dnc(brain)


@pytest.mark.parametrize("again", ["सुनिए", HANGUP, REPEAT], ids=["contact", "hangup", "repeat"])
async def test_segment_controls_cannot_replace_a_request_after_an_invitation(recorded, again):
    brain, llm, goodbye = recorded
    await interrupt(brain, "grace")
    await finish_turn(brain, "Hello?")
    assert_invited(brain, "Hello?", attention=True)
    await brain.process_frame(BotStartedSpeakingFrame(), UP)
    await brain.process_frame(BotStoppedSpeakingFrame(), UP)
    await brain.process_frame(UserStartedSpeakingFrame(), DOWN)
    await finish_turn(brain, again)
    retained(brain, "caller_request" if again == HANGUP else "recorded")
    brain._take_decision.assert_not_called()
    assert not llm.systems and spoken(brain)[2:] == [goodbye]
    assert events(brain, "closing_resumed")[-1] == {"close": DNC}
    await finish_dnc(brain)


@pytest.mark.parametrize("next_text", ["हाँ, बताइए", CONTACT, DETAIL], ids=["go_ahead", "contact", "end_call"])
async def test_wait_ends_on_the_next_turn_and_the_call_cannot_end_on_the_wait_line(recorded, next_text):
    brain, llm, goodbye = recorded
    brain._take_decision.return_value = ConversationDecision(
        caller_request=proposal("wait", WAIT, explicit=False), next_action="end_call", confidence=.96,
    )
    await brain._handle_turn(WAIT)
    assert_invited(brain, WAIT, wait=True)
    assert events(brain, "caller_request")[0]["accepted"] and events(brain, "hold_acknowledged")
    brain._take_decision.return_value = ConversationDecision(next_action="end_call", confidence=.97)
    await brain._handle_turn(next_text)
    assert not brain._hold_active() and events(brain, "hold_ended") == [{"reason": "caller_turn"}]
    if next_text == CONTACT:
        brain._take_decision.assert_awaited_once_with(WAIT)
        retained(brain, "recorded")
    elif next_text == DETAIL:
        retained(brain, "decision")
    assert spoken(brain)[2:] == [goodbye] and not llm.systems
    await finish_dnc(brain)


async def test_answer_to_the_old_flow_after_contact_does_not_restart_it(recorded):
    brain, llm, goodbye = recorded
    await brain._handle_turn(CONTACT)
    assert_invited(brain, CONTACT, attention=True)
    brain._take_decision.return_value = ConversationDecision(
        signal="affirm", decision="yes", next_action="continue_workflow", intent="archive",
        tool_request="store_sundial", response_text="I can send another sundial.", confidence=.98,
    )
    text = "రాగి గడియారాన్ని మూడో బల్ల మీద పెట్టండి"
    await brain._handle_turn(text)
    brain._take_decision.assert_awaited_once_with(text)
    retained(brain, "recorded")
    assert not llm.systems and spoken(brain)[2:] == [goodbye]
    await finish_dnc(brain)


@pytest.mark.parametrize("announce", [False, True], ids=["question", "announcement_then_question"])
async def test_only_the_question_generates_one_restricted_answer_then_closes(recorded, announce):
    brain, llm, _ = recorded
    if announce:
        brain._take_decision.return_value = ConversationDecision(
            floor_request=True, next_action="end_call", confidence=.9,
        )
        await brain._handle_turn(ANNOUNCE)
        assert_invited(brain, ANNOUNCE)
        assert events(brain, "floor_request") == [{"accepted": True, "reason": "accepted"}]
    brain._take_decision.return_value = ConversationDecision(
        signal="question", next_action="answer", confidence=.55, floor_request=True,
    )
    await brain._handle_turn(ASK)
    assert events(brain, "closing_reopened") == [{"close": DNC}] * (1 + announce)
    assert events(brain, "floor_request")[-1] == {"accepted": False, "reason": "question_signal"}
    assert spoken(brain)[1 + announce:] == [llm.reply]
    prompt, = llm.systems
    _, instruction = prompt.split("# After the do-not-call request\n")
    assert sha256(instruction.encode()).hexdigest() == "0abdadf8649ff11c6171abe8b2368b9a125e67e76ad664c29d155d69913be0f7"
    await finish_dnc(brain)


async def test_repeated_model_request_after_an_answer_keeps_the_first_language_and_line(recorded):
    brain, llm, goodbye = recorded
    brain._take_decision.return_value = ConversationDecision(signal="question", confidence=1)
    await brain._handle_turn(ASK)
    assert brain._pending_workflow_close
    brain._conversation_language = "te-IN"
    text = "ఇక మీదట ఇత్తడి గడియారాల గురించి నా నంబరుకు ఫోన్ వద్దు"
    brain._take_decision.return_value = ConversationDecision(
        caller_request=proposal("stop_calling", text, about="all_future_calls"), floor_request=True, confidence=1,
    )
    await brain._handle_turn(text)
    assert events(brain, "caller_request")[-1]["accepted"]
    retained(brain, "recorded")
    assert len(llm.systems) == 1 and spoken(brain) == [goodbye, llm.reply, goodbye]
    await finish_dnc(brain)


@pytest.mark.parametrize("kind,by", [("end_call", "caller_request"), (None, "decision")])
async def test_explicit_end_or_end_action_wins_over_a_question_and_is_silent(recorded, kind, by):
    brain, llm, goodbye = recorded
    brain._take_decision.return_value = ConversationDecision(
        caller_request=proposal(kind, ASK) if kind else None,
        signal="question", next_action="answer" if kind else "end_call", confidence=.97,
    )
    await brain._handle_turn(ASK)
    retained(brain, by)
    assert not llm.systems and spoken(brain) == [goodbye]
    await finish_dnc(brain)


@pytest.mark.parametrize("decision", [
    pytest.param(None, id="no_decision"),
    pytest.param(TimeoutError(), id="timeout"),
    pytest.param(ValueError("simulated"), id="error"),
    pytest.param(ConversationDecision(next_action="answer", confidence=.98), id="no_signal"),
    pytest.param(ConversationDecision(signal="complaint", confidence=.95), id="concern"),
    pytest.param(ConversationDecision(signal="callback", confidence=.92), id="callback"),
])
async def test_no_question_signal_means_no_generated_reply(recorded, decision):
    brain, llm, goodbye = recorded
    if isinstance(decision, Exception):
        brain._take_decision.side_effect = decision
    else:
        brain._take_decision.return_value = decision
    await brain._handle_turn(DETAIL)
    brain._take_decision.assert_awaited_once_with(DETAIL)
    retained(brain, "recorded")
    assert spoken(brain) == [goodbye, goodbye] and not llm.systems
    await finish_dnc(brain)


async def test_engine_off_does_not_infer_a_question_from_punctuation(recorded):
    brain, llm, goodbye = recorded
    del brain._take_decision  # Use the real disabled engine.
    assert not brain._goal_engine.enabled
    await brain._handle_turn(ASK)
    retained(brain, "recorded")
    assert spoken(brain) == [goodbye, goodbye] and not llm.systems
    await finish_dnc(brain)


async def test_a_completed_flow_without_a_declared_ending_does_not_own_the_platform_goodbye():
    brain, flow, llm = call()
    try:
        flow.result = consumed_result("The sundial has been filed. Goodbye.", done=True)
        await brain._handle_workflow(RouteDecision(kind=RouteKind.WORKFLOW, action=WORKFLOW), DETAIL, 0)
        assert brain._completed_workflow == WORKFLOW
        await brain._handle_turn(REPEAT)
        await brain._handle_turn(CONTACT)
        await brain._handle_turn(DETAIL)
        assert len(flow.calls) == 1 and not llm.systems
        assert spoken(brain)[1:] == [canned(k, brain._conversation_language)
                                    for k in ("dnc_ack", "invite_speak", "dnc_ack")]
        assert_recorded(brain)
        await finish_dnc(brain)
    finally:
        await cleanup(brain)


async def test_input_guard_precedes_both_models(recorded):
    brain, llm, _ = recorded
    brain._guardrails.check_user_input = Mock(return_value=InputCheck(blocked=True, reply_key="blocked"))
    await brain._handle_turn(ASK)
    brain._take_decision.assert_not_called()
    assert not llm.systems and events(brain, "closing_reopened") == [{"close": DNC}]
    assert spoken(brain)[1:] == [guardrail_reply("blocked", brain._conversation_language)]
    await finish_dnc(brain)


@pytest.mark.parametrize("resume", [False, True], ids=["silence", "caller_returns"])
async def test_silence_can_finish_but_cannot_take_the_next_caller_turn(recorded, resume):
    brain, llm, goodbye = recorded
    await brain._handle_turn(CONTACT)
    assert_invited(brain, CONTACT, attention=True)
    for _ in range(brain._silence_policy.max_prompts + 1):
        await brain._on_silence_timeout()
    assert brain._close_intent.kind == "no_response"
    assert_recorded(brain)
    if resume:
        token = fence(brain).token
        await played(brain)
        await brain._handle_turn("हाँ")
        assert events(brain, "closing_cancelled")[-1] == {"close": "no_response", "reason": "caller_turn"}
        assert events(brain, "closing_resumed")[-1] == {"close": DNC}
        assert brain._hearing_probe_pending is None
        retained(brain, "reaction")
        assert spoken(brain)[-1] == goodbye
        await played(brain, token)
        assert not brain._workflow_close_task
        await finish_dnc(brain)
    else:
        await finish_playback(brain)
        assert [end.reason for end in endings(brain)] == [REASONS["no_response"]]
    assert not llm.systems
    brain._take_decision.assert_not_called()


@pytest.mark.parametrize("path", ["played", "shutdown", "turn"])
async def test_collections_policy_cannot_replace_the_recorded_disposition(path):
    brain = policy_brain(context=snapshot(), verified=True)
    try:
        await brain._begin_do_not_call(None)
        await brain._handle_turn(CONTACT)
        assert_recorded(brain)
        brain._recorder.call_state.update(last_disposition="previous", reference="brass")
        if path == "turn":
            # A pending transfer still uses ordinary turn bookkeeping.
            brain._transfer_requested = True
            brain._policy.plan_turn = Mock(wraps=brain._policy.plan_turn)
            await brain._handle_turn("Please call back tomorrow morning about the studio clock.")
            brain._policy.plan_turn.assert_called_once()
        else:
            await brain._close_call_completed("studio_complete")
            assert brain._close_intent.kind == "policy"
            if path == "played":
                await finish_playback(brain)
            else:
                brain.begin_shutdown()
            assert events(brain, "call_completed_by_policy") == [
                {"disposition": DNC, "completion_reason": "studio_complete"},
            ]
        assert brain._policy.disposition() != DNC
        assert_recorded(brain)
        assert brain._recorder.call_state["reference"] == "brass"
    finally:
        await cleanup(brain)


async def test_flow_interrupted_after_recording_before_delivery_uses_platform_goodbye():
    brain, flow, llm = call()
    flow.call_control_target = AsyncMock(return_value="sundial_stop")
    entered = asyncio.Event()

    async def pending_ending(**turn):
        flow.calls.append(turn)
        entered.set()
        await asyncio.Future()  # The caller interrupts while the flow is still running.

    flow.handle_turn_detailed = pending_ending
    try:
        brain._pending_segments.append(REPEAT)
        await brain._consume_pending_turn()
        first = brain._generation
        await asyncio.wait_for(entered.wait(), timeout=2)
        assert_recorded(brain)
        assert not spoken(brain) and brain._dnc_intent is None
        assert events(brain, "call_control") == [{"action": DNC, "closing": "workflow"}]

        await brain.process_frame(InterruptionFrame(), DOWN)
        assert first.cancelled()
        await finish_turn(brain, DETAIL)
        assert spoken(brain) == [canned("dnc_ack", brain._conversation_language)]
        assert events(brain, "closing_resumed") == [{"close": DNC}]
        retained(brain, "recorded")
        assert [entry["call_control"] for entry in flow.calls] == [DNC] and not llm.systems
        await finish_playback(brain)
        assert [end.reason for end in endings(brain)] == [REASONS[DNC]]
        assert not events(brain, "call_completed_by_workflow")
        assert_recorded(brain)
    finally:
        await cleanup(brain)


async def test_turn_after_dnc_invitation_keeps_an_earlier_clarified_fragment_separate():
    brain, flow, llm = call()
    brain._active_workflow = None
    brain._pending_workflow_question = ""
    brain._config.greeting = ""  # No pending opening question for the fragment to answer.
    brain._router = TurnRouter(intents=[{
        "name": "archive", "route": f"workflow:{WORKFLOW}", "samples": ["yes"],
    }])
    flow.call_control_target = AsyncMock(return_value="sundial_stop")
    flow.result = {**consumed_result(FLOW_LINE, done=True), "callControlHandled": DNC}
    brain._take_decision.return_value = None
    try:
        fragment = "Brass spokes"
        await brain._handle_turn(fragment)
        assert spoken(brain) == [canned("clarify", brain._conversation_language)]
        await brain._handle_turn(REPEAT)
        await brain._handle_turn(CONTACT)
        assert_recorded(brain)
        assert brain._close_intent is None and brain._pending_workflow_close is None
        assert spoken(brain)[1:] == [FLOW_LINE, canned("invite_speak", brain._conversation_language)]
        assert brain._clarify_rollback[0] == fragment

        brain._take_decision.reset_mock()
        await finish_turn(brain, DETAIL)
        assert not events(brain, "clarify_fragment_merged")
        assert not any(event["type"] == "turn_rewound" for event in brain._notified)
        brain._take_decision.assert_awaited_once_with(DETAIL)
        assert [t.text for t in brain._recorder.turns if t.role == "user"] == [fragment, REPEAT, CONTACT, DETAIL]
        assert spoken(brain)[3:] == [FLOW_LINE] and len(flow.calls) == 1 and not llm.systems
        await finish_dnc(brain)
    finally:
        await cleanup(brain)


async def test_pickup_hello_during_unplayed_opening_belongs_to_the_recorded_request():
    brain, flow, llm = call()
    brain._active_workflow = None
    brain._pending_workflow_question = ""
    greeting = "Welcome to the sundial workshop. Is the brass dial ready?"
    try:
        await brain._say_opening_greeting(greeting)
        # The fast request final and the hello can both arrive without a speech-start frame.
        await brain.process_frame(transcript(REPEAT), DOWN)
        assert_recorded(brain)
        old = fence(brain).token
        hello = "Hello?"
        assert brain._pickup_hello_pending(hello)
        assert not any(brain._opening_greeting[key] for key in ("heard", "interrupted", "failed"))

        await finish_turn(brain, hello)
        assert not events(brain, "pickup_hello_answered")
        assert events(brain, "closing_reopened") == [{"close": DNC, "by": "attention"}]
        assert [t.route for t in brain._recorder.turns if t.role == "user"] == ["call_control", "call_control"]
        assert spoken(brain) == [greeting, canned("dnc_ack", brain._conversation_language),
                                 canned("invite_speak", brain._conversation_language)]
        brain._take_decision.assert_not_called()
        assert not flow.calls and not llm.systems
        await played(brain, old)
        assert not brain._workflow_close_task and not brain._pending_workflow_close
    finally:
        await cleanup(brain)
