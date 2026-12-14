"""Offline ownership tests. Replay comparisons expose only counts and field names."""

import ast
import asyncio
import itertools
import time
from collections import defaultdict
from contextvars import Context
from copy import deepcopy
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from pipecat.frames import frames
from pipecat.pipeline.pipeline import Pipeline
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.turns.user_turn_processor import UserTurnProcessor
from pipecat.turns.user_start.base_user_turn_start_strategy import UserTurnStartedParams
from pipecat.utils.asyncio.task_manager import TaskManager

from shared.bot_config import ResolvedBotConfig
from shared.config import get_settings
from shared.orchestration.router import RouteDecision, RouteKind
from shared.orchestration.tool_executor import ToolExecutor
from tests.turn_enforce_builder import build_enforce_pipeline
from tests.unit import test_turn_shadow_production_mode as clips
from tests.unit import test_turn_shadow as assembly
from tests.unit.test_brain_guardrails import _engine as blocking_guardrails
from tests.unit.test_brain_response_modes import _LLMStub, _RecorderStub
from voice_runtime import brain as brain_module, pipeline
from voice_runtime.brain import ConversationBrain
from voice_runtime.frames import GreetingPlaybackFrame, ReplyMarkerFrame, TTSFlushHintFrame, WorkflowClosingFrame
from voice_runtime.turn_enforce import EnforceConversationBrain, EnforceUserTurnProcessor, TurnPort


class NeverRevokePort(TurnPort):
    def revoke_reply(self):
        pass


def replay_with_tools(clip, path):
    with patch.object(ToolExecutor, "execute", autospec=True, side_effect=ToolExecutor.execute) as calls:
        run = clips.replay("legacy", clip, path)
    return run, [call.kwargs for call in calls.await_args_list]


@pytest.mark.parametrize("clip_id", list(clips.CLIPS))
@pytest.mark.parametrize("port_factory", [NeverRevokePort, TurnPort])
def test_offline_replay(clip_id, port_factory):
    def build_candidate(**kwargs):
        worker, brain = build_enforce_pipeline(port_factory=port_factory, **kwargs)
        inner, = (p for p in worker.pipeline.processors if isinstance(p, Pipeline))
        turns, = (p for p in inner.processors if isinstance(p, UserTurnProcessor))
        clips.check(type(brain) is EnforceConversationBrain and type(turns) is EnforceUserTurnProcessor
                    and turns.turn_port is brain.turn_port, "offline builder ownership mismatch")
        return worker, brain

    with clips.private_clip(clip_id) as (clip, path):
        legacy, legacy_tools = replay_with_tools(clip, path)
        with patch.object(clips, "build_voice_pipeline", build_candidate):
            candidate, candidate_tools = replay_with_tools(clip, path)
        clips.check(candidate_tools == legacy_tools, "ordered tool calls differ")
        clips.compare_delivery(legacy, candidate)


def brain_for(brain_type=EnforceConversationBrain, *, llm=None, guardrails=None):
    config = ResolvedBotConfig(
        tenant_id="offline", bot_id="lab", bot_name="Lab", version="1", published=True,
        language="en-IN", languages=["en-IN"], stt={"provider": "sarvam"},
        system_prompt="Describe the fictional observatory.",
    )
    brain = brain_type(
        config=config, llm=llm or _LLMStub(), recorder=_RecorderStub(), guardrails=guardrails,
        **({"port": TurnPort()} if brain_type is EnforceConversationBrain else {}),
    )
    brain._task_manager = TaskManager(context=Context())
    return brain


def capture_brain_frames(brain, receive):
    """Capture both directions at this brain's SDK handoff, after its output fence."""
    upstream, downstream = FrameProcessor(), FrameProcessor()
    upstream.queue_frame = downstream.queue_frame = receive
    upstream.link(brain)
    brain.link(downstream)


async def dispatch(brain, handler, segment="Copper prism"):
    brain._handle_turn = handler
    brain._pending_segments.append(segment)
    await brain._consume_pending_turn()
    return brain._generation


def reply_state(brain):
    return (
        [m.copy() for m in brain._history if m["role"] == "assistant"],
        brain._last_bot_reply,
        [r.text for r in brain._recorder.turns if r.role == "bot"],
    )


