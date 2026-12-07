"""Passive turn evidence and parity with the assembled legacy worker."""

import ast
import asyncio
from collections import defaultdict
from copy import deepcopy
from dataclasses import fields
from hashlib import sha256
import itertools
from pathlib import Path
from types import SimpleNamespace
import time
from unittest.mock import AsyncMock
import uuid

import pytest
from pipecat.frames import frames
from pipecat.observers.base_observer import FramePushed
from pipecat.observers.turn_tracking_observer import TurnTrackingObserver
from pipecat.pipeline.pipeline import Pipeline
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.utils import utils as sdk_ids
from pipecat.workers.runner import WorkerRunner

from shared.config import Settings, get_settings
from tests.golden.assembly.clock import VirtualLoop
from tests.unit.test_turn_admission_settings import _config, _policy_events
from voice_runtime import brain as brain_module
from voice_runtime import pipeline, turn_context, turn_shadow
from voice_runtime.channel_profiles import turn_mode_for
from voice_runtime.frames import GreetingPlaybackFrame
from voice_runtime.latency_breakdown import TurnLatencyBreakdownObserver
from voice_runtime.recording import SessionRecorder, TurnRecord
from voice_runtime.stt_recovery import STTFinalMissingFrame
from voice_runtime.turn_context import BrainTurnContext, TurnContextSnapshot
from voice_runtime.turn_shadow import Observation, ShadowLedger, ShadowSink, ShadowTurnObserver


class Wire(FrameProcessor):
    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        await self.push_frame(frame, direction)


class CaptureOutput(Wire):
    def __init__(self):
        super().__init__()
        self.received = []
        self.speech = asyncio.Queue()

    async def process_frame(self, frame, direction):
        self.received.append((direction, type(frame), deepcopy(vars(frame))))
        if isinstance(frame, frames.TTSAudioRawFrame):
            self.speech.put_nowait(frame.audio)
        await super().process_frame(frame, direction)


def build(config=None, use_vad=True):
    config = config or _config()
    recorder = SessionRecorder("shadow-test", config)
    source, output = Wire(), CaptureOutput()
    worker, brain = pipeline.build_voice_pipeline(
        config=config, transport=SimpleNamespace(input=lambda: source, output=lambda: output),
        recorder=recorder, use_vad=use_vad, tts_sample_rate=16000,
    )
    return worker, brain, recorder, output


def topology(worker):
    inner, = [p for p in worker.pipeline.processors if isinstance(p, Pipeline)]
    return [type(p) for p in inner.processors], [type(o) for o in worker._observer._observers]


@pytest.fixture
def settings(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "turn_policy", Settings.model_fields["turn_policy"].default)
    monkeypatch.setattr(settings, "voice_call_recording_enabled", False)
    return settings


async def test_admission_observer_and_constructor_failure(settings, monkeypatch):
    baseline, _, recorder, _ = build()
    processors, observers = topology(baseline)
    assert observers == [TurnLatencyBreakdownObserver, TurnTrackingObserver]
    assert recorder.turn_shadow is None and _policy_events(recorder) == []
    await baseline.pipeline.cleanup()

    monkeypatch.setattr(settings, "turn_policy", " SHADOW ")
    worker, _, recorder, _ = build()
    assert topology(worker) == (processors, [observers[0], ShadowTurnObserver, observers[1]])
    assert isinstance(recorder.turn_shadow, ShadowSink)
    assert _policy_events(recorder) == [{
        "kind": "turn_policy_admitted", "policy": "shadow", "turn_mode": "segmented",
        "fingerprint": recorder.turn_admission.fingerprint,
    }]
    await worker.pipeline.cleanup()

    def broken(*args):
        raise ValueError("sensitive detail")

    monkeypatch.setattr(pipeline, "ShadowTurnObserver", broken)
    worker, _, recorder, _ = build()
    assert topology(worker) == (processors, observers)
    assert recorder.turn_shadow is None
    assert _policy_events(recorder) == [{
        "kind": "turn_policy_fallback", "requested": "shadow", "effective": "legacy",
        "reason": "shadow_build_error", "error": "ValueError",
    }]
    await worker.pipeline.cleanup()


