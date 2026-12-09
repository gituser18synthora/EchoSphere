"""Private stereo replay through the production local Silero / legacy Sarvam assembly.

PYTEST_DONT_REWRITE: private payload comparisons must never render their operands.
"""

import asyncio
import base64
from collections import Counter, defaultdict
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, datetime
import hashlib
import itertools
import json
import logging
import os
from pathlib import Path
import socket
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock
import uuid
import wave

from loguru import logger
import numpy as np
import pytest
from pipecat.audio.turn.smart_turn.base_smart_turn import BaseSmartTurn, EndOfTurnState
from pipecat.audio.vad.vad_analyzer import VADAnalyzer
from pipecat.frames import frames
from pipecat.observers.base_observer import BaseObserver
from pipecat.pipeline.pipeline import Pipeline
from pipecat.processors.audio.vad_processor import VADProcessor
from pipecat.services.sarvam import stt as sdk_stt
from pipecat.turns.user_turn_processor import UserTurnProcessor
from pipecat.utils import utils as sdk_ids
from pipecat.workers.runner import WorkerRunner
from sarvamai.speech_to_text_streaming.socket_client import AsyncSpeechToTextStreamingSocketClient

from shared.config import get_settings
from tests.background_replay import load_clips
from tests.golden.assembly.clock import VirtualLoop
from tests.unit.test_turn_admission_settings import _config
from tests.unit.test_turn_shadow import Wire, build as build_segmented
from voice_runtime import brain as brain_module
from voice_runtime.barge_in import WordConfirmedBargeInStrategy
from voice_runtime.frames import FillerAudioOwner, FillerClearFrame
from voice_runtime.pipeline import build_voice_pipeline
from voice_runtime.recording import SessionRecorder, TurnRecord
from voice_runtime.sarvam_stt import EndpointedSarvamSTTService
from voice_runtime.smart_turn import EndpointReportingSmartTurnStrategy, SharedSmartTurnAnalyzer
from voice_runtime.turn_shadow import DECISION_KINDS
from voice_runtime.turn_stop import FinalBoundedTurnStopStrategy
from voice_runtime.vad_confidence import ConfidenceTrackingSileroVADAnalyzer


CLIPS = {clip["id"]: clip for clip in load_clips()}
ROOT = Path(os.environ.get("BACKGROUND_REPLAY_ROOT", "storage/tmp/background_replay"))
pytestmark = pytest.mark.skipif(
    not any((ROOT / clip["file"]).is_file() for clip in CLIPS.values()),
    reason="Private local recordings absent",
)
RATE = 8000
SAMPLES = 160  # 20 ms at 8 kHz.
# Replay-only bot-channel RMS threshold, -45 dBFS, with 120 ms release
# to bridge short gaps inside speech. Independent of the caller channel.
BOT_MEAN_SQUARE = (32768 * 10 ** (-45 / 20)) ** 2
BOT_RELEASE_FRAMES = 6


class ReplayFailure(Exception):
    """Messages are restricted to harness-owned labels, indexes and counts."""


def check(ok, label):
    if not ok:
        raise ReplayFailure(label)


class RecordedSocket:
    """Fake network below the real SDK message parser and callback dispatcher.

    Flush seals the pending PCM batch and publishes any due final once. The
    recorded offset itself also releases a final, even without a local VAD
    stop. A flush never moves future words into an earlier acoustic interval.
    """

    def __init__(self, loop, clip):
        self.loop = loop
        self.offsets = [(s["offset_s"] - clip["start_s"], s["text"]) for s in clip["segments"]]
        self.responses = asyncio.Queue()
        self.anchor = None
        self.sent = 0
        self.samples = 0
        self.buffered = 0
        self.flushes = 0

    def start_clip(self):
        self.anchor = self.loop.time()
        for offset, _ in self.offsets:
            self.loop.call_at(self.anchor + offset, self.release_due)

    def release_due(self):
        while self.anchor is not None and self.sent < len(self.offsets):
            offset, words = self.offsets[self.sent]
            if self.loop.time() < self.anchor + offset:
                return
            self.sent += 1
            # Mandatory SDK envelope metrics describe this in-process fake.
            self.responses.put_nowait({"type": "data", "data": {
                "request_id": str(self.sent), "transcript": words,
                "metrics": {"audio_duration": self.buffered / RATE, "processing_latency": 0.0},
            }})
            self.buffered = 0

    async def send(self, raw):
        packet = json.loads(raw)
        if packet.get("type") == "flush":
            self.flushes += 1
            self.release_due()
            self.buffered = 0
            return
        audio = packet["audio"]
        check(int(audio["sample_rate"]) == RATE and audio["encoding"] == "audio/wav", "audio envelope")
        size = len(base64.b64decode(audio["data"], validate=True))
        check(size > 0 and size % 2 == 0, "PCM envelope")
        self.samples += size // 2
        self.buffered += size // 2

    async def __aiter__(self):
        while True:
            yield await self.responses.get()

    @asynccontextmanager
    async def connect(self, **params):
        check(params.get("flush_signal") == "true" and params.get("input_audio_codec") == "pcm_s16le"
              and int(params["sample_rate"]) == RATE, "legacy socket negotiation")
        yield AsyncSpeechToTextStreamingSocketClient(websocket=self)