@pytest.mark.parametrize("mode", ["generated", "fallback", "fixed", "grounded", "guardrail"])
@pytest.mark.parametrize("boundary", ["start", "text", "end", "client"])
async def test_fence_during_delivery(mode, boundary):
    script = "The observatory dome is silver."
    llm = _LLMStub(stream_reply="The dome is silver.", fail_stream=mode == "fallback")
    if mode == "guardrail":
        llm.stream_reply = "Take 725 mg of the tablet daily."
    brain = brain_for(llm=llm, guardrails=blocking_guardrails() if mode == "guardrail" else None)
    decision = RouteDecision(kind=RouteKind.CHAT)
    replacement_event = {
        "fallback": "orchestration_fallback_reply",
        "guardrail": "guardrail_blocked_turn",
    }.get(mode)
    wire = []
    state_at_cut = None
    after_cut = []

    async def sink(frame, direction):
        nonlocal state_at_cut
        if type(frame) is frames.TextFrame:
            kind = "text"
        elif isinstance(frame, frames.LLMFullResponseStartFrame):
            kind = "start"
        elif isinstance(frame, frames.LLMFullResponseEndFrame):
            kind = "end"
        elif isinstance(frame, frames.OutputTransportMessageUrgentFrame) and frame.message["type"] == "bot_text":
            kind = "client"
        else:
            kind = type(frame).__name__
        wire.append(kind)
        if state_at_cut is not None:
            after_cut.append(kind)
        elif kind == boundary and (replacement_event is None or replacement_event in brain._recorder.event_kinds()):
            # The failed/blocked stream has its own start and end before
            # legacy attempts the replacement. Exercise the replacement itself.
            # The receiver has taken this frame. Revoke while its push is
            # outstanding. The post-push fence must unwind the producer.
            state_at_cut = reply_state(brain)
            brain.turn_port.accept_start()
            # A different processor can still report an error while this push is outstanding.
            await FrameProcessor().push_frame(frames.ErrorFrame(error="Synthetic router error"))
            await asyncio.sleep(0)

    capture_brain_frames(brain, sink)

    async def produce(text):
        if mode == "fixed":
            await brain._say(script)
        elif mode == "grounded":
            await brain._stream_grounded_rewrite(script, "Describe the dome.", workflow_name="lab",
                                                  pending_question="", must_include=[], verified_context={})
        else:
            await brain._generate_reply(text, decision, time.perf_counter(), fallback_text=script)

    child = await dispatch(brain, produce)
    with pytest.raises(asyncio.CancelledError):
        await child
    assert child.cancelled() and state_at_cut is not None and after_cut == []
    assert reply_state(brain) == state_at_cut
    # The multi-path cases use the actual writer's commit point. Both the
    # fallback's fixed writer and the grounded recorder commit before notify.
    fixed_commit = mode in ("fixed", "fallback", "guardrail")
    grounded_commit = mode == "grounded" and boundary == "client"
    if fixed_commit or grounded_commit:
        history, last, turns = state_at_cut
        assert history == [{"role": "assistant", "content": last}]
        assert turns == [last] and last
    else:
        assert not any(state_at_cut)
    if replacement_event:
        assert replacement_event in brain._recorder.event_kinds()
    if mode == "grounded" and boundary == "client":
        assert "workflow_reply_grounded" in brain._recorder.event_kinds()

    wire.clear()
    # Deliver a new turn from its own task with the real dispatch wrapper.
    async def next_turn(text):
        brain._guardrails.begin_turn()
        await brain._say(text)

    next_child = await dispatch(brain, next_turn, "Fresh lunar diagram")
    await next_child
    assert wire[-3:] == ["start", "text", "end"]
    assert brain._last_bot_reply == "Fresh lunar diagram"
    brain._disarm_silence_timer()


