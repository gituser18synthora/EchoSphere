"""Replay real frames through ConversationBrain with scripted external actors."""
import asyncio
import builtins
from contextlib import ExitStack, contextmanager
from copy import deepcopy
import io
import os
from pathlib import Path
import socket
import sqlite3
import sys
import time
from types import SimpleNamespace
from unittest.mock import patch

from pipecat.frames import frames
from pipecat.processors.frame_processor import FrameDirection
from sqlalchemy.pool import Pool

# shared.config normally loads the repository .env as an import side effect.
# Disable the loader before a standalone recorder imports any application code.
with patch.dict(os.environ, {"PYTHON_DOTENV_DISABLED": "1"}):
    import shared.config as config

from tests.unit.test_held_segment_guard import make_brain
from tests.unit.test_turn_endpointing import transcript
from voice_runtime import brain as runtime, closing_lifecycle
from voice_runtime.recording import TurnRecord
from .actors import Actors
from .clock import VirtualLoop


@contextmanager
def isolated(loop):
    attempts = []

    def deny(operation):
        def fail(*args, **kwargs):
            attempts.append(operation)
            raise AssertionError(f"external operation during replay: {operation}")
        return fail

    def guarded_open(original):
        def guarded(file, *args, **kwargs):
            if isinstance(file, (str, os.PathLike)) and Path(file).name == ".env":
                deny(".env")()
            return original(file, *args, **kwargs)
        return guarded

    # The dataclass captured time.time at import, before the scoped clock patch.
    def turn_record(**fields):
        fields.setdefault("timestamp", loop.wall())
        return TurnRecord(**fields)

    with ExitStack() as stack:
        stack.enter_context(patch.object(runtime, "TurnRecord", turn_record))
        stack.enter_context(patch.object(closing_lifecycle, "TurnRecord", turn_record))
        for module, name in ((socket.socket, "connect"), (socket.socket, "connect_ex"),
                             (socket, "getaddrinfo"), (Pool, "connect"), (sqlite3, "connect"), (time, "sleep")):
            stack.enter_context(patch.object(module, name, deny(name)))
        for module in (io, builtins):
            stack.enter_context(patch.object(module, "open", guarded_open(module.open)))
        stack.enter_context(patch.dict(os.environ, {}, clear=True))
        stack.enter_context(patch.object(config, "get_settings", return_value=SimpleNamespace()))
        for name, read in (("monotonic", loop.time), ("perf_counter", lambda: 2048 + loop.now - loop.origin),
                           ("time", loop.wall)):
            stack.enter_context(patch.object(time, name, read))
        yield
        if attempts:
            raise AssertionError(f"external operations caught by runtime: {attempts}")


FRAME_TYPES = {
    "pipeline_start": frames.StartFrame, "transport_end": frames.EndFrame,
    "tts_complete": runtime.ReplyTTSCompleteFrame, "tts_cut": runtime.ReplyTTSInterruptedFrame,
    "start": frames.UserStartedSpeakingFrame, "stop": frames.UserStoppedSpeakingFrame,
    "interrupt": frames.InterruptionFrame, "bot_start": frames.BotStartedSpeakingFrame,
    "bot_stop": frames.BotStoppedSpeakingFrame, "vad_start": frames.VADUserStartedSpeakingFrame,
    "vad_stop": frames.VADUserStoppedSpeakingFrame, "interim": frames.InterimTranscriptionFrame,
    "eager": runtime.STTEagerEndOfTurnFrame, "resumed": runtime.STTTurnResumedFrame,
    "missing": runtime.STTFinalMissingFrame, "greeting": runtime.GreetingPlayedFrame,
    "closing_played": runtime.WorkflowClosingPlayedFrame,
}