@pytest.mark.parametrize(("provider", "realtime", "requested", "vad", "service", "mode"), [
    ("deepgram", False, "vad", True, "EchoDeepgramFluxSTTService", "deepgram_flux"),
    ("deepgram", False, "vad", False, "EchoDeepgramFluxSTTService", "deepgram_flux"),
    (None, False, "manual", True, "EndpointedSarvamSTTService", "local_legacy_sarvam"),
    ("sarvam", True, "manual", True, "RealtimeSarvamSTTService", "local_sarvam_realtime_manual"),
    ("sarvam", True, "vad", True, "RealtimeSarvamSTTService", "local_sarvam_realtime_manual"),
    ("mock", False, "vad", True, "EchoSTTService", "segmented"),
    ("mock", False, "vad", False, "EchoSTTService", "unknown"),
    ("sarvam", True, "manual", False, "RealtimeSarvamSTTService", "unknown"),
    ("sarvam", False, "manual", False, "EndpointedSarvamSTTService", "unknown"),
])
async def test_effective_mode_matches_built_service(settings, monkeypatch, provider, realtime, requested,
                                                    vad, service, mode):
    monkeypatch.setattr(settings, "sarvam_realtime_stt", realtime)
    monkeypatch.setattr(settings, "sarvam_realtime_endpointing", requested)
    monkeypatch.setenv("TEST_STT_REF", "offline-placeholder")
    config = _config()
    config.stt.update(provider=provider, model="flux-general-en" if provider == "deepgram" else "saaras:v4")
    worker, _, recorder, _ = build(config, vad)
    assert service in [cls.__name__ for cls in topology(worker)[0]]
    assert recorder.turn_admission.turn_mode == mode
    await worker.pipeline.cleanup()


def test_future_native_mode_requires_an_effective_vad_selection():
    assert turn_mode_for(None, "vad", True) == "sarvam_realtime_native_vad"
    assert turn_mode_for(None, "vad", False) == "unknown"


@pytest.mark.parametrize(("mode", "source"), [
    ("local_legacy_sarvam", "vad"), ("local_sarvam_realtime_manual", "vad"), ("segmented", "vad"),
    ("sarvam_realtime_native_vad", "provider"), ("deepgram_flux", "user_turn"), ("unknown", "user_turn"),
])
def test_independent_spans_generation_and_transcript_joins(mode, source):
    ledger = ShadowLedger(mode)
    ids = itertools.count()

    def edge(kind, ns=0):
        return ledger.observe(Observation(kind, ns, ns, "DOWNSTREAM", next(ids)))

    edge("generation_open")
    edge("user_turn_start")
    edge("provider_start")
    edge("vad_start")
    assert edge("vad_start") is None
    assert edge("vad_stop")["span"] == 1
    assert edge("vad_stop") is None
    assert edge("vad_start")["span"] == 2
    assert ledger.duplicates == {"vad_start": 1, "vad_stop": 1}
    expected = 2 if source == "vad" else 1
    accepted = edge("legacy_accept")
    assert (accepted["episode"], accepted["generation"]) == (expected, 1)
    assert edge(f"{source}_stop", 100)["span"] == expected
    for kind in ("final", "interim", "final_missing"):
        joined = edge(kind, 1_900_000_100)
        assert joined["episode"] == expected and joined["bot_audible"] is True
    assert edge("final", 2_100_000_100)["episode"] == "unknown"
    edge("generation_close")
    accepted = edge("legacy_accept", 2_100_000_100)
    assert (accepted["episode"], accepted["generation"]) == ("unknown", "unknown")


def test_frame_and_broadcast_dedup_and_bounded_sink():
    ledger = ShadowLedger("segmented")
    a = Observation("legacy_accept", 7, 8, "UPSTREAM", 121, 120)
    assert ledger.observe(a)["frame_id"] == 121
    for _ in range(4):
        assert ledger.observe(a) is None
    assert ledger.observe(Observation("legacy_accept", 7, 8, "DOWNSTREAM", 120, 121)) is None
    sink = ShadowSink()
    for i in range(4001):
        sink.append({"kind": "final", "frame_id": i})
    assert (len(sink.records), sink.records[0]["frame_id"], sink.dropped) == (4000, 1, 1)
    assert sink.counts() == {"final": 4001}