@pytest.mark.parametrize("arrival", ["before_join", "after_join"])
async def test_dispatch_merges_final_received_during_monitor_cancel(monkeypatch, arrival):
    brain = brain_for()
    brain._turn_active = True
    brain._pending_segments.append("Jasper marker")
    brain._pending_level_samples.append({"sample": 1})
    brain._transcript_timing.include(101.0)
    entered, release = asyncio.Event(), asyncio.Event()
    seen = []

    async def pause(fn, *args):
        entered.set()
        await release.wait()
        return await fn(*args)

    # _stop_backchannel_monitor has already detached its handle when its
    # cancel awaits. For the other interleaving, pause after the join instead.
    if arrival == "before_join":
        brain._backchannel_task = asyncio.create_task(asyncio.sleep(60))
        monkeypatch.setattr(brain, "cancel_task", partial(pause, brain.cancel_task))
    else:
        monkeypatch.setattr(brain, "_maybe_recover_identifier", partial(pause, brain._maybe_recover_identifier))

    async def collect(text):
        seen.append((text, brain._turn_audio_start.get(), [s["sample"] for s in brain._open_turn.level_samples]))

    brain._handle_turn = collect
    first = asyncio.create_task(brain._consume_pending_turn())
    await asyncio.wait_for(entered.wait(), 2)
    await brain.process_frame(frames.VADUserStartedSpeakingFrame(timestamp=202.0, start_secs=0),
                              FrameDirection.DOWNSTREAM)
    await brain.process_frame(frames.TranscriptionFrame(text="Quartz marker", user_id="lab", timestamp="2"),
                              FrameDirection.DOWNSTREAM)
    brain._pending_level_samples.append({"sample": 2})
    if arrival == "before_join":
        # A redundant close must return even while the first close is held.
        await asyncio.wait_for(brain._consume_pending_turn(), 2)
    release.set()
    await first
    await brain._generation
    if arrival == "before_join":
        assert seen == [("Jasper marker Quartz marker", 101.0, [1, 2])]
    else:
        assert seen == [("Jasper marker", 101.0, [1])]
        assert brain._pending_segments == ["Quartz marker"]
    await brain._consume_pending_turn()
    await brain._generation
    if arrival == "after_join":
        assert seen == [("Jasper marker", 101.0, [1]), ("Quartz marker", 202.0, [2])]
    else:
        assert len(seen) == 1
    assert not brain._pending_segments and not brain._pending_level_samples
    brain._disarm_silence_timer()


async def run_second_close_after_join(monkeypatch, brain_type, running_child, first_segment, second_segment):
    brain = brain_for(brain_type)
    brain._turn_active = True
    brain._pending_segments.append(first_segment)
    joined, release_dispatch = asyncio.Event(), asyncio.Event()
    child_entered, allow_answer = asyncio.Event(), asyncio.Event()
    answers, cancelled = [], []

    recover = brain._maybe_recover_identifier

    async def hold_first_join(text):
        if text == first_segment:
            joined.set()
            await release_dispatch.wait()
        return await recover(text)

    async def answer(text):
        child_entered.set()
        try:
            if running_child:
                await allow_answer.wait()
            await brain.push_frame(frames.TextFrame(text))
        except asyncio.CancelledError:
            cancelled.append(text)
            raise

    async def record(frame, direction):
        if type(frame) is frames.TextFrame:
            answers.append(frame.text)

    cancel_generation = brain._cancel_generation

    async def cancel_after_child_enters(reason):
        if running_child and brain._generation is not None:
            # Exercise cancellation inside the child as well as before its first instruction.
            await asyncio.wait_for(child_entered.wait(), 2)
        await cancel_generation(reason)

    capture_brain_frames(brain, record)
    monkeypatch.setattr(brain, "_maybe_recover_identifier", hold_first_join)
    monkeypatch.setattr(brain, "_cancel_generation", cancel_after_child_enters)
    brain._handle_turn = answer
    first_close = asyncio.create_task(brain._consume_pending_turn())
    try:
        await asyncio.wait_for(joined.wait(), 2)
        await brain.process_frame(frames.VADUserStartedSpeakingFrame(timestamp=42., start_secs=0),
                                  FrameDirection.DOWNSTREAM)
        await brain.process_frame(frames.TranscriptionFrame(text=second_segment, user_id="lab", timestamp="2"),
                                  FrameDirection.DOWNSTREAM)
        await asyncio.wait_for(brain._consume_pending_turn(), 2)
        assert not first_close.done() and not release_dispatch.is_set()
        # Let any child already dispatched by the second close enter before releasing the first.
        if brain._generation is not None:
            await asyncio.wait_for(child_entered.wait(), 2)
        release_dispatch.set()
        await asyncio.wait_for(first_close, 2)
        allow_answer.set()
        await asyncio.wait_for(brain._generation, 2)
        return answers, cancelled, list(brain._pending_segments)
    finally:
        release_dispatch.set()
        allow_answer.set()
        first_close.cancel()
        await asyncio.gather(first_close, return_exceptions=True)
        if brain._generation is not None:
            await asyncio.gather(brain._generation, return_exceptions=True)
        brain._disarm_silence_timer()