@contextmanager
def method_calls(brain, note):
    # PY_START fires once per invocation, never on a coroutine resumption.
    # Monitoring individual code objects leaves dispatch and task identity intact.
    monitor = sys.monitoring
    tool = next(i for i in range(6) if monitor.get_tool(i) is None)
    monitor.use_tool_id(tool, "assembly replay")
    try:
        monitor.register_callback(tool, monitor.events.PY_START,
                                  lambda code, offset: note("call", code.co_name))
        for name in vars(type(brain)):
            fn = getattr(type(brain), name, None)
            if hasattr(fn, "__code__"):
                monitor.set_local_events(tool, fn.__code__, monitor.events.PY_START)
        yield
    finally:
        monitor.clear_tool_id(tool)
        monitor.free_tool_id(tool)


def set_brain_field(brain, name, value):
    """Apply a case fixture to an existing brain or open-turn attribute."""
    if name.startswith("_open_turn."):
        target, field = brain._open_turn, name.removeprefix("_open_turn.")
    else:
        target, field = brain, name
    if not hasattr(target, field):
        raise ValueError(f"unknown brain field: {name}")
    setattr(target, field, deepcopy(value))


class Replay:
    def __init__(self, loop, case):
        self.loop = loop
        self.case = case
        self.brain, self.gate, _ = make_brain(guard=case.initial.get("guard", True))
        self.serial = 0
        self.actors = {}
        self.releases = {}
        self.claims = []
        self.closed = False
        self.peers = Actors(self)
        b = self.brain
        self.strategy = None
        if "strategy" in case.initial:
            self.strategy = self.peers.make_strategy(case.initial["strategy"])
        b._handle_turn = self.handle_turn
        b.push_frame = self.push
        b._notify_client = self.notify
        for name, value in case.initial.get("state", {}).items():
            self.set_field(name, value)

        def event(kind, **data):
            self.loop.note("event", kind, deepcopy(data))
        b._recorder.add_event = b._recorder.flush_event_soon = event

        async def flush(kind, **data):
            event(kind, **data)
        b._recorder.flush_event = flush

    def set_field(self, name, value):
        set_brain_field(self.brain, name, value)

    def barrier(self, name):
        if name not in self.releases:
            self.releases[name] = self.loop.create_future()
        return self.releases[name]

    async def push(self, frame, direction=FrameDirection.DOWNSTREAM):
        self.loop.note("push", type(frame).__name__, getattr(frame, "text", None),
                       getattr(direction, "name", None))

    async def notify(self, payload):
        self.loop.note("notify", deepcopy(payload))
        if self.case.initial.get("slow_transcript") and payload.get("type") == "transcript":
            await self.barrier("transcript")
        if self.case.initial.get("slow_notify") and payload.get("name") == "bot_speaking_started":
            await self.barrier("notify")

    async def handle_turn(self, text):
        b = self.brain
        anchor = b._turn_audio_start.get()
        self.loop.note("dispatch", text, anchor, b._latency.endpoint_by, self.snapshot())
        record = TurnRecord(role="user", text=text, timestamp=self.loop.wall(), audio_started_at=anchor)
        b._open_turn.record = record
        b._recorder.add_turn(record)
        b._history.append({"role": "user", "content": text})
        mode = self.case.initial.get("generation", "complete")
        if mode == "workflow":
            b._open_turn.workflow = ("booking", "booking", text)
        if mode == "self_cancel":
            await b._cancel_generation("hangup")
            self.loop.note("self.cancel.returned")
        if mode in ("blocked", "workflow"):
            await self.barrier("generation")
        if mode == "workflow":
            reply = "Which booking?"
            b._recorder.add_turn(TurnRecord(role="bot", text=reply, timestamp=self.loop.wall()))
            b._history.append({"role": "assistant", "content": reply})
            b._last_bot_reply = reply
        if b._open_turn.record is record:
            b._open_turn.record = b._open_turn.text = None

    def snapshot(self):
        b = self.brain
        return {
            "recorded_interruption": (getattr(b._recorder, "call_state", None) or {}).get("interruption_detected"),
            "segments": list(b._pending_segments), "held": deepcopy(b._held_multiword),
            "active": b._turn_active, "physical": b._physical_speech_active,
            "closing": b._closing, "open": b._open_turn.text, "reply_audio": b._reply_audio_started,
            "question": b._pending_workflow_question, "workflow": b._active_workflow,
            "clarification": deepcopy(b._pending_context_clarification), "language": b._conversation_language,
            "generation": self.loop.tasks.get(b._generation),
            "missing": b._pending_missing_stt_generation, "history": deepcopy(b._history),
            "turns": [[t.role, t.text, t.timestamp, t.audio_started_at] for t in b._recorder.turns],
            "open_record_in_turns": any(t is b._open_turn.record for t in b._recorder.turns),
            "pending_ask": deepcopy(b._pending_ask_shape), "reply": b._last_bot_reply,
            "greeting_heard": (b._opening_greeting or {}).get("heard"),
            "pending_close": b._pending_workflow_close,
            "smart_closed": b._smart_turn_closed, "committed": b._open_turn.workflow_committed,
            "side_effects": b._open_turn.workflow_side_effects,
            "detached": sorted(self.loop.tasks[t] for t in b._detached_segment_tasks),
        }

    async def operate(self, event):
        b, op, data = self.brain, event.op, dict(event.payload)
        if op in ("gate", "verdict", "claim", "rewind", "preload_tasks", "speculate", "inspect", "rewind_unclaimed"):
            await getattr(self.peers, op)(**data)
            return
        if op == "hearing_probe_answer":
            await b._answer_hearing_probe(data["text"], self.loop.wall())
            return
        if op == "speak_greeting":
            await b.speak_greeting()
            return
        if op == "wait_for_opening":
            async def setup():
                self.loop.note("opening.setup")
                await self.barrier("opening")
            b._ensure_session_setup = setup
            return
        if op == "set":
            for name, value in data.items():
                self.set_field(name, value)
            return
        if op == "release":
            self.barrier(data["name"]).set_result(data.get("result", True))
            return
        if op == "cancel":
            task = self.actors[data["actor"]]
            self.loop.note("actor.cancel", self.loop.tasks[task])
            task.cancel()
            return
        if op == "cleanup":
            await b.cleanup()
            self.closed = True
            return
        if op == "flux":
            from tests.unit.test_brain_turn_dedup import flux_final
            frame = flux_final(**data)
        elif op == "final":
            self.serial += 1
            data.setdefault("timestamp", f"segment-{self.serial}")
            data.setdefault("metrics", {"audio_duration": 1 + self.serial / 100})
            frame = transcript(**data)
        else:
            if op == "vad_start":
                data.setdefault("timestamp", self.loop.wall())
                b._latency.mark_speech_started()
            if op == "vad_stop":
                data.setdefault("timestamp", self.loop.wall())
                b._latency.mark_speech_stopped()
            if op == "interim":
                data.update(user_id="caller", timestamp="partial")
            frame = FRAME_TYPES[op](**data)
        if self.strategy is not None:
            verdict = await self.strategy.process_frame(frame)
            self.loop.note("barge.strategy", verdict.name, self.strategy.provisional)
        await b.process_frame(frame, FrameDirection.DOWNSTREAM)

    def run(self):
        for event in self.case.events:
            self.loop.advance(event.at, input_first=event.input_first)
            self.loop.note("input", event.actor, event.op)
            task = self.loop.create_task(self.operate(event))
            self.actors[event.actor] = task
            self.loop.drain()
        self.loop.advance(self.case.end)
        self.loop.drain()
        self.loop.note("end", self.snapshot())
        if not self.closed:
            task = self.loop.create_task(self.brain.cleanup())
            self.loop.drain()
            task.result()
        self.loop.note("after.cleanup", self.snapshot(), [self.loop.tasks[t] for t in self.loop.pending()])
        self.loop.finish()
        for task in self.loop.tasks:
            if not task.cancelled():
                task.result()
        return self.loop.log


def replay(case):
    loop = VirtualLoop()
    try:
        with isolated(loop):
            scene = Replay(loop, case)
            with method_calls(scene.brain, loop.note):
                return scene.run()
    finally:
        try:
            if loop.pending():
                loop.finish()
        finally:
            loop.close()