async def test_observer_subclasses_misses_privacy_and_error_isolation():
    class Broken:
        def __getattr__(self, _):
            raise RuntimeError

    sink = ShadowSink()
    observer = ShadowTurnObserver(BrainTurnContext(Broken()).snapshot, ShadowLedger("segmented"), sink)

    async def push(frame, first=True):
        await observer.on_push_frame(FramePushed(None, None, frame, FrameDirection.UPSTREAM, 17, first))

    await push(GreetingPlaybackFrame())
    await push(frames.InputAudioRawFrame(bytes(20), 16000, 1))
    await push(frames.TranscriptionFrame("caller private", "u", ""), first=False)
    await push(frames.TranscriptionFrame("caller private", "u", ""))
    assert sink.counts() == {"tts_stop": 1, "final": 1}
    assert observer._types[frames.InputAudioRawFrame] is None
    record = sink.records[-1]
    assert record["word_count"] == 2 and record["text_hash"] == sha256(b"caller private").hexdigest()[:12]
    assert "caller private" not in repr(sink.records)
    assert record["context"].unknown
    await observer.on_push_frame(None)
    assert sink.errors == 1


async def test_context_reads_are_independent_and_do_not_change_the_brain(settings, monkeypatch):
    class Broken:
        def __getattr__(self, _):
            raise RuntimeError

    missing = BrainTurnContext(Broken()).snapshot("stop")
    assert set(missing.unknown) == {f.name for f in fields(TurnContextSnapshot)} - {"unknown"}
    worker, brain, _, _ = build()
    reader = BrainTurnContext(brain)
    before = {name: id(value) for name, value in vars(brain).items()}
    for i in range(100):
        assert reader.snapshot("haan" if i % 2 else None).ask_kind in turn_context.ASK_KINDS
    assert before == {name: id(value) for name, value in vars(brain).items()}
    for kind in turn_context.ASK_KINDS | {"future"}:
        monkeypatch.setattr(brain, "_pending_ask", lambda: SimpleNamespace(kind=kind, question="Answer?"))
        view = reader.snapshot()
        assert view.ask_kind == (kind if kind != "future" else "none")
        assert view.ask_presented and not view.unknown
    monkeypatch.setattr(brain, "_pending_hub_options", ("continue",))
    assert reader.snapshot().ask_kind == "hub"
    await worker.pipeline.cleanup()


def test_observer_and_context_have_no_effectful_ports():
    forbidden = {"push_frame", "queue_frame", "queue_frames", "broadcast_frame", "broadcast_interruption",
                 "create_task", "add_event", "flush_event", "flush_event_soon", "cancel", "setattr"}
    for module in (turn_context, turn_shadow):
        tree = ast.parse(Path(module.__file__).read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute):
                assert node.attr not in forbidden
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id not in forbidden
            if module is turn_context and isinstance(node, (ast.Attribute, ast.Subscript)) and isinstance(
                node.ctx, (ast.Store, ast.Del)
            ):
                assert not any(
                    isinstance(part, ast.Name) and part.id == "brain" or
                    isinstance(part, ast.Attribute) and part.attr == "_brain"
                    for part in ast.walk(node.value)
                )