@pytest.mark.parametrize("running_child", [False, True], ids=["immediate", "running"])
async def test_second_close_after_join_preserves_spoken_order(monkeypatch, record_property, running_child):
    first_segment, second_segment = "Jasper ridge", "Copper trail"
    # Known legacy defect (6a5 review, round 2): B precedes A, and a still-running B loses
    # its reply. Record the baseline so a future repair is visible. No repair step is assigned
    # for the legacy path. L17 concerns terminal closing policy.
    legacy_answers, legacy_cancelled, legacy_pending = await run_second_close_after_join(
        monkeypatch, ConversationBrain, running_child, first_segment, second_segment,
    )
    record_property("legacy_answers", legacy_answers)
    record_property("legacy_cancelled", legacy_cancelled)
    record_property("legacy_pending", legacy_pending)

    answers, cancelled, pending = await run_second_close_after_join(
        monkeypatch, EnforceConversationBrain, running_child, first_segment, second_segment,
    )
    assert answers == [f"{first_segment} {second_segment}"]
    assert pending == []
    if running_child:
        assert cancelled == [first_segment]


async def test_first_sdk_broadcast_sees_the_retirement(monkeypatch):
    port = TurnPort()
    task = asyncio.current_task()
    port.set_generation(task)
    processor = EnforceUserTurnProcessor(port=port)
    observations = []

    async def capture(label, *args):
        observations.append((label, not port.is_revoked(task)))

    monkeypatch.setattr(processor, "broadcast_frame", partial(capture, "started"))
    monkeypatch.setattr(processor._user_idle_controller, "process_frame", partial(capture, "idle"))
    monkeypatch.setattr(processor, "broadcast_interruption", partial(capture, "interrupt"))
    monkeypatch.setattr(processor, "_call_event_handler", partial(capture, "notify"))
    await processor._on_user_turn_started(processor._user_turn_controller, None, UserTurnStartedParams(True, True))
    assert observations == [(k, False) for k in ("started", "idle", "interrupt", "notify")]
    assert port.take_dispatch()


async def test_restored_generation_keeps_its_revoked_ticket():
    brain = brain_for()
    output_allowed = asyncio.Event()
    delivered = AsyncMock()
    capture_brain_frames(brain, delivered)

    async def reply(text):
        await output_allowed.wait()
        await brain.push_frame(frames.TextFrame(text))

    task = await dispatch(brain, reply)
    original = brain.turn_port.ticket_for(task)
    brain.turn_port.accept_start()
    brain._generation = None
    brain._generation = task
    output_allowed.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert original is not None and brain.turn_port.ticket_for(task) is original
    assert brain.turn_port.is_revoked(task)
    delivered.assert_not_awaited()


async def test_revoked_fixed_reply_cannot_record_an_output_guardrail_hit():
    brain = brain_for(guardrails=blocking_guardrails())
    phrase = "Take 725 mg of the tablet daily."
    ready = asyncio.Event()

    async def fixed_reply(text):
        await ready.wait()
        await brain._say(text)

    task = await dispatch(brain, fixed_reply, phrase)
    brain.turn_port.accept_start()
    ready.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert "guardrail_blocked_turn" not in brain._recorder.event_kinds()
    assert not any(reply_state(brain))

    # Positive control: the very same fixed phrase reaches the real _spoken_form
    # on a fresh grant and records its guardrail decision before writing the reply.
    fresh = await dispatch(brain, fixed_reply, phrase)
    await fresh
    hits = [data for kind, data in brain._recorder.events if kind == "guardrail_blocked_turn"]
    assert hits == [{"stage": "output", "fixed_phrase": True, "rules": ["medical_advice_boundary"]}]
    brain._disarm_silence_timer()