class OfflineClient:
    def __init__(self, streaming):
        self._speech_to_text_streaming = streaming

    @property
    def speech_to_text_streaming(self):
        return self._speech_to_text_streaming


def pair_id(frame_id, sibling):
    return frame_id if sibling is None else min(frame_id, sibling)


class ReplayOutput(Wire):
    def __init__(self):
        super().__init__()
        self.received = []
        self._owner_ordinals: dict[FillerAudioOwner, int] = {}

    def snapshot(self, frame):
        payload = vars(frame).copy()
        owner = payload.get("owner")
        if isinstance(owner, FillerAudioOwner):
            # Number the live object before deepcopy breaks sharing. Capture
            # its state now, even if a later clear cancels the same owner.
            ordinal = self._owner_ordinals.setdefault(owner, len(self._owner_ordinals) + 1)
            payload["owner"] = ("FillerAudioOwner", owner.turn_id, owner.cancelled, ordinal)
        return deepcopy(payload)

    async def process_frame(self, frame, direction):
        self.received.append((direction, type(frame), self.snapshot(frame)))
        await super().process_frame(frame, direction)


class PushAudit(BaseObserver):
    """Independent first-push evidence. Treat broadcast siblings as one edge."""

    def __init__(self, vad=None, adapter=None):
        super().__init__(observe_every_push=False)
        self.vad = vad
        self.adapter = adapter
        self.seen = set()
        self.audible = False
        self.generation = 0
        self.accepts = []
        self.vad_edges = []
        self.finals = []
        self.errors = 0
        self.frame_ids = set()
        self.first_media = self.last_media = None

    async def on_push_frame(self, data):
        f = data.frame
        if not data.first_push:
            return
        self.frame_ids.add(f.id)
        if isinstance(f, (frames.InputAudioRawFrame, frames.TranscriptionFrame, frames.BotStartedSpeakingFrame)):
            self.last_media = time.monotonic()
            if self.first_media is None:
                self.first_media = self.last_media
        if isinstance(f, frames.ErrorFrame):
            self.errors += 1
        if data.source is self.adapter and isinstance(f, frames.TranscriptionFrame) and f.finalized:
            self.finals.append(f.text)
        if not isinstance(f, (frames.BotStartedSpeakingFrame, frames.BotStoppedSpeakingFrame,
                              frames.InterruptionFrame, frames.VADUserStartedSpeakingFrame,
                              frames.VADUserStoppedSpeakingFrame)):
            return
        key = pair_id(f.id, f.broadcast_sibling_id)
        if key in self.seen:
            return
        self.seen.add(key)
        if isinstance(f, frames.BotStartedSpeakingFrame):
            if not self.audible:
                self.generation += 1
            self.audible = True
        elif isinstance(f, frames.BotStoppedSpeakingFrame):
            self.audible = False
        elif isinstance(f, frames.InterruptionFrame):
            if self.audible:
                self.accepts.append((self.generation, data.timestamp))
        elif data.source is self.vad:
            opening = isinstance(f, frames.VADUserStartedSpeakingFrame)
            self.vad_edges.append((opening, key, data.timestamp))