def _replay(policy, settings, second_utterance="Please stop right there", *, missing_final=False):
    """Drive the production worker on the golden suite's manually advanced loop."""
    loop = VirtualLoop()

    async def exchange():
        config = _config()
        # STT finals are scripted; the empty VAD stop segment has no words.
        config.stt["extra"] = {"transcripts": [""]}
        worker, brain, recorder, output = build(config)
        brain._naturalness._rng.seed(42)
        # Pipecat's latency observer captures its default clock at import time.
        worker._observer._observers[0]._now = loop.wall
        runner = WorkerRunner(name="replay", handle_sigint=False)
        await runner.add_workers(worker)
        # Establish an identical initial SDK ID stream at the media boundary.
        # IDs allocated to assembled objects differ by one observer. Every
        # subsequent allocation, including each frame and its sibling, is real.
        sdk_ids._ID = itertools.count(10000)
        running = asyncio.create_task(runner.run())
        await asyncio.sleep(0.1)
        await brain.speak_greeting()
        greeting = await output.speech.get()
        assert b"Hello!" in greeting
        await output.broadcast_frame(frames.BotStartedSpeakingFrame)
        await asyncio.sleep(0.3)
        await output.broadcast_frame(frames.BotStoppedSpeakingFrame)
        while not output.speech.empty():
            output.speech.get_nowait()
        await asyncio.sleep(0.2)
        await worker.queue_frame(frames.VADUserStartedSpeakingFrame(timestamp=loop.wall()))
        await asyncio.sleep(0.2)
        text = "Please explain the renewal process"
        await worker.queue_frame(frames.InterimTranscriptionFrame("Please explain", "caller", "1"))
        await asyncio.sleep(0.1)
        await worker.queue_frame(frames.TranscriptionFrame(text, "caller", "2", finalized=True))
        await asyncio.sleep(0.1)
        await worker.queue_frame(frames.VADUserStoppedSpeakingFrame(timestamp=loop.wall()))
        reply = await output.speech.get()
        assert text.encode() in reply
        await output.broadcast_frame(frames.BotStartedSpeakingFrame)
        await asyncio.sleep(0.02)
        reply_start = len(output.received)
        await worker.queue_frame(frames.VADUserStartedSpeakingFrame(timestamp=loop.wall()))
        await asyncio.sleep(0.04)
        if missing_final:
            # Two stable interims over sustained VAD confirm the cut. The
            # offline STT leg then reports the loss of this utterance's final.
            await worker.queue_frame(frames.InterimTranscriptionFrame(second_utterance, "caller", "3"))
            await asyncio.sleep(0.45)
            await worker.queue_frame(frames.InterimTranscriptionFrame(second_utterance, "caller", "4"))
        else:
            await worker.queue_frame(frames.TranscriptionFrame(second_utterance, "caller", "3", finalized=True))
        await asyncio.sleep(0.2)
        assert any(cls is frames.InterruptionFrame for _, cls, _ in output.received[reply_start:])
        await output.broadcast_frame(frames.BotStoppedSpeakingFrame)
        await asyncio.sleep(0.1)
        if missing_final:
            await worker.queue_frame(frames.VADUserStoppedSpeakingFrame(timestamp=loop.wall()))
            await asyncio.sleep(0.05)
            recorder.add_event("stt_final_missing", generation=73)
            await worker.queue_frame(STTFinalMissingFrame(generation=73))
            assert await output.speech.get() == reply
        await worker.queue_frame(frames.EndWorkerFrame(reason="done"))
        await running
        assert any(cls is frames.EndFrame for _, cls, _ in output.received)
        events = [{k: v for k, v in event.items() if k != "at"} for event in recorder.events
                  if event["kind"] != "turn_policy_admitted"]
        return output.received, events, recorder.turn_shadow

    try:
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(settings, "turn_policy", policy)
            if missing_final:
                # Exercise the real bounded pause timer on the virtual clock.
                # Smart Turn model inference runs on an independent thread.
                patch.setattr(settings, "smart_turn_enabled", False)
            patch.setattr(SessionRecorder, "_persist_event", AsyncMock())
            patch.setattr(sdk_ids, "_COUNTS", defaultdict(itertools.count))
            patch.setattr(sdk_ids, "_ID", itertools.count())
            unique = itertools.count(1)
            patch.setattr(uuid, "uuid4", lambda: uuid.UUID(int=next(unique)))
            # The dataclass timestamp factory, like the SDK observer clock, was
            # captured before this test's time patch.
            def turn_record(**kwargs):
                kwargs.setdefault("timestamp", loop.wall())
                return TurnRecord(**kwargs)

            patch.setattr(brain_module, "TurnRecord", turn_record)
            patch.setattr(time, "time", loop.wall)
            patch.setattr(time, "monotonic", loop.time)
            patch.setattr(time, "monotonic_ns", lambda: round(loop.time() * 1e9))
            patch.setattr(time, "perf_counter", loop.time)
            task = loop.create_task(exchange())
            try:
                loop.drain()
                for _ in range(500):
                    if task.done():
                        return task.result()
                    deadline = loop.deadline()
                    assert deadline <= loop.origin + 20, "worker did not finish within replay time"
                    loop.now = deadline
                    loop.drain()
                pytest.fail("worker did not quiesce")
            finally:
                loop.finish()
    finally:
        loop.close()