async def test_fences_at_entry_and_frames_that_always_pass():
    brain = brain_for()
    received = []
    direction = FrameDirection.DOWNSTREAM

    async def sink(frame, direction):
        received.append((frame, direction))

    capture_brain_frames(brain, sink)
    port = brain.turn_port
    output = [
        frames.LLMFullResponseStartFrame(), frames.TextFrame("Marble disc"), TTSFlushHintFrame(),
        frames.LLMTextFrame("Silver disc"), frames.TTSTextFrame("Copper disc", text_type="sentence"),
        frames.LLMFullResponseEndFrame(), ReplyMarkerFrame(marker=7), GreetingPlaybackFrame(marker=7),
        frames.OutputTransportMessageUrgentFrame(message={"type": "bot_text", "text": "Amber disc"}),
        frames.OutputTransportMessageUrgentFrame(message={"type": "event", "name": "bot_speaking_started"}),
    ]
    forwarded = [
        frames.TranscriptionFrame(text="Cobalt disc", user_id="lab", timestamp="3"),
        frames.InterimTranscriptionFrame(text="Cobalt", user_id="lab", timestamp="3"),
        frames.InputAudioRawFrame(audio=bytes(32), sample_rate=8000, num_channels=1),
        frames.UserStartedSpeakingFrame(), frames.InterruptionFrame(), frames.StartFrame(),
        frames.EndWorkerFrame(), frames.CancelFrame(), WorkflowClosingFrame(token=3),
        frames.OutputTransportMessageUrgentFrame(message={"type": "session_config"}),
        frames.OutputTransportMessageUrgentFrame(message={"type": "telephony_control"}),
    ]

    async def exercise_revoked_generation():
        for frame in output:
            with pytest.raises(asyncio.CancelledError):
                await brain.push_frame(frame)
        for call in (brain._say("Umber"), brain._record_bot_text("Umber"), brain._push_reply_marker()):
            with pytest.raises(asyncio.CancelledError):
                await call
        for frame in forwarded:
            await brain.push_frame(frame, FrameDirection.UPSTREAM)

    owner = asyncio.create_task(exercise_revoked_generation())
    brain._generation = owner
    port.accept_start()
    for frame in output + forwarded:
        await brain.push_frame(frame, direction)
    assert received == [(f, direction) for f in output + forwarded]
    received.clear()
    await owner
    assert received == [(f, FrameDirection.UPSTREAM) for f in forwarded]
    assert not any(reply_state(brain))
    assert brain._reply_marker == 0


async def test_two_calls_with_equal_numbers():
    left, right = brain_for(), brain_for()
    gates = [asyncio.Event(), asyncio.Event()]
    ready = [asyncio.Event(), asyncio.Event()]
    tickets = []
    sent = []

    async def sink(brain, frame, direction):
        sent.append(brain)

    async def produce(brain, i, _text):
        tickets.append(brain.turn_port.ticket_for(asyncio.current_task()))
        ready[i].set()
        await gates[i].wait()
        await brain.push_frame(frames.TextFrame("Opal"))

    for brain in (left, right):
        capture_brain_frames(brain, partial(sink, brain))
    a = await dispatch(left, partial(produce, left, 0))
    b = await dispatch(right, partial(produce, right, 1))
    await asyncio.gather(*(r.wait() for r in ready))
    assert tickets[0].generation == tickets[1].generation
    assert tickets[0].call is not tickets[1].call
    left.turn_port.accept_start()
    for gate in gates:
        gate.set()
    with pytest.raises(asyncio.CancelledError):
        await a
    await b
    assert sent == [right]
    left._disarm_silence_timer()
    right._disarm_silence_timer()


@pytest.mark.parametrize("audible", [False, True])
async def test_fenced_generation_then_start_matches_legacy(audible):
    async def run(brain_type):
        brain = brain_for(brain_type)
        entered, release = asyncio.Event(), asyncio.Event()

        async def sink(frame, direction):
            if type(frame) is frames.TextFrame:
                entered.set()
                await release.wait()

        capture_brain_frames(brain, sink)
        child = await dispatch(brain, brain._say, "Telescope diagram")
        await asyncio.wait_for(entered.wait(), 2)
        brain._bot_speaking = brain._reply_audio_started = audible
        if brain_type is EnforceConversationBrain:
            brain.turn_port.accept_start()
            release.set()
            with pytest.raises(asyncio.CancelledError):
                await child
            # The done callback precedes this start; the logical generation
            # is still in flight for rewind and silence-timer purposes.
            await asyncio.sleep(0)
        assert brain._silence_task is None
        await brain._on_user_started_speaking(frames.UserStartedSpeakingFrame(), FrameDirection.DOWNSTREAM)
        assert child.cancelled()
        await brain._on_user_started_speaking(frames.InterruptionFrame(), FrameDirection.DOWNSTREAM)
        result = (brain._silence_task is not None, brain._open_turn.text, brain._open_turn.record,
                  brain._open_turn.workflow, list(brain._pending_segments), brain._recorder.events)
        await brain._stop_backchannel_monitor()
        brain._disarm_silence_timer()
        return result

    legacy = await run(ConversationBrain)
    candidate = await run(EnforceConversationBrain)
    assert candidate == legacy
    assert [e for e in candidate[-1] if e[0] == "generation_cancelled"] == [
        ("generation_cancelled", {"reason": "barge_in" if audible else "late_transcript_merge"})
    ]


