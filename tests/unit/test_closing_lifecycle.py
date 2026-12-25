"""The ordinary call stays open until the ordered goodbye has played."""

import asyncio
import time
from unittest.mock import AsyncMock, Mock

import pytest
from pipecat.clocks.system_clock import SystemClock
from pipecat.frames.frames import (
    BotStartedSpeakingFrame, BotStoppedSpeakingFrame, EndWorkerFrame,
    InterruptionFrame, StartFrame, TextFrame, UserStartedSpeakingFrame, UserStoppedSpeakingFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineParams, PipelineWorker
from pipecat.processors.frame_processor import FrameProcessorSetup
from pipecat.transports.websocket.fastapi import FastAPIWebsocketParams
from pipecat.utils.asyncio.task_manager import TaskManager

from shared.guardrails.engine import InputCheck
from shared.orchestration.decision_schema import ConversationDecision
from shared.orchestration.phrases import canned
from shared.orchestration.router import RouteDecision, RouteKind
from tests.closing_playback import finish_playback, finish_transfer_announcement, transfer_fences
from tests.golden.assembly.clock import VirtualLoop
from tests.unit.test_brain_collection_policy import make_brain as policy_brain, snapshot
from tests.unit.test_brain_goal_end_call import WRONG_PERSON, opted_in, survey_brain
from tests.unit.test_brain_workflow_routing import (
    _LLMStub, _WorkflowStub, consumed_result, make_brain, settle, transcript,
)
from tests.unit.test_filler_interruption_pipeline import InterruptSocket, until
from tests.unit.test_filler_websocket_cleanup import ObservedOutput
from tests.unit.test_latency_ack_pipeline import Provider, Recorder, Router, _run_worker
from tests.unit.test_workflow_closing import (
    DOWN, UP, cleanup, closing_brain, endings, fence, played, short_close_grace,
)
from voice_runtime import closing_lifecycle, transfer_lifecycle
from voice_runtime.brain import ConversationBrain
from voice_runtime.closing import ClosingPlaybackObserver
from voice_runtime.frames import WorkflowClosingFrame, WorkflowClosingPlayedFrame
from voice_runtime.serializer import RawPCMSerializer


REASONS = {
    "hangup": "caller_hangup_request", "no_response": "no_response",
    "do_not_call": "do_not_call_request", "decision": "decision_end_call",
    "policy": "policy_completed",
}
QUESTION = "Should the copper sample be archived?"
QUESTION_TURN = "Which drawer contains the copper sample?"
REPLY = "The sample is in the amber drawer."
WORKFLOW = "sample_archive"
REQUESTS = {
    "hangup": ("Please disconnect the call.", "hangup_ack"),
    "do_not_call": ("Please remove my number.", "dnc_ack"),
}


def call():
    flow = _WorkflowStub(consumed_result("The sample is labelled.", done=False))
    llm = _LLMStub(reply=REPLY)
    brain = make_brain(workflow_engine=flow, llm=llm)
    brain._recorder.call_state = {}
    brain._active_workflow = WORKFLOW
    brain._pending_workflow_question = QUESTION
    brain._take_decision = AsyncMock(return_value=ConversationDecision(
        next_action="continue_workflow", scope="in_scope", confidence=1,
    ))
    return brain, flow, llm


def events(brain, name):
    return [data for kind, data in brain._recorder.events if kind == name]


def spoken(brain):
    return [f.text for f in brain._pushed if type(f) is TextFrame]


async def begin(brain, kind):
    if kind == "no_response":
        await brain._end_call_no_response()
    elif kind == "hangup":
        await brain._begin_hangup(None)
    elif kind == "do_not_call":
        await brain._begin_do_not_call(None)
    elif kind == "policy":
        await brain._close_call_completed("sample_complete")
    else:
        await brain._close_call_by_decision("sample_complete")


async def begin_with_audio(brain, kind):
    if kind in ("policy", "decision"):
        await brain._say("The sample is filed. Goodbye.")
    await begin(brain, kind)


async def interrupt(brain, phase):
    token = fence(brain).token
    await brain.process_frame(BotStartedSpeakingFrame(), UP)
    if phase == "grace":
        await brain.process_frame(BotStoppedSpeakingFrame(), UP)
        await played(brain)
    await brain.process_frame(UserStartedSpeakingFrame(), DOWN)
    await brain.process_frame(InterruptionFrame(), DOWN)
    if phase == "audio":
        await brain.process_frame(BotStoppedSpeakingFrame(), UP)
    await played(brain, token)
    assert brain._workflow_close_task is None and not brain._closing


async def finish_turn(brain, text):
    await brain.process_frame(transcript(text), DOWN)
    await brain.process_frame(UserStoppedSpeakingFrame(), DOWN)
    if brain._pending_segments:
        await brain._consume_pending_turn()
    if brain._generation is not None:
        await brain._generation


async def caller_start(brain):
    await brain.process_frame(UserStartedSpeakingFrame(), DOWN)
    interruption = InterruptionFrame()
    await brain.process_frame(interruption, DOWN)
    return interruption


def preparing_reply(brain):
    brain._open_turn.text = QUESTION_TURN
    brain._generation = asyncio.create_task(asyncio.Event().wait())
    return brain._generation


@pytest.mark.parametrize("kind", REQUESTS)
@pytest.mark.parametrize("phase", ["audible", "preparing"])
async def test_request_final_precedes_its_own_start(kind, phase):
    brain, _, _ = call()
    text, goodbye = REQUESTS[kind]
    try:
        if phase == "audible":
            await brain.process_frame(BotStartedSpeakingFrame(), UP)
        else:
            previous = preparing_reply(brain)
        await brain.process_frame(transcript(text), DOWN)
        assert events(brain, "closing_started") == [{"close": kind}]
        assert not spoken(brain) and not any(isinstance(f, InterruptionFrame) for f in brain._pushed)
        if phase == "preparing":
            assert previous.cancelled()
            assert events(brain, "generation_cancelled") == [{"reason": kind}]
        if kind == "do_not_call":
            assert brain._recorder.disposition == "do_not_call"
            assert brain._recorder.call_state["last_disposition"] == "do_not_call"
        continuation = brain._close_intent.request_start.continuation
        await brain.process_frame(UserStartedSpeakingFrame(), DOWN)
        assert not spoken(brain) and not events(brain, "closing_cancelled")
        interruption = InterruptionFrame()
        await brain.process_frame(interruption, DOWN)
        await continuation
        assert not events(brain, "closing_cancelled")
        waited, = events(brain, "closing_goodbye_waited")
        assert waited["by"] == "start" and waited["ms"] >= 0
        clears = [i for i, f in enumerate(brain._pushed) if isinstance(f, InterruptionFrame)]
        assert len(clears) == 2 and brain._pushed[clears[0]] is interruption
        assert clears[1] < next(i for i, f in enumerate(brain._pushed) if type(f) is TextFrame)
        assert spoken(brain) == [canned(goodbye, brain._conversation_language)]
        await brain.process_frame(UserStoppedSpeakingFrame(), DOWN)
        if phase == "audible":
            await brain.process_frame(BotStoppedSpeakingFrame(), UP)
        await finish_playback(brain)
        assert [f.reason for f in endings(brain)] == [REASONS[kind]]
        assert events(brain, "call_control") == [{"action": kind}]
        if kind == "do_not_call":
            assert brain._recorder.disposition == "do_not_call"
            assert brain._recorder.call_state["last_disposition"] == "do_not_call"
    finally:
        await cleanup(brain)


@pytest.mark.parametrize("paired", [False, True], ids=["alone", "first"])
async def test_interruption_releases_goodbye_only_after_push(paired):
    brain, _, _ = call()
    interruption = InterruptionFrame()
    push = brain.push_frame

    async def slow_push(frame, direction=None):
        if frame is interruption:
            # Give a prematurely released continuation a chance to overtake this frame.
            await settle()
            assert not spoken(brain)
            assert not any(isinstance(f, InterruptionFrame) for f in brain._pushed)
        await push(frame, direction)

    brain.push_frame = slow_push
    try:
        await brain.process_frame(BotStartedSpeakingFrame(), UP)
        await brain.process_frame(transcript(REQUESTS["hangup"][0]), DOWN)
        continuation = brain._close_intent.request_start.continuation
        await brain.process_frame(interruption, DOWN)
        if paired:
            await brain.process_frame(UserStartedSpeakingFrame(), DOWN)
        assert not events(brain, "closing_cancelled")
        await continuation
        waited, = events(brain, "closing_goodbye_waited")
        assert waited["by"] == "start"
        assert spoken(brain) == [canned("hangup_ack", brain._conversation_language)]
        caller = next(i for i, f in enumerate(brain._pushed) if f is interruption)
        assert caller < next(i for i, f in enumerate(brain._pushed) if type(f) is TextFrame)
        if paired:
            await brain.process_frame(UserStoppedSpeakingFrame(), DOWN)
        await brain.process_frame(BotStoppedSpeakingFrame(), UP)
        await finish_playback(brain)
        assert not events(brain, "closing_cancelled")
        assert [f.reason for f in endings(brain)] == [REASONS["hangup"]]
    finally:
        await cleanup(brain)


async def test_already_started_request_speaks_immediately():
    brain, _, _ = call()
    try:
        await brain.process_frame(BotStartedSpeakingFrame(), UP)
        await caller_start(brain)
        await brain.process_frame(transcript(REQUESTS["hangup"][0]), DOWN)
        assert spoken(brain) == [canned("hangup_ack", brain._conversation_language)]
        assert not events(brain, "closing_goodbye_waited")
        await brain.process_frame(BotStoppedSpeakingFrame(), UP)
        await brain.process_frame(UserStoppedSpeakingFrame(), DOWN)
        await finish_playback(brain)
        assert [f.reason for f in endings(brain)] == [REASONS["hangup"]]
    finally:
        await cleanup(brain)


@pytest.mark.parametrize("clear_ms", [0, 120])
def test_missing_start_releases_goodbye_at_300_ms_from_final(monkeypatch, clear_ms):
    loop = VirtualLoop()
    monkeypatch.setattr(time, "monotonic", loop.time)
    brain, _, _ = call()
    clearing, release = pause_filler(brain)

    async def request():
        await brain.process_frame(BotStartedSpeakingFrame(), UP)
        await brain.process_frame(transcript(REQUESTS["hangup"][0]), DOWN)

    try:
        handling = loop.create_task(request())
        loop.drain()
        assert clearing.is_set() and not spoken(brain)
        loop.advance(clear_ms)
        release.set()
        loop.drain()
        handling.result()  # The frame path returned while the timer was still armed.
        loop.advance(299)
        assert not spoken(brain)
        loop.advance(300)
        assert spoken(brain) == [canned("hangup_ack", brain._conversation_language)]
        assert events(brain, "closing_goodbye_waited") == [{"ms": 300, "by": "bound"}]
        assert fence(brain).token == 1
    finally:
        brain.begin_shutdown()
        loop.finish()
        loop.close()


def pause_filler(brain):
    clearing, release = asyncio.Event(), asyncio.Event()
    original = brain._cancel_latency_filler

    async def clear(reason):
        if reason == "hangup":
            clearing.set()
            await release.wait()
        await original(reason)

    brain._cancel_latency_filler = clear
    return clearing, release


async def test_request_start_during_filler_clear_uses_real_pipecat_queues(monkeypatch):
    # A real InterruptionFrame can cancel the SDK's non-system handler mid-clear.
    brain, _, _ = call()
    await brain.setup(FrameProcessorSetup(clock=SystemClock(), task_manager=TaskManager(), pipeline_worker=None))
    clearing, release = pause_filler(brain)
    monkeypatch.setattr(closing_lifecycle, "_REQUEST_START_BOUND_S", 60)
    handler = None

    async def send(frame):
        done = asyncio.Event()

        async def processed(*_):
            done.set()

        await brain.queue_frame(frame, DOWN, processed)
        await done.wait()

    try:
        async with asyncio.timeout(2):
            await send(StartFrame())
            previous = preparing_reply(brain)
            final = transcript(REQUESTS["hangup"][0])
            handler = asyncio.create_task(send(final))
            await clearing.wait()
            assert previous.cancelled()
            await send(UserStartedSpeakingFrame())
            await send(InterruptionFrame())
            assert not events(brain, "closing_cancelled") and not spoken(brain)
            release.set()
            await handler
            assert final.interruptible
            assert spoken(brain) == [canned("hangup_ack", brain._conversation_language)]
            assert not events(brain, "closing_goodbye_waited")
            await send(UserStoppedSpeakingFrame())
            await finish_playback(brain)
            assert [f.reason for f in endings(brain)] == [REASONS["hangup"]]
    finally:
        release.set()
        if handler is not None and not handler.done():
            handler.cancel()
            await asyncio.gather(handler, return_exceptions=True)
        await brain.cleanup()


async def test_next_start_after_own_start_can_reopen_before_goodbye():
    brain, flow, _ = call()
    clearing, release = pause_filler(brain)
    preparing_reply(brain)
    handler = asyncio.create_task(brain.process_frame(transcript(REQUESTS["hangup"][0]), DOWN))
    try:
        async with asyncio.timeout(2):
            await clearing.wait()
            await caller_start(brain)
            assert not events(brain, "closing_cancelled")
            await brain.process_frame(UserStoppedSpeakingFrame(), DOWN)
            await caller_start(brain)
            release.set()
            await handler
        assert events(brain, "closing_cancelled") == [{"close": "hangup", "reason": "caller_interruption"}]
        assert not spoken(brain) and not any(isinstance(f, WorkflowClosingFrame) for f in brain._pushed)
        await finish_turn(brain, QUESTION_TURN)
        assert events(brain, "closing_reopened") == [{"close": "hangup"}]
        assert flow.calls[-1]["user_text"] == QUESTION_TURN and not endings(brain)
    finally:
        release.set()
        await asyncio.gather(handler, return_exceptions=True)
        await cleanup(brain)


async def test_new_start_before_goodbye_then_reaction_keeps_one_unheard_goodbye():
    brain, _, _ = call()
    clearing, release = pause_filler(brain)
    await brain.process_frame(BotStartedSpeakingFrame(), UP)
    handler = asyncio.create_task(brain.process_frame(transcript(REQUESTS["hangup"][0]), DOWN))
    try:
        async with asyncio.timeout(2):
            await clearing.wait()
            await caller_start(brain)
            await brain.process_frame(UserStoppedSpeakingFrame(), DOWN)
            # Only the displaced reply has played. Its stop cannot count as a heard goodbye.
            await brain.process_frame(BotStoppedSpeakingFrame(), UP)
            assert brain._reply_audio_started_at is not None and not events(brain, "closing_cancelled")
            await caller_start(brain)
            release.set()
            await handler
        assert events(brain, "closing_cancelled") == [{"close": "hangup", "reason": "caller_interruption"}]
        assert not spoken(brain)
        await finish_turn(brain, "Thank you.")
        assert events(brain, "closing_retained") == [{"close": "hangup", "by": "reaction"}]
        assert spoken(brain) == [canned("hangup_ack", brain._conversation_language)]
        await finish_playback(brain)
        assert [f.reason for f in endings(brain)] == [REASONS["hangup"]]
    finally:
        release.set()
        await asyncio.gather(handler, return_exceptions=True)
        await cleanup(brain)


def test_superseding_dnc_keeps_first_request_deadline(monkeypatch):
    loop = VirtualLoop()
    monkeypatch.setattr(time, "monotonic", loop.time)
    brain, _, _ = call()

    def send(frame, direction):
        handling = loop.create_task(brain.process_frame(frame, direction))
        loop.drain()
        handling.result()

    try:
        send(BotStartedSpeakingFrame(), UP)
        send(transcript(REQUESTS["hangup"][0]), DOWN)
        loop.advance(200)
        send(transcript(REQUESTS["do_not_call"][0]), DOWN)
        assert events(brain, "closing_started") == [{"close": "hangup"}, {"close": "do_not_call"}]
        loop.advance(299)
        assert not spoken(brain)
        loop.advance(300)
        assert spoken(brain) == [canned("dnc_ack", brain._conversation_language)]
        assert events(brain, "closing_goodbye_waited") == [{"ms": 100, "by": "bound"}]
        loop.advance(500)
        assert len(spoken(brain)) == 1
        assert [f.token for f in brain._pushed if isinstance(f, WorkflowClosingFrame)] == [2]
    finally:
        brain.begin_shutdown()
        loop.finish()
        loop.close()


@pytest.mark.parametrize("phase", ["audible", "preparing"])
async def test_dnc_supersedes_waiting_hangup(phase):
    brain, _, _ = call()
    try:
        if phase == "audible":
            await brain.process_frame(BotStartedSpeakingFrame(), UP)
        else:
            preparing_reply(brain)
        await brain.process_frame(transcript(REQUESTS["hangup"][0]), DOWN)
        replaced = brain._close_intent.request_start.continuation
        await brain.process_frame(transcript(REQUESTS["do_not_call"][0]), DOWN)
        current = brain._close_intent.request_start.continuation
        assert brain._recorder.disposition == "do_not_call" and not spoken(brain)
        await caller_start(brain)
        await current
        assert replaced.cancelled()
        assert spoken(brain) == [canned("dnc_ack", brain._conversation_language)]
        assert len(events(brain, "closing_goodbye_waited")) == 1
        assert [f.token for f in brain._pushed if isinstance(f, WorkflowClosingFrame)] == [2]
        await brain.process_frame(UserStoppedSpeakingFrame(), DOWN)
        if phase == "audible":
            await brain.process_frame(BotStoppedSpeakingFrame(), UP)
        await finish_playback(brain)
        assert [f.reason for f in endings(brain)] == [REASONS["do_not_call"]]
        assert events(brain, "call_control") == [{"action": "do_not_call"}]
    finally:
        await cleanup(brain)


@pytest.mark.parametrize("kind", REQUESTS)
async def test_shutdown_drops_waiting_goodbye_but_keeps_request(kind):
    brain, _, _ = call()
    await brain.process_frame(BotStartedSpeakingFrame(), UP)
    text, _ = REQUESTS[kind]
    await brain.process_frame(transcript(text), DOWN)
    continuation = brain._close_intent.request_start.continuation
    await settle()  # Let the continuation arm its deadline before shutdown.
    await brain.process_frame(UserStartedSpeakingFrame(), DOWN)
    brain.begin_shutdown()
    await brain.cleanup()
    await asyncio.gather(continuation, return_exceptions=True)
    assert continuation.cancelled()
    assert brain._pending_workflow_close is None and brain._close_intent is None
    assert not spoken(brain) and not endings(brain) and not events(brain, "closing_goodbye_waited")
    assert [turn.text for turn in brain._recorder.turns if turn.role == "user"] == [text]
    assert events(brain, "call_control") == [{"action": kind}]
    if kind == "do_not_call":
        assert brain._recorder.call_state["last_disposition"] == "do_not_call"


@pytest.mark.parametrize("audio", ["stopped", "early_cut", "not_started", "stopped_then_question"])
async def test_retention_uses_goodbye_audio_before_played_receipt(audio):
    brain, _, _ = call()
    try:
        await begin(brain, "hangup")
        first = fence(brain).token
        if audio != "not_started":
            await brain.process_frame(BotStartedSpeakingFrame(), UP)
        if audio == "early_cut":
            brain._reply_played_seconds = Mock(return_value=0.08)
        if audio in ("stopped", "stopped_then_question"):
            await brain.process_frame(BotStoppedSpeakingFrame(), UP)
        await caller_start(brain)
        assert brain._close_intent.cut_seconds == {"early_cut": 0.08, "not_started": 0.0}.get(audio)
        if audio == "early_cut":
            await brain.process_frame(BotStoppedSpeakingFrame(), UP)
        await played(brain, first)
        assert brain._workflow_close_task is None
        if audio == "stopped_then_question":
            await finish_turn(brain, QUESTION_TURN)
            assert events(brain, "closing_reopened") == [{"close": "hangup"}]
            assert not events(brain, "closing_retained") and not endings(brain)
            assert spoken(brain).count(canned("hangup_ack", brain._conversation_language)) == 1
        else:
            await finish_turn(brain, "Thank you.")
            assert events(brain, "closing_retained") == [{"close": "hangup", "by": "reaction"}]
            assert spoken(brain) == [canned("hangup_ack", brain._conversation_language)] * (
                1 if audio == "stopped" else 2)
            await finish_playback(brain)
            assert [f.reason for f in endings(brain)] == [REASONS["hangup"]]
    finally:
        await cleanup(brain)


@pytest.mark.parametrize("kind", REASONS)
async def test_commit_exactly_once_after_played_grace(kind):
    brain, _, _ = call()
    try:
        await begin_with_audio(brain, kind)
        assert len(spoken(brain)) == 1
        assert events(brain, "closing_started") == [{"close": kind}]
        assert not brain._closing and not endings(brain)
        if kind == "do_not_call":
            assert events(brain, "call_control") == [{"action": "do_not_call"}]
        else:
            assert not events(brain, "call_control")
        assert not events(brain, "call_completed_by_policy")
        assert not events(brain, "call_completed_by_decision")
        await played(brain)
        task = brain._workflow_close_task
        await played(brain)
        assert brain._workflow_close_task is task and not brain._closing
        await task
        for other in REASONS:
            await begin(brain, other)
        await played(brain)
        await brain.process_frame(transcript("One more detail about the drawer."), DOWN)
        assert len(events(brain, "post_hangup_transcript_dropped")) == 1
        assert [frame.reason for frame in endings(brain)] == [REASONS[kind]]
        if kind == "policy":
            assert events(brain, "call_completed_by_policy") == [
                {"disposition": None, "completion_reason": "sample_complete"}]
        elif kind == "decision":
            assert events(brain, "call_completed_by_decision") == [{"reason": "sample_complete"}]
        else:
            assert len(events(brain, "call_control")) == 1
    finally:
        await cleanup(brain)


@pytest.mark.parametrize("kind", ["hangup", "do_not_call", "policy", "decision"])
@pytest.mark.parametrize("phase", ["audio", "grace"])
async def test_reaction_retains_without_a_decision_or_flow(kind, phase):
    brain, flow, _ = call()
    try:
        await begin_with_audio(brain, kind)
        await interrupt(brain, phase)
        await finish_turn(brain, "Thank you.")
        assert events(brain, "closing_retained") == [{"close": kind, "by": "reaction"}]
        brain._take_decision.assert_not_called()
        assert not flow.calls
        assert len(spoken(brain)) == (2 if phase == "audio" else 1)
        if phase == "audio":
            await interrupt(brain, phase)
            await finish_turn(brain, "Goodbye.")
            assert len(spoken(brain)) == 2
        await finish_playback(brain)
        assert [f.reason for f in endings(brain)] == [REASONS[kind]]
    finally:
        await cleanup(brain)


@pytest.mark.parametrize("kind", REASONS)
@pytest.mark.parametrize("phase", ["audio", "grace"])
async def test_substantive_turn_reopens_with_original_context(kind, phase):
    brain, flow, llm = call()
    if kind == "policy":
        brain = policy_brain(context=snapshot())
        policy = brain._policy
        policy.wrong_party = True
        policy.mark_closed = Mock(wraps=policy.mark_closed)
        policy.plan_turn = Mock(wraps=policy.plan_turn)
    if kind in ("policy", "do_not_call"):
        brain._take_decision = AsyncMock(return_value=ConversationDecision(
            next_action="answer", signal="question", confidence=1))
    try:
        await begin_with_audio(brain, kind)
        await interrupt(brain, phase)
        await finish_turn(brain, QUESTION_TURN)
        assert not endings(brain)
        assert events(brain, "closing_reopened") == [{"close": kind}]
        if kind == "policy":
            assert brain._policy is policy and policy.wrong_party
            policy.plan_turn.assert_called_once()
            policy.mark_closed.assert_not_called()
        elif kind == "do_not_call":
            assert brain._active_workflow is None and not flow.calls and brain._dnc
            assert brain._recorder.disposition == "do_not_call"
            assert brain._recorder.call_state["last_disposition"] == "do_not_call"
            assert "request is recorded and stays" in llm.systems[-1]
            assert "Do not make, repeat or hint at an offer" in llm.systems[-1]
            assert brain._pending_workflow_close is not None
            await finish_playback(brain)
            assert len(events(brain, "call_control")) == 1
        else:
            assert brain._active_workflow == WORKFLOW
            assert [entry["user_text"] for entry in flow.calls] == [QUESTION_TURN]
            assert not events(brain, "scope_redirect")
            if kind != "no_response":
                brain._take_decision.assert_awaited_once_with(QUESTION_TURN)
    finally:
        await cleanup(brain)


@pytest.mark.parametrize("decision", [None, TimeoutError(), ValueError("synthetic failure")])
async def test_no_decision_reopens(decision):
    brain, flow, _ = call()
    states = []

    async def decide(text):
        states.append(brain._orchestration_state())
        if isinstance(decision, Exception):
            raise decision
        return decision

    brain._take_decision = AsyncMock(side_effect=decide)
    try:
        await begin(brain, "hangup")
        await interrupt(brain, "grace")
        await finish_turn(brain, QUESTION_TURN)
        assert len(states) == 1
        assert states[0]["call_connected"] and states[0]["closing_interrupted"]
        assert QUESTION in states[0]["pending_question"]
        assert events(brain, "closing_reopened") and not endings(brain)
        assert flow.calls and not brain._pending_workflow_close
    finally:
        await cleanup(brain)


@pytest.mark.parametrize("kind,action", [
    ("hangup", "end_call"), ("decision", "end_call"), ("decision", "continue_workflow"),
    ("decision", "redirect_to_goal"),
])
async def test_wrong_person_followup_uses_decision_once(kind, action):
    brain, llm = survey_brain(opted_in())
    brain.cancel_task = make_brain().cancel_task
    try:
        brain._take_decision = AsyncMock(return_value=ConversationDecision.model_validate(WRONG_PERSON))
        if kind == "decision":
            await brain._handle_turn("The sample was issued to someone else.")
        else:
            await begin(brain, kind)
        original = len(llm.systems)
        brain._take_decision = AsyncMock(return_value=ConversationDecision(
            next_action=action, signal="affirm", confidence=1,
            scope="out_of_scope" if action == "redirect_to_goal" else "in_scope",
        ))
        await interrupt(brain, "grace")
        await finish_turn(brain, "Aa okay.")
        brain._take_decision.assert_awaited_once()
        assert not events(brain, "scope_redirect")
        if action == "end_call":
            assert len(llm.systems) == original
            assert events(brain, "closing_retained")[-1]["by"] == "decision"
        elif action == "continue_workflow":
            assert not brain._pending_workflow_close
            assert events(brain, "orchestration_turn")[-1]["route"] == "clarify"
            assert spoken(brain)[-1] == canned("clarify", brain._conversation_language)
            return
        else:
            assert "# Ending the call" in llm.systems[-1]
            assert len(llm.systems) == original + 1
        await finish_playback(brain)
    finally:
        await cleanup(brain)


@pytest.mark.parametrize("answer,reask", [("nahi", True), ("yes", False)])
async def test_content_free_answer_never_reaches_the_previous_ask(answer, reask):
    brain, flow, _ = call()
    brain._deterministic_answers = True
    try:
        await begin(brain, "hangup")
        await interrupt(brain, "grace")
        await finish_turn(brain, answer)
        assert not flow.calls
        if reask:
            brain._take_decision.assert_awaited_once()
            assert QUESTION in spoken(brain)[-1]
            assert events(brain, "presence_check_answered")
        else:
            brain._take_decision.assert_not_awaited()
            assert events(brain, "closing_retained")[-1]["by"] == "reaction"
    finally:
        await cleanup(brain)


async def test_no_response_ladder_runs_again_after_a_caller_returns():
    brain, flow, _ = call()
    async def ladder():
        for _ in range(brain._silence_policy.max_prompts + 1):
            await brain._on_silence_timeout()
        assert brain._pending_workflow_close is not None
    try:
        await ladder()
        await interrupt(brain, "grace")
        await finish_turn(brain, "I can hear you.")
        assert QUESTION in spoken(brain)[-1] and not flow.calls
        await ladder()
        await interrupt(brain, "audio")
        await finish_turn(brain, QUESTION_TURN)
        assert flow.calls[-1]["user_text"] == QUESTION_TURN
        await ladder()
        await finish_playback(brain)
        assert [f.reason for f in endings(brain)] == ["no_response"]
        assert len(events(brain, "silence_prompt")) == 3 * brain._silence_policy.max_prompts
    finally:
        await cleanup(brain)


async def test_five_reopenings_then_a_reaction():
    brain, flow, _ = call()
    try:
        for sample in ("bronze", "gold", "silver", "zinc", "tin"):
            await begin(brain, "hangup")
            await interrupt(brain, "grace")
            await finish_turn(brain, f"Where is the {sample} drawer?")
            assert not brain._pending_workflow_close
        assert len(flow.calls) == 5 and len(events(brain, "closing_reopened")) == 5
        await begin(brain, "hangup")
        await interrupt(brain, "grace")
        await finish_turn(brain, "Bye.")
        await finish_playback(brain)
        assert len(endings(brain)) == 1
    finally:
        await cleanup(brain)


async def test_duplicate_and_superseding_requests():
    brain, _, _ = call()
    try:
        await begin(brain, "no_response")
        first = fence(brain).token
        await brain._on_silence_timeout()
        assert fence(brain).token == first and len(spoken(brain)) == 1
        await brain.process_frame(BotStartedSpeakingFrame(), UP)
        await brain.process_frame(transcript("Please hang up."), DOWN)
        continuation = brain._close_intent.request_start.continuation
        await brain.process_frame(UserStartedSpeakingFrame(), DOWN)
        await brain.process_frame(InterruptionFrame(), DOWN)
        await brain.process_frame(UserStoppedSpeakingFrame(), DOWN)
        await continuation
        await brain.process_frame(transcript("Disconnect the call."), DOWN)
        assert len(spoken(brain)) == 2
        await played(brain, first)
        assert brain._workflow_close_task is None
        await brain.process_frame(BotStoppedSpeakingFrame(), UP)
        await finish_playback(brain)
        assert [f.reason for f in endings(brain)] == ["caller_hangup_request"]
    finally:
        await cleanup(brain)
    brain, _, _ = await closing_brain()
    try:
        old = fence(brain).token
        await brain.process_frame(transcript("Please do not call me again."), DOWN)
        assert brain._dnc and fence(brain).token != old
        await played(brain, old)
        assert brain._workflow_close_task is None
        await finish_playback(brain)
        assert [f.reason for f in endings(brain)] == ["do_not_call_request"]
    finally:
        await cleanup(brain)


@pytest.mark.parametrize("kind", REASONS)
async def test_accepted_start_without_final_retains_at_next_silence(kind):
    brain, _, _ = call()
    try:
        await begin_with_audio(brain, kind)
        await interrupt(brain, "audio")
        await brain.process_frame(UserStoppedSpeakingFrame(), DOWN)
        assert brain._silence_task is not None
        await brain._on_silence_timeout()
        assert events(brain, "closing_retained")[-1] == {"close": kind, "by": "silence"}
        assert not events(brain, "silence_prompt")
        await finish_playback(brain)
        assert [f.reason for f in endings(brain)] == [REASONS[kind]]
    finally:
        await cleanup(brain)


@pytest.mark.parametrize("request_kind", ["hangup", "do_not_call"])
@pytest.mark.parametrize("sent", [False, True])
async def test_pending_transfer_preserves_immediate_requests(request_kind, sent):
    # The transfer state is unchanged by L17, including already-issued controls.
    brain, _, _ = call()
    try:
        await brain._handle_handoff(RouteDecision(kind=RouteKind.HANDOFF, action="transfer"))
        if sent:
            await finish_transfer_announcement(brain)
        assert brain._transfer_requested and bool(brain._pending_controls) != sent
        text = "Disconnect the call." if request_kind == "hangup" else "Please do not call me again."
        await brain.process_frame(transcript(text), DOWN)
        assert brain._closing and not brain._pending_controls
        assert sum(n.get("event") == "transfer" for n in brain._notified) == int(sent)
        assert [f.reason for f in endings(brain)] == [REASONS[request_kind]]
        assert not events(brain, "closing_started")
        assert events(brain, "call_control") == [{"action": request_kind}]
        if request_kind == "do_not_call":
            assert brain._dnc and brain._recorder.disposition == request_kind
            assert brain._recorder.call_state["last_disposition"] == request_kind
    finally:
        await cleanup(brain)


@pytest.mark.parametrize("winner", ["start", "commit"])
async def test_start_racing_commit_has_one_winner(winner):
    brain, _, _ = call()
    entered, release = asyncio.Event(), asyncio.Event()
    if winner == "start":
        original = brain._finish_workflow_close
        async def at_grace(pending):
            entered.set()
            await release.wait()
            await original(pending)
        brain._finish_workflow_close = at_grace
    else:
        original = brain._recorder.flush_event
        async def at_flush(name, **data):
            entered.set()  # First await after the policy commit.
            await release.wait()
            await original(name, **data)
        brain._recorder.flush_event = at_flush
    try:
        await begin_with_audio(brain, "policy")
        await played(brain)
        task = brain._workflow_close_task
        await asyncio.wait_for(entered.wait(), timeout=2)
        await brain.process_frame(UserStartedSpeakingFrame(), DOWN)
        release.set()
        await asyncio.gather(task, return_exceptions=True)
        assert brain._closing == (winner == "commit")
        assert len(endings(brain)) == int(winner == "commit")
        assert len(events(brain, "closing_cancelled")) == int(winner == "start")
        assert brain._turn_active == (winner == "start")
    finally:
        release.set()
        await cleanup(brain)


@pytest.mark.parametrize("teardown", ["begin_shutdown", "cleanup"])
async def test_teardown_with_played_fence(teardown):
    brain, _, _ = call()
    await begin(brain, "hangup")
    await played(brain)
    token, task = fence(brain).token, brain._workflow_close_task
    if teardown == "cleanup":
        await brain.cleanup()
    else:
        brain.begin_shutdown()
    await played(brain, token)
    await asyncio.gather(task, return_exceptions=True)
    assert not endings(brain) and events(brain, "call_control") == [{"action": "hangup"}]
    assert not brain._workflow_close_task


async def test_start_while_reply_is_clearing_audio_before_goodbye():
    brain, _, _ = call()
    entered, release = asyncio.Event(), asyncio.Event()
    original = brain.push_frame

    async def push(frame, direction=DOWN):
        await original(frame, direction)
        if isinstance(frame, InterruptionFrame):
            entered.set()
            await release.wait()
    brain.push_frame = push
    try:
        reply = brain._generation = asyncio.create_task(brain._begin_hangup(None))
        await asyncio.wait_for(entered.wait(), timeout=2)
        await brain.process_frame(UserStartedSpeakingFrame(), DOWN)
        release.set()
        await reply
        assert not spoken(brain) and not endings(brain)
        assert brain._pending_workflow_close is None
        await finish_turn(brain, QUESTION_TURN)
        assert events(brain, "closing_reopened")
    finally:
        release.set()
        await cleanup(brain)


@pytest.mark.parametrize("kind", ["hangup", "no_response"])
async def test_goodbye_passes_router_and_transport_before_commit(kind):
    arrived, release = asyncio.Event(), asyncio.Event()

    class Receipt(ClosingPlaybackObserver):
        async def process_frame(self, frame, direction):
            if isinstance(frame, WorkflowClosingFrame) and direction == DOWN:
                arrived.set()
                await release.wait()
            await super().process_frame(frame, direction)

    client = InterruptSocket(browser=True)
    output = ObservedOutput(client, client, FastAPIWebsocketParams(
        serializer=RawPCMSerializer(), audio_out_enabled=True, audio_out_sample_rate=8000,
        audio_out_10ms_chunks=4, audio_out_end_silence_secs=0,
    ))
    config = make_brain()._config
    recorder = Recorder()
    brain = ConversationBrain(config=config, llm=None, recorder=recorder)
    provider = Provider({"tts": 0.01})
    tts = Router(tts_config={"provider": "sarvam", "voice": "anushka"}, language=config.language,
                 sample_rate=16000, provider_factory=lambda settings: provider, recorder=recorder)
    worker = PipelineWorker(
        Pipeline([brain, tts, output, Receipt()]),
        params=PipelineParams(audio_in_sample_rate=8000, audio_out_sample_rate=8000),
        enable_rtvi=False, idle_timeout_secs=None,
    )
    ends = []
    push = brain.push_frame
    async def observe(frame, direction=DOWN):
        if isinstance(frame, EndWorkerFrame) and direction == DOWN:
            ends.append((frame.reason, arrived.is_set(), release.is_set()))
        await push(frame, direction)
    brain.push_frame = observe
    runner = asyncio.create_task(_run_worker(worker))
    try:
        async with asyncio.timeout(8):
            await until(lambda: bool(output._media_senders))
            await begin(brain, kind)
            await arrived.wait()
            assert provider.requested and client.packets
            assert not brain._closing and not ends
            release.set()
            await runner
            assert ends == [(REASONS[kind], True, True)]
    finally:
        release.set()
        runner.cancel()
        await asyncio.gather(runner, return_exceptions=True)


async def test_a_filtered_final_does_not_leave_the_cancelled_close_orphaned():
    brain, _, _ = call()
    try:
        await begin_with_audio(brain, "decision")
        await interrupt(brain, "audio")
        rejected = transcript("Muted sample input.")
        rejected.result = {"no_speech_prob": 0.99}
        await brain.process_frame(rejected, DOWN)
        await brain.process_frame(UserStoppedSpeakingFrame(), DOWN)
        assert events(brain, "stt_segment_rejected")[-1]["reason"] == "no_speech"
        assert not brain._pending_workflow_close and brain._silence_task
        await brain._on_silence_timeout()
        assert events(brain, "closing_retained")[-1] == {"close": "decision", "by": "silence"}
        await finish_playback(brain)
    finally:
        await cleanup(brain)


async def test_superseded_reply_cannot_start_a_tool_during_the_filler_clear():
    brain, _, _ = call()
    clearing, release = asyncio.Event(), asyncio.Event()
    decision_ready, deciding = asyncio.Event(), asyncio.Event()
    tool = AsyncMock()
    old_cancel_filler = brain._cancel_latency_filler

    async def clear(reason):
        if reason == "hangup":
            clearing.set()
            await release.wait()
        await old_cancel_filler(reason)

    async def previous_reply():
        deciding.set()
        await decision_ready.wait()
        await tool()

    brain._cancel_latency_filler = clear
    previous = brain._generation = asyncio.create_task(previous_reply())
    try:
        await deciding.wait()
        closing = asyncio.create_task(brain._begin_hangup(None))
        await clearing.wait()
        decision_ready.set()
        assert previous.cancelled()
        release.set()
        await closing
        tool.assert_not_called()
        assert events(brain, "generation_cancelled") == [{"reason": "hangup"}]
        await finish_playback(brain)
    finally:
        release.set()
        await cleanup(brain)


@pytest.mark.parametrize("kind", REASONS)
@pytest.mark.parametrize("phase", ["speaking", "interrupted_without_final", "committed"])
async def test_disconnect_settles_only_the_intended_close_once(kind, phase):
    brain, _, _ = call()
    if kind == "policy":
        brain = policy_brain(context=snapshot())
        brain._policy.wrong_party = True
        brain._policy.mark_closed = Mock(wraps=brain._policy.mark_closed)
    brain._recorder.disposition = None
    brain._silence_prompts = 2
    expected = {
        "hangup": ("call_control", {"action": "hangup"}),
        "no_response": ("call_control", {"action": "hangup", "reason": "no_response", "prompts": 2}),
        "do_not_call": ("call_control", {"action": "do_not_call"}),
        "policy": ("call_completed_by_policy", {
            "completion_reason": "sample_complete",
            "disposition": brain._policy.disposition() if kind == "policy" else None,
        }),
        "decision": ("call_completed_by_decision", {"reason": "sample_complete"}),
    }
    name, payload = expected[kind]
    await begin_with_audio(brain, kind)
    if phase == "committed":
        await finish_playback(brain)
        assert brain._close_intent is None
    elif phase == "speaking":
        await brain.process_frame(BotStartedSpeakingFrame(), UP)
    else:
        await interrupt(brain, "audio")
    if kind == "policy" and phase != "committed":
        brain._policy.mark_closed.assert_not_called()
    assert events(brain, name) == ([payload] if kind == "do_not_call" or phase == "committed" else [])
    assert brain.begin_shutdown() == (phase != "committed")
    for cleaned_up in (False, True):
        if cleaned_up:
            await brain.cleanup()
        assert brain._close_intent is None
        assert events(brain, name) == [payload]
        assert [f.reason for f in endings(brain)] == ([REASONS[kind]] if phase == "committed" else [])
        if kind == "policy":
            brain._policy.mark_closed.assert_called_once_with()
            assert brain._recorder.disposition == payload["disposition"]
        elif kind in ("no_response", "do_not_call"):
            assert brain._recorder.disposition == kind


@pytest.mark.parametrize("kind", ["hangup", "decision", "policy", "no_response"])
async def test_disconnect_after_reopening_has_no_completion(kind):
    brain, _, _ = call()
    await begin_with_audio(brain, kind)
    await interrupt(brain, "audio")
    await finish_turn(brain, QUESTION_TURN)
    assert events(brain, "closing_reopened") == [{"close": kind}]
    assert brain.begin_shutdown()
    await brain.cleanup()
    assert not events(brain, "call_control")
    assert not events(brain, "call_completed_by_policy")
    assert not events(brain, "call_completed_by_decision")
    assert not endings(brain)


async def test_policy_disposition_visible_before_the_goodbye_is_played():
    brain = policy_brain(context=snapshot(), verified=True)
    try:
        await brain._handle_turn("Please call back tomorrow morning.")
        assert brain._close_intent.kind == "policy"
        assert brain._recorder.disposition == brain._policy.disposition() == "callback_requested"
        assert not events(brain, "call_completed_by_policy")
        await finish_playback(brain)
        assert events(brain, "call_completed_by_policy")[0]["disposition"] == "callback_requested"
    finally:
        await cleanup(brain)


async def test_reaction_reopens_no_response_and_restarts_the_silence_count():
    brain, _, _ = call()
    try:
        brain._silence_prompts = brain._silence_policy.max_prompts
        await begin(brain, "no_response")
        # A buffered turn can arrive without a fresh speech-start frame.
        await brain._handle_turn("Thank you.")
        assert events(brain, "closing_reopened") == [{"close": "no_response"}]
        assert brain._close_intent is None and brain._silence_prompts == 0
        await brain._on_silence_timeout()
        assert brain._silence_prompts == 1 and not endings(brain)
    finally:
        await cleanup(brain)


@pytest.mark.parametrize("text,kind", [
    ("Please end the call.", "hangup"), ("Please do not call me again.", "do_not_call"),
])
async def test_explicit_control_in_an_assembled_turn_replaces_the_close(text, kind):
    brain, _, _ = call()
    try:
        await begin_with_audio(brain, "decision")
        await brain._handle_turn(text)
        brain._take_decision.assert_not_called()
        assert events(brain, "closing_started")[-1] == {"close": kind}
        await finish_playback(brain)
        assert [f.reason for f in endings(brain)] == [REASONS[kind]]
    finally:
        await cleanup(brain)


async def test_farewell_segment_is_a_reaction_before_hangup_detection(monkeypatch):
    from shared.orchestration.deterministic_answers import closing_reaction
    from shared.orchestration.router import detect_hangup

    text = "Bye bye."
    assert closing_reaction(text)
    hangup = Mock(wraps=detect_hangup)
    monkeypatch.setattr("voice_runtime.brain.detect_hangup", hangup)
    brain, _, _ = call()
    try:
        await begin_with_audio(brain, "decision")
        await interrupt(brain, "grace")
        await finish_turn(brain, text)
        hangup.assert_not_called()
        assert events(brain, "closing_retained") == [{"close": "decision", "by": "reaction"}]
        await finish_playback(brain)
        assert [f.reason for f in endings(brain)] == ["decision_end_call"]
    finally:
        await cleanup(brain)


async def test_dnc_outlives_a_subsequent_explicit_hangup():
    brain, flow, _ = call()
    try:
        await begin(brain, "do_not_call")
        await interrupt(brain, "audio")
        await brain.process_frame(UserStoppedSpeakingFrame(), DOWN)
        await brain._handle_turn("Disconnect the call.")
        assert brain._dnc and not flow.calls
        await finish_playback(brain)
        assert [f.reason for f in endings(brain)] == ["do_not_call_request"]
        assert events(brain, "call_control") == [{"action": "do_not_call"}]
    finally:
        await cleanup(brain)


async def test_new_start_during_decision_invalidates_old_turn():
    brain, flow, _ = call()
    deciding, release = asyncio.Event(), asyncio.Event()

    async def decide(_):
        deciding.set()
        await release.wait()
        return ConversationDecision(next_action="end_call", confidence=1)

    brain._take_decision = decide
    try:
        await begin(brain, "hangup")
        pending_turn = asyncio.create_task(brain._handle_turn(QUESTION_TURN))
        await asyncio.wait_for(deciding.wait(), timeout=2)
        await brain.process_frame(UserStartedSpeakingFrame(), DOWN)
        release.set()
        await pending_turn
        assert not events(brain, "closing_retained") and not events(brain, "closing_reopened")
        assert not brain._pending_workflow_close and not flow.calls
    finally:
        release.set()
        await cleanup(brain)


@pytest.mark.parametrize("kind", ["hangup", "do_not_call"])
async def test_guarded_followup_reaches_neither_model(kind):
    brain, flow, llm = call()
    try:
        await begin(brain, kind)
        brain._guardrails.check_user_input = Mock(return_value=InputCheck(blocked=True, reply_key="blocked"))
        await brain._handle_turn(QUESTION_TURN)
        brain._take_decision.assert_not_awaited()
        assert not llm.systems and not flow.calls
        assert len(spoken(brain)) == 2
        if kind == "do_not_call":
            await finish_playback(brain)
    finally:
        await cleanup(brain)


async def test_pending_close_suppresses_speculative_decision_until_reopened():
    brain, _, _ = call()
    brain._goal_engine = Mock(enabled=True)
    try:
        await begin(brain, "decision")
        brain._start_decision_prefetch(text_override=QUESTION_TURN)
        assert brain._decision_prefetch is None
        await brain._handle_turn(QUESTION_TURN)
        brain._start_decision_prefetch(text_override=QUESTION_TURN)
        assert brain._decision_prefetch is not None
    finally:
        await brain.cleanup()


async def test_dispatched_post_goodbye_turn_bypasses_old_question_shortcuts():
    brain, flow, _ = call()
    try:
        await begin(brain, "hangup")
        brain._pending_segments.append(QUESTION_TURN)
        brain._merge_clarified_fragment = AsyncMock(wraps=brain._merge_clarified_fragment)
        brain._maybe_recover_identifier = AsyncMock(wraps=brain._maybe_recover_identifier)
        await brain._consume_pending_turn()
        await brain._generation
        assert [item["user_text"] for item in flow.calls] == [QUESTION_TURN]
        brain._merge_clarified_fragment.assert_not_awaited()
        brain._maybe_recover_identifier.assert_not_awaited()
    finally:
        await cleanup(brain)


async def test_reopened_turn_uses_closing_decision_before_identifier_or_deterministic_answer():
    brain, flow, _ = call()
    try:
        await begin(brain, "hangup")
        shortcuts = ("_identifier_payload", "_identifier_confirmation_answer",
                     "_deterministic_fast_path", "_deterministic_answer")
        for name in shortcuts:
            setattr(brain, name, Mock(name=name, wraps=getattr(brain, name)))
        await brain._handle_turn(QUESTION_TURN)
        assert [item["user_text"] for item in flow.calls] == [QUESTION_TURN]
        for name in shortcuts:
            getattr(brain, name).assert_not_called()
    finally:
        await cleanup(brain)


async def test_restricted_dnc_answer_omits_normal_turn_instructions():
    brain, _, llm = call()
    try:
        await begin(brain, "do_not_call")
        brain._take_decision.return_value = ConversationDecision(signal="question", confidence=1)
        brain._identity_reply_note = Mock(return_value="Return to the sample questionnaire.")
        await brain._handle_turn(QUESTION_TURN)
        assert len(llm.systems) == 1
        assert brain._static_system in llm.systems[0]
        assert "# After the do-not-call request\nThe caller asked not to be called again." in llm.systems[0]
        assert "Return to the sample questionnaire" not in llm.systems[0]
        brain._identity_reply_note.assert_not_called()
    finally:
        await cleanup(brain)


@pytest.mark.parametrize("kind", ["policy", "decision"])
async def test_transfer_owns_disconnect_over_bot_initiated_closes(kind):
    brain, _, _ = call()
    try:
        await brain._handle_handoff(RouteDecision(kind=RouteKind.HANDOFF, action="transfer"))
        assert brain._transfer_requested
        await begin(brain, kind)
        assert brain._pending_controls and not brain._pending_workflow_close
        assert not events(brain, "closing_started") and not endings(brain)
    finally:
        await cleanup(brain)


async def test_pending_close_disarms_timer_and_holds_queued_controls():
    brain, _, _ = call()
    try:
        brain._arm_silence_timer()
        timer = brain._silence_task
        assert timer is not None
        await transfer_lifecycle.request(brain, {"type": "control", "event": "transfer"})
        brain._transfer_requested = False        # only the queued control, as before
        await begin(brain, "decision")
        assert brain._silence_task is None and (timer.cancelling() or timer.cancelled())
        await brain.process_frame(BotStoppedSpeakingFrame(), UP)
        await brain.process_frame(
            WorkflowClosingPlayedFrame(token=transfer_fences(brain)[-1].token), UP)
        await asyncio.sleep(0.2)                 # several rounds of the quiet wait
        assert brain._pending_controls == [{"type": "control", "event": "transfer"}]
        assert not any(n.get("event") == "transfer" for n in brain._notified)
    finally:
        await cleanup(brain)


@pytest.mark.parametrize("kind", ["hangup", "workflow"])
async def test_no_response_cannot_replace_a_pending_goodbye(kind):
    brain, _, _ = call()
    try:
        if kind == "workflow":
            await brain._close_workflow_completed(WORKFLOW)
        else:
            await begin(brain, kind)
        token = fence(brain).token
        words = spoken(brain)
        await brain._end_call_no_response()
        assert fence(brain).token == token and spoken(brain) == words
        assert not any(e["close"] == "no_response" for e in events(brain, "closing_started"))
    finally:
        await cleanup(brain)


async def test_replaced_goodbye_cannot_emit_a_stale_fence_or_settle_its_outcome():
    brain, _, _ = call()
    speaking, release = asyncio.Event(), asyncio.Event()
    original = brain._say

    async def delayed(text):
        await original(text)
        speaking.set()
        await release.wait()

    brain._say = delayed
    try:
        first = asyncio.create_task(begin(brain, "hangup"))
        await asyncio.wait_for(speaking.wait(), timeout=2)
        await brain._close_workflow_completed(WORKFLOW)
        current = fence(brain).token
        release.set()
        await first
        assert [f.token for f in brain._pushed if isinstance(f, WorkflowClosingFrame)] == [current]
        await finish_playback(brain)
        assert [f.reason for f in endings(brain)] == ["workflow_completed"]
        assert not events(brain, "call_control")
    finally:
        release.set()
        await cleanup(brain)


async def test_confirmed_start_cancels_the_goodbye_producer_before_its_next_output():
    brain, _, _ = call()
    ready, release = asyncio.Event(), asyncio.Event()
    original = brain._say

    async def paused(text):
        ready.set()
        await release.wait()
        await original(text)

    brain._say = paused
    try:
        handler = asyncio.create_task(begin(brain, "hangup"))
        await asyncio.wait_for(ready.wait(), timeout=2)
        await brain.process_frame(UserStartedSpeakingFrame(), DOWN)
        release.set()
        await handler
        assert not spoken(brain) and not any(isinstance(f, WorkflowClosingFrame) for f in brain._pushed)
    finally:
        release.set()
        await cleanup(brain)
