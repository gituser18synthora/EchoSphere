"""Step 6b. Local Silero + manual Sarvam realtime, with synthetic input only."""

import asyncio
import base64
import json
import socket
import struct
import time
from collections import Counter
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pipecat.frames import frames
from pipecat.observers.base_observer import BaseObserver
from pipecat.pipeline.pipeline import Pipeline
from pipecat.processors.audio.vad_processor import VADProcessor
from pipecat.turns.user_turn_processor import UserTurnProcessor
from websockets.protocol import State

from shared.config import get_settings
from tests.golden.assembly.clock import VirtualLoop
from tests.unit import test_turn_enforce_equivalence as local
from tests.unit.test_turn_enforce_equivalence import MS, clock
from tests.unit.test_turn_shadow import Wire
from voice_runtime import pipeline, sarvam_realtime_stt, turn_decisions
from voice_runtime.barge_in import WordConfirmedBargeInStrategy
from voice_runtime.recording import SessionRecorder
from voice_runtime.sarvam_realtime_stt import RealtimeSarvamSTTService
from voice_runtime.sarvam_stt import EndpointedSarvamSTTService
from voice_runtime.smart_turn import EndpointReportingSmartTurnStrategy
from voice_runtime.turn_shadow import ShadowTurnObserver
from voice_runtime.turn_stop import FinalBoundedTurnStopStrategy


MODE = "local_sarvam_realtime_manual"
RATE = 16000
KNOWN_DIFFERENCES = {
    **local.KNOWN_DIFFERENCES,
    "expired_short_final": "After the 500 ms partial deadline only legacy accepts. Shadow honours the accept.",
    "repeated_confirmation": "A stable partial and its final log two confirmations of the same interruption.",
    "double_talk_identical": "An exact repeat over playback still drops just like a matched return.",
    "echo_tail_repeat": "A repeat that began in the echo window drops even when its final arrives later.",
    "owed_during_next_speech": "The adapter settles the first span, but downstream attributes its final to span 2.",
    "owed_outside_lookback": "The adapter admits a positioned final for 2.5 s, but the interruption join ends at 2 s.",
}


def test_known_difference_names():
    assert set(KNOWN_DIFFERENCES) == {
        "probe_contact", "questioning_yes", "hum_yes", "gate_changed", "close_committed",
        "second_stop", "queued_final", "expired_short_final", "double_talk_identical",
        "repeated_confirmation", "owed_during_next_speech", "owed_outside_lookback",
        "echo_tail_repeat",
    }


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("unexpected network access in Step 6b")

    monkeypatch.setattr(socket.socket, "connect", unexpected)
    monkeypatch.setattr(socket, "getaddrinfo", unexpected)
    monkeypatch.setattr(SessionRecorder, "_persist_event", AsyncMock())


def build(patch, *, policy="shadow", model="saaras:v4", smart=False, recorder=None, guard=False, endpointing="manual"):
    settings = get_settings().model_copy(update={
        "turn_policy": policy, "sarvam_realtime_stt": True,
        "sarvam_realtime_endpointing": endpointing, "sarvam_realtime_stream_type": "balanced",
        "voice_call_recording_enabled": False, "smart_turn_enabled": smart,
    })
    patch.setattr(pipeline, "get_settings", lambda: settings)
    # The guard is on by default since 2026-12-24; these scripts name their choice.
    config = local._config({
        "mode": "custom", "overrides": {"telephony": {"turn_detection": {"background_speech_guard": int(guard)}}},
    })
    config.language, config.languages = "en-IN", ["en-IN"]
    config.stt.update(provider="sarvam", model=model, api_key_reference="offline")
    recorder = recorder or SessionRecorder("manual-script", config)
    source, output = Wire(), Wire()
    worker, brain = pipeline.build_voice_pipeline(
        config=config, recorder=recorder, transport_kind="telephony",
        transport=SimpleNamespace(input=lambda: source, output=lambda: output),
        stt_sample_rate=RATE, tts_sample_rate=RATE,
    )
    inner, = (p for p in worker.pipeline.processors if isinstance(p, Pipeline))
    service, = (p for p in inner.processors if isinstance(p, (RealtimeSarvamSTTService, EndpointedSarvamSTTService)))
    turns, = (p for p in inner.processors if isinstance(p, UserTurnProcessor))
    detector, = (p for p in inner.processors if isinstance(p, VADProcessor))
    assert inner.processors.index(detector) < inner.processors.index(service)
    assert inner.processors.index(service) < inner.processors.index(turns) < inner.processors.index(brain)
    return SimpleNamespace(
        worker=worker, brain=brain, recorder=recorder, output=output, stt=service, turns=turns,
        strategies=turns._user_turn_controller.user_turn_strategies, admission=recorder.turn_admission,
    )


def check_manual(call, smart=False, guard=False):
    admission = call.admission
    assert admission.turn_mode == MODE
    assert admission.tenant_keys == ("turn_detection.background_speech_guard",)
    assert admission.turn["background_speech_guard"] == int(guard)
    assert admission.process["sarvam_realtime_stt"] is True
    assert admission.process["realtime_endpointing_requested"] == "manual"
    assert admission.process["realtime_endpointing_effective"] == "manual"
    assert type(call.stt) is RealtimeSarvamSTTService and call.stt.endpointing == "manual"
    assert call.stt.service_metadata_frame().user_turn_strategies is None
    assert [type(s) for s in call.strategies.start] == [WordConfirmedBargeInStrategy]
    stops = [EndpointReportingSmartTurnStrategy] if smart else []
    assert [type(s) for s in call.strategies.stop] == [*stops, FinalBoundedTurnStopStrategy]
    assert call.strategies.stop[-1].wait_for_transcript is True
    assert turn_decisions.candidate_cap_ms(admission.turn_mode) == 500


@pytest.mark.parametrize("policy", ["shadow", "enforce"])
@pytest.mark.parametrize("smart", [False, True])
async def test_manual_admission(monkeypatch, policy, smart):
    call = build(monkeypatch, policy=policy, smart=smart)
    try:
        check_manual(call, smart)
        assert call.admission.policy_requested == policy
        shadow = policy == "shadow"
        assert call.admission.policy == ("shadow" if shadow else "legacy")
        assert call.admission.policy_fallback_reason == (None if shadow else "policy_not_available")
        observers = call.worker._observer._observers
        assert sum(isinstance(o, ShadowTurnObserver) for o in observers) == int(shadow)
        assert (call.recorder.turn_shadow is not None) is shadow
    finally:
        await call.worker.pipeline.cleanup()


async def test_unserved_model_uses_legacy_admission(monkeypatch):
    # The installed streaming SDK serves only v3 and v4. First exercise an
    # actually unknown model, then remove just v4's realtime mapping so the
    # fallback can also be constructed with a valid streaming model.
    recorder = SessionRecorder("unserved", local._config())
    with pytest.raises(ValueError, match="Unsupported model 'unserved'"):
        build(monkeypatch, model="unserved", recorder=recorder)
    assert recorder.turn_admission.turn_mode == local.MODE
    assert recorder.turn_admission.process["realtime_endpointing_effective"] is None

    models = dict(sarvam_realtime_stt.REALTIME_MODEL_FOR)
    del models["saaras:v4"]
    monkeypatch.setattr(sarvam_realtime_stt, "REALTIME_MODEL_FOR", models)
    call = build(monkeypatch)
    try:
        assert call.admission.turn_mode == local.MODE
        assert type(call.stt) is EndpointedSarvamSTTService
    finally:
        await call.worker.pipeline.cleanup()