async def test_start_records_one_cancellation_while_fenced_reply_unwinds():
    brain = brain_for()
    output_allowed, unwinding, finish_cleanup = asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def reply(text):
        await output_allowed.wait()
        try:
            await brain.push_frame(frames.TextFrame(text))
        except asyncio.CancelledError:
            unwinding.set()
            raise
        finally:
            await finish_cleanup.wait()

    task = await dispatch(brain, reply)
    try:
        brain._bot_speaking = brain._reply_audio_started = True
        brain.turn_port.accept_start()
        output_allowed.set()
        await asyncio.wait_for(unwinding.wait(), 2)
        assert not task.done()
        assert "generation_cancelled" not in brain._recorder.event_kinds()
        await asyncio.wait_for(
            brain.process_frame(frames.UserStartedSpeakingFrame(), FrameDirection.DOWNSTREAM), 2,
        )
        assert task.cancelled()
        assert [data for kind, data in brain._recorder.events if kind == "generation_cancelled"] == [
            {"reason": "barge_in"}
        ]
    finally:
        finish_cleanup.set()
        await asyncio.gather(task, return_exceptions=True)
        await brain._stop_backchannel_monitor()
        brain._disarm_silence_timer()


async def test_default_assembly_rejects_enforce(monkeypatch):
    monkeypatch.setattr(get_settings(), "turn_policy", "enforce")
    worker, brain, recorder, _ = assembly.build()
    try:
        processors, _ = assembly.topology(worker)
        assert type(brain) is ConversationBrain and UserTurnProcessor in processors
        assert EnforceUserTurnProcessor not in processors
        assert recorder.turn_admission.policy == "legacy"
        assert recorder.turn_admission.policy_fallback_reason == "policy_not_available"
    finally:
        await worker.pipeline.cleanup()


def test_builder_restores_names_on_failure():
    with patch.object(pipeline, "build_voice_pipeline", side_effect=RuntimeError("offline construction")):
        with pytest.raises(RuntimeError, match="offline construction"):
            build_enforce_pipeline()
    assert pipeline.ConversationBrain is ConversationBrain
    assert pipeline.UserTurnProcessor is UserTurnProcessor


def test_no_runtime_import_of_enforce():
    root = Path(__file__).resolve().parents[2]
    for name in ("voice_runtime", "shared", "backend"):
        for path in (root / name).rglob("*.py"):
            source = path.read_text()
            if "turn_enforce" not in source:
                continue
            for node in ast.walk(ast.parse(source)):
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    modules = [alias.name for alias in node.names]
                    if isinstance(node, ast.ImportFrom):
                        modules.append(node.module or "")
                    assert all("turn_enforce" not in m.split(".") for m in modules), path


@dataclass
class ScriptTrace:
    wire: list = field(default_factory=list)
    calls: list = field(default_factory=list)
    opening_targeted: bool | None = None


class StartDuringDelivery:
    """Control SDK acceptance, delivery of its frame and the paused producer independently."""

    def __init__(self, brain_type, patcher):
        self.brain = brain_for(brain_type)
        self.brain._recorder.call_state = {}
        self.brain._naturalness._rng.seed(42)
        self.trace = ScriptTrace()
        self.paused = asyncio.Event()
        self.release = asyncio.Event()
        self.pause_on = lambda frame: False
        self.started = asyncio.Queue()
        if brain_type is ConversationBrain:
            self.processor = UserTurnProcessor()
        else:
            self.processor = EnforceUserTurnProcessor(port=self.brain.turn_port)

        async def broadcast(frame_type):
            self.started.put_nowait(frame_type())

        async def deliver(frame, direction):
            self.trace.wire.append((type(frame), direction, deepcopy(vars(frame))))
            if not self.paused.is_set() and self.pause_on(frame):
                self.paused.set()
                await self.release.wait()

        patcher.setattr(self.processor, "broadcast_frame", broadcast)
        capture_brain_frames(self.brain, deliver)

    async def accept(self):
        await self.processor._on_user_turn_started(
            self.processor._user_turn_controller, None,
            UserTurnStartedParams(enable_user_speaking_frames=True, enable_interruptions=False),
        )

    async def handle_start(self):
        frame = self.started.get_nowait()
        await self.observe("frame handler", self.brain.process_frame(frame, FrameDirection.DOWNSTREAM))

    async def observe(self, name, operation):
        try:
            value = await operation
        except asyncio.CancelledError:
            self.trace.calls.append((name, "cancelled", None))
        else:
            self.trace.calls.append((name, "returned", value))

    def has_frame(self, frame_type, **fields):
        return any(cls is frame_type and fields.items() <= payload.items()
                   for cls, _, payload in self.trace.wire)