@dataclass
class Run:
    output: list
    events: list
    audit: PushAudit
    sink: object
    fingerprint: str
    fed: int = 0
    flushes: int = 0
    min_words: int | None = None
    vad_start_secs: float | None = None


def recorder_events(recorder):
    return [{k: v for k, v in ev.items() if k != "at"} for ev in recorder.events]


async def start_worker(loop, worker, brain, audit, name, *, reset_ids):
    worker.add_observer(audit)
    brain._naturalness._rng.seed(42)
    worker._observer._observers[0]._now = loop.wall
    runner = WorkerRunner(name=name, handle_sigint=False)
    await runner.add_workers(worker)
    if reset_ids:
        sdk_ids._ID = itertools.count(10000)
    running = asyncio.create_task(runner.run())
    await asyncio.sleep(.1)
    return running


async def play(loop, clip, path, network, *, smart_turn, profile, reset_ids):
    config = _config(profile)
    if smart_turn:
        config.language = "hi-IN"
    config.stt.update(provider="sarvam", model="saaras:v3")
    recorder = SessionRecorder("private-offline-replay", config)
    source, output = Wire(), ReplayOutput()
    worker, brain = build_voice_pipeline(
        config=config, recorder=recorder, transport_kind="telephony",
        transport=SimpleNamespace(input=lambda: source, output=lambda: output),
        use_vad=True, tts_sample_rate=RATE, stt_sample_rate=RATE,
    )
    check(recorder.turn_admission.turn_mode == "local_legacy_sarvam", "effective turn mode")
    inner, = (p for p in worker.pipeline.processors if isinstance(p, Pipeline))
    vad, = (p for p in inner.processors if isinstance(p, VADProcessor))
    adapter, = (p for p in inner.processors if isinstance(p, EndpointedSarvamSTTService))
    turns, = (p for p in inner.processors if isinstance(p, UserTurnProcessor))
    strategies = turns._user_turn_controller.user_turn_strategies
    stops = [FinalBoundedTurnStopStrategy]
    if smart_turn:
        stops.insert(0, EndpointReportingSmartTurnStrategy)
    check([type(s) for s in strategies.start] == [WordConfirmedBargeInStrategy]
          and [type(s) for s in strategies.stop] == stops, "turn strategies")
    if smart_turn:
        gate, = [e for e in recorder.events if e["kind"] == "smart_turn_gate"]
        check(gate["enabled"] is True and gate["reason"] == "auto_supported_language"
              and gate["language"] == "hi-IN" and isinstance(strategies.stop[0]._turn_analyzer, SharedSmartTurnAnalyzer),
              "Smart Turn model and admission")
    check(isinstance(vad._vad_controller._vad_analyzer, ConfidenceTrackingSileroVADAnalyzer)
          and isinstance(brain, brain_module.ConversationBrain) and brain in inner.processors, "voice assembly")

    audit = PushAudit(vad, adapter)
    running = await start_worker(loop, worker, brain, audit, "replay", reset_ids=reset_ids)
    network.start_clip()
    audible = False
    fed = 0
    last_energy = -BOT_RELEASE_FRAMES
    with wave.open(str(path), "rb") as wav:
        check((wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) == (RATE, 2, 2), "WAV format")
        while block := wav.readframes(SAMPLES):
            # Pad only the last, partial stereo frame. Never discard real PCM.
            stereo = np.frombuffer(block.ljust(SAMPLES * 4, b"\0"), dtype="<i2").reshape(-1, 2)
            if np.mean(np.square(stereo[:, 1], dtype=np.float64)) >= BOT_MEAN_SQUARE:
                last_energy = fed
            active = fed - last_energy < BOT_RELEASE_FRAMES
            if active != audible:
                await output.broadcast_frame(frames.BotStartedSpeakingFrame if active else frames.BotStoppedSpeakingFrame)
                audible = active
            await worker.queue_frame(frames.InputAudioRawFrame(stereo[:, 0].tobytes(), RATE, 1))
            fed += 1
            await asyncio.sleep(network.anchor + fed * SAMPLES / RATE - loop.time())
        check(fed == (wav.getnframes() + SAMPLES - 1) // SAMPLES, "frame cadence")
    if audible:
        await output.broadcast_frame(frames.BotStoppedSpeakingFrame)
    # Let the real VAD audio-idle stop, final retry and bounded turn stop drain.
    await asyncio.sleep(3)
    await worker.queue_frame(frames.EndWorkerFrame(reason="done"))
    await running
    check(any(cls is frames.EndFrame for _, cls, _ in output.received), "terminal output")
    check(audit.errors == 0 and network.samples > 0, "provider or frame error")
    check(audit.finals == [s["text"] for s in clip["segments"]], "adapter finals")
    return Run(output.received, recorder_events(recorder), audit, recorder.turn_shadow,
               recorder.turn_admission.fingerprint, fed, network.flushes,
               strategies.start[0]._min_words, vad._vad_controller._vad_analyzer.params.start_secs)


async def play_segmented(loop):
    """The segmented _replay exchange, using its offline assembly and two synthetic turns."""
    config = _config()
    config.stt["extra"] = {"transcripts": [""]}
    worker, brain, recorder, output = build_segmented(config)
    check(recorder.turn_admission.turn_mode == "segmented", "segmented mode")
    audit = PushAudit()
    running = await start_worker(loop, worker, brain, audit, "segmented", reset_ids=False)
    await brain.speak_greeting()
    check(b"Hello!" in await output.speech.get(), "segmented greeting")
    await output.broadcast_frame(frames.BotStartedSpeakingFrame)
    await asyncio.sleep(.3)
    await output.broadcast_frame(frames.BotStoppedSpeakingFrame)
    while not output.speech.empty():
        output.speech.get_nowait()
    await asyncio.sleep(.2)
    await worker.queue_frame(frames.VADUserStartedSpeakingFrame(timestamp=loop.wall()))
    await asyncio.sleep(.2)
    await worker.queue_frame(frames.InterimTranscriptionFrame("Please explain", "caller", "1"))
    await asyncio.sleep(.1)
    synthetic = "Please explain the renewal process"
    await worker.queue_frame(frames.TranscriptionFrame(synthetic, "caller", "2", finalized=True))
    await asyncio.sleep(.1)
    await worker.queue_frame(frames.VADUserStoppedSpeakingFrame(timestamp=loop.wall()))
    check(synthetic.encode() in await output.speech.get(), "segmented reply")
    await output.broadcast_frame(frames.BotStartedSpeakingFrame)
    await asyncio.sleep(.02)
    await worker.queue_frame(frames.VADUserStartedSpeakingFrame(timestamp=loop.wall()))
    await asyncio.sleep(.04)
    await worker.queue_frame(frames.TranscriptionFrame("Please stop right there", "caller", "3", finalized=True))
    await asyncio.sleep(.2)
    check(bool(audit.accepts), "segmented interruption")
    await output.broadcast_frame(frames.BotStoppedSpeakingFrame)
    await asyncio.sleep(.1)
    await worker.queue_frame(frames.EndWorkerFrame(reason="done"))
    await running
    return Run(output.received, recorder_events(recorder), audit, recorder.turn_shadow, recorder.turn_admission.fingerprint)


_CALL_SLOT = ContextVar("replay_call_slot")


class CallCounter:
    """Two disjoint SDK ID/name/UUID sequences, reproducible alone and interleaved."""

    def __init__(self, start=0):
        self.streams = (itertools.count(start, 2), itertools.count(start + 1, 2))

    def __next__(self):
        return next(self.streams[_CALL_SLOT.get()])


def replay(policy, clip, path, *, smart_turn=False, profile=None, isolation_modes=()):
    loop = VirtualLoop()
    network = RecordedSocket(loop, clip)

    async def local():
        return await play(loop, clip, path, network, smart_turn=smart_turn, profile=profile,
                          reset_ids=not isolation_modes)

    async def isolated(mode):
        # Tasks and callbacks inherit only their allocator slot. Frame routing,
        # observers, recorders and sinks all come from the production workers.
        token = _CALL_SLOT.set(0 if mode == "local_legacy_sarvam" else 1)
        try:
            return await local() if mode == "local_legacy_sarvam" else await play_segmented(loop)
        finally:
            _CALL_SLOT.reset(token)

    async def exchange():
        if isolation_modes:
            return await asyncio.gather(*(isolated(mode) for mode in isolation_modes))
        return await local()

    async def inline_silero(analyzer, buffer):
        # Only bypass run_in_executor. Identical PCM, ONNX model and VAD state machine.
        return analyzer._run_analyzer(buffer)

    async def inline_smart_turn(analyzer):
        # Same v3 inference, metrics and COMPLETE clear as the pinned SDK.
        state, result = analyzer._process_speech_segment(analyzer._audio_buffer)
        if state == EndOfTurnState.COMPLETE:
            analyzer._clear(state)
        return state, result

    def turn_record(**kwargs):
        kwargs.setdefault("timestamp", loop.wall())
        return TurnRecord(**kwargs)

    def offline(*args, **kwargs):
        raise ReplayFailure("unexpected network access")

    try:
        with pytest.MonkeyPatch.context() as patch:
            settings = get_settings()
            # Change both the environment and the already-resolved process snapshot.
            patch.setenv("TURN_POLICY", policy)
            patch.setattr(settings, "turn_policy", policy)
            patch.setattr(settings, "voice_call_recording_enabled", False)
            patch.setattr(settings, "sarvam_realtime_stt", False)
            patch.setattr(settings, "smart_turn_enabled", smart_turn)
            if smart_turn:
                patch.setattr(BaseSmartTurn, "analyze_end_of_turn", inline_smart_turn)
            patch.setenv("TEST_STT_REF", "offline-placeholder")
            patch.setattr(socket.socket, "connect", offline)
            patch.setattr(SessionRecorder, "_persist_event", AsyncMock())
            patch.setattr(sdk_stt, "AsyncSarvamAI", lambda **kwargs: OfflineClient(network))
            patch.setattr(VADAnalyzer, "analyze_audio", inline_silero)
            patch.setattr(sdk_stt, "time_now_iso8601", lambda: datetime.fromtimestamp(loop.wall(), UTC).isoformat())
            patch.setattr(brain_module, "TurnRecord", turn_record)
            counter = CallCounter if isolation_modes else itertools.count
            patch.setattr(sdk_ids, "_COUNTS", defaultdict(counter))
            patch.setattr(sdk_ids, "_ID", counter())
            unique = counter(1)
            patch.setattr(uuid, "uuid4", lambda: uuid.UUID(int=next(unique)))
            # Dataclass timestamp factories captured wall time before patching.
            for cls in (frames.VADUserStartedSpeakingFrame, frames.VADUserStoppedSpeakingFrame):
                closure = dict(zip(cls.__init__.__code__.co_freevars, cls.__init__.__closure__))
                patch.setattr(closure["__dataclass_dflt_timestamp__"], "cell_contents", loop.wall)
            patch.setattr(time, "time", loop.wall)
            patch.setattr(time, "monotonic", loop.time)
            patch.setattr(time, "monotonic_ns", lambda: round(loop.time() * 1e9))
            patch.setattr(time, "perf_counter", loop.time)
            task = loop.create_task(exchange())
            limit = loop.origin + clip["end_s"] - clip["start_s"] + 15
            try:
                loop.drain()
                while not task.done():
                    deadline = loop.deadline()
                    check(deadline <= limit, "virtual deadline exceeded")
                    loop.now = deadline
                    loop.drain()
                return task.result()
            finally:
                loop.finish()
    finally:
        loop.close()


def compare_delivery(left_run, right_run, *, exclude_events=()):
    left_events = [e for e in left_run.events if e["kind"] not in exclude_events]
    right_events = [e for e in right_run.events if e["kind"] not in exclude_events]
    for label, a, b in (("output", left_run.output, right_run.output), ("recorder", left_events, right_events)):
        check(len(a) == len(b), f"{label} length {len(a)}/{len(b)}")
        for index, (left, right) in enumerate(zip(a, b)):
            if left != right:
                # Never render frames, event values or transcript-bearing fields.
                if label == "output":
                    detail = left[1].__name__ + "/" + right[1].__name__
                    before, after = left[2], right[2]
                else:
                    detail = left["kind"] + "/" + right["kind"]
                    before, after = left, right
                keys = [key for key in before.keys() | after.keys() if before.get(key) != after.get(key)]
                raise ReplayFailure(f"{label} index {index} {detail} differing fields {sorted(keys)}")


def compare(legacy, shadow):
    compare_delivery(legacy, shadow, exclude_events={"turn_policy_admitted"})
    sink = shadow.sink
    check(legacy.sink is None and sink is not None, "selector")
    check(sink.errors == sink.dropped == sink.open_comparisons == 0 and sink.terminal_seen, "shadow integrity")
    check(legacy.audit.vad_edges == shadow.audit.vad_edges and legacy.audit.accepts == shadow.audit.accepts,
          "cross-policy push audit")
    accepts = Counter((r["generation"], r["legacy_at_ns"]) for r in sink.records
                      if r["kind"] == "interrupt_decision" and r["legacy"] == "accept")
    check(accepts == Counter(legacy.audit.accepts), "interruption comparison per audible push")
    edges = [(r["kind"] == "speech_open", pair_id(r["frame_id"], r["broadcast_sibling_id"]), r["timestamp"])
             for r in sink.records if r.get("source") == "vad" and r["kind"] in ("speech_open", "speech_close")]
    check(edges == shadow.audit.vad_edges, "VAD push correspondence")
    spans = [r for r in sink.records if r.get("source") == "vad" and r["kind"] in ("speech_open", "speech_close")]
    for index, edge in enumerate(spans):
        check(edge["span"] == index // 2 + 1 and (edge["kind"] == "speech_open") == (index % 2 == 0),
              "VAD span pairing")
    check(len(edges) % 2 == 0, "open VAD span at terminal")
    decisions = Counter((r["kind"], r.get("outcome", r.get("relation"))) for r in sink.records
                        if r["kind"] in DECISION_KINDS)
    return dict(frames=legacy.fed, spans=len(edges) // 2, accepts=len(legacy.audit.accepts),
                flushes=legacy.flushes, decisions={f"{k}/{v}": n for (k, v), n in sorted(decisions.items())})


def test_owner_snapshots_keep_sharing_and_capture_cancellation():
    output = ReplayOutput()
    first = FillerAudioOwner(turn_id=7)
    other = FillerAudioOwner(turn_id=7)
    before = output.snapshot(FillerClearFrame(first))["owner"]
    second = output.snapshot(FillerClearFrame(other))["owner"]
    first.cancel()
    after = output.snapshot(FillerClearFrame(first))["owner"]
    assert before == ("FillerAudioOwner", 7, False, 1)
    assert second == ("FillerAudioOwner", 7, False, 2)
    assert after == ("FillerAudioOwner", 7, True, 1)


@contextmanager
def private_clip(clip_id):
    clip = CLIPS[clip_id]
    path = ROOT / clip["file"]
    if not path.is_file():
        pytest.skip("Private local recording asset absent")
    # Third-party diagnostic logging can include partial or final transcripts.
    # Suppress it for both runs and never pass foreign exception text to pytest.
    failure = None
    saved_level = logging.root.manager.disable
    logging.disable(logging.CRITICAL)
    try:
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(logger._core, "min_level", float("inf"))
            check(hashlib.sha256(path.read_bytes()).hexdigest() == clip["sha256"], "WAV digest")
            yield clip, path
    except ReplayFailure as exc:
        failure = f"{clip_id}: {exc}"
    except Exception as exc:
        tb = exc.__traceback__
        while tb.tb_next:
            tb = tb.tb_next
        where = tb.tb_frame.f_code
        failure = f"{clip_id}: {type(exc).__name__} at {Path(where.co_filename).name}:{tb.tb_lineno}"
    finally:
        logging.disable(saved_level)
    if failure:
        raise pytest.fail.Exception(failure, pytrace=False) from None


@pytest.mark.parametrize("clip_id", list(CLIPS))
def test_private_production_mode_parity(clip_id, record_property):
    with private_clip(clip_id) as (clip, path):
        start = time.perf_counter()
        metrics = compare(replay("legacy", clip, path), replay("shadow", clip, path))
        metrics["seconds"] = round(time.perf_counter() - start, 3)
        record_property("clip_counts", json.dumps(metrics, sort_keys=True))


@pytest.mark.parametrize("clip_id", list(CLIPS))
def test_smart_turn_parity(clip_id, record_property):
    with private_clip(clip_id) as (clip, path):
        legacy = replay("legacy", clip, path, smart_turn=True)
        shadow = replay("shadow", clip, path, smart_turn=True)
        metrics = compare(legacy, shadow)
        metrics["smart_events"] = Counter(e["kind"] for e in legacy.events if e["kind"].startswith("smart_turn_"))
        record_property("smart_counts", json.dumps(metrics, sort_keys=True))


def test_unsupported_policy_falls_back_to_legacy():
    with private_clip("incident_later") as (clip, path):
        legacy = replay("legacy", clip, path)
        fallback = replay("enforce", clip, path)
        events = [e for e in fallback.events if e["kind"] == "turn_policy_fallback"]
        check(len(events) == 1 and events[0]["effective"] == "legacy" and events[0]["requested"] == "enforce"
              and events[0]["reason"] == "policy_not_available"
              and fallback.sink is None, "unsupported policy fallback")
        check(legacy.sink is None and all(e["kind"] != "turn_policy_fallback" for e in legacy.events),
              "plain legacy admission")
        compare_delivery(legacy, fallback, exclude_events={"turn_policy_admitted", "turn_policy_fallback"})


@pytest.mark.parametrize(("clip_id", "interrupts"), [("incident_later", True), ("overlap_no", False)])
def test_tenant_overrides(clip_id, interrupts, record_property):
    fields = {"barge_in_min_words": 3, "start_secs": 0.8}
    profile = {"mode": "custom", "overrides": {"telephony": {"turn_detection": fields}}}
    with private_clip(clip_id) as (clip, path):
        baseline = replay("legacy", clip, path)
        shadow_baseline = replay("shadow", clip, path)
        legacy = replay("legacy", clip, path, profile=profile)
        shadow = replay("shadow", clip, path, profile=profile)
        # The fingerprint includes policy. Hold it fixed for each comparison.
        for run, default in ((legacy, baseline), (shadow, shadow_baseline)):
            check(run.min_words == 3 and run.vad_start_secs == 0.8, "consumer override values")
            check(run.fingerprint != default.fingerprint, "tenant fingerprint")
        check(baseline.min_words != 3 and baseline.vad_start_secs != 0.8, "default consumer values")
        metrics = compare(legacy, shadow)
        original = Counter(baseline.audit.accepts)
        changed = Counter(legacy.audit.accepts)
        check(bool(original) is interrupts, "default interruption during playback")
        metrics.update(default_accepts=original.total(), appeared=(changed - original).total(),
                       disappeared=(original - changed).total())
        record_property("override_counts", json.dumps(metrics, sort_keys=True))


def test_parallel_shadow_calls_match_solo_and_keep_own_evidence(record_property):
    modes = ("local_legacy_sarvam", "segmented")
    with private_clip("incident_later") as (clip, path):
        runs = replay("shadow", clip, path, isolation_modes=modes)
        local, segmented = runs
        check(local.sink is not segmented.sink and local.audit.frame_ids.isdisjoint(segmented.audit.frame_ids),
              "disjoint calls and frame IDs")
        check(max(run.audit.first_media for run in runs) < min(run.audit.last_media for run in runs),
              "overlapping media on shared virtual clock")
        counts = {}
        for mode, run in zip(modes, runs):
            solo, = replay("shadow", clip, path, isolation_modes=(mode,))
            compare_delivery(solo, run)
            check(run.sink.errors == run.sink.open_comparisons == run.sink.dropped == run.audit.errors == 0
                  and run.sink.terminal_seen, "concurrent shadow integrity")
            records = run.sink.records
            check({r["turn_mode"] for r in records if "turn_mode" in r} == {mode}, "sink mode ownership")
            ids = {r[key] for r in records for key in ("frame_id", "broadcast_sibling_id") if r.get(key) is not None}
            check(bool(ids) and ids <= run.audit.frame_ids, "sink first-push provenance")
            check(solo.sink.records == records, "concurrent ledger differs from solo")
            counts[mode] = dict(records=len(records), referenced_ids=len(ids), output_frames=len(run.output),
                                recorder_events=len(run.events))
        record_property("concurrent_counts", json.dumps(counts, sort_keys=True))