def test_no_runtime_import_of_enforce():
    local.test_no_runtime_import_of_enforce()


async def test_manual_state_grid(monkeypatch, clock, record_property):
    call = build(monkeypatch)
    try:
        check_manual(call)
        # The 6a6 single-final matrix is mode independent. Only an earlier
        # eligible partial can start the deadline before this final (tested below).
        await local.test_short_final_state_grid(clock, call.admission.turn, record_property)
    finally:
        await call.worker.pipeline.cleanup()


class ScriptedSocket:
    """Exercise Pipecat's JSON receive loop and retain exactly what went on the wire."""

    def __init__(self, request_id, callback):
        self.request_id = request_id
        self.callback = callback
        self.state = State.OPEN
        self.sent = []
        self.received = 0
        self.open_at = 0
        self.closed = []
        self.inbox = asyncio.Queue()
        self.inbox.put_nowait({"event": "session.begin", "request_id": request_id})

    async def __aiter__(self):
        while (message := await self.inbox.get()) is not None:
            yield json.dumps(message)

    async def send(self, raw):
        data = json.loads(raw)
        self.sent.append(data)
        if data["event"] == "audio_input":
            self.received += len(base64.b64decode(data["audio"], validate=True))
        elif data["event"] == "speech_start":
            self.open_at = self.received
        elif data["event"] == "speech_end":
            self.closed.append((self.open_at, self.received))
            self.open_at = self.received

    def stall_next_send(self, event=None, *, after=0):
        """Pause after receipt, before send returns. The reader can reconnect meanwhile."""
        release = asyncio.Event()
        send = self.send

        async def paused(raw):
            nonlocal after
            if event is not None and json.loads(raw)["event"] != event:
                return await send(raw)
            if after:
                after -= 1
                return await send(raw)
            self.send = send
            await send(raw)
            await release.wait()

        self.send = paused
        return release

    def fail_once(self, event, *, after=0):
        """One failed write before receipt. The same peer remains writable."""
        send = self.send

        async def fail(raw):
            nonlocal after
            if json.loads(raw)["event"] == event:
                if not after:
                    self.send = send
                    raise OSError("scripted write failure")
                after -= 1
            await send(raw)

        self.send = fail

    async def ping(self):
        assert self.state == State.OPEN

    async def close(self):
        self.state = State.CLOSED

    def message(self, text, *, partial=False, idx=None, bounds=None, positions=True, named=False):
        # Measure from the bytes received on this socket, never the adapter's
        # counters, the virtual wall clock or the time of transcript delivery.
        # In native mode the script supplies the provider range explicitly.
        if idx is None:
            idx = len(self.closed) if self.received > self.open_at else max(0, len(self.closed) - 1)
        data = {
            "event": "transcript.partial" if partial else "transcript.final",
            "language": "en-IN", "text": text, "utterance_idx": idx,
        }
        # The live transcript has no request id. Pipecat supplies it on
        # the resulting frame. Only adversarial session conflicts name it.
        if named:
            data["request_id"] = self.request_id
        if positions:
            if bounds is None:
                bounds = self.closed[idx] if idx < len(self.closed) else (self.open_at, self.received)
            start, end = bounds
            assert 0 <= start < end <= self.received
            data.update(speech_start_s=start / (RATE * 2), speech_end_s=end / (RATE * 2))
        return data

    @property
    def events(self):
        return [data["event"] for data in self.sent]

    @property
    def chunks(self):
        return [base64.b64decode(data["audio"], validate=True) for data in self.sent if data["event"] == "audio_input"]


class Audit(BaseObserver):
    def __init__(self, adapter, *, reply_source=None):
        super().__init__(observe_every_push=True)
        self.adapter = adapter
        self.reply_source = reply_source
        self.reply_lengths = []
        self.output = []
        self.errors = []
        self.cuts = []
        self.stops = []

    async def on_push_frame(self, data):
        if self.reply_source is not None and data.source is self.reply_source and type(data.frame) is frames.TextFrame:
            self.reply_lengths.append(len(data.frame.text.strip()))
        if isinstance(data.frame, frames.ErrorFrame):
            self.errors.append(data.frame)
        if data.source is self.adapter:
            self.output.append(data.frame)
            # Count upstream copies once, independently of shadow's broadcast dedup.
            if isinstance(data.frame, frames.InterruptionFrame):
                self.cuts.append(data.timestamp)
            elif isinstance(data.frame, frames.UserStoppedSpeakingFrame):
                self.stops.append(data.timestamp)


def frame_signature(frame):
    if isinstance(frame, frames.InterimTranscriptionFrame):
        assert frame._echosphere_stability_reference is False
        return ("partial", frame.text)
    if isinstance(frame, frames.TranscriptionFrame):
        assert frame.finalized and frame.result["event"] == "transcript.final"
        return ("final", frame.text, frame._echosphere_mid_utterance, frame.result["request_id"])
    return type(frame)