async def compare_script(script):
    async def run(brain_type):
        with pytest.MonkeyPatch.context() as patcher:
            # Match identifiers and timestamps at their source. Keep every
            # frame field, recorder event, history entry and observed return.
            patcher.setattr(clips.sdk_ids, "_ID", itertools.count())
            patcher.setattr(clips.sdk_ids, "_COUNTS", defaultdict(itertools.count))
            clock = SimpleNamespace(time=lambda: 1000., monotonic=lambda: 100., perf_counter=lambda: 100.)
            patcher.setattr(brain_module, "time", clock)
            patcher.setattr(brain_module, "TurnRecord", partial(brain_module.TurnRecord, timestamp=clock.time()))
            case = StartDuringDelivery(brain_type, patcher)
            try:
                await asyncio.wait_for(script(case), 5)
                brain = case.brain
                state = (deepcopy(brain._history), brain._last_bot_reply, deepcopy(brain._recorder.turns),
                         deepcopy(brain._recorder.events), brain._closing, brain._pending_workflow_close)
                return case, state
            finally:
                case.release.set()
                await case.brain._stop_backchannel_monitor()
                case.brain._disarm_silence_timer()

    base, base_state = await run(ConversationBrain)
    enforce, enforce_state = await run(EnforceConversationBrain)
    assert enforce.trace == base.trace
    assert enforce_state == base_state
    return base


@pytest.mark.parametrize("close", ["hangup", "do_not_call", "decision", "policy", "workflow"])
@pytest.mark.parametrize("when", ["during_goodbye", "before_close"])
async def test_start_at_terminal_delivery(close, when):
    owns_goodbye = close in ("hangup", "do_not_call")
    control = WorkflowClosingFrame if close == "workflow" else frames.EndWorkerFrame

    async def script(case):
        brain = case.brain
        at_close, start_close = asyncio.Event(), asyncio.Event()
        # Hangup and DNC speak after setting _closing. Decision and workflow
        # queue their goodbye first, then send an end or a playback marker.
        case.pause_on = lambda frame: type(frame) is (
            frames.TextFrame if when == "during_goodbye" or owns_goodbye else control
        )

        async def finish(_):
            if not owns_goodbye:
                await brain._say("The atlas is filed.")
            if when == "before_close":
                at_close.set()
                await start_close.wait()
            if close == "hangup":
                await brain._begin_hangup(None)
            elif close == "do_not_call":
                await brain._begin_do_not_call(None)
            elif close == "decision":
                await brain._close_call_by_decision("atlas_archived")
            elif close == "policy":
                await brain._close_call_completed("atlas_archived")
            else:
                await brain._close_workflow_completed("atlas")

        child = await dispatch(brain, finish)
        if when == "before_close":
            await at_close.wait()
            await case.accept()
            start_close.set()
        await case.paused.wait()
        if when == "during_goodbye":
            await case.accept()
        await case.handle_start()
        case.release.set()
        await case.observe("reply", child)

    base = await compare_script(script)
    # These assertions pin today's closing rule. The owner scheduled its
    # change in Step L17. The comparison above follows the base through L17.
    assert base.has_frame(control) == (owns_goodbye or when == "before_close")
    if owns_goodbye or (close in ("decision", "policy") and when == "before_close"):
        assert ("reply", "returned", None) in base.trace.calls
    else:
        assert ("reply", "cancelled", None) in base.trace.calls