def test_assembled_exchange_has_identical_output_and_recorder_events(settings):
    legacy_frames, legacy_events, no_sink = _replay("legacy", settings)
    shadow_frames, shadow_events, sink = _replay("shadow", settings)
    assert no_sink is None
    assert legacy_frames == shadow_frames
    assert legacy_events == shadow_events
    assert sink.errors == 0
    assert {"legacy_accept", "final", "generation_open"} <= sink.counts().keys()
    assert any(r["kind"] == "legacy_accept" and r["generation"] == 2 for r in sink.records)


def test_assembled_stop_compares_interruptions_without_changing_output_or_events(settings):
    legacy_frames, legacy_events, _ = _replay("legacy", settings, "stop")
    shadow_frames, shadow_events, sink = _replay("shadow", settings, "stop")
    assert legacy_frames == shadow_frames
    assert legacy_events == shadow_events
    assert sink.errors == 0
    decision, = [record for record in sink.records if record["kind"] == "interrupt_decision"]
    assert decision["generation"] == 2
    assert decision["outcome"] == "agree_accept"
    assert decision["legacy_reason"] == "contextual short final (attention)"


def test_snapshot_reads_ask_options_and_identifier_delay_independently():
    texts = []

    def hold(text):
        texts.append(text)
        return 0.0

    brain = SimpleNamespace(
        _closing=False, _bot_speaking=False, _reply_audio_started=False, _reply_marker=0,
        _pending_hub_options=(), _open_turn=SimpleNamespace(text=None, workflow_side_effects=False),
        _short_barge_in_context=lambda _: None, _identifier_capture=SimpleNamespace(hold_delay=hold),
        _pending_ask=lambda: SimpleNamespace(question="Choose", kind="choice", options=["first", "second"]),
    )
    reader = BrainTurnContext(brain)
    assert reader.snapshot().identifier_hold_delay is None and not texts
    active = reader.snapshot("twelve")
    assert active.ask_options == ("first", "second") and active.identifier_hold_delay == 0.0
    assert texts == ["twelve"] and active.unknown == ()
    brain._identifier_capture = None
    assert reader.snapshot("twelve").identifier_hold_delay is None and texts == ["twelve"]

    def unavailable(*args):
        raise RuntimeError

    brain._identifier_capture = SimpleNamespace(hold_delay=unavailable)
    brain._pending_ask = unavailable
    missing = reader.snapshot("twelve")
    assert missing.ask_options == () and missing.identifier_hold_delay is None
    assert set(missing.unknown) == {"ask_kind", "ask_presented", "ask_options", "identifier_hold_delay"}


@pytest.mark.parametrize("terminal_frame", [frames.EndFrame, frames.CancelFrame])
async def test_endpoint_observer_discards_text_after_stops_and_terminal(terminal_frame):
    finals = ("private-evergreen", "private-summit ٢")
    joined = " ".join(finals)
    option = joined.upper()
    context = TurnContextSnapshot(
        closing=False, bot_speaking=False, reply_audio_started=False, identifier_capture_active=False,
        ask_kind="choice", ask_presented=True, reply_marker=0, open_turn_has_text=False,
        workflow_side_effects=False, short_word_class=None, unknown=(), ask_options=(option,),
    )
    reads = []

    def snapshot(text):
        reads.append(text)
        return context

    sink = ShadowSink()
    observer = ShadowTurnObserver(snapshot, ShadowLedger("segmented", base_pause_ms=1000), sink)

    async def push(frame, at):
        await observer.on_push_frame(FramePushed(None, None, frame, FrameDirection.DOWNSTREAM, at))

    await push(frames.UserStartedSpeakingFrame(), 0)
    interim = "interim-private-word"
    await push(frames.InterimTranscriptionFrame(interim, "caller", ""), 1)
    first = frames.TranscriptionFrame(finals[0], "caller", "")
    await push(first, 2)
    await push(first, 3)
    await push(frames.TranscriptionFrame(finals[1], "caller", ""), 4)
    stop, sibling = frames.UserStoppedSpeakingFrame(), frames.UserStoppedSpeakingFrame()
    stop.broadcast_sibling_id, sibling.broadcast_sibling_id = sibling.id, stop.id
    await push(stop, 5)
    assert reads[-1] == joined and reads.count(joined) == 1
    assert observer._final_texts == []
    endpoint, = [r for r in sink.records if r["kind"] == "end_of_thought"]
    assert endpoint["word_count"] == 3 and endpoint["features"].exact_option
    assert endpoint["reason"] == "no_condition"
    # A delayed sibling from the first stop cannot consume the next final.
    later = "private-next-final"
    await push(frames.TranscriptionFrame(later, "caller", ""), 6)
    await push(sibling, 7)
    await push(frames.UserStoppedSpeakingFrame(), 7)
    assert observer._final_texts == [later] and reads[-1] == later
    await push(terminal_frame(), 8)
    assert observer._final_texts == []
    await push(frames.TranscriptionFrame(later, "caller", ""), 9)
    assert observer._final_texts == [] and sink.errors == 0
    for text in (*finals, joined, option, interim, later):
        assert text not in repr(sink.records)
    assert sink.counts()["end_of_thought"] == 1