BOT = frames.BotStartedSpeakingFrame
QUIET = frames.BotStoppedSpeakingFrame
SPEECH = frames.VADUserStartedSpeakingFrame
PAUSE = frames.VADUserStoppedSpeakingFrame
PCM = frames.InputAudioRawFrame
METRICS = frames.MetricsFrame
CUT = (frames.UserStartedSpeakingFrame, frames.InterruptionFrame)
TURN_END = frames.UserStoppedSpeakingFrame
MISSING = sarvam_realtime_stt.STTFinalMissingFrame
SAMPLE = struct.pack("<h", 1500) * (RATE // 20)  # one 50 ms socket packet


def wire(chunks=1):
    return ["speech_start", *(["audio_input"] * chunks), "speech_end", "speech_start"]


MANUAL = wire()


class ManualCall:
    """Production worker under the golden harness clock. Only the socket and inputs are scripted."""

    initial_events = ["speech_start"]

    def __init__(self, loop, patch):
        self.loop = loop
        self.patch = patch
        self.sockets = []

    def run(self, coro):
        task = self.loop.create_task(coro)
        self.loop.drain()
        assert task.done(), "scripted input did not drain"
        return task.result()

    async def start(self, guard):
        self.pipeline = build(self.patch, guard=guard)
        check_manual(self.pipeline, guard=guard)
        await self.start_worker()

    async def start_worker(self):
        assert self.pipeline.admission.policy == "shadow"
        self.stt = self.pipeline.stt
        self.audit = Audit(self.stt, reply_source=self.pipeline.brain)
        self.sink = self.pipeline.recorder.turn_shadow
        self.patch.setattr(self.stt, "_websocket_connect", self.connect)
        self.running = await local.clips.start_worker(
            self.loop, self.pipeline.worker, self.pipeline.brain, self.audit, self.stt.endpointing, reset_ids=False,
        )

    async def connect(self, uri, **kwargs):
        sock = ScriptedSocket(f"socket-{len(self.sockets) + 1}", self.stt._handle_message)
        self.sockets.append(sock)
        return sock

    @property
    def socket(self):
        return self.sockets[-1]

    def at(self, ms, *, ns=0):
        self.loop.advance(ms + ns / MS)
        self.loop.drain()

    def bot(self, speaking=True):
        cls = frames.BotStartedSpeakingFrame if speaking else frames.BotStoppedSpeakingFrame
        self.run(self.pipeline.output.broadcast_frame(cls))

    def vad(self, speaking):
        turn = self.pipeline.admission.turn
        if speaking:
            frame = frames.VADUserStartedSpeakingFrame(timestamp=self.loop.wall(), start_secs=turn["start_secs"])
        else:
            frame = frames.VADUserStoppedSpeakingFrame(timestamp=self.loop.wall(), stop_secs=turn["stop_secs"])
        self.run(self.pipeline.worker.queue_frame(frame))

    def audio(self, pcm):
        # The synthetic PCM is already gated. Feed it at the adapter's input,
        # leaving speech boundaries to the explicit local VAD frames above.
        self.run(self.stt.queue_frame(frames.InputAudioRawFrame(pcm, RATE, 1)))

    def receive(self, text, *, partial=False, **evidence):
        self.socket.inbox.put_nowait(self.socket.message(text, partial=partial, **evidence))
        self.loop.drain()

    def reconnect(self):
        old = self.socket
        old.inbox.put_nowait(None)
        self.loop.drain()
        assert self.socket is not old and old.state == State.CLOSED
        return old

    def records(self, kind):
        return [row for row in self.sink.records if row["kind"] == kind]

    def events(self, kind):
        return [row for row in self.pipeline.recorder.events if row["kind"] == kind]

    def finish(self):
        if not self.running.done():
            self.run(self.pipeline.worker.queue_frame(frames.EndWorkerFrame(reason="complete")))
        self.loop.drain()
        assert self.running.done()
        self.running.result()
        assert not self.audit.errors
        assert not getattr(self.stt, "_missing_tasks", None)   # the Flux and segmented scripts reuse this
        assert self.sink.terminal_seen and self.sink.errors == self.sink.dropped == self.sink.open_comparisons == 0
        assert self.socket.state == State.CLOSED

    def expect(self, sequence, decisions, *, ends=(), drops=(), committed=False):
        """Check the service output and the actual worker's shadow comparison, including empty runs."""
        assert self.running.done() == committed
        self.finish()
        # The played close ends the worker itself. Otherwise finish() also
        # sends an explicit EndWorkerFrame through the head of the pipeline.
        terminal = [frames.EndWorkerFrame, frames.EndFrame]
        if not committed:
            terminal.insert(0, frames.EndWorkerFrame)
        assert [frame_signature(f) for f in self.audit.output] == [*sequence, *terminal]
        assert [(e["reason"], e["final"]) for e in self.events("stt_realtime_transcript_dropped")] == list(drops)
        interrupts = self.records("interrupt_decision")
        assert [(d["episode"], d["outcome"], d["candidate"]) for d in interrupts] == decisions
        assert [d["legacy_at_ns"] for d in interrupts if d["legacy"] == "accept"] == self.audit.cuts
        assert all(d["episode_source"] == ("unknown" if d["episode"] == "unknown" else "vad") for d in interrupts)
        endpoints = self.records("end_of_thought")
        assert all(d["turn_mode"] == MODE for d in interrupts + endpoints)
        assert [d["timestamp"] for d in endpoints] == self.audit.stops == list(ends)
        assert [(d["user_turn"], d["timestamp"]) for d in endpoints] == [
            (r["span"], r["timestamp"]) for r in self.records("speech_close") if r["source"] == "user_turn"
        ]
        for end in endpoints:
            assert end["extra_ms"] == 0 and end["relation"] in ("same", "earlier")
            assert end["candidate_total_ms"] <= end["legacy_silence_ms"]


class DeferredBegin(ManualCall):
    initial_events = []

    async def connect(self, uri, **kwargs):
        sock = await super().connect(uri, **kwargs)
        self.begin = sock.inbox.get_nowait()
        return sock

    def ready(self):
        self.socket.inbox.put_nowait(self.begin)
        self.loop.drain()


@pytest.fixture
def call(monkeypatch, request, record_property):
    variation = getattr(request, "param", False)
    cls = DeferredBegin if variation == "deferred" else ManualCall
    yield from worker_script(cls, monkeypatch, record_property, guard=variation is True)


def worker_script(cls, monkeypatch, record_property, *, guard=False):
    loop = VirtualLoop()
    with monkeypatch.context() as patch:
        patch.setattr(time, "monotonic", loop.time)
        patch.setattr(time, "monotonic_ns", lambda: round(loop.time() * 1e9))
        patch.setattr(time, "time", loop.wall)
        patch.setattr(time, "perf_counter", loop.time)
        script = cls(loop, patch)
        try:
            start = loop.create_task(script.start(guard))
            loop.drain()
            script.at(100)
            assert start.done()
            start.result()
            assert script.socket.events == script.initial_events
            assert [type(f) for f in script.audit.output] == [
                frames.StartFrame, frames.STTMetadataFrame, frames.STTMetadataFrame,
                frames.SpeechControlParamsFrame, METRICS,
            ]
            script.audit.output.clear()
            yield script
            assert script.running.done(), "each script must check its output and endpoints"
            counts = Counter(row["outcome"] for row in script.records("interrupt_decision"))
            counts.update(row["relation"] for row in script.records("end_of_thought"))
            record_property("decision_counts", dict(counts))
        finally:
            try:
                loop.finish()
            finally:
                loop.close()


ACCEPT = (1, "agree_accept", "accept")
CONTINUE = (1, "agree_continue", "none")
ORDINARY = (1, "legacy_accept_no_veto", "none")


def final(words, *, mid=False, request="socket-1"):
    return ("final", words, mid, request)


@pytest.mark.parametrize("delta", [-1, 0, 1], ids=["before", "at", "expired_short_final"])
def test_manual_candidate_cap(call, delta):
    # Only the first eligible interim opens the clock. Neither VAD boundary
    # nor receipt time is the origin of this deadline.
    call.bot()
    call.at(150)
    call.vad(True)
    call.at(210)
    call.audio(SAMPLE)
    call.receive("stop", partial=True)
    call.at(370)
    call.vad(False)
    call.at(710, ns=delta)
    call.receive("stop")
    call.at(750)
    call.bot(False)
    call.at(1800)
    assert call.socket.events == MANUAL
    call.expect(
        [BOT, SPEECH, PCM, ("partial", "stop"), PAUSE, METRICS, final("stop"), *CUT, QUIET, TURN_END],
        [ACCEPT if delta <= 0 else (1, "legacy_accept_no_veto", "expired")],
        ends=(1210 * MS + delta,),
    )
    pushed = 710 * MS + delta
    for kind, stamp in (("interim", 210 * MS), ("final", pushed)):
        row, = call.records(kind)
        assert (row["episode"], row["short_word_class"], row["timestamp"]) == (1, "stop", stamp)
    decision, = call.records("interrupt_decision")
    assert decision["legacy_at_ns"] == pushed
    assert decision["candidate_at_ns"] == (pushed if delta <= 0 else None)


@pytest.mark.parametrize("stable", [False, True], ids=["revision", "repeated_confirmation"])
def test_revised_partials_and_one_final(call, stable):
    call.bot()
    call.at(200)
    call.vad(True)
    call.at(230)
    call.audio(SAMPLE)
    call.receive("file amber", partial=True)
    # Speech has lasted over 300 ms by this revision. It is the changed
    # prefix, not the minimum speech duration, that prevents an early cut.
    call.at(540)
    call.receive("file copper", partial=True)
    assert len(call.pipeline.strategies.start[0]._interim_words) == 2
    assert not call.events("barge_in_confirmed")
    if stable:
        call.at(680)
        call.receive("file copper sheets", partial=True)
        assert len(call.events("barge_in_confirmed")) == 1
    call.at(740)
    call.vad(False)
    call.at(810)
    call.receive("file copper plates")
    call.at(900)
    call.bot(False)
    call.at(1900)
    call.expect(
        [BOT, SPEECH, PCM, ("partial", "file amber"), ("partial", "file copper"),
         *([("partial", "file copper sheets"), *CUT] if stable else []),
         PAUSE, METRICS, final("file copper plates"), *([] if stable else CUT), QUIET, TURN_END],
        [ORDINARY], ends=((1240 if stable else 1310) * MS,),
    )
    assert [r["timestamp"] for r in call.records("interim")] == [
        230 * MS, 540 * MS, *([680 * MS] if stable else []),
    ]
    assert [r["episode"] for r in call.records("final")] == [1]
    decision, = call.records("interrupt_decision")
    assert decision["legacy_at_ns"] == (680 if stable else 810) * MS
    # BotStoppedSpeaking arrives after the final. The strategy can log a
    # second confirmation, while the controller emits only one real cut.
    events = call.events("barge_in_confirmed")
    assert [e["reason"].split(" (")[0] for e in events] == (
        ["interim transcript", "transcript"] if stable else ["transcript"]
    )
    assert decision["legacy_reason"] == events[0]["reason"]
    assert call.audit.cuts == [decision["legacy_at_ns"]]


@pytest.mark.parametrize(
    "delay_ms", [1600, 1999, 2000, 2001], ids=["owed", "before_limit", "at_limit", "owed_outside_lookback"],
)
def test_final_after_speech_stop(call, delay_ms):
    call.bot()
    call.at(150)
    call.vad(True)
    call.at(240)
    call.audio(SAMPLE)
    call.at(350)
    call.vad(False)
    span, = call.stt._spans
    assert call.socket.events == MANUAL and span.owed
    call.at(350 + delay_ms)
    call.receive("stop")
    assert span.finals == 1 and not span.owed and span.reported_missing
    call.at(360 + delay_ms)
    call.receive("stop")  # the same speech_end cannot pay for a second final
    call.at(2400)
    call.bot(False)
    call.at(3000)
    joined = delay_ms <= 2000
    call.expect(
        # Pipecat's 2 s TTFB timer fires before input at the same clock
        # instant. The VAD join, independently, is inclusive at 2 s.
        [BOT, SPEECH, PCM, PAUSE, MISSING, *([METRICS] if delay_ms < 2000 else []), final("stop"),
         *(CUT if joined else []), QUIET, *([TURN_END] if joined else [])],
        [ACCEPT] if joined else [CONTINUE, ("unknown", "agree_continue", "none")],
        ends=((850 + delay_ms) * MS,) if joined else (),
        drops=[("duplicate_final", True)],
    )
    row, = call.records("final")
    assert row["episode"] == (1 if joined else "unknown")
    assert row["timestamp"] == (350 + delay_ms) * MS


def test_owed_during_next_speech(call):
    # The script sends the answer to the first speech_end during span 2.
    # The wire supplies distinct positions and utterance ids. The current
    # downstream episode and the source of the final are two different facts.
    call.bot()
    call.at(200)
    call.vad(True)
    call.at(250)
    call.audio(SAMPLE)
    call.at(350)
    call.vad(False)
    first, = call.stt._spans
    assert first.owed
    call.at(420)
    call.vad(True)
    call.at(440)
    call.audio(SAMPLE)
    second = call.stt._span
    call.at(455)
    call.receive("stop", idx=0)
    assert first.finals == 1 and not first.owed and second.finals == 0
    call.at(550)
    call.vad(False)
    assert second.owed
    call.at(670)
    call.receive("file amber", idx=1)
    assert (first.finals, second.finals, second.owed) == (1, 1, False)
    assert call.socket.closed == [(0, 1600), (1600, 3200)]
    call.at(900)
    call.bot(False)
    call.at(1900)
    call.expect(
        [BOT, SPEECH, PCM, PAUSE, SPEECH, PCM, final("stop", mid=True), *CUT, PAUSE,
         METRICS, final("file amber"), QUIET, TURN_END],
        [CONTINUE, (2, "agree_accept", "accept")], ends=(1050 * MS,),
    )
    assert [r["episode"] for r in call.records("final")] == [2, 2]


BOT_WORDS = "silver parcel north"


@pytest.mark.parametrize("speech", ["none", "open", "stopped"])
def test_bot_text_match(call, speech):
    # Populate the actual per-call reference used by the adapter. The offline
    # TTS double does not record spoken words.
    call.stt._spoken_text.add(BOT_WORDS)
    if speech == "none":
        call.audio(SAMPLE)  # real session positions but no local span
    call.bot()
    if speech != "none":
        call.at(200)
        call.vad(True)
        call.at(260)
        call.audio(SAMPLE)
    if speech == "stopped":
        call.at(430)
        call.vad(False)
    call.at(540)
    call.receive(BOT_WORDS)
    if speech == "open":
        call.at(610)
        call.vad(False)
    call.at(900)
    call.bot(False)
    call.at(1900)
    no_speech = speech == "none"
    call.expect(
        [PCM, BOT, QUIET] if no_speech else [BOT, SPEECH, PCM, PAUSE, QUIET],
        [] if no_speech else [CONTINUE],
        drops=[("no_vad_speech" if no_speech else "echo_text", True)],
    )
    drop, = call.events("stt_realtime_transcript_dropped")
    assert drop["bot_speaking"] and drop["vad_open"] == (speech == "open")
    assert not call.records("final")


def mixed_pcm(double_talk):
    # A marked return and an independent overlapping signal, 100 ms in
    # signed 16-bit mono. The speech boundaries and transcript are scripted.
    echo = [1200 if (i // 40) % 2 else -1200 for i in range(1600)]
    if double_talk:
        echo = [sample + (700 if (i // 23) % 2 else -700) for i, sample in enumerate(echo)]
    return struct.pack("<1600h", *echo)


@pytest.mark.parametrize("double_talk,words,dropped", [
    pytest.param(False, BOT_WORDS, True, id="echo"),
    pytest.param(True, BOT_WORDS, True, id="double_talk_identical"),
    pytest.param(True, "silver parcel south", False, id="corrected_last_word"),
    pytest.param(True, "south parcel silver", False, id="correction_first"),
])
def test_echo_and_double_talk(call, double_talk, words, dropped):
    call.stt._spoken_text.add(BOT_WORDS)
    call.bot()
    call.at(200)
    call.vad(True)
    call.at(310)
    audio = mixed_pcm(double_talk)
    call.audio(audio)
    call.at(430)
    call.vad(False)
    call.at(540)
    call.receive(words)
    call.at(900)
    call.bot(False)
    call.at(1900)
    assert call.socket.chunks == [audio[:1600], audio[1600:]]
    assert call.socket.events == wire(2)
    call.expect(
        [BOT, SPEECH, PCM, PAUSE, QUIET] if dropped else
        [BOT, SPEECH, PCM, PAUSE, METRICS, final(words), *CUT, QUIET, TURN_END],
        [CONTINUE if dropped else ORDINARY],
        ends=() if dropped else (1040 * MS,),
        drops=[("echo_text", True)] if dropped else [],
    )
    assert len(call.records("final")) == int(not dropped)


@pytest.mark.parametrize("delta", [-1, 0, 1], ids=["echo_tail_repeat", "at_edge", "outside"])
def test_echo_tail_after_bot_stop(monkeypatch, request, delta):
    # Set the clock origin before building the worker. At the edge the
    # adapter subtracts 1.5 - 0.9, exactly the float 0.6. With the default
    # origin (1024 s), rounding can put the edge inside the window.
    monkeypatch.setattr(VirtualLoop, "origin", 0.25)
    call = request.getfixturevalue("call")
    call.stt._spoken_text.add(BOT_WORDS)
    call.bot()
    # The scripted caller repeats the bot's words over its audio. Only
    # delivery of the owed final moves across the post-playback boundary.
    call.at(150)
    call.vad(True)
    call.at(300)
    audio = mixed_pcm(True)
    call.audio(audio)
    call.at(600)
    call.vad(False)
    call.at(650)
    call.bot(False)
    assert call.socket.events == wire(2)
    assert b"".join(call.socket.chunks) == audio
    span, = call.stt._spans
    assert span.owed
    call.at(1250, ns=delta)
    elapsed = call.loop.time() - call.stt._bot_stopped_at
    assert round(elapsed * 1e9) == 600 * MS + delta
    if delta == 0:
        assert elapsed == 0.6
    call.receive(BOT_WORDS)
    assert span.echo == 1 and not span.finals
    call.at(2300)

    call.expect([BOT, SPEECH, PCM, PAUSE, QUIET], [CONTINUE], drops=[("echo_text", True)])
    decision, = call.records("interrupt_decision")
    assert decision["timestamp"] == 650 * MS
    drop, = call.events("stt_realtime_transcript_dropped")
    assert not drop["bot_speaking"] and not drop["vad_open"]
    assert not call.records("final") and not call.events("stt_final_missing")
    assert not span.owed, "a rejected terminal echo must not admit a later unpositioned final"


@pytest.mark.parametrize("delta", [-1, 0, 1], ids=["inside", "at_edge", "outside"])
def test_echo_tail_at_local_onset(monkeypatch, request, delta):
    monkeypatch.setattr(VirtualLoop, "origin", 0.25)
    call = request.getfixturevalue("call")
    call.stt._spoken_text.add(BOT_WORDS)
    call.bot()
    call.at(650)
    call.bot(False)
    call.at(1250, ns=delta)
    assert (call.loop.time() - call.stt._bot_stopped_at < 0.6) is (delta < 0)
    call.vad(True)
    call.at(1320)
    call.audio(mixed_pcm(True))
    call.at(1480)
    call.vad(False)
    call.at(1550)
    call.receive(BOT_WORDS)
    call.at(3000)
    call.finish()
    span, = call.stt._spans
    assert span.bot_overlap is (delta < 0)
    assert [frame_signature(f) for f in call.audit.output if isinstance(f, frames.TranscriptionFrame)] == (
        [] if delta < 0 else [final(BOT_WORDS)]
    )
    assert [r["reason"] for r in call.events("stt_realtime_transcript_dropped")] == (
        ["echo_text"] if delta < 0 else []
    )
    assert not call.events("stt_final_missing")


def test_pre_speech_ring(call):
    # 500 ms in distinct 20 ms blocks before onset, then another 60 ms.
    # The newest 400 ms must precede the entire live suffix exactly once.
    blocks = [bytes([tag]) * 640 for tag in range(1, 29)]
    call.bot()
    for index, block in enumerate(blocks[:25], 1):
        call.at(100 + index * 20)
        call.audio(block)
    assert call.socket.events == ["speech_start"]
    call.at(612)
    call.vad(True)
    for index, block in enumerate(blocks[25:], 1):
        call.at(620 + index * 20)
        call.audio(block)
    call.at(785)
    call.vad(False)
    call.at(995)
    call.receive("stop")
    call.at(1100)
    call.bot(False)
    call.at(2100)
    assert call.socket.events == wire(10)
    assert list(map(len, call.socket.chunks)) == [1600] * 9 + [320]
    assert b"".join(call.socket.chunks) == b"".join(blocks[5:])
    call.expect(
        [BOT, *([PCM] * 25), SPEECH, PCM, PCM, PCM, PAUSE, METRICS, final("stop"), *CUT, QUIET, TURN_END],
        [ACCEPT], ends=(1495 * MS,),
    )


def test_ring_without_live_pcm(call):
    call.bot()
    call.at(150)
    call.audio(bytes([16]) * 640)
    call.at(200)
    call.vad(True)
    assert not call.stt._pre_vad_ring and call.stt._audio_buffer == bytes([16]) * 640
    call.at(300)
    call.audio(bytes(1600))
    call.at(440)
    call.vad(False)
    assert not call.stt._pre_vad_ring
    assert call.socket.chunks == [bytes([16]) * 640]
    call.at(540)
    call.receive("stop")
    call.at(900)
    call.bot(False)
    call.at(1900)
    assert call.socket.events == MANUAL
    call.expect(
        [BOT, PCM, SPEECH, PCM, PAUSE, METRICS, final("stop"), *CUT, QUIET, TURN_END],
        [ACCEPT], ends=(1040 * MS,),
    )


def reconnect_during_speech(call):
    call.bot()
    call.at(200)
    call.vad(True)
    call.at(245)
    before = bytes([1]) * 1920
    call.audio(before)
    call.at(305)
    old = call.reconnect()
    call.at(365)
    after = bytes([2]) * 1600
    call.audio(after)
    call.at(430)
    call.vad(False)
    assert [e["request_id"] for e in call.events("stt_realtime_session")] == ["socket-1", "socket-2"]
    assert old.events == ["speech_start", "audio_input"]
    assert call.socket.events == wire(2)
    assert old.chunks == [before[:1600]]
    assert call.socket.chunks == [before[1600:] + after[:1280], after[1280:]]
    span, = call.stt._spans
    assert (span.epoch, span.start_pos, span.end_pos, span.owed) == (1, 0, 1920, True)
    return old


def test_mid_utterance_reconnect(call):
    old = reconnect_during_speech(call)
    call.at(450)
    old.inbox.put_nowait(old.message("stop"))
    call.loop.drain()
    assert not call.audit.cuts and call.stt._spans[-1].owed
    call.at(540)
    call.receive("stop")
    call.at(900)
    call.bot(False)
    call.at(1900)
    call.expect(
        [BOT, SPEECH, PCM, PCM, PAUSE, METRICS, final("stop", request="socket-2"), *CUT, QUIET, TURN_END],
        [ACCEPT], ends=(1040 * MS,),
    )
    assert [r["episode"] for r in call.records("final")] == [1]


@pytest.mark.parametrize("channel", ["saved_callback", "new_inbox"])
def test_old_socket_final(call, channel):
    old = reconnect_during_speech(call)
    # Inject a delayed callback saved at the first connection. The normal
    # serial receive loop does not read the closed socket a second time.
    call.at(450)
    if channel == "saved_callback":
        call.run(old.callback(old.message("stop", named=True)))
    else:
        # Same conflict through the production reader. The two sockets
        # share a valid audio range, but have different session ids.
        call.socket.inbox.put_nowait(old.message("stop", named=True))
        call.loop.drain()
    call.at(540)
    call.receive("cobalt receipt")
    call.at(900)
    call.bot(False)
    call.at(1900)
    call.expect(
        [BOT, SPEECH, PCM, PCM, PAUSE, METRICS, final("cobalt receipt", request="socket-2"), *CUT, QUIET, TURN_END],
        [ORDINARY], ends=(1040 * MS,), drops=[("stale_connection", True)],
    )
    assert [r["timestamp"] for r in call.records("final")] == [540 * MS]
    drop, = call.events("stt_realtime_transcript_dropped")
    assert drop["text"] == "stop"


def test_reconnect_clears_old_debt_without_a_new_speech_end(call):
    call.bot()
    call.at(200)
    call.vad(True)
    call.at(320)
    call.audio(SAMPLE)
    call.at(430)
    call.vad(False)
    span, = call.stt._spans
    assert span.owed
    call.at(450)
    old = call.reconnect()
    assert not span.owed
    call.at(540)
    # Even when there is no new debt, the recorded reason should identify the stale session.
    call.run(old.callback(old.message("stop", named=True)))
    call.at(900)
    call.bot(False)
    call.at(1900)
    assert old.events == MANUAL and call.socket.events == ["speech_start"]
    call.expect([BOT, SPEECH, PCM, PAUSE, QUIET, MISSING], [CONTINUE], drops=[("stale_connection", True)])


@pytest.mark.parametrize("positions", [False, True], ids=["no_positions", "positioned"])
def test_one_owed_final_and_its_replay(call, positions):
    call.bot()
    call.at(200)
    call.vad(True)
    call.at(250)
    call.audio(SAMPLE)
    call.at(400)
    call.vad(False)
    call.at(510)
    call.receive("stop", positions=positions)
    call.at(540)
    call.receive("stop", positions=positions)
    call.at(615)
    call.bot(False)
    call.at(2000)
    call.expect(
        [BOT, SPEECH, PCM, PAUSE, METRICS, final("stop"), *CUT, QUIET, TURN_END],
        [ACCEPT], ends=(1010 * MS,), drops=[("duplicate_final", True)],
    )
    span, = call.stt._spans
    assert (span.finals, span.owed, span.reported_missing) == (1, False, False)
    frame, = (f for f in call.audit.output if type(f) is frames.TranscriptionFrame)
    assert frame.result["turn_index"] == frame.result["utterance_idx"] == 0
    assert ("speech_start_s" in frame.result) is positions
    assert ("speech_end_s" in frame.result) is positions


def test_no_positions_with_an_already_identified_utterance(call):
    call.bot()
    call.at(200)
    call.vad(True)
    call.at(250)
    call.audio(SAMPLE)
    call.receive("violet", partial=True, idx=0)
    call.at(350)
    call.vad(False)
    call.at(420)
    call.vad(True)
    call.at(480)
    call.audio(SAMPLE)
    call.at(490)
    call.receive("violet ink", idx=0, positions=False)
    first, = call.stt._spans
    second = call.stt._span
    attributed = (first.finals, first.owed, second.finals)
    call.at(600)
    call.vad(False)
    call.at(685)
    call.receive("mark the envelope", idx=1)
    call.at(820)
    call.bot(False)
    call.at(2100)
    call.finish()
    assert attributed == (1, False, 0)
    assert (second.finals, second.owed) == (1, False)
    assert not call.events("stt_final_missing")


@pytest.mark.parametrize("revision", ["show me the blue wheels", "show me the blue wheel!"], ids=["word", "punctuation"])
def test_changed_replay_cannot_cut_a_new_reply(call, revision):
    call.bot()
    call.at(200)
    call.vad(True)
    call.at(260)
    call.audio(SAMPLE)
    call.at(350)
    call.vad(False)
    call.at(410)
    call.receive("show me the blue wheel", idx=0)
    call.at(500)
    call.bot(False)
    call.at(1320)
    call.bot()
    call.at(1400)
    call.receive(revision, idx=0)
    call.at(1520)
    call.bot(False)
    call.at(2300)
    call.finish()
    assert call.audit.cuts == [410 * MS]
    assert len(call.records("final")) == len(call.events("orchestration_turn")) == 1
    assert [e["reason"] for e in call.events("stt_realtime_transcript_dropped")] == ["duplicate_final"]


@pytest.mark.parametrize("words", ["shift the copper wheel south", "shift the copper wheel north stop"],
                         ids=["changed_direction", "added_stop"])
def test_novel_content_survives_a_long_matching_prefix(call, words):
    call.stt._spoken_text.add("shift the copper wheel north")
    call.bot()
    call.at(200)
    call.vad(True)
    call.at(260)
    call.audio(mixed_pcm(True))
    call.at(350)
    call.vad(False)
    call.at(420)
    call.receive(words)
    call.at(615)
    call.bot(False)
    call.at(1980)
    call.finish()
    assert [frame_signature(f) for f in call.audit.output if type(f) is frames.TranscriptionFrame] == [final(words)]
    assert call.audit.cuts == [420 * MS]
    assert not call.events("stt_realtime_transcript_dropped")


@pytest.mark.parametrize("call", ["deferred"], indirect=True)
@pytest.mark.parametrize("begin", ["before_onset", "during_speech", "after_stop"])
def test_before_session_begin(call, begin):
    first, second, third = [bytes([i]) * 1600 for i in (11, 12, 13)]
    call.bot()
    call.at(150)
    call.audio(first)
    if begin == "before_onset":
        call.at(170)
        call.ready()
    call.at(235)
    call.audio(second)
    call.at(250)
    call.vad(True)
    if begin == "during_speech":
        call.at(290)
        call.ready()
    if begin == "before_onset":
        call.at(320)
        call.audio(third)
    call.at(410)
    call.vad(False)
    if begin == "after_stop":
        call.at(480)
        call.ready()
    call.at(560)
    expected = [first, second] + ([third] if begin == "before_onset" else [])
    sent = call.socket.chunks
    wire_before_end = call.socket.events
    call.finish()
    assert [block[0] for block in sent] == [block[0] for block in expected]
    assert sent == expected and wire_before_end == wire(len(expected))
    assert not call.stt._held_audio


@pytest.mark.parametrize("trim_ms", [0, 20, 50, 100])
@pytest.mark.parametrize("call", ["deferred"], indirect=True)
def test_preconnect_trim_never_closes_an_empty_utterance(call, trim_ms):
    # One short utterance followed by a long one before session.begin.
    # The six-second bound can remove part or all of the first utterance.
    first = bytes([11]) * len(SAMPLE)
    second = bytes([12]) * ((5950 + trim_ms) * RATE * 2 // 1000)
    call.at(150)
    call.vad(True)
    call.at(200)
    call.audio(first)
    call.at(285)
    call.vad(False)
    call.at(335)
    call.vad(True)
    for index, offset in enumerate(range(0, len(second), len(SAMPLE))):
        call.at(390 + 50 * index)
        call.audio(second[offset:offset + len(SAMPLE)])
    call.at(6500)
    call.vad(False)
    call.ready()
    sent = b"".join(call.socket.chunks)
    call.finish()

    held, = call.events("stt_audio_buffered_before_connect")
    assert (held["buffered_ms"], held["dropped_ms"]) == (6000, trim_ms)
    assert sent == (first + second)[-6 * RATE * 2:]
    boundary = max(0, 50 - trim_ms) * RATE * 2 // 1000
    assert call.socket.closed == ([(0, boundary)] if boundary else []) + [(boundary, len(sent))]
    assert call.stt._audio_position_bytes == call.stt._handed_bytes == len(sent)


@pytest.mark.parametrize("call", ["deferred"], indirect=True)
@pytest.mark.parametrize("end", [frames.EndWorkerFrame, frames.CancelFrame])
def test_shutdown_during_reader_drain_never_sends_the_first_packet_twice(call, end):
    first, last = [bytes([i]) * len(SAMPLE) for i in (11, 12)]
    call.at(150)
    call.vad(True)
    call.at(230)
    call.audio(first + last)
    call.at(280)
    call.vad(False)
    call.at(350)
    release = call.socket.stall_next_send("audio_input")
    try:
        call.ready()  # the reader, rather than the frame task, now holds the writer
        assert call.socket.chunks == [first]
        call.at(390)
        call.run(call.pipeline.worker.queue_frame(end()))
        call.at(925)
    finally:
        release.set()
        call.loop.drain()
    call.finish()
    # Cancellation may abandon the unsent tail. Neither path may duplicate
    # the prefix the peer received before the write suspended.
    assert call.socket.received in (len(first), len(first + last))
    assert b"".join(call.socket.chunks) == (first + last)[:call.socket.received]
    assert call.socket.received == call.stt._audio_position_bytes


def test_failed_manual_end_retries_even_if_only_silence_follows(call):
    call.at(170)
    call.vad(True)
    call.at(220)
    call.audio(SAMPLE)
    call.socket.fail_once("speech_end")
    call.at(400)
    call.vad(False)
    # No second speech should be required for the first to get its words.
    for ms in range(450, 1651, 50):
        call.at(ms)
        call.audio(bytes(len(SAMPLE)))
    sent = call.socket.events
    if call.socket.closed:
        call.receive("move the copper latch")
    call.at(2050)
    call.finish()
    assert sent == MANUAL
    assert len(call.records("final")) == 1 and not call.events("stt_final_missing")


def test_unpositioned_manual_finals_use_the_owed_spans_in_order(call):
    for start in (150, 500):
        call.at(start)
        call.vad(True)
        call.at(start + 50)
        call.audio(SAMPLE)
        call.at(start + 150)
        call.vad(False)
    call.at(720)
    call.vad(True)
    call.at(800)
    call.audio(SAMPLE)
    first, second = call.stt._spans
    third = call.stt._span
    claimed = []
    for idx, words in enumerate(("lift the latch", "move the ruler")):
        call.at(850 + idx * 50)
        call.receive(words, idx=idx, positions=False)
        claimed.append((first.finals, second.finals, third.finals))
    call.at(1000)
    call.vad(False)
    call.at(1120)
    call.receive("set the screw", idx=2)
    call.at(2500)
    call.finish()
    assert claimed == [(1, 0, 0), (1, 1, 0)]
    assert third.finals == 1 and not call.events("stt_final_missing")
    assert len(call.records("final")) == 3


@pytest.mark.parametrize("arrival", [1649, 1651], ids=["before_watch", "after_watch"])
@pytest.mark.parametrize("next_start", [False, True], ids=["alone", "next_open"])
def test_manual_fallback_preserves_wire_order_when_the_watch_ends(call, arrival, next_start):
    # No earlier partial. Index zero still belongs to the first and only
    # speech_end on the wire, even once the missing-report timer has run.
    call.bot()
    call.at(150)
    call.vad(True)
    call.at(240)
    call.audio(SAMPLE)
    call.at(350)
    call.vad(False)
    if next_start:
        call.at(1420)
        call.vad(True)
        call.at(1480)
        call.audio(SAMPLE)
    call.at(arrival)
    call.receive("stop", idx=0, positions=False)
    if next_start:
        call.at(1820)
        call.vad(False)
        call.at(1910)
        call.receive("hold the lever", idx=1)
    call.at(2070)
    call.bot(False)
    call.at(3500)
    call.finish()
    assert [s.finals for s in call.stt._spans] == ([1, 1] if next_start else [1])
    assert len(call.records("final")) == 1 + int(next_start)
    assert len(call.events("stt_final_missing")) == int(not next_start and arrival == 1651)


def test_idle_audio_cannot_fund_a_later_empty_span(call):
    # No VAD during the first 200 ms of line audio. No new samples
    # throughout the much later local episode under a reply.
    for ms in (150, 200, 250, 300):
        call.at(ms)
        call.audio(SAMPLE)
    call.at(350)
    call.bot()
    call.at(4990)
    call.vad(True)
    call.at(5220)
    call.vad(False)
    after_stop = call.socket.events
    call.at(5400)
    call.receive("dust the brass mill", idx=0, bounds=(0, 6400))
    call.at(5600)
    call.bot(False)
    call.at(7000)
    call.finish()
    assert not call.audit.cuts and not call.records("final")
    assert "speech_end" not in after_stop and len(call.events("stt_realtime_empty_span")) == 1


def test_reconnect_preserves_the_last_unflushed_syllable(call):
    call.bot()
    call.at(200)
    call.vad(True)
    call.at(255)
    call.audio(SAMPLE + SAMPLE[:320])
    call.at(330)
    old = call.reconnect()
    call.at(400)
    call.vad(False)
    before_shutdown = call.socket.events
    call.finish()
    assert old.chunks == [SAMPLE]
    assert before_shutdown == MANUAL
    assert call.socket.chunks == [SAMPLE[:320]]


def test_inflight_end_does_not_reopen_a_replacement_socket(call):
    call.bot()
    call.at(180)
    call.vad(True)
    call.at(270)
    call.audio(SAMPLE)
    release = call.socket.stall_next_send()
    call.at(400)
    call.vad(False)
    call.at(413)
    old = call.reconnect()
    call.at(465)
    release.set()
    call.loop.drain()
    before_shutdown = call.socket.events
    call.finish()
    assert old.events == ["speech_start", "audio_input", "speech_end"]
    assert before_shutdown == ["speech_start"]


@pytest.mark.parametrize("case", ["unfed", "blank", "none", "interim_echo_then_caller", "still_playing"])
def test_missing_is_scoped_to_unresolved_speech(call, case):
    playback = case in ("interim_echo_then_caller", "still_playing")
    if playback:
        call.bot()
    call.at(200)
    call.vad(True)
    if case != "unfed":
        call.at(250)
        call.audio(SAMPLE)
    if case == "interim_echo_then_caller":
        call.stt._spoken_text.add(BOT_WORDS)
        call.at(295)
        call.receive(BOT_WORDS, partial=True)
        call.at(365)
        call.receive("cover the glass", partial=True)
    call.at(400)
    call.vad(False)
    if case == "blank":
        call.at(480)
        call.receive(" ")
    if case == "interim_echo_then_caller":
        call.at(580)
        call.bot(False)
    call.at(1699)
    assert not call.events("stt_final_missing")
    call.at(1701)
    call.finish()
    assert [f.generation for f in call.audit.output if type(f) is MISSING] == ([] if case == "unfed" else [1])
    assert [e["blank"] for e in call.events("stt_final_missing")] == ([] if case == "unfed" else [case == "blank"])
    assert len(call.events("stt_repeat_requested")) == int(case not in ("unfed", "still_playing"))
    if case == "still_playing":
        assert [e["reason"] for e in call.events("stt_final_missing_ignored")] == ["reply_still_playing"]


@pytest.mark.parametrize("played_at", [1699, 1701])
def test_unaccepted_sound_cannot_cancel_goodbye(call, played_at):
    brain = call.pipeline.brain
    call.run(brain._begin_hangup(None))
    call.bot()
    call.at(200)
    call.vad(True)
    call.at(240)
    call.audio(SAMPLE)
    call.at(400)
    call.vad(False)
    call.at(played_at)
    call.bot(False)
    call.at(3300)
    committed = call.running.done() and brain._closing
    call.finish()
    assert not call.audit.cuts and not call.records("final")
    assert not call.events("stt_repeat_requested") and not call.events("closing_cancelled")
    assert committed


# Drive each of 6a6's seven different reads through the manual socket as
# well. The controls distinguish a disagreement from a held ordinary answer.
CANDIDATE_ONLY = (1, "v2_only_accept", "accept")


@pytest.mark.parametrize("case,call,decision", [
    pytest.param("ordinary", False, ACCEPT, id="ordinary"),
    pytest.param("at_boundary", False, ACCEPT, id="at_boundary"),
    pytest.param("guard_off", False, ACCEPT, id="guard_off"),
    pytest.param("both_suspect", True, CONTINUE, id="both_suspect"),
    pytest.param("observer_suspect", True, ORDINARY, id="observer_suspect"),
    *(pytest.param(name, name == "gate_changed", CANDIDATE_ONLY, id=name)
      for name in local.KNOWN_DIFFERENCES),
], indirect=["call"])
def test_readers_during_goodbye(case, call, decision):
    brain = call.pipeline.brain
    turns = call.pipeline.turns
    brain._active_workflow = "archive"
    brain._pending_workflow_question = "Is the amber drawer empty?"
    brain._pending_ask_shape = {"kind": "yes_no"}
    call.run(brain._begin_hangup(None))
    assert brain._close_intent.kind == "hangup" and not brain._closing
    call.bot()
    call.at(200)
    call.vad(True)
    call.at(300)
    call.audio(SAMPLE)
    call.at(400)
    call.vad(False)
    if case == "second_stop":
        call.at(410)
        call.vad(False)
    assert call.socket.events == MANUAL
    assert brain._bot_speaking and brain._hearing_probe_pending is not None

    gate_changes = case in ("gate_changed", "observer_suspect", "guard_off")
    if gate_changes or case == "both_suspect":
        level = brain._caller_level
        assert level.enforce == (case != "guard_off")
        for _ in range(level.min_segments):
            level.observe_trusted(-12)
        assert level.established
        local.segment(brain._audio_gate, suspect=case in ("both_suspect", "observer_suspect"), live=False)

    # Hold just the user-turn processor's inbox. The push and observer
    # complete on the real worker before the strategy reads the same frame.
    queued = gate_changes or case in ("queued_final", "close_committed")
    if queued:
        call.run(turns.pause_processing_frames())
    boundary = case in ("at_boundary", "queued_final")
    at = 2400 if boundary else 2200 if case == "close_committed" else 500
    call.at(at)
    word = {"probe_contact": "hello", "questioning_yes": "yes?", "hum_yes": min(local.HUM_YES)}.get(case, "yes")
    call.receive(word)
    observed, = call.records("final")
    assert observed["timestamp"] == at * MS and observed["word_count"] == 1
    assert observed["short_word_class"] == (None if case in ("both_suspect", "observer_suspect") else "answer")
    span, = call.stt._spans
    assert span.finals == 1 and not span.owed

    if case == "close_committed":
        # Keep the arbiter audible while the played goodbye commits upstream.
        call.run(turns.pause_processing_system_frames())
        call.at(2205)
        call.bot(False)
        call.at(2270)
        assert brain._closing and call.pipeline.strategies.start[0]._bot_speaking
        call.run(turns.resume_processing_frames())
        call.run(turns.resume_processing_system_frames())
        call.at(2350)
        assert call.running.done()
    else:
        if queued:
            if gate_changes:
                local.segment(brain._audio_gate, suspect=case != "observer_suspect", live=False)
            call.at(at + 1)
            call.run(turns.resume_processing_frames())
        call.at(2450 if boundary else 650)
        call.bot(False)
        call.at(at + 600 if decision in (ACCEPT, ORDINARY) else (2560 if boundary else 760))

    cut = decision in (ACCEPT, ORDINARY)
    read_at = (at + int(queued)) * MS
    call.expect(
        [BOT, SPEECH, PCM, PAUSE, *([PAUSE] if case == "second_stop" else []),
         *([MISSING] if at >= 1700 else []),
         *([] if boundary else [METRICS]), final(word), *(CUT if cut else []), QUIET,
         *([TURN_END] if cut else [])],
        [decision], ends=(read_at + 500 * MS,) if cut else (), committed=case == "close_committed",
    )
    row, = call.records("interrupt_decision")
    assert row["ask_kind"] == "yes_no"
    assert row["legacy_at_ns"] == (read_at if cut else None)
    assert row["candidate_at_ns"] == (at * MS if decision in (ACCEPT, CANDIDATE_ONLY) else None)
    assert bool(call.events("barge_in_contact_check_held")) == (case in ("probe_contact", "questioning_yes"))
    assert bool(call.events("post_hangup_transcript_dropped")) == (case == "close_committed")
    assert bool(call.events("stt_segment_rejected")) == (case == "hum_yes")


# Round 3. Manual wire order when an interim arrives late or the socket
# acknowledges the session after more spans than fit in the result history.


@pytest.mark.parametrize("partial", ["none", "positioned", "unpositioned"])
def test_unpositioned_manual_final_after_a_late_partial(call, partial):
    call.at(150)
    call.vad(True)
    call.at(200)
    call.audio(SAMPLE)
    call.at(350)
    call.vad(False)
    call.at(860)
    call.vad(True)
    call.at(960)
    call.audio(SAMPLE)
    if partial != "none":
        call.at(1080)
        call.receive("check the", idx=0, partial=True, positions=partial == "positioned")
    call.at(1130)
    # Only one utterance has ended. A provisional interim cannot give
    # that final to a second utterance still open on the wire.
    assert call.socket.closed == [(0, len(SAMPLE))]
    call.receive("check the brass clamp", idx=0, positions=False)
    call.at(1215)
    call.vad(False)
    call.at(1340)
    call.receive("fold the handle", idx=1)
    call.at(3000)
    call.finish()
    assert [span.finals for span in call.stt._spans] == [1, 1]
    assert len(call.records("final")) == 2 and not call.events("stt_final_missing")


@pytest.mark.parametrize("call", ["deferred"], indirect=True)
@pytest.mark.parametrize("short_spans", [16, 17])
def test_all_evicted_ends_retire_even_after_result_history_fills(call, short_spans):
    t = 110
    for index in range(short_spans):
        call.at(t + 40)
        call.vad(True)
        for offset in (90, 140):
            call.at(t + offset)
            call.audio(bytes([21 + index]) * len(SAMPLE))
        t += 445
        call.at(t)
        call.vad(False)

    # The last utterance fills the whole six-second startup buffer.
    call.at(t + 200)
    call.vad(True)
    kept = bytes([46]) * len(SAMPLE)
    for index in range(120):
        call.at(t + 250 + index * 50)
        call.audio(kept)
    call.at(t + 6550)
    call.vad(False)
    call.ready()
    call.finish()
    held, = call.events("stt_audio_buffered_before_connect")
    assert (held["buffered_ms"], held["dropped_ms"]) == (6000, short_spans * 100)
    assert call.socket.chunks == [kept] * 120
    assert call.socket.closed == [(0, len(kept) * 120)]
    assert call.socket.events.count("speech_end") == 1


def test_replacement_writer_can_drain_while_the_old_send_waits(call):
    call.at(130)
    call.vad(True)
    old = call.socket
    release = old.stall_next_send("audio_input")
    try:
        call.at(215)
        call.audio(SAMPLE)
        call.at(340)
        assert call.reconnect() is old
        call.at(460)
        # No result ever acknowledged the old write. A new session can
        # submit the unanswered input while that write is still suspended.
        submitted = call.socket.events
        call.at(525)
        call.receive("attach the spring", idx=0, bounds=(0, len(SAMPLE)))
        received = len(call.records("final"))
    finally:
        release.set()
        call.loop.drain()
    call.at(650)
    call.vad(False)
    call.at(2050)
    call.finish()
    assert submitted == ["speech_start", "audio_input"] and received == 1
    assert call.socket.events == [*MANUAL, "end"]
    assert call.socket.chunks == [SAMPLE] and not call.events("stt_final_missing")