@pytest.mark.parametrize("queued", [False, True])
async def test_opening_and_frame_handler_returns_match_legacy(queued):
    async def script(case):
        brain = case.brain
        brain._config.greeting = "Welcome to the copper observatory."
        brain._client_info = {"station": "copper"}
        case.pause_on = lambda f: isinstance(f, frames.OutputTransportMessageUrgentFrame) and (
            f.message["type"] == "session_config"
        )
        if queued:
            await case.observe("transport greeting", brain.speak_greeting())
            await case.observe("pipeline start", brain._on_pipeline_start(frames.StartFrame(), FrameDirection.DOWNSTREAM))
            producer = brain._generation
        else:
            brain._pipeline_started = True
            producer = asyncio.create_task(brain.speak_greeting())
        await case.paused.wait()
        await case.accept()
        # Observe the target before the frame handler's ordinary cancellation
        # can mask a missing ticket on the queued opening.
        if isinstance(brain, EnforceConversationBrain):
            case.trace.opening_targeted = brain.turn_port.is_revoked(producer)
        else:
            case.trace.opening_targeted = brain._generation is producer
        await case.handle_start()
        case.release.set()
        await case.observe("queued generation" if queued else "transport greeting", producer)

    base = await compare_script(script)
    assert ("transport greeting", "returned", None) in base.trace.calls
    assert ("frame handler", "returned", None) in base.trace.calls
    assert base.trace.opening_targeted == queued
    assert base.has_frame(GreetingPlaybackFrame) == (not queued)
    if queued:
        assert ("queued generation", "cancelled", None) in base.trace.calls


@pytest.mark.parametrize("branch", ["notice", "retained_close", "pickup", "language_notice"])
async def test_start_during_inline_dispatch_matches_legacy(branch):
    async def script(case):
        brain = case.brain
        if branch == "notice":
            brain._interrupted_reply = "The copper hatch is open."
            segment = "This call is being recorded."
            message_type = "event"
        elif branch == "retained_close":
            brain._completed_workflow = "atlas"
            brain._workflow_farewell_active = True
            brain._workflow_farewell_text = "The chart is safely filed."
            brain._farewell_cut_played = 0.
            brain._closing_followup_limit = 1
            segment = "Okay"
            message_type = "bot_text"
        elif branch == "pickup":
            brain._prepare_opening_greeting("Welcome to the lunar archive.")
            segment = "Hello"
            message_type = "transcript"
        else:
            brain._config.languages = ["hi-IN"]
            brain._config.language = brain._conversation_language = "hi-IN"
            brain._pending_language = "en-IN"
            brain._observe_language_candidate("en-IN")
            brain._handle_turn = AsyncMock(return_value=None)
            segment = "The copper observatory overlooks the western hillside."
            message_type = "bot_text"
        case.pause_on = lambda f: isinstance(f, frames.OutputTransportMessageUrgentFrame) and (
            f.message.get("type") == message_type
        )
        brain._pending_segments.append(segment)
        producer = asyncio.create_task(brain._consume_pending_turn())
        await case.paused.wait()
        assert brain._generation is None
        await case.accept()
        await case.handle_start()
        case.release.set()
        await case.observe("dispatch", producer)
        if branch == "language_notice":
            await case.observe("next generation", brain._generation)

    base = await compare_script(script)
    assert ("dispatch", "returned", None) in base.trace.calls
    assert base.has_frame(frames.TextFrame)
    if branch == "retained_close":
        assert base.has_frame(WorkflowClosingFrame)
    if branch == "pickup":
        assert base.has_frame(GreetingPlaybackFrame)
    if branch == "language_notice":
        assert "language_unsupported_notice_spoken" in base.brain._recorder.event_kinds()
        assert ("next generation", "returned", None) in base.trace.calls


@pytest.mark.parametrize("spawn", ["brain", "asyncio"])
async def test_reply_child_speaks_after_parent_is_cancelled(spawn):
    async def script(case):
        brain = case.brain
        children = asyncio.Queue()
        async def decorate():
            await case.release.wait()
            await brain._say("The amber dial is ready.")

        async def reply(_):
            create = brain.create_task if spawn == "brain" else asyncio.create_task
            children.put_nowait(create(decorate()))
            await asyncio.Event().wait()

        parent = await dispatch(brain, reply)
        child = await children.get()
        await case.accept()
        await case.handle_start()
        await case.observe("reply", parent)
        case.release.set()
        await case.observe("child", child)

    base = await compare_script(script)
    assert base.has_frame(frames.TextFrame, text="The amber dial is ready.")
    assert ("reply", "cancelled", None) in base.trace.calls
    assert ("child", "returned", None) in base.trace.calls