def test_assembled_endpoint_matches_each_legacy_turn_close(settings):
    legacy_frames, legacy_events, _ = _replay("legacy", settings)
    shadow_frames, shadow_events, sink = _replay("shadow", settings)
    assert legacy_frames == shadow_frames
    assert legacy_events == shadow_events and sink.errors == 0
    stops = [r for r in sink.records if r["kind"] == "speech_close" and r["source"] == "user_turn"]
    endpoints = [r for r in sink.records if r["kind"] == "end_of_thought"]
    assert stops
    assert len(endpoints) == sum(cls is frames.UserStoppedSpeakingFrame for _, cls, _ in legacy_frames)
    assert [(e["user_turn"], e["timestamp"]) for e in endpoints] == [(s["span"], s["timestamp"]) for s in stops]
    assert endpoints[0]["word_count"] == 5
    assert "base_pause_ms" not in endpoints[0]["unknown"]
    assert "Please explain the renewal process" not in repr(sink.records)


def test_assembled_missing_final_after_cut_compares_recovery(settings):
    legacy_frames, legacy_events, _ = _replay("legacy", settings, missing_final=True)
    shadow_frames, shadow_events, sink = _replay("shadow", settings, missing_final=True)
    assert shadow_frames == legacy_frames and shadow_events == legacy_events
    assert sink.errors == 0
    action, = [e["action"] for e in legacy_events if e["kind"] == "stt_repeat_requested"]
    recovery, = [r for r in sink.records if r["kind"] == "recovery_decision"]
    assert recovery["generation"] == 2 and recovery["interrupted"]
    assert recovery["trigger"] == "missing_final_cut"
    assert recovery["legacy_action"] == action == "resume_interrupted_reply"
    assert recovery["candidate_action"] in ("ask_repeat", "reask_pending_question")
    assert "Please stop right there" not in repr(sink.records)


@pytest.mark.parametrize(("age_ns", "expected"), [
    (turn_shadow._LOOKBACK_NS + 1, ("unknown", "unknown", "unknown")),
    (turn_shadow._LOOKBACK_NS, (2500, 2500, "same")),
    (100_000_000, (600, 600, "same")),
])
def test_endpoint_uses_a_preceding_physical_close_only_within_lookback(age_ns, expected):
    ledger = ShadowLedger("local_legacy_sarvam")
    close_ns = 200_000_000
    turn_open_ns = close_ns + age_ns
    for frame_id, (kind, at) in enumerate((
        ("vad_start", 0), ("vad_stop", close_ns), ("user_turn_start", turn_open_ns),
        ("user_turn_stop", turn_open_ns + 500_000_000),
    )):
        ledger.observe(Observation(kind, at, at, "DOWNSTREAM", frame_id))
    endpoint, = [r for r in ledger.drain_decisions() if r["kind"] == "end_of_thought"]
    timing = ("legacy_silence_ms", "candidate_total_ms", "relation")
    assert tuple(endpoint[key] for key in timing) == expected
    assert set(timing).intersection(endpoint["unknown"]) == (set(timing) if expected[0] == "unknown" else set())
