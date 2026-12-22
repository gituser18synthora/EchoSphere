"""Step 6c. Native Sarvam supplies text and timing evidence under the local turn owner.

The reach matrix and assembled scripts run the real builder. The adapter-only
scripts isolate the wire from the controller. All inputs are synthetic.
"""

import asyncio
import time
from itertools import product
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
from pipecat.frames import frames
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineParams
from pipecat.workers.runner import WorkerRunner

from shared.config import get_settings
from tests.golden.assembly.clock import VirtualLoop
from tests.unit import test_turn_enforce_equivalence as local
from tests.unit import test_turn_enforce_equivalence_realtime_manual as manual
from tests.unit.test_turn_decisions import Script
from tests.unit.test_turn_shadow import Wire
from voice_runtime import pipeline, sarvam_realtime_stt as rt, turn_decisions as rules
from voice_runtime.recording import SessionRecorder
from voice_runtime.spoken_text import SpokenTextReference
from voice_runtime.turn_shadow import ShadowLedger, ShadowPipelineWorker, ShadowSink, ShadowTurnObserver


offline = manual.offline  # autouse: deny network access and recorder persistence
MS = local.MS
RATE = manual.RATE
MODE = "sarvam_realtime_native_vad"
SERVED = {
    "saaras:v3": "saaras:v3-realtime",
    "saaras:v3-realtime": "saaras:v3-realtime",
    "saaras:v4": "saaras:v4",
}
# normalize_endpointing strips whitespace and lowercases. Exercise all
# eight spellings with no padding, left, right and both sides padded.
REQUESTS = tuple(
    left + "".join(chars) + right
    for chars in product("vV", "aA", "dD")
    for left, right in (("", ""), ("\t", ""), ("", "\n"), (" ", " "))
)
SILENCE = [bytes(16000), bytes(16000), bytes(6400)]  # 1,000 + 200 ms at 16 kHz
UNKNOWN = ("ask_kind", "presented_readback", "short_word_class", "veto_evidence")


REPAIR_WITNESSES = {
    "quiet_cadence": "Forward quiet samples on the same clock as nonzero PCM so provider time includes pauses.",
    "playback_audio": "Guard playback and tail audio until there is evidence of local speech.",
    "caller_onset": "Send the retained onset at the local start, once, before live PCM.",
    "provider_boundaries": "Keep provider events inside the service, without a second boundary owner.",
    "local_dependency": "Admit positioned overlap for local spans and quiet provider-only speech separately.",
    "echo_or_repeat": "An exact caller repeat over playback still gets the same treatment as a return.",
    "owed_across_utterances": "Keep an owed final with its own provider episode when the next utterance starts.",
    "owed_across_reconnect": "Reject stale results by socket before allowing a new episode to claim them.",
    "reconnect_state": "Separate connection buffers and positions from call state and account for unsent audio once.",
}


def test_repair_witness_names():
    assert set(REPAIR_WITNESSES) == {
        "quiet_cadence", "playback_audio", "caller_onset", "provider_boundaries", "local_dependency",
        "echo_or_repeat", "owed_across_utterances", "owed_across_reconnect", "reconnect_state",
    }
    for name in REPAIR_WITNESSES:
        assert callable(globals().get(f"test_{name}")), name


def config_for(model):
    config = local._config()
    config.language, config.languages = "en-IN", ["en-IN"]
    config.stt.update(provider="sarvam", model=model, api_key_reference="offline")
    return config


@pytest.mark.parametrize("model", SERVED)
@pytest.mark.parametrize("transport", ["browser", "telephony"])
@pytest.mark.parametrize("smart", [False, True])
@pytest.mark.parametrize("policy", ["legacy", "shadow", "enforce"])
async def test_native_reachable(monkeypatch, model, transport, smart, policy):
    assert rt.REALTIME_MODEL_FOR == SERVED
    assert len(set(REQUESTS)) == 32
    settings = get_settings().model_copy(update={
        "turn_policy": policy, "sarvam_realtime_stt": True, "smart_turn_enabled": smart,
        "voice_call_recording_enabled": False,
    })
    monkeypatch.setattr(pipeline, "get_settings", lambda: settings)
    for requested in REQUESTS:
        assert rt.normalize_endpointing(requested) == "vad"
        settings.sarvam_realtime_endpointing = requested
        config = config_for(model)
        recorder = SessionRecorder("native-reach", config)
        worker, _ = pipeline.build_voice_pipeline(
            config=config, recorder=recorder, transport_kind=transport,
            transport=SimpleNamespace(input=Wire, output=Wire),
            stt_sample_rate=RATE, tts_sample_rate=RATE,
        )
        try:
            inner, = (p for p in worker.pipeline.processors if isinstance(p, Pipeline))
            service, = (p for p in inner.processors if isinstance(p, rt.RealtimeSarvamSTTService))
            admission = recorder.turn_admission
            assert admission.process["realtime_endpointing_requested"] == "vad", requested
            assert service._settings.model == SERVED[model]
            assert service.endpointing == "vad" and admission.turn_mode == MODE, requested
            assert admission.process["realtime_endpointing_effective"] == "vad"
            detector, = (p for p in inner.processors if isinstance(p, manual.VADProcessor))
            turns, = (p for p in inner.processors if isinstance(p, manual.UserTurnProcessor))
            assert inner.processors.index(detector) < inner.processors.index(service) < inner.processors.index(turns)
            assert service.service_metadata_frame().user_turn_strategies is None
            strategies = turns._user_turn_controller.user_turn_strategies
            assert [type(s) for s in strategies.start] == [manual.WordConfirmedBargeInStrategy]
            stops = [manual.EndpointReportingSmartTurnStrategy] if smart else []
            assert [type(s) for s in strategies.stop] == [*stops, manual.FinalBoundedTurnStopStrategy]
            assert strategies.stop[-1].wait_for_transcript is True
            assert (recorder.turn_shadow is not None) is (policy == "shadow")
            assert not [r for r in recorder.events if r["kind"] == "stt_realtime_endpointing_fallback"]
            assert admission.transport_kind == transport and admission.process["smart_turn_enabled"] is smart
            assert admission.policy_requested == policy
            if policy == "enforce":
                assert (admission.policy, admission.policy_fallback_reason) == ("legacy", "policy_not_available")
            else:
                assert admission.policy == policy and admission.policy_fallback_reason is None
        finally:
            await worker.pipeline.cleanup()


class NativeAdapter(manual.ManualCall):
    """Use the 6b socket, virtual clock operations, frame audit and teardown.

    Only wires surround the service. The passive observer has no brain
    context or turn processor that could turn a proposal into a real turn.
    """

    async def start(self):
        recorder = SessionRecorder("native-socket", config_for("saaras:v4"))
        self.stt = rt.RealtimeSarvamSTTService(
            api_key="offline", endpointing="vad", sample_rate=RATE,
            settings=rt.RealtimeSarvamSTTService.Settings(model="saaras:v4", stream_type="balanced"),
            recorder=recorder, spoken_text=SpokenTextReference(),
        )
        self.patch.setattr(self.stt, "_websocket_connect", self.connect)
        self.audit = manual.Audit(self.stt)
        self.sink = ShadowSink()
        observer = ShadowTurnObserver(
            lambda _text: None, ShadowLedger(MODE), self.sink, lambda cursor: recorder.events[cursor:],
        )
        output = Wire()
        worker = ShadowPipelineWorker(
            Pipeline([Wire(), self.stt, output]),
            params=PipelineParams(audio_in_sample_rate=RATE, audio_out_sample_rate=RATE, enable_metrics=True),
            observers=[self.audit, observer], enable_rtvi=False, idle_timeout_secs=None,
        )
        self.pipeline = SimpleNamespace(worker=worker, output=output, recorder=recorder)
        runner = WorkerRunner(name="native-adapter", handle_sigint=False)
        await runner.add_workers(worker)
        self.running = asyncio.create_task(runner.run())

    async def connect(self, uri, **kwargs):
        query = parse_qs(urlsplit(uri).query)
        assert query["endpointing"] == ["vad"] and query["sample_rate"] == [str(RATE)]
        return await super().connect(uri, **kwargs)

    def vad(self, speaking):
        # Exercise local edges independently of the provider evidence.
        cls = manual.SPEECH if speaking else manual.PAUSE
        self.run(self.stt.queue_frame(cls(timestamp=self.loop.wall())))

    def provider(self, speaking, *, idx=0, at_byte=None):
        event = "vad.speech_start" if speaking else "vad.speech_end"
        if at_byte is None:
            at_byte = 0 if speaking else self.socket.received
        assert 0 <= at_byte <= self.socket.received
        # The live start supplies confidence, not a position. An optional
        # start byte above checks the script's ordering only.
        data = {"event": event}
        if idx is not None:
            data["utterance_idx"] = idx
        if speaking:
            data["confidence"] = 0.94
        else:
            data["speech_end_s"] = at_byte / (RATE * 2)
        self.socket.inbox.put_nowait(data)
        self.loop.drain()

    @property
    def output(self):
        return [manual.frame_signature(f) for f in self.audit.output]

    @property
    def drops(self):
        return [(e["reason"], e["final"], e["vad_open"]) for e in self.events("stt_realtime_transcript_dropped")]

    @property
    def provider_edges(self):
        return [
            (r["kind"], r["span"], r["timestamp"]) for r in self.sink.records if r.get("source") == "provider"
        ]


@pytest.fixture
def native(monkeypatch):
    loop = VirtualLoop()
    with monkeypatch.context() as patch:
        patch.setattr(time, "monotonic", loop.time)
        patch.setattr(time, "monotonic_ns", lambda: round(loop.time() * 1e9))
        patch.setattr(time, "time", loop.wall)
        patch.setattr(time, "perf_counter", loop.time)
        adapter = NativeAdapter(loop, patch)
        try:
            adapter.run(adapter.start())
            adapter.at(100)
            assert adapter.stt.endpointing == "vad" and adapter.socket.events == []
            session, = adapter.events("stt_realtime_session")
            assert session["endpointing"] == "vad" and not session["always_open"]
            assert adapter.output == [frames.StartFrame, frames.STTMetadataFrame, frames.STTMetadataFrame, manual.METRICS]
            for metadata in adapter.audit.output[1:3]:
                assert metadata.user_turn_strategies is None
            adapter.audit.output.clear()
            yield adapter
            assert not adapter.provider_edges
            proposals = (frames.ProposedUserStartedSpeakingFrame, frames.ProposedUserStoppedSpeakingFrame)
            assert not any(isinstance(f, proposals) for f in adapter.audit.output)
            assert not adapter.audit.cuts and not adapter.audit.stops
            assert not adapter.records("legacy_accept") and not adapter.records("end_of_thought")
        finally:
            try:
                if hasattr(adapter, "running"):
                    adapter.finish()
            finally:
                try:
                    loop.finish()
                finally:
                    loop.close()


def test_quiet_cadence(native):
    # 10 ms per input at 16 kHz, including exact silence and a quiet
    # nonzero control. The SDK's native wire unit is 50 ms (1,600 bytes).
    quiet = bytes([1, 0]) * 160
    blocks = [bytes([i]) * 320 for i in range(1, 6)] + [bytes(320)] * 10 + [quiet] * 5
    sent_at = []
    for index, block in enumerate(blocks, 1):
        at = 100 + index * 10
        native.at(at)
        before = len(native.socket.sent)
        native.audio(block)
        sent_at.extend([at] * (len(native.socket.sent) - before))
    assert sent_at == [150, 200, 250, 300]
    assert native.socket.chunks == [b"".join(blocks[:5]), bytes(1600), bytes(1600), quiet * 5]
    assert native.stt._audio_position_bytes == 6400
    assert native.stt._guard_stats["silence_skipped_ms"] == 0
    # Even at the old ping deadlines, silence on an idle native call
    # continues on the same sample clock. The last 40 ms is buffered.
    for at in (8299, 8301, 16300, 16302):
        native.at(at)
        native.audio(bytes(320))
        assert native.socket.events == ["audio_input"] * 4
    assert native.stt._audio_position_bytes == native.socket.received == 6400
    assert native.stt._audio_buffer == bytes(1280)
    assert native.stt._handed_bytes == 7680
    assert native.output == [manual.PCM] * 24
    assert not native.provider_edges


def test_playback_audio(native):
    # Unwitnessed playback must not be relabelled as quiet provider speech.
    # The input immediately before the edge can still be a genuine onset.
    before, during, tail, after = [bytes([i]) * 1600 for i in range(1, 5)]
    native.at(150)
    native.audio(before)
    assert native.socket.chunks == [before]
    native.at(200)
    native.bot()
    native.at(250)
    native.audio(during)
    assert native.socket.chunks == [before]
    native.at(300)
    native.bot(False)
    native.at(899)
    native.audio(tail)
    assert native.socket.chunks == [before]
    assert native.stt._guard_stats["guarded_skipped_ms"] == 100
    native.at(901)
    native.audio(after)
    assert native.output == [manual.PCM, manual.BOT, manual.PCM, manual.QUIET, manual.PCM, manual.PCM]
    assert not native.records("interrupt_decision")
    assert native.socket.events == ["audio_input"] * 3
    assert native.socket.chunks == [before, tail, after]


@pytest.mark.parametrize("local_start", [False, True], ids=["provider_alone", "local_control"])
def test_caller_onset(native, local_start):
    # Supply a provider start even though the service has sent no onset
    # audio yet. This tests its effect, not the server's ability to hear it.
    native.bot()
    blocks = [bytes([i]) * 640 for i in range(1, 26)]  # 500 ms in distinct 20 ms blocks
    for i, block in enumerate(blocks, 1):
        native.at(100 + 20 * i)
        if i == 4:
            native.provider(True)
        if i == 7 and local_start:
            native.vad(True)
            assert b"".join(native.socket.chunks) + native.stt._audio_buffer == b"".join(blocks[:6])
        native.audio(block)
        if not local_start or i < 7:
            assert not native.socket.sent
    assert native.stt._provider_utterances == {0: False}
    assert native.stt._vad_open is local_start
    assert b"".join(native.socket.chunks) == (b"".join(blocks) if local_start else b"")
    assert native.stt._pre_vad_ring == (b"" if local_start else b"".join(blocks[5:]))
    native.at(610)
    native.provider(False)
    expected = []
    if local_start:
        native.vad(False)
        signal = b"".join(blocks)
        expected = [signal[pos:pos + 1600] for pos in range(0, len(signal), 1600)] + SILENCE
    native.at(650)
    native.bot(False)
    assert native.socket.events == ["audio_input"] * len(expected)
    assert native.socket.chunks == expected
    native.at(1260)
    fresh = bytes([26]) * 1600
    native.audio(fresh)
    assert not native.stt._pre_vad_ring and not native.provider_edges
    assert native.socket.events == ["audio_input"] * (len(expected) + 1)
    assert native.socket.chunks == expected + [fresh]
    native.at(1920)
    assert len(native.events("stt_final_missing")) == int(local_start)
    assert not any(s.owed for s in native.stt._spans)


def test_provider_boundaries(native):
    native.at(120)
    native.audio(bytes([1]) * 1600)
    native.at(150)
    native.bot()
    # Duplicated provider edges must not open local speech or create a proposal.
    native.at(190)
    native.provider(True)
    native.at(215)
    native.provider(True)
    assert native.stt._provider_utterances == {0: False} and not native.stt._vad_open
    native.at(300)
    native.provider(False)
    native.at(330)
    native.provider(False)
    assert native.stt._speech_end_audio_position_s == 0.05
    assert not native.stt._spans and native.stt._span is None
    native.at(390)
    native.bot(False)
    assert native.output == [manual.PCM, manual.BOT, manual.QUIET]
    assert native.socket.events == ["audio_input"]
    assert [e["kind"] for e in native.pipeline.recorder.events] == ["stt_realtime_session"]
    assert not native.provider_edges and not native.records("interrupt_decision")


@pytest.mark.parametrize("final_first", [False, True], ids=["stop_then_final", "final_then_stop"])
@pytest.mark.parametrize("local_span", ["none", "open", "closed"])
def test_local_dependency(native, local_span, final_first):
    native.at(130)
    native.audio(bytes([20]) * 1600)
    native.at(150)
    native.bot()
    if local_span != "none":
        native.at(180)
        native.vad(True)
    native.at(200)
    native.provider(True)
    native.at(230)
    native.receive("stop", partial=True)
    if local_span == "closed":
        native.at(330)
        native.vad(False)
    if not final_first:
        native.at(370)
        native.provider(False, at_byte=1600)
    native.at(450)
    assert [s.owed for s in native.stt._spans] == ([True] if local_span == "closed" else [])
    native.receive("stop", bounds=(0, 1600))
    if final_first:
        native.at(500)
        native.provider(False, at_byte=1600)
    if local_span == "open":
        native.at(565)
        native.vad(False)
    native.at(600)
    native.bot(False)
    expected = [manual.PCM, manual.BOT]
    heard = local_span != "none"
    if heard:
        expected.extend([manual.SPEECH, ("partial", "stop")])
        if local_span == "closed":
            expected.append(manual.PAUSE)
        expected.append(manual.final("stop", mid=local_span == "open"))
        if local_span == "open":
            expected.append(manual.PAUSE)
    assert native.output == [*expected, manual.QUIET]
    assert native.socket.events == ["audio_input"] * (4 if heard else 1)
    assert native.socket.chunks == [bytes([20]) * 1600, *(SILENCE if heard else [])]
    assert not native.provider_edges
    assert native.stt._guard_stats["partials_dropped"] == int(not heard)
    assert native.stt._guard_stats["finals_dropped"] == int(not heard)
    assert len(native.records("interim")) == int(heard)
    if heard:
        assert not native.drops
        row, = native.records("final")
        assert (row["episode_source"], row["episode"], row["timestamp"]) == ("vad", 1, 450 * MS)
        frame, = (f for f in native.audit.output if type(f) is frames.TranscriptionFrame)
        assert frame.result["speech_end_audio_position_s"] == (None if final_first else 0.05)
        assert frame.result["turn_index"] == frame.result["utterance_idx"] == 0
        decision, = native.records("interrupt_decision")
        assert (decision["episode_source"], decision["episode"], decision["timestamp"]) == ("vad", 1, 600 * MS)
        assert (decision["candidate"], decision["outcome"], decision["unknown"]) == ("none", "agree_continue", UNKNOWN)
        span, = native.stt._spans
        assert (span.finals, span.owed) == (1, False)
    else:
        assert native.drops == [("no_vad_speech", True, False)]
        assert not native.records("final") and not native.records("interrupt_decision")


@pytest.mark.parametrize("local_start,second_signal,reason", [
    pytest.param(False, True, "no_vad_speech", id="provider_only"),
    pytest.param(True, False, "echo_text", id="return"),
    pytest.param(True, True, "echo_text", id="caller_repeat"),
])
def test_echo_or_repeat(native, local_start, second_signal, reason):
    # Same scripted final. The 6b PCM markers model the presence of a
    # second source, not a measured acoustic diagnosis.
    native.stt._spoken_text.add(manual.BOT_WORDS)
    native.bot()
    if local_start:
        native.at(150)
        native.vad(True)
    native.at(200)
    audio = manual.mixed_pcm(second_signal)
    native.audio(audio)
    native.at(230)
    native.provider(True)
    native.at(310)
    # The adversarial provider-only input has no wire samples to position.
    native.receive(manual.BOT_WORDS, positions=local_start)
    native.at(340)
    native.provider(False)
    if local_start:
        native.at(355)
        native.vad(False)
    native.at(400)
    native.bot(False)
    native.at(1820)
    assert native.socket.chunks == ([audio[:1600], audio[1600:], *SILENCE] if local_start else [])
    assert native.output == [
        manual.BOT, *([manual.SPEECH] if local_start else []), manual.PCM,
        *([manual.PAUSE] if local_start else []), manual.QUIET,
    ]
    assert native.drops == [(reason, True, local_start)]
    assert not native.records("final") and not native.events("stt_final_missing")
    assert not any(s.owed for s in native.stt._spans), "the echo already received a terminal result"


@pytest.mark.parametrize("local_on_second", [False, True], ids=["provider_only", "local_control"])
def test_owed_across_utterances(native, local_on_second):
    native.at(150)
    native.audio(bytes([1]) * 1600)
    native.at(170)
    native.provider(True)
    native.at(250)
    native.provider(False)
    assert not native.stt._spans and native.stt._span is None
    if local_on_second:
        native.at(300)
        native.vad(True)
    native.at(320)
    native.audio(bytes([2]) * 1600)
    native.at(330)
    native.provider(True, idx=1, at_byte=1600)
    native.at(350)
    native.receive("amber tray", idx=0, bounds=(0, 1600))
    native.at(460)
    native.provider(False, idx=1)
    native.at(480)
    native.receive("copper box", idx=1, bounds=(1600, 3200))
    if local_on_second:
        native.at(510)
        native.vad(False)
    assert not native.provider_edges
    assert not native.drops
    assert [f.result["turn_index"] for f in native.audit.output if type(f) is frames.TranscriptionFrame] == [0, 1]
    assert native.output == [
        manual.PCM, *([manual.SPEECH] if local_on_second else []), manual.PCM,
        # Mid-utterance tracks physical speech at delivery, independently of ownership.
        manual.final("amber tray", mid=local_on_second), manual.final("copper box", mid=local_on_second),
        *([manual.PAUSE] if local_on_second else []),
    ]
    if local_on_second:
        span, = native.stt._spans
        assert (span.finals, span.owed) == (1, False)
    else:
        assert [(r["episode_source"], r["episode"]) for r in native.records("final")] == [("unknown", "unknown")] * 2


@pytest.mark.parametrize("local_open", [False, True], ids=["provider_only", "local_left_open"])
def test_owed_across_reconnect(native, local_open):
    native.at(130)
    native.audio(bytes([1]) * 1600)
    native.at(150)
    native.provider(True)
    if local_open:
        native.at(180)
        native.vad(True)
    native.at(280)
    native.provider(False)
    assert not native.stt._spans
    native.at(320)
    old = native.reconnect()
    assert native.stt._request_id == "socket-2" and native.stt._vad_open is local_open
    assert native.stt._speech_end_audio_position_s is None
    assert not native.stt._provider_utterances and not native.stt._spans
    native.at(400)
    native.audio(bytes([2]) * 1600)
    native.at(420)
    native.provider(True)
    assert native.stt._speech_end_audio_position_s is None
    native.at(470)
    # Adversarial callback after a swap. The serial reader has an extra
    # epoch check that a saved callback does not pass through.
    native.run(old.callback(old.message("amber tray", named=True)))
    native.at(510)
    native.provider(False)
    native.at(550)
    native.receive("copper box")
    assert old.events == native.socket.events == ["audio_input"]
    if local_open:
        native.at(600)
        native.vad(False)
    assert not native.provider_edges
    assert native.output == [
        manual.PCM, *([manual.SPEECH] if local_open else []), manual.PCM,
        manual.final("copper box", mid=local_open, request="socket-2"),
        *([manual.PAUSE] if local_open else []),
    ]
    assert native.drops == [("stale_connection", True, local_open)]
    assert len(native.records("final")) == 1


def test_reconnect_state(native):
    # Mark the SDK's partial chunk and the two sides of a disconnect in
    # the echo ring. No local speech ever claims this guarded input.
    before = bytes([11]) * 1920
    guarded, disconnected, fresh = [bytes([i]) * 640 for i in (21, 31, 41)]
    service = native.stt
    native.at(110)
    native.audio(before)
    native.at(150)
    native.provider(True)
    native.at(190)
    native.receive("stop", partial=True)
    native.at(220)
    service._spoken_text.add(manual.BOT_WORDS)
    native.bot()
    native.at(310)
    native.audio(guarded)
    native.at(325)
    native.run(native.socket.close())
    native.at(340)
    native.audio(disconnected)
    assert service._provider_utterances == {0: False} and service._speech_end_audio_position_s is None
    assert service._audio_position_bytes == 1600 and service._audio_buffer == before[1600:]
    # Guarded input is kept as a possible onset whether or not the socket is up.
    assert service._pre_vad_ring == guarded + disconnected and not service._held_audio

    native.at(380)
    old = native.reconnect()
    assert [r["request_id"] for r in native.events("stt_realtime_session")] == ["socket-1", "socket-2"]
    assert service._request_id == "socket-2" and not service._provider_utterances
    assert service._audio_position_bytes == 0 and service._speech_end_audio_position_s is None
    # The kept onset was never sent and belongs to no session: it stays until it ages out.
    assert service._pre_vad_ring == guarded + disconnected
    assert not service._spans and not service._audio_buffer
    assert service._bot_speaking and service._guard_stats["partials_dropped"] == 0
    assert service._spoken_text.is_echo(manual.BOT_WORDS)
    assert not native.provider_edges
    assert old.chunks == [before[:1600]] and native.socket.events == []
    native.at(400)
    native.bot(False)
    native.at(1020)
    native.audio(fresh)
    assert native.output == [
        manual.PCM, ("partial", "stop"), manual.BOT, manual.PCM, manual.PCM, manual.QUIET, manual.PCM,
    ]
    assert not native.socket.chunks and service._audio_position_bytes == 0
    assert len(service._audio_buffer) == len(fresh)
    assert service._audio_buffer == fresh and not service._held_audio
    assert not native.events("stt_audio_buffered_before_connect")


@pytest.mark.parametrize("window,packet_sizes", [
    (300, [16000]),
    (1600, [16000, 16000, 16000, 9600]),
])
def test_configured_padding_once_per_local_span(native, window, packet_sizes):
    native.stt._settings.silence_duration_ms = window
    native.bot()
    native.at(150)
    native.audio(bytes(1600))
    assert native.socket.received == 0
    native.at(180)
    native.vad(True)
    native.at(240)
    native.audio(manual.SAMPLE)
    native.at(320)
    native.audio(bytes(1600))
    native.at(400)
    native.vad(False)
    native.at(405)
    native.vad(False)
    assert native.socket.chunks == [manual.SAMPLE, bytes(1600), *map(bytes, packet_sizes)]
    assert native.socket.received == native.stt._audio_position_bytes == native.stt._handed_bytes
    assert native.stt._guard_stats["silence_injected_ms"] == window + 200


@pytest.mark.parametrize("change", ["resume", "closing", "reconnect"])
def test_during_silence_send(native, change):
    native.bot()
    native.at(180)
    native.vad(True)
    native.at(270)
    native.audio(manual.SAMPLE)
    release = native.socket.stall_next_send()
    native.at(400)
    native.vad(False)
    first = native.socket
    assert first.received == len(manual.SAMPLE) + len(SILENCE[0])
    if change == "resume":
        native.at(401)
        native.vad(True)
        native.at(402)
        native.audio(manual.SAMPLE)
    elif change == "closing":
        first.state = manual.State.CLOSING
    else:
        native.at(413)
        assert native.reconnect() is first
    native.at(465)
    release.set()
    native.loop.drain()
    if change == "resume":
        assert native.socket.chunks == [manual.SAMPLE, *SILENCE, manual.SAMPLE]
        assert native.stt._vad_open
        native.at(520)
        native.vad(False)
        assert native.socket.chunks == [manual.SAMPLE, *SILENCE] * 2
    elif change == "closing":
        assert native.socket.chunks == [manual.SAMPLE, SILENCE[0]]
        assert native.stt._guard_stats["silence_injected_ms"] == 500
    else:
        # Position the new speech by what the new peer actually received,
        # even if part of the previous peer's silence leaked into its stream.
        start = native.socket.received
        native.at(540)
        native.vad(True)
        native.at(640)
        native.audio(manual.SAMPLE)
        end = native.socket.received
        native.at(715)
        native.vad(False)
        native.at(830)
        native.receive("stamp the ledger", idx=0, bounds=(start, end))
        assert not native.drops
        assert start == 0 and end == len(manual.SAMPLE)
        assert native.socket.chunks == [manual.SAMPLE, *SILENCE]
        assert native.stt._spans[-1].finals == 1
    assert native.socket.received == native.stt._audio_position_bytes == native.stt._handed_bytes


def test_new_utterance_does_not_inherit_the_previous_provider_end(native):
    native.at(150)
    native.audio(manual.SAMPLE)
    native.provider(True)
    native.at(215)
    native.provider(False)
    native.at(250)
    native.receive("dust the dial", idx=0)
    native.at(390)
    native.audio(manual.SAMPLE)
    native.provider(True, idx=1, at_byte=1600)
    native.at(445)
    native.receive("flip the hinge", idx=1, bounds=(1600, 3200))
    finals = [f.result for f in native.audit.output if type(f) is frames.TranscriptionFrame]
    assert [f["turn_index"] for f in finals] == [0, 1]
    assert [f["speech_end_audio_position_s"] for f in finals] == [0.05, None]


class NativeCall(manual.ManualCall):
    initial_events = []
    provider = NativeAdapter.provider

    async def start(self, guard):
        self.pipeline = manual.build(self.patch, endpointing="vad")
        assert self.pipeline.admission.turn_mode == MODE
        assert self.pipeline.stt.endpointing == "vad"
        await self.start_worker()


@pytest.fixture
def assembled(monkeypatch, record_property):
    yield from manual.worker_script(NativeCall, monkeypatch, record_property)


@pytest.fixture(params=[manual.ManualCall, NativeCall], ids=["manual", "native"])
def realtime(request, monkeypatch, record_property):
    """Drive identical scripts through both real workers on an offline socket."""
    yield from manual.worker_script(request.param, monkeypatch, record_property)


@pytest.mark.parametrize("partial,words,is_echo", [
    pytest.param("pack forty seven bolts", "pack 47 bolts", True, id="same_value"),
    pytest.param("pack forty nine bolts", "pack 49 bolts", False, id="changed_in_partial"),
    pytest.param(None, "pack 47 bolts", False, id="no_partial"),
    pytest.param("pack forty seven bolts", "pack 49 bolts", False, id="changed_in_final"),
    pytest.param("pack forty seven bolts", "pack 47 bolts 91", False, id="extra_number"),
    pytest.param("rotate the dial", "rotate the dial 91", False, id="no_number_in_partial"),
    pytest.param("rotate the dial", "91", False, id="digits_alone"),
])
def test_digits_need_evidence_for_the_value_in_this_final(realtime, partial, words, is_echo):
    call = realtime
    call.stt._spoken_text.add("pack forty seven bolts" if "pack" in words else "rotate the dial")
    call.bot()
    call.at(200)
    call.vad(True)
    call.at(300)
    call.audio(manual.SAMPLE * 2)
    if partial:
        call.at(315)
        call.receive(partial, partial=True, idx=0, bounds=(0, 3200))
    call.at(440)
    call.audio(manual.SAMPLE * 2)
    call.at(560)
    call.vad(False)
    call.at(620)
    call.receive(words, idx=0, bounds=(0, 6400))
    call.at(760)
    call.bot(False)
    call.at(1950)
    call.finish()
    finals = [f.text for f in call.audit.output if type(f) is frames.TranscriptionFrame]
    assert finals == ([] if is_echo else [words])
    drops = [e["reason"] for e in call.events("stt_realtime_transcript_dropped") if e["final"]]
    assert drops == (["echo_text"] if is_echo else [])
    if len(words.split()) > 1:
        assert call.audit.cuts == ([] if is_echo else [620 * MS])


@pytest.mark.parametrize("gap", [750, 3800])
def test_an_earlier_reply_is_not_a_return_of_the_current_reply(realtime, gap):
    call = realtime
    old = "paint the lower dial"
    call.stt._spoken_text.add(old)
    call.bot()
    call.at(400)
    call.bot(False)
    # A different TTS request, after the echo tail of the first playback.
    call.at(390 + gap)
    call.stt._spoken_text.add("build another desk")
    call.at(400 + gap)
    call.bot()
    call.at(1300 + gap)
    call.vad(True)
    call.at(1450 + gap)
    call.audio(manual.SAMPLE * 3)
    call.at(1530 + gap)
    call.vad(False)
    call.at(1630 + gap)
    call.receive(old, idx=0, bounds=(0, 4800))
    call.at(1950 + gap)
    call.bot(False)
    call.at(3100 + gap)
    call.finish()
    assert [f.text for f in call.audit.output if type(f) is frames.TranscriptionFrame] == [old]
    assert call.audit.cuts == [(1630 + gap) * MS]


@pytest.mark.parametrize("onset", [412, 950], ids=["recent", "expired"])
def test_unsent_onset_during_disconnect_keeps_its_age(realtime, onset):
    call = realtime
    first, last = [bytes([i]) * len(manual.SAMPLE) for i in (33, 61)]
    call.bot()
    call.at(320)
    call.run(call.socket.close())
    call.at(330)
    call.audio(first)  # captured while disconnected, never written to the old session
    call.at(370)
    old = call.reconnect()
    call.at(onset)
    call.vad(True)
    call.at(onset + 50)
    call.audio(last)
    call.at(onset + 120)
    call.vad(False)
    call.at(onset + 180)
    call.bot(False)
    call.finish()
    assert old.received == 0
    expected = ([first] if onset == 412 else []) + [last]
    if call.stt.endpointing == "vad":
        expected += SILENCE
    assert [block[0] for block in call.socket.chunks] == [block[0] for block in expected]
    assert call.socket.chunks == expected
    assert call.socket.received == call.stt._handed_bytes == call.stt._audio_position_bytes


@pytest.mark.parametrize("end", [350, 430], ids=["before_swap", "after_swap"])
def test_reconnect_keeps_one_watch_for_unanswered_speech(realtime, end):
    call = realtime
    call.at(170)
    call.vad(True)
    call.at(255)
    call.audio(manual.SAMPLE)
    if end < 370:
        call.at(end)
        call.vad(False)
    call.at(370)
    old = call.reconnect()
    if end > 370:
        call.at(end)
        call.vad(False)
    call.at(end + 1299)
    early = len(call.events("stt_final_missing"))
    call.at(end + 1301)
    due = len(call.events("stt_final_missing"))
    call.at(end + 1950)
    call.finish()
    assert old.chunks[0] == manual.SAMPLE and not call.socket.chunks
    assert "speech_end" not in call.socket.events
    assert (early, due) == (0, 1)
    assert [f.generation for f in call.audit.output if type(f) is manual.MISSING] == [1]
    assert [row["action"] for row in call.events("stt_repeat_requested")] == ["ask_repeat"]


@pytest.mark.parametrize("played_at", [1699, 1701])
def test_an_unaccepted_contact_partial_cannot_cancel_the_goodbye(realtime, played_at):
    call = realtime
    brain = call.pipeline.brain
    call.run(brain._begin_hangup(None))
    call.bot()
    call.at(200)
    call.vad(True)
    call.at(240)
    call.audio(manual.SAMPLE)
    call.at(275)
    call.receive("hello", partial=True)
    call.at(400)
    call.vad(False)
    call.at(played_at)
    call.bot(False)
    call.at(3300)
    committed = call.running.done() and brain._closing
    call.finish()
    assert len(call.records("interim")) == 1 and not call.records("final")
    assert not call.audit.cuts and not call.events("barge_in")
    assert not call.events("closing_cancelled") and not call.events("stt_repeat_requested")
    assert committed


@pytest.mark.parametrize("playback,action", [
    ("quiet", "ask_repeat"), ("starts_later", "ask_repeat"),
    ("continued", "ask_repeat"), ("cut", "resume_interrupted_reply"),
])
def test_unanswered_speech_in_quiet_after_overlap_needs_recovery(realtime, playback, action):
    call = realtime
    if playback in ("cut", "continued"):
        call.run(call.pipeline.brain._say("Which brass sample would you prefer?"))
        call.bot()
    call.at(220)
    call.vad(True)
    call.at(275)
    call.audio(manual.SAMPLE)
    if playback == "starts_later":
        call.at(300)
        call.bot()
    if playback in ("continued", "starts_later"):
        call.at(380)
        call.bot(False)
    # 1.05 s of further non-zero input, including 450 ms beyond the tail.
    for i in range(21):
        call.at(395 + 50 * i)
        call.audio(manual.SAMPLE)
    if playback == "cut":
        call.at(1420)
        call.bot(False)
    call.at(1610)
    call.vad(False)
    call.at(3970)
    call.finish()
    assert len(call.events("stt_final_missing")) == 1 and not call.records("final")
    assert [r["action"] for r in call.events("stt_repeat_requested")] == [action]
    assert len(call.events("bot_reply_resumed_after_announcement")) == int(playback == "cut")


@pytest.mark.parametrize("old,new", [("3.5", "35"), ("-17", "17"), ("0098", "098")])
def test_changed_numeric_value_is_not_punctuation(realtime, old, new):
    call = realtime
    call.stt._spoken_text.add(f"set dial to {old}")
    call.bot()
    call.at(180)
    call.vad(True)
    call.at(240)
    call.audio(manual.SAMPLE)
    call.at(350)
    call.vad(False)
    call.at(420)
    call.receive(f"set dial to {new}", bounds=(0, 1600))
    call.at(580)
    call.bot(False)
    call.at(1900)
    call.finish()
    assert len(call.records("final")) == 1 and call.audit.cuts == [420 * MS]


def test_text_first_generated_after_the_last_sample_cannot_be_its_echo(realtime):
    call = realtime
    call.at(125)
    call.vad(True)
    call.at(230)
    call.audio(manual.SAMPLE)
    # No bot audio or TTS request existed when the peer got the entire range.
    call.at(260)
    call.stt._spoken_text.add("lead the parade")
    call.at(270)
    call.bot()
    call.at(450)
    call.vad(False)
    call.at(470)
    call.receive("lead the parade", bounds=(0, 1600))
    call.at(640)
    call.bot(False)
    call.at(2000)
    call.finish()
    assert len(call.records("final")) == 1 and not call.events("stt_realtime_transcript_dropped")


@pytest.mark.parametrize("positions", [False, True])
def test_a_partial_cannot_outweigh_the_position_of_its_final(realtime, positions):
    call = realtime
    call.at(150)
    call.vad(True)
    call.at(200)
    call.audio(manual.SAMPLE)
    call.at(350)
    call.vad(False)
    second_start = call.socket.received
    call.at(860)
    call.vad(True)
    call.at(960)
    call.audio(manual.SAMPLE)
    second_end = call.socket.received
    call.at(1080)
    call.receive("check the", idx=0, partial=True, positions=positions, bounds=(0, 1600))
    call.at(1130)
    call.receive("check the top latch", idx=0, bounds=(0, 1600))
    call.at(1215)
    call.vad(False)
    call.at(1340)
    call.receive("use the lift", idx=1, bounds=(second_start, second_end))
    call.at(3000)
    call.finish()
    assert [s.finals for s in call.stt._spans] == [1, 1]
    assert len(call.records("final")) == 2 and not call.events("stt_final_missing")


@pytest.mark.parametrize("blank", [False, True])
def test_impossible_position_cannot_claim_the_utterance_index(realtime, blank):
    call = realtime
    call.at(150)
    call.vad(True)
    call.at(200)
    call.audio(manual.SAMPLE)
    call.at(350)
    call.vad(False)
    call.at(515)
    # A deliberately impossible end. Neither peer has five seconds of audio.
    invalid = call.socket.message("" if blank else "press the wheel", idx=0, bounds=(0, 1600))
    invalid["speech_end_s"] = 5.0
    call.socket.inbox.put_nowait(invalid)
    call.loop.drain()
    call.at(645)
    call.receive("turn the wheel", idx=0, bounds=(0, 1600))
    call.at(2200)
    call.finish()
    assert [f.text for f in call.audit.output if type(f) is frames.TranscriptionFrame] == ["turn the wheel"]
    assert not call.events("stt_final_missing")


@pytest.mark.parametrize("streaming", [False, True], ids=["finished", "unfinished"])
def test_a_real_cut_is_not_proof_of_playback_completion(realtime, streaming):
    call = realtime
    brain = call.pipeline.brain
    piece = "You can find the copper dial on the left side."

    async def tokens(*args, **kwargs):
        yield piece + " "
        if streaming:
            await asyncio.Event().wait()  # still producing the answer when the caller cuts it

    call.patch.setattr(brain._llm, "stream", tokens)
    call.at(1100)
    call.vad(True)
    call.at(1240)
    call.audio(manual.SAMPLE)
    call.at(1365)
    call.vad(False)
    call.at(1450)
    call.receive("check the upper hinge", idx=0, bounds=(0, 1600))
    call.at(2530)
    first_emission = list(call.audit.reply_lengths)
    generating = brain._generation_in_flight()
    call.bot()
    call.at(3000)
    call.vad(True)
    for i in range(23):
        call.at(3050 + i * 50)
        call.audio(manual.SAMPLE)
    call.at(4250)
    call.bot(False)
    call.at(4350)
    call.vad(False)
    call.at(6400)
    call.finish()
    assert first_emission == [len(piece)] and generating is streaming
    assert call.audit.cuts == [1100 * MS, 4000 * MS]
    assert len(call.events("barge_in")) == 1
    assert [e["reason"] for e in call.events("generation_cancelled")] == (["barge_in"] if streaming else [])
    assert [f.generation for f in call.audit.output if type(f) is manual.MISSING] == [2]
    assert not call.events("stt_final_missing_ignored")
    actions = [r["action"] for r in call.events("stt_repeat_requested")]
    assert actions == (["ask_repeat"] if streaming else ["resume_interrupted_reply"])
    assert len(call.audit.reply_lengths) == 2


@pytest.mark.parametrize("early", [False, True], ids=["late_provider_start", "early_provider_end"])
def test_only_the_local_edges_control_the_worker(assembled, early):
    call = assembled
    call.bot()
    call.at(200)
    call.vad(True)
    call.at(250)
    call.audio(manual.SAMPLE)
    if early:
        call.at(260)
        call.provider(True)
    call.at(300)
    call.receive("draw the top ring")
    if early:
        call.at(310)
        call.provider(False)
        call.at(5350)
        assert call.pipeline.brain._physical_speech_active and not call.audit.stops
        call.at(5400)
        call.vad(False)
        call.at(5450)
        call.bot(False)
    else:
        call.at(400)
        call.vad(False)
        call.at(450)
        call.provider(True)
        call.at(660)
        call.bot(False)
        call.at(1300)
        call.provider(False, at_byte=1600)
    call.at(6550)
    call.finish()
    assert [manual.frame_signature(f) for f in call.audit.output] == [
        manual.BOT, manual.SPEECH, manual.PCM, manual.final("draw the top ring", mid=True),
        *manual.CUT, manual.PAUSE, manual.QUIET, manual.TURN_END,
        *([] if early else [manual.METRICS]),  # 2 s TTFB deadline after the first local stop
        frames.EndWorkerFrame, frames.EndWorkerFrame, frames.EndFrame,
    ]
    assert call.audit.cuts == [300 * MS]
    assert call.audit.stops == [(5900 if early else 900) * MS]
    assert len(call.events("orchestration_turn")) == 1
    assert not call.pipeline.brain._physical_speech_active
    for kind in ("speech_open", "speech_close"):
        assert [record["source"] for record in call.records(kind)] == ["vad", "user_turn"]


def test_one_local_cut_has_one_shadow_comparison(assembled):
    call = assembled
    call.bot()
    call.at(200)
    call.vad(True)
    call.at(250)
    call.audio(manual.SAMPLE)
    call.at(300)
    call.provider(True)
    call.at(400)
    call.vad(False)
    call.at(420)
    call.receive("stop", bounds=(0, 1600))
    call.at(450)
    call.provider(False, at_byte=1600)
    call.at(500)
    call.bot(False)
    call.at(1800)
    call.finish()
    assert call.audit.cuts == [420 * MS] and call.audit.stops == [920 * MS]
    assert [(r["episode_source"], r["episode"], r["outcome"]) for r in call.records("interrupt_decision")] == [
        ("vad", 1, "agree_accept")
    ]
    end, = call.records("end_of_thought")
    assert (end["legacy_silence_ms"], end["relation"]) == (520, "same")


@pytest.mark.parametrize("local", ["none", "open", "owed", "starts_later"])
def test_quiet_provider_only_cannot_answer_another_local_turn(assembled, local):
    call = assembled
    call.at(150)
    call.audio(manual.SAMPLE)
    call.at(170)
    call.provider(True)
    call.at(185)
    call.provider(False)
    if local == "starts_later":
        call.at(220)
        call.receive("fetch the chart")
        call.at(265)
        call.vad(True)
        call.at(410)
        call.vad(False)
    else:
        if local != "none":
            # More than a ring of real line silence separates the two ranges.
            call.at(650)
            call.audio(bytes(16000))
            call.at(710)
            call.vad(True)
            call.at(770)
            call.audio(manual.SAMPLE)
            if local == "owed":
                call.at(940)
                call.vad(False)
        call.at(980)
        call.receive("fetch the chart", idx=0, bounds=(0, 1600))
        if local == "open":
            call.at(1120)
            call.vad(False)
    call.at(2590)
    call.finish()
    if local in ("open", "owed"):
        # The old provider-only result cannot stand in for the new local speech.
        assert call.stt._spans[-1].finals == 0
        assert len(call.events("stt_final_missing")) == 1
        assert not call.events("orchestration_turn")
    else:
        assert len(call.events("orchestration_turn")) == len(call.records("final")) == 1
        assert not call.events("stt_final_missing") and not call.events("stt_repeat_requested")
        if local == "none":
            assert not call.audit.cuts and not call.audit.stops


def test_guarded_return_is_not_quiet_provider_only_speech(assembled):
    call = assembled
    call.bot()
    call.stt._spoken_text.add(manual.BOT_WORDS)
    call.at(230)
    call.audio(manual.mixed_pcm(False))
    assert not call.socket.chunks
    call.at(320)
    call.bot(False)
    call.at(955)
    call.audio(bytes(1600))
    if any(any(block) for block in call.socket.chunks):
        # Script a recognition only if the held signal actually crossed the wire.
        call.at(1050)
        call.provider(True)
        call.at(1090)
        call.provider(False, at_byte=3200)
        call.at(1190)
        call.receive(manual.BOT_WORDS, bounds=(0, 3200))
    call.at(2050)
    call.finish()
    assert not call.events("orchestration_turn") and not call.records("final")
    assert not call.audit.cuts and not call.audit.stops


@pytest.mark.parametrize("after", [0, 1, 2])
def test_native_padding_resumes_after_one_failed_write(native, after):
    first, second = [bytes([i]) * len(manual.SAMPLE) for i in (11, 21)]
    native.at(140)
    native.vad(True)
    native.at(210)
    native.audio(first)
    native.socket.fail_once("audio_input", after=after)
    native.at(280)
    native.vad(False)
    native.at(405)
    native.vad(True)
    native.at(470)
    native.audio(second)
    native.at(790)
    native.vad(False)
    # On the same writable connection the next speech cannot begin in
    # the remainder of the previous speech's silence window.
    sizes = [len(block) for block in native.socket.chunks]
    assert sizes == [1600, 16000, 16000, 6400] * 2
    assert native.socket.chunks == [first, *SILENCE, second, *SILENCE]
    assert native.socket.received == native.stt._handed_bytes == native.stt._audio_position_bytes
    assert [(s.start_pos, s.end_pos) for s in native.stt._spans] == [(0, 1600), (40000, 41600)]


def test_padding_inserted_before_waiting_audio_moves_its_positions(native):
    first, second = [bytes([i]) * len(manual.SAMPLE) for i in (11, 21)]
    send = native.socket.send

    async def unavailable(_raw):
        raise OSError("scripted backpressure")

    native.at(140)
    native.vad(True)
    native.socket.send = unavailable
    native.at(210)
    native.audio(first)
    native.at(280)
    native.vad(False)
    native.at(405)
    native.vad(True)
    native.at(470)
    native.audio(second)
    assert native.socket.received == 0
    native.socket.send = send
    native.at(790)
    native.vad(False)
    assert native.socket.chunks == [first, *SILENCE, second, *SILENCE]
    assert native.socket.received == native.stt._handed_bytes == native.stt._audio_position_bytes
    assert [(s.start_pos, s.end_pos) for s in native.stt._spans] == [(0, 1600), (40000, 41600)]
    native.at(820)
    native.receive("bend the lower pin", idx=0, bounds=(0, 1600))
    native.at(930)
    native.receive("attach the ring", idx=1, bounds=(40000, 41600))
    assert [s.finals for s in native.stt._spans] == [1, 1]
    assert not native.drops


@pytest.mark.parametrize("source", ["previous_index", "previous_session", "same_index"])
def test_numeric_echo_evidence_belongs_to_one_utterance(native, source):
    reference = "twenty six"
    native.stt._spoken_text.add(reference)
    native.bot()
    native.at(200)
    native.vad(True)
    native.at(300)
    native.audio(manual.SAMPLE * 2)
    native.at(315)
    native.receive(reference, partial=True, idx=0)
    if source == "previous_session":
        native.at(340)
        native.reconnect()
    elif source == "previous_index":
        native.at(340)
        native.receive(reference, idx=0)
    native.at(440)
    native.audio(manual.SAMPLE * 2)
    native.at(560)
    native.vad(False)
    native.at(620)
    start = 3200 if source == "previous_index" else 0
    end = 3200 if source == "previous_session" else 6400
    native.receive("26", idx=int(source == "previous_index"), bounds=(start, end))
    finals = [f.text for f in native.audit.output if type(f) is frames.TranscriptionFrame]
    assert finals == (["26"] if source != "same_index" else [])


@pytest.mark.parametrize("first_end", [302, 440], ids=["before_next_start", "after_next_start"])
@pytest.mark.parametrize("playback", [True, False], ids=["overlap", "quiet"])
def test_provider_end_already_in_a_local_span_cannot_lead_the_next(assembled, playback, first_end):
    call = assembled
    if playback:
        call.bot()
    call.at(170)
    call.vad(True)
    call.at(220)
    call.audio(manual.SAMPLE)
    call.at(224)
    call.provider(True)
    call.at(235)
    call.receive("lift", partial=True, idx=0)
    call.at(280)
    call.vad(False)
    if first_end < 380:
        call.at(first_end)
        call.provider(False, at_byte=1600)
    call.at(380)
    call.vad(True)
    call.at(435)
    call.audio(manual.SAMPLE)
    if first_end > 380:
        call.at(first_end)
        call.provider(False, at_byte=1600)
    call.at(445)
    call.receive("lift the gate", idx=0, bounds=(0, 1600))
    call.at(605)
    call.vad(False)
    if playback:
        call.at(711)
        call.bot(False)
    call.at(2450)
    call.finish()
    first, second = call.stt._spans
    assert [(s.start_pos, s.end_pos) for s in (first, second)] == [(0, 1600), (40000, 41600)]
    assert (first.finals, second.finals) == (1, 0)
    assert [f.generation for f in call.audit.output if type(f) is manual.MISSING] == [2]
    assert len(call.records("final")) == 1 and not call.events("stt_realtime_transcript_dropped")
    if playback:
        assert call.audit.cuts == [445 * MS]


@pytest.mark.parametrize("remainder_ms", [1000, 1001, 1100])
@pytest.mark.parametrize("answer", ["early", "delayed", "echo", "complete"])
def test_a_split_final_only_answers_the_range_it_covers(native, answer, remainder_ms):
    reference = "bend the upper fork"
    if answer == "echo":
        native.stt._spoken_text.add(reference)
        native.bot()
    native.at(190)
    native.vad(True)
    native.at(245)
    native.audio(manual.SAMPLE)
    native.at(252)
    native.provider(True)
    native.at(330)
    native.provider(False)
    native.at(360)
    if answer != "delayed":
        native.receive(reference, idx=0)
    # The tail belongs to another provider utterance, in the same local span.
    for offset in range(0, remainder_ms, 50):
        native.at(455 + offset)
        native.audio(manual.SAMPLE[:(remainder_ms - offset) * 32])
        if offset == 0:
            native.provider(True, idx=1)
    end = len(manual.SAMPLE) + remainder_ms * RATE * 2 // 1000
    stop = 500 + remainder_ms
    native.at(stop)
    native.vad(False)
    assert native.socket.received == end + sum(map(len, SILENCE))
    native.at(stop + 40)
    native.provider(False, idx=1, at_byte=end)
    native.at(stop + 80)
    if answer == "delayed":
        native.receive(reference, idx=0, bounds=(0, 1600))
    if answer == "complete":
        native.receive("turn the spring", idx=1, bounds=(1600, end))
    native.at(stop + 1299)
    assert not native.events("stt_final_missing")
    native.at(stop + 1301)
    expected = [1] if remainder_ms > 1000 and answer != "complete" else []
    assert [f.generation for f in native.audit.output if type(f) is manual.MISSING] == expected
    native.at(stop + 2000)
    assert [r["generation"] for r in native.events("stt_final_missing")] == expected
    assert not native.stt._spans[-1].owed


@pytest.mark.parametrize("order", ["end_first", "local_first", "reconnect", "end_without_idx"])
def test_delivered_leading_speech_does_not_acquire_a_false_missing_report(assembled, order):
    call = assembled
    call.at(150)
    call.audio(manual.SAMPLE)
    call.at(175)
    call.provider(True)
    if order != "local_first":
        call.at(195)
        # Exercise both shapes. The start and final always identify the
        # same index, and no other episode could own this end.
        call.provider(False, idx=None if order == "end_without_idx" else 0)
    call.at(250)
    call.receive("switch the latch", idx=0)
    call.at(290)
    call.vad(True)
    if order == "local_first":
        call.at(320)
        call.provider(False, at_byte=1600)
    call.at(340)
    call.audio(bytes(1600))
    call.at(460)
    call.vad(False)
    if order == "reconnect":
        call.at(620)
        call.reconnect()
    call.at(2350)
    call.finish()
    assert len(call.records("final")) == len(call.events("orchestration_turn")) == 1
    assert not call.events("stt_final_missing") and not call.events("stt_repeat_requested")


@pytest.mark.parametrize("late", ["none", "partial", "duplicate_end"])
def test_an_ended_provider_episode_cannot_refresh_its_own_age(assembled, late):
    call = assembled
    call.at(150)
    call.audio(manual.SAMPLE)
    call.at(175)
    call.provider(True)
    call.at(195)
    call.provider(False)
    call.at(2910)
    if late == "partial":
        call.receive("lift the", partial=True)
    elif late == "duplicate_end":
        call.provider(False)
    call.at(3050)
    call.receive("lift the gate")
    call.at(4500)
    call.finish()
    assert not call.records("final") and not call.events("orchestration_turn")
    assert not call.records("interim")
    assert [row["reason"] for row in call.events("stt_realtime_transcript_dropped") if row["final"]] == [
        "no_vad_speech"
    ]


@pytest.mark.parametrize("tail_ms", [100, 101])
@pytest.mark.parametrize("arrival", ["during", "after"])
def test_final_position_inside_already_sent_padding(native, arrival, tail_ms):
    native.at(150)
    native.vad(True)
    native.at(210)
    native.audio(manual.SAMPLE)
    native.at(225)
    native.provider(True)
    # The first 500 ms send completed. Only the second one is suspended.
    release = native.socket.stall_next_send("audio_input", after=1)
    try:
        native.at(315)
        native.vad(False)
        end = len(manual.SAMPLE) + tail_ms * RATE * 2 // 1000
        assert end <= native.stt._audio_position_bytes <= native.socket.received
        if arrival == "after":
            release.set()
            native.loop.drain()
        native.at(360)
        native.provider(False, at_byte=end)
        native.at(415)
        native.receive("wind the spring", idx=0, bounds=(0, end))
    finally:
        release.set()
        native.loop.drain()
    native.at(1850)
    assert native.socket.received == native.stt._handed_bytes == native.stt._audio_position_bytes
    assert not native.drops and len(native.records("final")) == 1
    assert not native.events("stt_final_missing")


@pytest.mark.parametrize("onset", [1200, 1250], ids=["within_release_window", "outside_release_window"])
def test_releasing_guarded_audio_does_not_restart_its_lookback(assembled, onset):
    call = assembled
    call.bot()
    call.at(200)
    call.bot(False)
    call.at(455)
    call.audio(manual.SAMPLE)
    # The tail ended at 800. This silent packet releases the guarded
    # sample at age 365 ms, without anyone claiming it as local speech.
    call.at(820)
    call.audio(bytes(1600))
    call.at(845)
    call.provider(True)
    call.at(900)
    call.bot()
    call.at(onset)
    call.vad(True)
    call.at(onset + 50)
    call.audio(manual.SAMPLE)
    call.at(onset + 170)
    call.vad(False)
    call.at(onset + 200)
    call.provider(False, at_byte=1600)
    call.at(onset + 265)
    call.receive("stop", idx=0, bounds=(0, 1600))
    call.at(onset + 450)
    call.bot(False)
    call.at(3100)
    call.finish()
    assert not call.audit.cuts and not call.records("final")
    assert len(call.events("stt_final_missing")) == 1


@pytest.mark.parametrize("delay,local", [(1299, False), (1301, False), (1301, True)])
def test_timeout_does_not_promote_an_unrelated_provider_final(assembled, delay, local):
    call = assembled
    call.at(150)
    call.audio(manual.SAMPLE)
    call.at(175)
    call.provider(True)
    call.at(195)
    call.provider(False)
    for at in range(200, 651, 50):
        call.at(at)
        call.audio(bytes(1600))
    call.at(720)
    call.vad(True)
    start = call.socket.received
    call.at(790)
    call.audio(manual.SAMPLE)
    end = call.socket.received
    call.at(940)
    call.vad(False)
    call.at(940 + delay)
    call.receive("check the wheel", idx=int(local), bounds=(start, end) if local else (0, 1600))
    call.at(3500)
    call.finish()
    assert len(call.events("stt_final_missing")) == 1
    assert len(call.records("final")) == len(call.events("orchestration_turn")) == int(local)


@pytest.mark.parametrize("second_answer", [False, True])
def test_a_short_lead_does_not_answer_a_distinct_long_continuation(native, second_answer):
    native.at(150)
    native.audio(manual.SAMPLE)
    native.at(175)
    native.provider(True)
    native.at(195)
    native.provider(False)
    native.at(250)
    native.receive("lift the cover", idx=0)
    native.at(310)
    native.vad(True)
    start = native.socket.received
    for index in range(22):
        native.at(365 + 50 * index)
        native.audio(manual.SAMPLE)
        if not index:
            native.provider(True, idx=1)
    end = native.socket.received
    native.at(1510)
    native.vad(False)
    native.at(1540)
    native.provider(False, idx=1, at_byte=end)
    if second_answer:
        native.at(1590)
        native.receive("insert the pin", idx=1, bounds=(start, end))
    native.at(2850)
    assert len(native.records("final")) == 1 + int(second_answer)
    assert [f.generation for f in native.audit.output if type(f) is manual.MISSING] == (
        [] if second_answer else [1]
    )


@pytest.mark.parametrize("pending", [False, True], ids=["completed", "pending"])
def test_reconnect_cannot_replay_a_packet_already_covered_by_a_final(assembled, pending):
    call = assembled
    old = call.socket
    packet = len(manual.SAMPLE)
    last = bytes([21]) * packet
    tail = bytes([31]) * (packet // 5)
    fresh = bytes([41]) * (packet - len(tail))
    call.at(130)
    call.vad(True)
    call.at(185)
    call.audio(manual.SAMPLE)
    call.at(195)
    call.provider(True)
    for index in range(18):
        call.at(235 + 50 * index)
        call.audio(manual.SAMPLE)

    # The first peer gets 1 s and returns a positioned final for it.
    # Only the last send's completion time changes. The 10 ms suffix
    # belongs to the same open local span and never reached that peer.
    release = old.stall_next_send("audio_input") if pending else None
    try:
        call.at(1135)
        call.audio(last + tail)
        assert old.received == 20 * packet and old.chunks[-1] == last
        call.at(1180)
        call.provider(False)
        call.at(1210)
        call.receive("check the hinge", idx=0, bounds=(0, old.received))
        assert len(call.records("final")) == 1
        call.at(1310)
        assert call.reconnect() is old
        call.at(1410)
    finally:
        if release is not None:
            release.set()
            call.loop.drain()
    call.at(1510)
    call.audio(fresh)
    call.at(1590)
    call.vad(False)
    call.at(2120)
    call.finish()
    assert [chunk[0] for chunk in call.socket.chunks] == [31, 0, 0, 0]
    assert call.socket.chunks == [tail + fresh, *SILENCE]
    assert call.socket.received == call.stt._handed_bytes == call.stt._audio_position_bytes


# Rule S in isolation. The repaired service keeps provider edges internal.
# Script still exercises hypothetical provider observations in the pure ledger.
PROVIDER = rules.SpeechSpan("provider", 7, 100 * MS, 300 * MS)
LOCAL = rules.SpeechSpan("vad", 2, 250 * MS)


@pytest.mark.parametrize("spans,expected", [
    pytest.param([PROVIDER], PROVIDER, id="provider_only"),
    pytest.param([PROVIDER, LOCAL], PROVIDER, id="closed_provider_over_open_local"),
    pytest.param([], None, id="neither"),
    pytest.param([LOCAL], LOCAL, id="before_first_provider_span"),
])
def test_provider_rule(spans, expected):
    by_source = {span.source: span for span in spans}
    episode = rules.episode_span("provider", by_source, 2300 * MS, 2000 * MS)
    assert episode is expected
    for word_class in ("answer", "stop", "attention", "contact", None):
        for audible in (True, False):
            qualifies = expected is not None and audible and word_class in ("answer", "stop", "attention")
            assert rules.short_word_decision(word_class, episode, audible) == (
                "accept" if qualifies else "no_candidate"
            )
    # Once provider evidence exists, a stale provider episode cannot
    # borrow a newer local span even if that span remains open.
    later = rules.episode_span("provider", by_source, 2300 * MS + 1, 2000 * MS)
    assert later is (LOCAL if expected is LOCAL else None)


@pytest.mark.parametrize("delta", [-1, 0, 1], ids=["before", "at", "after"])
def test_provider_cap(delta):
    assert rules.candidate_cap_ms(MODE) == 600
    script = Script(MODE)
    script.push("generation_open", 50 * MS)
    script.push("provider_start", 100 * MS)
    script.words("interim", 150 * MS, "hello", "contact")
    script.words("interim", 200 * MS, "stop", "stop")
    script.words("interim", 500 * MS, "stop", "stop")
    script.push("provider_stop", 680 * MS)
    at = 800 * MS + delta
    final = script.words("final", at, "stop", "stop")
    assert (final["episode_source"], final["episode"], final["bot_audible"]) == ("provider", 1, True)
    decision, = script.end(900 * MS)
    assert decision["turn_mode"] == MODE and decision["legacy"] == "none"
    assert decision["unknown"] == ("presented_readback", "veto_evidence")
    assert (decision["candidate"], decision["candidate_at_ns"], decision["outcome"]) == (
        ("accept", at, "v2_only_accept") if delta <= 0 else ("expired", None, "agree_continue")
    )


@pytest.mark.parametrize("provider,local_vad", [(True, False), (True, True), (False, False), (False, True)])
def test_hypothetical_answer_join(provider, local_vad):
    script = Script(MODE)
    script.push("generation_open", 50 * MS)
    if provider:
        script.push("provider_start", 100 * MS)
    if local_vad:
        script.push("vad_start", 200 * MS)
    if provider:
        script.push("provider_stop", 300 * MS)
    # Before the first local span the ledger may observe a provider-only
    # episode. A later local edge starts its own comparison and owns the word.
    final = script.words("final", 450 * MS, "yes", "answer", ask_kind="yes_no")
    decisions = script.end(500 * MS)
    if provider and local_vad:
        prior, decision = decisions
        assert (prior["episode_source"], prior["episode"]) == ("provider", 1)
        assert (prior["candidate"], prior["candidate_at_ns"], prior["outcome"]) == ("none", None, "agree_continue")
    else:
        decision, = decisions
    source = "vad" if local_vad else "provider" if provider else None
    for record in (final, decision):
        assert (record["episode_source"], record["episode"]) == (
            (source, 1) if source else ("unknown", "unknown")
        )
    assert ("episode" in decision["unknown"]) == (source is None)
    assert decision["candidate_at_ns"] == (450 * MS if source else None)
    assert decision["candidate"] == ("accept" if source else "none")
    assert decision["outcome"] == ("v2_only_accept" if source else "agree_continue")


def test_provider_only_unknowns():
    script = Script(MODE)
    script.push("generation_open", 50 * MS)
    script.push("provider_start", 100 * MS)
    script.push("provider_stop", 300 * MS)
    decision, = script.end(500 * MS)
    assert decision["kind"] == "interrupt_decision"
    assert (decision["episode_source"], decision["episode"]) == ("provider", 1)
    assert decision["ask_kind"] == "unknown" and decision["unknown"] == UNKNOWN
    assert decision["candidate_at_ns"] is decision["legacy_at_ns"] is None
    assert (decision["candidate"], decision["outcome"]) == ("none", "agree_continue")


@pytest.mark.parametrize("provider_end", [False, True])
def test_hypothetical_logical_stop(provider_end):
    # The ledger can join an early provider episode, but only the local
    # VAD stop supplies physical silence for a logical turn end.
    script = Script(MODE)
    script.push("provider_start", 50 * MS)
    script.push("user_turn_start", 70 * MS)
    if provider_end:
        script.push("provider_stop", 250 * MS)
    script.push("user_turn_stop", 450 * MS)
    end, = script.end(600 * MS)
    assert end["kind"] == "end_of_thought" and end["reason"] == "unknown_features"
    unknown = {"ask_kind", "base_pause_ms", "cadence_ms", "endpoint_features", "word_count"}
    timing = ("legacy_silence_ms", "candidate_total_ms", "relation")
    unknown.update(timing)
    assert end["unknown"] == tuple(sorted(unknown))
    assert tuple(end[k] for k in timing) == ("unknown",) * 3


def test_hypothetical_logical_stop_measures_from_local_end():
    script = Script(MODE)
    script.push("provider_start", 50 * MS)
    script.push("user_turn_start", 70 * MS)
    script.push("vad_start", 100 * MS)
    script.push("provider_stop", 250 * MS)
    script.push("vad_stop", 310 * MS)
    script.push("user_turn_stop", 450 * MS)
    end, = script.end(600 * MS)
    assert end["kind"] == "end_of_thought" and end["reason"] == "unknown_features"
    assert (end["legacy_silence_ms"], end["candidate_total_ms"], end["relation"]) == (140, 140, "same")
    assert end["unknown"] == ("ask_kind", "base_pause_ms", "cadence_ms", "endpoint_features", "word_count")


# Round 3. The socket measures positions independently. Keep the true
# return and the correction beside each other on the same audio schedule.


@pytest.mark.parametrize("reference,partial,final,echo", [
    pytest.param("fit forty seven pins", None, "fit 47 pins", True, id="composed"),
    pytest.param("fit forty seven pins", None, "fit 40 pins", False, id="lost_unit"),
    pytest.param("fit forty seven pins", None, "fit 7 pins", False, id="lost_tens"),
    pytest.param("fit forty seven pins", None, "fit 40 7 pins", False, id="split_number"),
    pytest.param("fit forty seven pins", "fit forty pins", "fit 40 pins", False, id="changed_partial"),
    pytest.param("set twelve pins or twenty six hooks", "set twelve pins", "26", False, id="other_clause"),
    pytest.param("कोड बारह सौ चौंतीस है", None, "कोड 1234 है", True, id="hi_same"),
    pytest.param("कोड बारह सौ चौंतीस है", None, "कोड 1200 है", False, id="hi_lost_suffix"),
    pytest.param("mark barah sau five pins", None, "mark 1205 pins", True, id="mixed_same"),
    pytest.param("mark barah sau five pins", None, "mark 1200 pins", False, id="mixed_lost_unit"),
    pytest.param("zero zero nine eight", None, "0098", True, id="all_digits"),
    pytest.param("zero zero nine eight", None, "98", False, id="lost_zeros"),
    pytest.param("tag 0098 here", None, "tag 98 here", False, id="written_zeroes"),
    pytest.param("tag 100 5 here", None, "tag 105 here", False, id="added_chunks"),
    pytest.param("fit minus seventeen pins", None, "fit 17 pins", False, id="lost_minus"),
    pytest.param("mark teen here", None, "mark ten here", False, id="three_to_ten"),
    pytest.param("mark ten here", None, "mark teen here", False, id="ten_to_three"),
    pytest.param("કોડ એક બે છે", None, "કોડ 12 છે", True, id="ascii_digits"),
    pytest.param("કોડ એક બે છે", None, "કોડ ૧૨ છે", True, id="script_digits"),
    pytest.param("fit one hundred and five pins", None, "fit 105 pins", True, id="hundred_and"),
    pytest.param("pin one two three four five six seven", None, "pin 1234567", True, id="seven_digits"),
    pytest.param("set ² on top", None, "set 3 on top", False, id="non_decimal_numeric"),
])
def test_written_number_needs_the_whole_run_and_its_own_partial(realtime, reference, partial, final, echo):
    call = realtime
    call.stt._spoken_text.add(reference)
    call.bot()
    call.at(200)
    call.vad(True)
    call.at(300)
    call.audio(manual.SAMPLE * 2)
    call.at(320)
    call.receive(partial or reference, partial=True, idx=0, bounds=(0, 3200))
    call.at(455)
    call.audio(manual.SAMPLE * 3)
    call.at(490)
    call.vad(False)
    call.at(630)
    call.receive(final, idx=0, bounds=(0, 8000))
    call.at(750)
    call.bot(False)
    call.at(2180)
    call.finish()
    assert len(call.sockets) == 1
    finals = [f.text for f in call.audit.output if type(f) is frames.TranscriptionFrame]
    assert finals == ([] if echo else [final])
    drops = [r["reason"] for r in call.events("stt_realtime_transcript_dropped") if r["final"]]
    assert drops == (["echo_text"] if echo else [])
    if echo:
        assert not call.audit.cuts
    assert not call.events("stt_final_missing")


@pytest.mark.parametrize("reference,correction", [
    ("35kg", "3.5kg"), ("5", ".5"), ("17", "- 17"), ("17", "-17"),
    ("17", "+17"), ("17", "1/7"), ("47", "4-7"),
])
def test_numeric_sign_and_decimal_boundaries_without_a_partial(native, reference, correction):
    native.stt._spoken_text.add(f"set to {reference} now")
    native.bot()
    native.at(200)
    native.vad(True)
    native.at(250)
    native.audio(manual.SAMPLE)
    native.at(410)
    native.vad(False)
    native.at(520)
    native.receive(f"set to {correction} now", idx=0, bounds=(0, 1600))
    assert len(native.records("final")) == 1 and not native.drops


@pytest.mark.parametrize("answered_by", ["final", "echo", "lead"])
@pytest.mark.parametrize("swap", ["none", "split", "before_stop", "after_stop", "at_watch", "boundary"])
def test_split_remainder_keeps_its_length_across_socket_changes(native, answered_by, swap):
    phrase = "paint the lantern"
    if answered_by == "echo":
        native.stt._spoken_text.add(phrase)
        native.bot()
    if answered_by != "lead":
        native.at(150)
        native.vad(True)
    native.at(200)
    native.audio(manual.SAMPLE)
    native.at(230)
    native.provider(True)
    native.at(250)
    native.provider(False)
    native.at(265)
    native.receive(phrase, idx=0, bounds=(0, 1600))
    if answered_by == "lead":
        native.at(280)
        native.vad(True)

    packets = 20 if swap == "boundary" else 22
    for index in range(packets):
        if index == 10 and swap in ("split", "boundary"):
            native.at(810)
            native.reconnect()
        native.at(340 + 50 * index)
        native.audio(manual.SAMPLE)
        if index == 0:
            native.provider(True, idx=1)
        elif index == 10 and swap in ("split", "boundary"):
            native.provider(True, idx=0)
    if swap == "before_stop":
        native.at(1450)
        native.reconnect()
    native.at(1520)
    native.vad(False)
    if swap == "after_stop":
        native.at(1670)
        native.reconnect()
    native.at(2819)
    if swap == "at_watch":
        native.reconnect()
    assert not native.events("stt_final_missing")
    native.at(2821)
    expected = [1] if packets > 20 else []
    assert [f.generation for f in native.audit.output if type(f) is manual.MISSING] == expected
    native.at(3500)
    assert [e["generation"] for e in native.events("stt_final_missing")] == expected


@pytest.mark.parametrize("first", ["words", "blank", "cumulative"])
def test_a_later_final_covers_only_its_own_range(native, first):
    native.at(125)
    native.vad(True)
    for index in range(22):
        native.at(190 + 50 * index)
        native.audio(manual.SAMPLE)
        if index == 0:
            native.provider(True)
    prefix = native.socket.received
    native.at(1260)
    native.provider(False)
    native.at(1265)
    native.receive("bend the bracket" if first == "words" else "", idx=0)
    native.at(1290)
    native.audio(manual.SAMPLE * 4)
    end = native.socket.received
    native.at(1340)
    native.provider(True, idx=1)
    native.at(1390)
    native.provider(False, idx=1)
    native.at(1460)
    native.vad(False)
    native.at(1550)
    start = 0 if first == "cumulative" else prefix
    native.receive("release the pin", idx=1, bounds=(start, end))
    native.at(2800)
    assert len(native.records("final")) == 1 + int(first == "words")
    assert [e["generation"] for e in native.events("stt_final_missing")] == ([1] if first == "blank" else [])


@pytest.mark.parametrize("prior", ["bound", "superseded", "end_only"])
def test_a_delayed_provider_end_beyond_padding_cannot_steal_earlier_local_speech(native, prior):
    # An utterance spans the first local speech, padding and 50 ms of
    # pre-roll. Its end alone is in unclaimed audio. The final also covers
    # the much longer first local speech, which has no other answer.
    if prior == "superseded":
        native.at(120)
        native.audio(manual.SAMPLE)
        native.at(134)
        native.provider(True)
    native.at(160)
    native.vad(True)
    native.at(210)
    native.audio(manual.SAMPLE * 3)
    if prior != "superseded":
        native.at(220)
        native.provider(True)
    if prior == "bound":
        native.at(235)
        native.receive("hold that", partial=True, idx=0)
    native.at(275)
    native.vad(False)
    boundary = native.socket.received
    native.at(315)
    native.audio(manual.SAMPLE)
    end = native.socket.received
    native.at(338)
    native.provider(False, idx=0)
    native.at(384)
    native.vad(True)
    native.at(440)
    native.audio(manual.SAMPLE)
    native.at(465)
    native.receive("hold the block", idx=0, bounds=(0, end))
    native.at(550)
    native.vad(False)
    native.at(2100)
    first, second = native.stt._spans
    assert boundary < end and first.end_pos < boundary
    assert len(native.records("final")) == 1
    assert (first.finals, second.finals) == (1, 0)
    assert [f.generation for f in native.audit.output if type(f) is manual.MISSING] == [2]


@pytest.mark.parametrize("delivery", ["missing", "blank", "both", "only_second", "single"])
def test_one_delivered_range_cannot_answer_another_provider_lead(native, delivery):
    # A result already delivered at [0,100] doesn't cover [100,200].
    native.at(140)
    native.audio(manual.SAMPLE * 2)
    native.at(160)
    native.provider(True)
    native.at(170)
    native.provider(False)
    if delivery != "only_second":
        native.at(190)
        native.receive("set the latch", idx=0)
    if delivery != "single":
        native.at(265)
        native.audio(manual.SAMPLE * 2)
        native.at(270)
        native.provider(True, idx=1)
        native.at(305)
        native.provider(False, idx=1)
    native.at(330)
    native.vad(True)
    native.at(380)
    native.audio(manual.SAMPLE)
    native.at(470)
    native.vad(False)
    if delivery in ("both", "blank", "only_second"):
        native.at(505)
        words = "" if delivery == "blank" else "turn the handle"
        native.receive(words, idx=1, bounds=(3200, 6400))
    native.at(2250)
    assert len(native.records("final")) == 1 + int(delivery == "both")
    expected = [1] if delivery in ("missing", "blank") else []
    assert [e["generation"] for e in native.events("stt_final_missing")] == expected


@pytest.mark.parametrize("keyed", [True, False])
@pytest.mark.parametrize("arrival", [250, 345])
def test_identified_final_can_follow_the_only_unkeyed_lead(assembled, keyed, arrival):
    call = assembled
    call.at(150)
    call.audio(manual.SAMPLE)
    call.at(175)
    call.provider(True, idx=0)
    call.at(195)
    call.provider(False, idx=0 if keyed else None)
    if arrival == 250:
        call.at(arrival)
        call.receive("turn the spindle", idx=0, bounds=(0, 1600))
    call.at(290)
    call.vad(True)
    call.at(340)
    call.audio(bytes(1600))
    if arrival == 345:
        call.at(arrival)
        call.receive("turn the spindle", idx=0, bounds=(0, 1600))
    call.at(460)
    call.vad(False)
    call.at(2350)
    call.finish()
    assert len(call.records("final")) == len(call.events("orchestration_turn")) == 1
    assert not call.events("stt_final_missing") and not call.events("stt_repeat_requested")


@pytest.mark.parametrize("case", ["ordinary", "swap", "kept_20s", "expired_20s"])
def test_losing_a_capture_mark_cannot_move_text_back_in_time(native, case):
    native.at(125)
    native.vad(True)
    if case == "swap":
        native.run(native.socket.close())
    native.at(230)
    native.audio(manual.SAMPLE)
    if case == "swap":
        native.at(250)
        assert native.reconnect().received == 0
    assert native.socket.received == len(manual.SAMPLE)
    native.at(260)
    native.stt._spoken_text.add("wind the hinge")
    native.at(270)
    native.bot()
    if case in ("kept_20s", "expired_20s"):
        for index in range(400):
            native.at(280 + index * 50)
            native.audio(manual.SAMPLE)
        if case == "expired_20s":
            native.at(20231)
            native.audio(manual.SAMPLE)
        native.at(20300)
    else:
        native.at(450)
    native.vad(False)
    # These words cannot be a return of speech first submitted at 260.
    native.receive("wind the hinge", idx=0, bounds=(0, len(manual.SAMPLE)))
    assert len(native.records("final")) == 1 and not native.drops


@pytest.mark.parametrize("replacement", ["none", "empty", "speech"])
def test_empty_local_edges_do_not_erase_the_only_quiet_answer(assembled, replacement):
    call = assembled
    call.at(150)
    call.audio(manual.SAMPLE)
    call.at(170)
    call.provider(True)
    call.at(195)
    call.provider(False)
    if replacement != "none":
        call.at(725)  # no local pre-roll left
        call.vad(True)
        if replacement == "speech":
            call.at(780)
            call.audio(manual.SAMPLE)
        call.at(830)
        call.vad(False)
    call.at(875)
    call.receive("turn the wheel", idx=0, bounds=(0, 1600))
    if replacement == "speech":
        call.at(930)
        call.receive("lift the lid", idx=1, bounds=(1600, 3200))
    call.at(2400)
    call.finish()
    idx = int(replacement == "speech")
    assert [f.result["utterance_idx"] for f in call.audit.output if type(f) is frames.TranscriptionFrame] == [idx]
    assert len(call.events("orchestration_turn")) == 1
    assert not call.events("stt_final_missing")


@pytest.mark.parametrize("shape", ["missing_time", "confirmed", "relocated"])
def test_final_attribution_retires_its_provisional_hearing_evidence(realtime, shape):
    call = realtime
    call.bot()
    call.at(170)
    call.vad(True)
    call.at(230)
    call.audio(manual.SAMPLE)
    call.at(325)
    call.vad(False)
    second = call.socket.received
    call.at(540)
    call.vad(True)
    call.at(610)
    call.audio(manual.SAMPLE)
    call.at(655)
    start = second if shape == "relocated" else 0
    call.receive("cobalt", partial=True, idx=0, positions=shape != "missing_time", bounds=(start, start + 1600))
    call.at(765)
    call.vad(False)
    call.at(820)
    call.receive("hello", idx=0, bounds=(0, 1600))
    call.at(1090)
    call.bot(False)
    call.at(2300)
    call.finish()
    assert [s.finals for s in call.stt._spans] == [1, 0]
    assert not call.audit.cuts
    # The only interim was part of index 0, which DID get its final.
    missing, = [f for f in call.audit.output if type(f) is manual.MISSING]
    assert (missing.generation, missing.during_reply, missing.heard) == (2, True, "")
    assert not call.events("stt_repeat_requested")


@pytest.mark.parametrize("blank", [True, False], ids=["blank", "words"])
@pytest.mark.parametrize("start,end", [(-0.01, 0.05), (0.04, 0.01)], ids=["negative", "backwards"])
def test_invalid_positions_are_not_an_unpositioned_result(realtime, blank, start, end):
    call = realtime
    call.bot()
    call.at(140)
    call.vad(True)
    call.at(220)
    call.audio(manual.SAMPLE)
    call.at(350)
    call.vad(False)
    call.at(470)
    packet = call.socket.message("" if blank else "shut the door", idx=0, bounds=(0, 1600))
    packet.update(speech_start_s=start, speech_end_s=end)
    call.socket.inbox.put_nowait(packet)
    call.loop.drain()
    call.at(610)
    call.receive("move the wheel", idx=0, bounds=(0, 1600))
    call.at(730)
    call.bot(False)
    call.at(2010)
    call.finish()
    assert [f.text for f in call.audit.output if type(f) is frames.TranscriptionFrame] == ["move the wheel"]
    assert call.audit.cuts == [610 * MS] and not call.events("stt_final_missing")


@pytest.mark.parametrize("previous,stopped_at,duplicate", [
    pytest.param(False, 5649, False, id="quiet_at_watch"),
    pytest.param(False, 5651, False, id="playing_at_watch"),
    pytest.param(False, 5649, True, id="duplicate_bot_start"),
    pytest.param(True, 5649, False, id="prior_reply_quiet"),
    pytest.param(True, 5651, False, id="prior_reply_playing"),
])
def test_lost_cut_belongs_to_the_unfinished_answer(realtime, previous, stopped_at, duplicate):
    call = realtime
    brain = call.pipeline.brain
    old = "Select a bronze handle from the list."
    current = "You can find the copper dial on the left side."

    async def tokens(*args, **kwargs):
        yield current + " "
        await asyncio.Event().wait()

    call.patch.setattr(brain._llm, "stream", tokens)
    if previous:
        call.run(brain._say(old))
        call.at(130)
        call.bot()
        call.at(440)
        call.bot(False)
    call.at(1100)
    call.vad(True)
    call.at(1240)
    call.audio(manual.SAMPLE)
    call.at(1365)
    call.vad(False)
    call.at(1450)
    call.receive("check the upper hinge", idx=0, bounds=(0, 1600))
    call.at(2530)
    call.bot()
    call.at(3000)
    call.vad(True)
    for packet in range(23):
        call.at(3050 + 50 * packet)
        call.audio(manual.SAMPLE)
    if duplicate:
        call.at(4151)
        call.bot()  # still the same reply, no new output or intervening stop
    call.at(4350)
    call.vad(False)
    call.at(stopped_at)  # straddles 4350 + 1300, with a real accepted cut at 4000
    before_quiet = list(call.audit.reply_lengths)
    call.bot(False)
    call.at(7450)
    call.finish()
    assert before_quiet == ([len(old)] if previous else []) + [len(current)]
    assert call.audit.cuts == [1100 * MS, 4000 * MS]
    assert len(call.events("barge_in")) == 1
    assert [e["reason"] for e in call.events("generation_cancelled")] == ["barge_in"]
    assert [f.generation for f in call.audit.output if type(f) is manual.MISSING] == [2]
    # The old turn was played out. An incomplete stream has no complete reply to resume.
    assert not call.events("bot_reply_resumed_after_announcement")
    assert [r["action"] for r in call.events("stt_repeat_requested")] == ["ask_repeat"]
    assert len(call.audit.reply_lengths) == len(before_quiet) + 1


@pytest.mark.parametrize("partial", ["hello", "sapphire"], ids=["contact", "novel"])
@pytest.mark.parametrize("stopped_at", [1699, 1701])
def test_a_lost_word_can_wait_for_playback_to_stop(realtime, partial, stopped_at):
    call = realtime
    call.stt._spoken_text.add("rotate the copper dial")
    call.bot()
    call.at(180)
    call.vad(True)
    call.at(245)
    call.audio(manual.SAMPLE)
    call.at(257)
    call.receive(partial, partial=True, idx=0, bounds=(0, 1600))
    call.at(400)
    call.vad(False)
    call.at(stopped_at)
    before_quiet = len(call.events("stt_repeat_requested"))
    call.bot(False)
    call.at(2650)
    call.finish()
    missing, = [f for f in call.audit.output if type(f) is manual.MISSING]
    assert (missing.during_reply, missing.heard) == (True, partial)
    assert before_quiet == 0 and not call.audit.cuts
    expected = [] if partial == "hello" else ["ask_repeat"]
    assert [r["action"] for r in call.events("stt_repeat_requested")] == expected


@pytest.mark.parametrize("onset", ["before", "lookback", "during"])
def test_playback_guard_uses_the_onset_samples_it_claimed(realtime, onset):
    call = realtime
    if onset == "before":
        call.at(180)
        call.vad(True)
    if onset != "during":
        call.at(190)
        call.audio(manual.SAMPLE)
    call.at(230)
    call.bot()
    if onset != "before":
        call.at(280)
        call.vad(True)
    if onset == "during":
        call.at(310)
        call.audio(manual.SAMPLE)
    call.at(480)
    call.vad(False)
    call.at(645)
    call.bot(False)
    call.at(2580)
    call.finish()
    assert call.socket.chunks[0] == manual.SAMPLE
    missing, = [f for f in call.audit.output if type(f) is manual.MISSING]
    assert missing.during_reply is (onset == "during")
    expected = [] if onset == "during" else ["ask_repeat"]
    assert [r["action"] for r in call.events("stt_repeat_requested")] == expected


@pytest.mark.parametrize("same", [True, False], ids=["corrected_interim", "separate_utterance"])
def test_a_partial_return_corrects_only_its_own_utterance(assembled, same):
    call = assembled
    reply = "rotate the copper dial"
    call.stt._spoken_text.add(reply)
    call.bot()
    call.at(280)
    call.vad(True)
    call.at(300)
    call.audio(manual.SAMPLE)
    call.at(313)
    call.provider(True)
    call.at(326)
    call.receive("sapphire", partial=True, idx=0, bounds=(0, 1600))
    if not same:
        call.at(335)
        call.provider(False)
        call.at(340)
        call.receive("", idx=0, bounds=(0, 1600))
    call.at(360)
    call.audio(manual.SAMPLE)
    if not same:
        call.at(365)
        call.provider(True, idx=1)
    call.at(380)
    call.receive(reply, partial=True, idx=0 if same else 1, bounds=(0 if same else 1600, 3200))
    call.at(480)
    call.vad(False)
    call.at(645)
    call.bot(False)
    call.at(2580)
    call.finish()
    assert [f.text for f in call.audit.output if type(f) is frames.InterimTranscriptionFrame] == ["sapphire"]
    assert not call.audit.cuts and not call.records("final")
    missing, = [f for f in call.audit.output if type(f) is manual.MISSING]
    assert missing.heard == ("" if same else "sapphire")
    assert [r["action"] for r in call.events("stt_repeat_requested")] == ([] if same else ["ask_repeat"])


@pytest.mark.parametrize("drains", [True, False], ids=["brief_pause", "stalled"])
def test_backpressure_cannot_keep_an_ended_worker_alive(realtime, drains):
    call = realtime
    # Pause after receipt. A peer can keep a socket open without draining it.
    release = call.socket.stall_next_send("audio_input")
    try:
        call.at(130)
        call.vad(True)
        call.at(215)
        call.audio(manual.SAMPLE)
        call.at(340)
        call.vad(False)
        call.at(400)
        call.run(call.pipeline.worker.queue_frame(frames.EndWorkerFrame()))
        if drains:
            call.at(800)
            release.set()
            call.loop.drain()
        call.at(65_000)  # well past both the installed ping interval and ping timeout
        ended = call.running.done()
    finally:
        release.set()
        call.loop.drain()
        call.finish()
    assert sum(sock.chunks.count(manual.SAMPLE) for sock in call.sockets) == 1
    assert ended


@pytest.mark.parametrize("send", [0, 1, 2], ids=["first_pad", "second_pad", "last_pad"])
@pytest.mark.parametrize("early,offset_ms", [(True, 100), (True, 101), (False, 101)])
def test_final_can_cover_padding_the_peer_received_before_drain(native, send, early, offset_ms):
    native.at(150)
    native.vad(True)
    native.at(210)
    native.audio(manual.SAMPLE)
    native.at(225)
    native.provider(True)
    release = native.socket.stall_next_send("audio_input", after=send)
    try:
        native.at(315)
        native.vad(False)
        prefix = len(manual.SAMPLE) + sum(map(len, SILENCE[:send]))
        end = prefix + offset_ms * RATE * 2 // 1000
        assert prefix < end <= native.socket.received
        if not early:
            release.set()
            native.loop.drain()
        native.at(360)
        native.provider(False, at_byte=end)
        native.at(415)
        native.receive("adjust the latch", idx=0, bounds=(0, end))
    finally:
        release.set()
        native.loop.drain()
    native.at(1850)
    assert native.socket.chunks == [manual.SAMPLE, *SILENCE]
    assert native.socket.received == native.stt._audio_position_bytes == native.stt._handed_bytes
    assert not native.drops and len(native.records("final")) == 1
    assert not native.events("stt_final_missing")


@pytest.mark.parametrize("arrival", [2239, 2241])
@pytest.mark.parametrize("edges", ["early", "mid", "after", "current"])
def test_provider_speech_age_follows_the_audio_not_the_first_callback(assembled, edges, arrival):
    call = assembled
    call.at(150)
    call.audio(manual.SAMPLE)
    first_end = call.socket.received
    if edges == "early":
        call.at(175)
        call.provider(True)
        call.at(195)
        call.provider(False)
    for i in range(10):
        call.at(205 + i * 50)
        call.audio(bytes(len(manual.SAMPLE)))
    second_start = call.socket.received
    call.at(720)
    call.vad(True)
    if edges == "mid":
        call.at(735)
        call.provider(True)
        call.at(770)
        call.provider(False, at_byte=first_end)
    call.at(790)
    call.audio(manual.SAMPLE)
    second_end = call.socket.received
    if edges == "current":
        call.at(815)
        call.provider(True)
        call.at(890)
        call.provider(False)
    call.at(940)
    call.vad(False)
    if edges == "after":
        call.at(995)
        call.provider(True)
        call.at(1125)
        call.provider(False, at_byte=first_end)
    call.at(arrival)
    current = edges == "current"
    bounds = (second_start, second_end) if current else (0, first_end)
    call.receive("rotate the lock", idx=0, bounds=bounds)
    call.at(4100)
    call.finish()
    assert len(call.events("stt_final_missing")) == int(arrival > 2240 or not current)
    assert len(call.records("final")) == len(call.events("orchestration_turn")) == int(current)


@pytest.mark.parametrize("keyed", [True, False])
def test_a_single_unkeyed_end_also_freezes_the_age_of_the_utterance(assembled, keyed):
    call = assembled
    call.at(150)
    call.audio(manual.SAMPLE)
    call.at(175)
    call.provider(True)
    call.at(195)
    call.provider(False, idx=0 if keyed else None)
    call.at(2910)
    call.receive("spin", partial=True, idx=0, bounds=(0, 1600))
    call.at(3050)
    call.receive("spin the dial", idx=0, bounds=(0, 1600))
    call.at(4100)
    call.finish()
    assert not call.records("final") and not call.events("orchestration_turn")
    assert not call.audit.cuts and not call.events("stt_repeat_requested")


@pytest.mark.parametrize("first", ["heard", "lost", "together"])
def test_new_socket_cannot_cover_an_unheard_second_on_the_old_socket(realtime, first):
    call = realtime
    call.at(150)
    call.vad(True)
    for i in range(22):
        call.at(200 + i * 50)
        call.audio(manual.SAMPLE)
    prefix = call.socket.received
    if first == "heard":
        call.at(1270)
        call.receive("choose the middle seal", idx=0, bounds=(0, prefix))
    if first != "together":
        call.at(1300)
        call.reconnect()
    call.at(1360)
    call.audio(manual.SAMPLE * 4)
    end = call.socket.received
    call.at(1460)
    call.vad(False)
    call.at(1520)
    call.receive("collect the altered seal", idx=0, bounds=(0, end))
    call.at(2820)
    call.finish()
    assert end == len(manual.SAMPLE) * (26 if first == "together" else 4)
    assert len(call.records("final")) == 1 + int(first == "heard")
    assert [f.generation for f in call.audit.output if type(f) is manual.MISSING] == ([1] if first == "lost" else [])


@pytest.mark.parametrize("started_at", [120, 510, None], ids=["audible", "queued_only", "never_played"])
def test_prepared_text_cannot_return_before_the_first_playback_sample(realtime, started_at):
    call = realtime
    words = "align the blue pin"
    call.at(110)
    call.stt._spoken_text.add(words)
    if started_at == 120:
        call.at(started_at)
        call.bot()
    call.at(150)
    call.vad(True)
    for i in range(6):
        call.at(200 + 50 * i)
        call.audio(manual.SAMPLE)
    end = call.socket.received
    if started_at == 510:
        call.at(started_at)
        call.bot()
        call.at(560)
        call.audio(manual.SAMPLE)  # overlap later in this local span, outside the final's range
    call.at(650)
    call.vad(False)
    call.at(750)
    call.receive(words, idx=0, bounds=(0, end))
    if started_at is not None:
        call.at(810)
        call.bot(False)
    call.at(2600)
    call.finish()
    assert end == len(manual.SAMPLE) * 6
    expected = int(started_at != 120)
    assert len(call.records("final")) == len(call.events("orchestration_turn")) == expected
    assert not call.events("stt_final_missing")


@pytest.mark.parametrize("prior_packets", [5, 14], ids=["inside_tail", "past_tail"])
def test_native_second_utterance_must_itself_overlap_playback_to_be_echo(native, prior_packets):
    words = "move the blue pin"
    native.stt._spoken_text.add(words)
    native.bot()
    native.at(150)
    native.vad(True)
    for i in range(prior_packets):
        native.at(200 + 50 * i)
        native.audio(manual.SAMPLE)
        if not i:
            native.at(220)
            native.provider(True)
            native.at(245)
            native.bot(False)
    split = native.socket.received
    first = 200 + 50 * prior_packets
    native.at(first - 25)
    native.provider(False)
    native.receive("", idx=0, bounds=(0, split))
    for i in range(5):
        native.at(first + 50 * i)
        native.audio(manual.SAMPLE)
        if not i:
            native.provider(True, idx=1)
    end = native.socket.received
    native.at(first + 225)
    native.provider(False, idx=1)
    native.at(first + 270)
    native.vad(False)
    native.at(first + 320)
    native.receive(words, idx=1, bounds=(split, end))
    assert len(native.records("final")) == int(first > 845)
    assert native.drops == ([] if first > 845 else [("echo_text", True, False)])


@pytest.mark.parametrize("previous_match", [True, False])
@pytest.mark.parametrize("latest_match", [True, False])
def test_latest_partial_has_to_vouch_even_when_the_index_moves_to_a_new_span(
    assembled, previous_match, latest_match,
):
    call = assembled
    first = "insert the clamp"
    second = "adjust twenty six turbines"
    call.stt._spoken_text.add(first)
    call.bot()
    call.at(200)
    call.vad(True)
    call.at(260)
    call.audio(manual.SAMPLE * 2)
    if previous_match:
        call.at(285)
        call.receive(first, partial=True, idx=0)
    call.at(340)
    call.vad(False)
    call.at(390)
    call.bot(False)
    call.at(1160)
    call.vad(True)
    start = call.socket.received
    call.at(1170)
    call.stt._spoken_text.add(second)
    if latest_match:
        call.at(1180)
        call.bot()
    call.at(1190)
    call.audio(manual.SAMPLE * 2)
    call.at(1205)
    call.receive(second if latest_match else "cobalt", partial=True, idx=0, bounds=(start, start + 3200))
    if not latest_match:
        call.at(1210)
        call.bot()
    call.at(1260)
    call.audio(manual.SAMPLE)
    call.at(1310)
    call.vad(False)
    call.at(1350)
    call.receive("26", idx=0, bounds=(start, start + 4800))
    call.at(1530)
    call.bot(False)
    call.at(3400)
    call.finish()
    assert [f.text for f in call.audit.output if type(f) is frames.InterimTranscriptionFrame] == (
        [] if latest_match else ["cobalt"]
    )
    assert [f.text for f in call.audit.output if type(f) is frames.TranscriptionFrame] == (
        [] if latest_match else ["26"]
    )


@pytest.mark.parametrize("ring,end_ms", [(False, 100), (True, 100), (True, 150)])
def test_a_guarded_onset_does_not_disown_the_unclaimed_word_just_before_it(realtime, ring, end_ms):
    call = realtime
    call.at(120)
    call.stt._spoken_text.add("tighten all screws")
    for at in (145, 195):
        call.at(at)
        call.audio(manual.SAMPLE)
    if call.stt.endpointing == "vad":
        call.at(200)
        call.provider(True)
    call.at(220)
    call.bot()
    if ring:
        call.at(251)
        call.audio(manual.SAMPLE)
    call.at(285)
    call.vad(True)
    call.at(330)
    call.audio(manual.SAMPLE)
    call.at(490)
    call.vad(False)
    end = end_ms * RATE * 2 // 1000
    if call.stt.endpointing == "vad":
        call.at(510)
        call.provider(False, at_byte=end)
    call.at(540)
    call.receive("stop", idx=0, bounds=(0, end))
    call.at(755)
    call.bot(False)
    call.at(2410)
    call.finish()
    assert call.socket.chunks[:3 + ring] == [manual.SAMPLE] * (3 + ring)
    assert len(call.records("final")) == 1 and not call.events("stt_realtime_transcript_dropped")
    assert call.audit.cuts == [540 * MS]
    assert not call.events("stt_final_missing")


# Round 4. A spoken number is confined to its own clause. The next
# sentence can already be queued, or arrive between this partial and final.
@pytest.mark.parametrize("later", ["control", "same_line", "next_line", "after_partial"])
@pytest.mark.parametrize("complete", [True, False], ids=["full", "lag"])
@pytest.mark.parametrize("digits", ["26", "262"])
def test_a_new_sentence_cannot_extend_the_number_already_heard(realtime, later, complete, digits):
    call = realtime
    first = "The lock is twenty six."
    following = "Do you need a spare?"
    call.stt._spoken_text.add(first + (" " + following if later == "same_line" else ""))
    call.at(105)
    call.bot()
    if later == "next_line":
        call.at(115)
        call.stt._spoken_text.add(following)
    call.at(200)
    call.vad(True)
    call.at(300)
    call.audio(manual.SAMPLE * 2)
    call.at(320)
    call.receive("the lock is twenty" + (" six" if complete else ""), partial=True, idx=0, bounds=(0, 3200))
    if later == "after_partial":
        call.at(367)
        call.stt._spoken_text.add(following)
    call.at(455)
    call.audio(manual.SAMPLE * 3)
    call.at(490)
    call.vad(False)
    call.at(630)
    text = "the lock is " + digits
    call.receive(text, idx=0, bounds=(0, 8000))
    call.at(750)
    call.bot(False)
    call.at(2180)
    call.finish()
    returned = digits == "26"
    assert [f.text for f in call.audit.output if type(f) is frames.TranscriptionFrame] == (
        [] if returned else [text]
    )
    assert call.audit.cuts == ([] if returned else [630 * MS])
    assert len(call.events("orchestration_turn")) == int(not returned)
    assert not call.events("stt_final_missing")


@pytest.mark.parametrize("reference,partial,final,returned", [
    pytest.param("set minus twenty six", "set minus", "set -26", False, id="sign_alone"),
    pytest.param("set minus twenty six", "set minus twenty", "set -26", True, id="first_value"),
    pytest.param("set minus twenty six", "set minus twenty", "set 26", False, id="changed_sign"),
    pytest.param("माप माइनस सत्रह है", None, "माप 17 है", False, id="spoken_sign_changed"),
    pytest.param("माप माइनस सत्रह है", None, "माप -17 है", True, id="spoken_sign_return"),
    pytest.param("set - seventeen pins", None, "set 17 pins", False, id="symbol_before_word"),
    pytest.param("set - .5 pins", None, "set .5 pins", False, id="separate_sign"),
    pytest.param("set -0.5 pins", None, "set 0.5 pins", False, id="attached_sign"),
    pytest.param("choose 22mm spacers", None, "choose 22m spacers", False, id="unit"),
    pytest.param("place the A12 label", None, "place the AA12 label", False, id="tag"),
    pytest.param("select double seven here", None, "select 7 here", False, id="lost_repeat"),
    pytest.param("select double seven here", None, "select 77 here", True, id="same_repeat"),
    pytest.param("use pin seventy-two", None, "use pin 72", True, id="hyphenated"),
    pytest.param("use pin seventy-two", None, "use pin 70", False, id="hyphenated_change"),
])
def test_number_operators_units_and_literal_letters_survive_echo_matching(
    realtime, reference, partial, final, returned,
):
    call = realtime
    call.stt._spoken_text.add(reference)
    call.bot()
    call.at(200)
    call.vad(True)
    call.at(300)
    call.audio(manual.SAMPLE * 2)
    call.at(320)
    call.receive(partial or reference, partial=True, idx=0, bounds=(0, 3200))
    call.at(455)
    call.audio(manual.SAMPLE * 3)
    call.at(490)
    call.vad(False)
    call.at(630)
    call.receive(final, idx=0, bounds=(0, 8000))
    call.at(750)
    call.bot(False)
    call.at(2180)
    call.finish()
    assert [f.text for f in call.audit.output if type(f) is frames.TranscriptionFrame] == (
        [] if returned else [final]
    )
    reasons = [e["reason"] for e in call.events("stt_realtime_transcript_dropped") if e["final"]]
    assert reasons == (["echo_text"] if returned else [])
    assert not call.events("stt_final_missing")
    if returned:
        assert not call.audit.cuts


@pytest.mark.parametrize("case", ["before", "late_edge", "later_result", "overlap"])
def test_detection_lag_does_not_backdate_the_first_playback(realtime, case):
    call = realtime
    words = "brass hinge"
    call.stt._spoken_text.add(words)
    for t in range(160, 411, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    if case == "before":
        call.at(420)
        call.vad(True)
    call.at(450)
    call.bot()  # first audible frame, after all six packets
    if case != "before":
        call.at(480)
        call.vad(True)
    if case == "overlap":
        call.at(530)
        call.audio(manual.SAMPLE)
    call.at(670)
    call.vad(False)
    start = 21 if case == "later_result" else 0
    end = 350 if case == "overlap" else 300
    call.at(750)
    call.receive(words, idx=0, bounds=(32 * start, 32 * end))
    call.at(810)
    call.bot(False)
    call.at(2750)
    call.finish()
    expected = [] if case == "overlap" else [words]
    assert [f.text for f in call.audit.output if type(f) is frames.TranscriptionFrame] == expected
    assert len(call.events("orchestration_turn")) == len(expected)
    assert not call.events("stt_final_missing")


@pytest.mark.parametrize("swap", [False, True])
def test_rebasing_to_zero_does_not_reopen_the_echo_tail(realtime, swap):
    call = realtime
    words = "brass hinge"
    call.stt._spoken_text.add(words)
    call.at(120)
    call.bot()
    call.at(200)
    call.vad(True)
    call.at(255)
    call.audio(manual.SAMPLE)
    call.at(350)
    call.bot(False)
    for t in range(390, 1091, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    if swap:
        call.at(1130)
        call.reconnect()
    start = call.socket.received
    call.at(1220)  # the previous bot audio ended 870 ms ago
    call.audio(manual.SAMPLE * 3)
    call.at(1480)
    call.vad(False)
    call.at(1560)
    call.receive(words, idx=0, bounds=(start, start + 4800))
    call.at(3450)
    call.finish()
    assert [f.text for f in call.audit.output if type(f) is frames.TranscriptionFrame] == [words]
    assert len(call.events("orchestration_turn")) == 1
    assert not call.events("stt_final_missing")


@pytest.mark.parametrize("resolution", [
    "before_watch", "after_watch", "revised_to_echo", "lost", "real_final", "new_speech",
])
def test_played_goodbye_rechecks_its_parked_recovery_at_quiet(realtime, resolution):
    from voice_runtime import closing_lifecycle

    call = realtime
    brain = call.pipeline.brain
    goodbye = "Thanks, copper team."
    call.patch.setattr(closing_lifecycle, "canned", lambda *_: goodbye)
    call.run(brain._begin_hangup(None))
    call.stt._spoken_text.add(goodbye)
    call.bot()
    call.at(180)
    call.vad(True)
    for t in (245, 300, 355):
        call.at(t)
        call.audio(manual.SAMPLE)
    call.at(397)
    call.receive("copper dome", partial=True, idx=0, bounds=(0, 4800))
    for t in range(408, 609, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    call.at(700)
    call.vad(False)
    call.at(1999 if resolution == "before_watch" else 2001)
    if resolution == "new_speech":
        call.vad(True)
        call.at(2074)
        call.audio(manual.SAMPLE)
        call.at(2110)
        call.vad(False)
    elif resolution != "lost":
        call.receive(
            "close the roof" if resolution == "real_final" else goodbye,
            partial=resolution == "revised_to_echo", idx=0, bounds=(0, 12800),
        )
    call.at(2210)
    call.bot(False)
    call.at(4180)
    committed = call.running.done() and brain._closing
    call.finish()
    assert len(call.records("interim")) == 1
    assert len(call.records("final")) == int(resolution == "real_final")
    if resolution in ("before_watch", "after_watch", "revised_to_echo"):
        assert [e["reason"] for e in call.events("stt_realtime_transcript_dropped")] == ["echo_text"]
    assert [e["action"] for e in call.events("stt_repeat_requested")] == (
        ["ask_repeat"] if resolution == "lost" else []
    )
    should_close = resolution not in ("lost", "real_final")
    assert committed == should_close
    assert bool(call.events("closing_cancelled")) != should_close


@pytest.mark.parametrize("onset", ["before_stop", "bound_after_stop", "after_stop"])
def test_a_disproved_provider_lead_returns_the_next_pre_roll(assembled, onset):
    call = assembled
    call.at(160)
    call.vad(True)
    call.at(210)
    call.audio(manual.SAMPLE * 3)
    if onset == "before_stop":
        call.at(220)
        call.provider(True)
    call.at(275)
    call.vad(False)
    boundary = call.socket.received
    if onset != "before_stop":
        call.at(290)
        call.provider(True)
    if onset == "bound_after_stop":
        call.at(306)
        call.receive("bronze latch", partial=True, idx=0, bounds=(0, 4800))
    call.at(315)
    call.audio(manual.SAMPLE)
    next_end = call.socket.received
    call.at(338)
    call.provider(False, idx=0, at_byte=next_end)
    call.at(384)
    call.vad(True)
    call.at(440)
    call.audio(manual.SAMPLE)
    call.at(465)
    # The provider's definitive range is in the FIRST local span. The
    # earlier end event rounded into the onset immediately after padding.
    call.receive("bronze latch", idx=0, bounds=(0, 4800))
    call.at(550)
    call.vad(False)
    call.at(630)
    call.receive("another answer", idx=1, bounds=(boundary, next_end))
    call.at(2480)
    call.finish()
    assert [f.result["utterance_idx"] for f in call.audit.output if type(f) is frames.TranscriptionFrame] == [0, 1]
    assert [span.finals for span in call.stt._spans] == [1, 1]
    assert not call.events("stt_final_missing")
    assert not call.events("stt_repeat_requested")


@pytest.mark.parametrize("completion", ["delivered", "missing", "blank", "end_later", "with_tail"])
def test_early_provider_end_is_not_itself_an_answer(assembled, completion):
    call = assembled
    call.at(150)
    call.audio(manual.SAMPLE * 4)
    call.at(175)
    call.provider(True)
    if completion != "end_later":
        call.at(195)
        call.provider(False)
    call.at(248)
    call.vad(True)
    if completion == "end_later":
        call.at(280)
        call.provider(False)
    if completion == "with_tail":
        call.at(300)
        call.audio(bytes(len(manual.SAMPLE)))
    call.at(490)
    call.vad(False)
    if completion != "missing":
        call.at(560)
        call.receive("copper cover" if completion == "delivered" else "", idx=0, bounds=(0, 6400))
    call.at(2480)
    call.finish()
    assert len(call.records("final")) == int(completion == "delivered")
    assert [f.generation for f in call.audit.output if type(f) is manual.MISSING] == (
        [] if completion == "delivered" else [1]
    )
    assert [r["action"] for r in call.events("stt_repeat_requested")] == (
        [] if completion == "delivered" else ["ask_repeat"]
    )


@pytest.mark.parametrize("replacement", ["empty", "zeros", "voiced"])
@pytest.mark.parametrize("received", [800, 875], ids=["during", "after"])
def test_quiet_answer_survives_a_replacement_that_never_has_sound(assembled, replacement, received):
    call = assembled
    call.at(150)
    call.audio(manual.SAMPLE)
    call.at(170)
    call.provider(True)
    call.at(195)
    call.provider(False)
    call.at(725)
    call.vad(True)
    if replacement != "empty":
        call.at(780)
        call.audio(manual.SAMPLE if replacement == "voiced" else bytes(len(manual.SAMPLE)))
    if received < 830:
        call.at(received)
        call.receive("turn the wheel", idx=0, bounds=(0, 1600))
    call.at(830)
    call.vad(False)
    if received > 830:
        call.at(received)
        call.receive("turn the wheel", idx=0, bounds=(0, 1600))
    if replacement == "voiced":
        call.at(930)
        call.receive("lift the lid", idx=1, bounds=(1600, 3200))
    call.at(2450)
    call.finish()
    # An empty opening can defer the original answer. It cannot answer a
    # second turn, and no separate provider turn edge is needed.
    assert [f.result["utterance_idx"] for f in call.audit.output if type(f) is frames.TranscriptionFrame] == [
        int(replacement == "voiced")
    ]
    assert len(call.events("orchestration_turn")) == 1
    assert not call.events("stt_final_missing")
    assert not call.events("stt_repeat_requested")


@pytest.mark.parametrize("revision", ["same_session", "reused", "other_index", "no_update"])
def test_echo_revision_is_local_to_the_index_and_connection(realtime, revision):
    call = realtime
    words = "rotate the copper dial"
    call.stt._spoken_text.add(words)
    call.at(101)
    call.bot()
    call.at(140)
    call.vad(True)
    for t in range(200, 451, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    call.at(470)
    call.receive("try sapphire", partial=True, idx=0, bounds=(0, 9600))
    if revision != "same_session":
        call.at(480)
        call.reconnect()
    call.at(660)
    call.audio(manual.SAMPLE * 3)
    if revision != "no_update":
        call.at(720)
        call.receive(words, partial=True, idx=int(revision == "other_index"), bounds=(0, call.socket.received))
    call.at(810)
    call.vad(False)
    call.at(920)
    call.bot(False)
    call.at(3560)
    call.finish()
    assert len(call.records("interim")) == 1
    assert not call.records("final") and not call.audit.cuts
    report, = [f for f in call.audit.output if type(f) is manual.MISSING]
    assert report.heard == ("" if revision == "same_session" else "try sapphire")
    assert [r["action"] for r in call.events("stt_repeat_requested")] == (
        [] if revision == "same_session" else ["ask_repeat"]
    )


@pytest.mark.parametrize("path", [
    "unfinished_workflow", "complete_workflow", "duplicate_start", "same_object", "equal_copy",
])
def test_cut_uses_the_reply_saved_by_this_workflow_generation(realtime, path):
    from voice_runtime.brain import RESPONSE_MODE_GROUNDED

    call = realtime
    brain = call.pipeline.brain
    old = "Select a bronze handle from the list"
    sentence = "You can find the copper dial on the left side."
    waiting_for_rewrite = path in ("same_object", "equal_copy")
    question = "આગલો રંગ કયો રાખીએ?" if waiting_for_rewrite else "Which tool should we add?"
    if waiting_for_rewrite:
        # English call, authored question in the bot's other language.
        call.patch.setattr(brain._config, "language", "gu-IN")
        call.patch.setattr(brain._config, "languages", ["gu-IN", "en-IN"])
    call.run(brain._say(old))
    call.at(130)
    call.bot()
    call.at(440)
    call.bot(False)
    previous = brain._last_bot_reply
    replay = previous if path == "same_object" else previous.encode().decode()
    blocked = asyncio.Event()

    class Parts:
        async def handle_turn_detailed(self, **kwargs):
            return {
                "done": False, "status": "collecting", "source": "definition",
                "workflowId": "parts", "trace": ["tool"], "spokenNodes": ["tool"],
                "reply": sentence + " " + question, "nodePrompt": question,
                "responseMode": RESPONSE_MODE_GROUNDED, "slots": {},
                "offScript": waiting_for_rewrite, "signal": "question" if waiting_for_rewrite else None,
            }

    async def tokens(*args, **kwargs):
        if waiting_for_rewrite:
            yield replay
        else:
            yield sentence + " " + question
            if path == "unfinished_workflow":
                await blocked.wait()

    async def rewrite(_):
        # Remain in the same task after a complete single-chunk answer
        # has been recorded, while the waiting question is being adapted.
        await blocked.wait()

    call.patch.setattr(brain, "_workflows", Parts())
    call.patch.setattr(brain, "_active_workflow", "parts")
    call.patch.setattr(brain, "_parallel_extraction", True)
    call.patch.setattr(brain, "_adapt_scripted_ask", rewrite)
    call.patch.setattr(brain._llm, "stream", tokens)
    call.at(1100)
    call.vad(True)
    call.at(1240)
    call.audio(manual.SAMPLE)
    call.at(1365)
    call.vad(False)
    call.at(1450)
    call.receive("check the upper hinge", idx=0, bounds=(0, 1600))
    call.at(2530)
    call.bot()
    producing = brain._generation_in_flight()
    saved = brain._last_bot_reply
    released = list(call.audit.reply_lengths)
    call.at(3000)
    call.vad(True)
    for t in range(3050, 4151, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    if path == "duplicate_start":
        call.at(4151)
        call.bot()
    call.at(4250)
    call.bot(False)
    call.at(4350)
    call.vad(False)
    call.at(7050)
    call.finish()
    unfinished = path == "unfinished_workflow"
    assert producing == (unfinished or waiting_for_rewrite)
    assert released[0] == len(old)
    assert released[1:] == (
        [len(old)] if waiting_for_rewrite else [len(sentence)] + ([] if unfinished else [len(question)])
    )
    if waiting_for_rewrite:
        assert saved == previous == replay
        assert (replay is previous) == (path == "same_object")
    assert call.audit.cuts == [1100 * MS, 4000 * MS]
    assert len(call.events("barge_in")) == 1
    assert [f.generation for f in call.audit.output if type(f) is manual.MISSING] == [2]
    assert [e["action"] for e in call.events("stt_repeat_requested")] == [
        "reask_pending_question" if unfinished else "resume_interrupted_reply"
    ]
    assert len(call.audit.reply_lengths) == len(released) + 1
    if unfinished:
        assert not call.events("bot_reply_resumed_after_announcement")
    else:
        assert call.audit.reply_lengths[-1] == len(saved)


@pytest.mark.parametrize("draining", [True, False])
@pytest.mark.parametrize("end_ms", [99, 100, 300])
def test_pad_receipt_cannot_credit_audio_still_behind_the_pad(assembled, draining, end_ms):
    call = assembled
    send = call.socket.send

    async def unavailable(_raw):
        raise OSError("scripted write backpressure")

    call.at(140)
    call.vad(True)
    call.socket.send = unavailable
    call.at(210)
    call.audio(manual.SAMPLE)
    call.at(280)
    call.vad(False)
    call.at(405)
    call.vad(True)
    call.at(470)
    second = bytes([19]) * (5 * len(manual.SAMPLE))
    call.audio(second)
    call.socket.send = send
    release = call.socket.stall_next_send("audio_input", after=1)
    try:
        call.at(790)
        call.vad(False)
        received = list(call.socket.chunks)
        if not draining:
            release.set()
            call.loop.drain()
        call.at(810)
        call.provider(True)
        call.at(820)
        call.provider(False, at_byte=end_ms * 32)
        call.at(865)
        call.receive("paint the ring", idx=0, bounds=(0, end_ms * 32))
    finally:
        release.set()
        call.loop.drain()
    call.at(2420)
    call.finish()
    assert received == [manual.SAMPLE, SILENCE[0]]
    assert call.socket.chunks == [manual.SAMPLE, *SILENCE, *([second[:1600]] * 5), *SILENCE]
    assert len(call.records("final")) == 1
    assert [s.finals for s in call.stt._spans] == [1, 0]
    assert [f.generation for f in call.audit.output if type(f) is manual.MISSING] == [2]
    assert [e["action"] for e in call.events("stt_repeat_requested")] == ["ask_repeat"]


@pytest.mark.parametrize("result", ["blank", "reconnect", "covered", "silence"])
def test_two_distinct_lost_answers_on_either_side_of_a_result(assembled, result):
    call = assembled
    words = "rotate the copper dial"
    silent = result == "silence"
    if not silent:
        call.stt._spoken_text.add(words)
        call.at(110)
        call.bot()
    call.at(155)
    call.vad(True)
    packet = bytes(len(manual.SAMPLE)) if silent else manual.SAMPLE
    for t in range(205, 706, 50):
        call.at(t)
        call.audio(packet)
    if not silent:
        call.at(720)
        call.receive("try sapphire", partial=True, idx=0, bounds=(0, 17600))
        call.at(740)
        call.receive("" if result != "covered" else "try sapphire", idx=0, bounds=(0, 17600))
    for t in range(755, 906, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    call.at(926)
    call.receive(words, idx=1, bounds=(17600, 24000))
    if result == "reconnect":
        call.at(950)
        call.reconnect()
    start = call.socket.received
    for t in range(976, 1477, 50):
        call.at(t)
        call.audio(packet)
    index = 0 if result == "reconnect" else 2
    bounds = (start, start + 17600)
    if not silent:
        call.at(1490)
        call.receive("use the green lever", partial=True, idx=index, bounds=bounds)
    call.at(1500)
    call.vad(False)
    if not silent:
        call.at(1520)
        call.bot(False)
        call.at(1590)
        call.receive("use the green lever" if result == "covered" else "", idx=index, bounds=bounds)
    call.at(3890)
    call.finish()
    if result in ("covered", "silence"):
        assert len(call.records("final")) == (1 if silent else 2)
        assert not call.events("stt_final_missing") and not call.events("stt_repeat_requested")
    else:
        assert len(call.records("interim")) == 2 and not call.records("final")
        assert len(call.events("barge_in")) == 1
        assert [e["reason"] for e in call.events("stt_realtime_transcript_dropped")] == ["echo_text"]
        assert [f.generation for f in call.audit.output if type(f) is manual.MISSING] == [1]
        assert [e["action"] for e in call.events("stt_repeat_requested")] == ["ask_repeat"]


@pytest.mark.parametrize("finish", ["before", "after", "second_piece", "superseded", "contact"])
def test_quiet_recovery_survives_the_same_stream_finishing(realtime, finish):
    call = realtime
    brain = call.pipeline.brain
    released = asyncio.Event()

    async def tokens(*args, **kwargs):
        yield "The blue dial is on the upper shelf. "
        await released.wait()
        if finish == "second_piece":
            yield "It is clean."

    call.patch.setattr(brain._llm, "stream", tokens)
    call.at(1100)
    call.vad(True)
    call.at(1240)
    call.audio(manual.SAMPLE)
    call.at(1365)
    call.vad(False)
    call.at(1450)
    call.receive("check the lower hinge", idx=0, bounds=(0, 1600))
    call.at(2530)
    call.bot()
    call.at(3000)
    call.vad(True)
    start = call.socket.received
    for t in range(3050, 3251, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    bounds = (start, start + 8000)
    call.at(3265)
    call.receive("hello" if finish == "contact" else "try sapphire", partial=True, idx=1, bounds=bounds)
    call.at(3310)
    call.vad(False)
    call.at(4685)
    if finish == "superseded":
        call.receive("try sapphire", idx=1, bounds=bounds)
    if finish == "before":
        call.at(4699)
        released.set()
        call.loop.drain()
    call.at(4700)
    still_generating = brain._generation_in_flight()
    call.bot(False)
    if finish != "before":
        call.at(4701)
        released.set()
        call.loop.drain()
    if finish == "second_piece":
        call.at(4920)
        call.bot()
        call.at(5500)
        call.bot(False)
    call.at(6850)
    call.finish()
    assert [f.generation for f in call.audit.output if type(f) is manual.MISSING] == [2]
    if finish not in ("superseded", "contact"):
        assert still_generating == (finish != "before")
        assert not call.events("barge_in")
    assert [r["action"] for r in call.events("stt_repeat_requested")] == (
        [] if finish in ("superseded", "contact") else ["ask_repeat"]
    )


@pytest.mark.parametrize("latest", ["revised", "empty", "reversed", "beyond", "different_index"])
def test_a_dropped_revision_cannot_leave_an_earlier_numeric_voucher_in_force(native, latest):
    words = "use twenty six bolts"
    native.stt._spoken_text.add(words)
    native.bot()
    native.at(140)
    native.vad(True)
    native.at(210)
    native.audio(manual.SAMPLE * 2)
    native.at(260)
    native.receive(words, partial=True, idx=0, bounds=(0, 3200))
    native.at(290)
    packet = native.socket.message(
        "" if latest == "empty" else "change that", partial=True, idx=int(latest == "different_index"),
        bounds=(0, 3200),
    )
    if latest == "reversed":
        packet.update(speech_start_s=0.045, speech_end_s=0.025)
    elif latest == "beyond":
        packet.update(speech_end_s=0.601)
    native.socket.inbox.put_nowait(packet)
    native.loop.drain()
    native.at(360)
    native.audio(manual.SAMPLE * 2)
    native.at(480)
    native.vad(False)
    native.at(550)
    native.receive("use 26 bolts", idx=0, bounds=(0, 6400))
    assert [f.text for f in native.audit.output if type(f) is frames.TranscriptionFrame] == (
        [] if latest == "different_index" else ["use 26 bolts"]
    )


@pytest.mark.parametrize("end", [0, 1e-6, 1e308, 10**400], ids=["empty", "sub_byte", "scaled", "huge_integer"])
def test_impossible_ranges_neither_claim_the_index_nor_disconnect(native, end):
    native.at(140)
    native.vad(True)
    native.at(220)
    native.audio(manual.SAMPLE * 2)
    native.at(355)
    native.vad(False)
    native.at(495)
    packet = native.socket.message("wrong range", idx=0, bounds=(0, 3200))
    packet.update(speech_end_s=end)
    native.socket.inbox.put_nowait(packet)
    native.loop.drain()
    assert len(native.sockets) == 1
    native.at(615)
    native.receive("blue lever", idx=0, bounds=(0, 3200))
    native.at(2400)
    assert [f.text for f in native.audit.output if type(f) is frames.TranscriptionFrame] == ["blue lever"]
    assert not native.events("stt_final_missing")


@pytest.mark.parametrize("kind", ["opposite", "same", "unrelated"])
def test_a_skipped_negation_changes_the_instruction(realtime, kind):
    call = realtime
    request = "please do stop now"
    reference = {"opposite": "please do not stop now", "same": request, "unrelated": "move the lever slowly"}
    call.stt._spoken_text.add(reference[kind])
    call.bot()
    call.at(200)
    call.vad(True)
    for t in range(250, 601, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    call.at(735)
    call.vad(False)
    call.at(850)
    call.receive(request, idx=0, bounds=(0, 12800))
    call.at(995)
    call.bot(False)
    call.at(2590)
    call.finish()
    assert len(call.records("final")) == int(kind != "same")
    assert call.audit.cuts == ([] if kind == "same" else [850 * MS])
    assert len(call.events("barge_in")) == int(kind != "same")


@pytest.mark.parametrize("blocked", ["audio", "boundary", "end", "retired"])
def test_a_timed_out_send_retires_only_its_own_socket(realtime, blocked):
    call = realtime
    peer = call.socket
    aborts = []

    def abort():
        aborts.append(peer)
        peer.inbox.put_nowait(None)

    peer.transport = SimpleNamespace(abort=abort)
    native_mode = call.stt.endpointing == "vad"
    boundary = "audio_input" if native_mode else "speech_end"
    event = {"audio": "audio_input", "retired": "audio_input", "boundary": boundary, "end": "end"}[blocked]
    call.at(140)
    call.vad(True)
    call.at(215)
    if blocked == "boundary":
        call.audio(manual.SAMPLE)
    release = peer.stall_next_send(event)
    try:
        if blocked != "boundary":
            call.audio(manual.SAMPLE)
        if blocked == "retired":
            call.at(300)
            call.reconnect()
        call.at(345)
        call.vad(False)
        if blocked == "end":
            call.at(410)
            call.run(call.pipeline.worker.queue_frame(frames.EndWorkerFrame()))
        deadline = {"end": 3410, "boundary": 3345}.get(blocked, 3215)
        call.at(deadline - 1)
        early = bool(aborts)
        call.at(deadline + 1)
        retired = list(aborts)
        call.at(4650)
        ended = call.running.done()
        submissions = [sum(any(block) for block in s.chunks) for s in call.sockets]
        if blocked != "end":
            # No premature replay of a timed-out message. A reader swap
            # before the timeout has the existing live carry-over policy.
            call.at(5050)
            call.vad(True)
            start = call.socket.received
            call.at(5190)
            call.audio(manual.SAMPLE)
            call.at(5380)
            call.vad(False)
            call.at(5520)
            call.receive("try the bronze tab", idx=int(blocked == "retired"), bounds=(start, start + 1600))
            call.at(7600)
    finally:
        release.set()
        call.loop.drain()
    call.finish()
    assert not early and retired == aborts == [peer]
    assert [e["wire_event"] for e in call.events("stt_realtime_write_stalled")] == [event]
    assert ended == (blocked == "end")
    if blocked == "end":
        assert submissions == [1]
        assert not call.events("stt_final_missing")
    else:
        assert submissions == [1, int(blocked == "retired")]
        assert [m.generation for m in call.audit.output if type(m) is manual.MISSING] == [1]
        assert len(call.records("final")) == 1
        assert len(call.events("orchestration_turn")) == 1


# Round 5. The worker's stub TTS has no aggregator. Use the real router
# against a scripted provider to populate the same reference as the STT.
def _echo_reference_router(call):
    from tests.unit import test_tts_router_flush_finals as tts

    router = tts.make_router(spoken_text=call.stt._spoken_text)
    provider = tts.FakeProvider()
    router._turn_context_id = "probe"
    router._generations["probe"] = tts._Generation(engine=tts.ENGINE, provider=provider)

    async def discard_output(*args, **kwargs):
        pass

    call.patch.setattr(router, "push_frame", discard_output)
    synthesize = provider.synthesize_stream

    async def sounding(text, *, generation_id):
        # Round 7 (Claude, as the review asked): positive synthetic audio for
        # every submitted piece. The router feeds the echo reference when a
        # piece's own audio arrives, no longer at submission.
        await synthesize(text, generation_id=generation_id)
        await router._dispatch_event(tts.KEY, tts.TTSStreamEvent(
            kind="audio", generation_id=generation_id, audio=b"\x01\x00" * 160,
        ))

    provider.synthesize_stream = sounding
    return router, provider


def _check_router_return(call, first, partial, final, *, echo, continuation=None, bare=False):
    router, provider = _echo_reference_router(call)

    async def deliver():
        # Only mock the sink and the provider. Keep Pipecat's aggregation,
        # transforms and the router's run_tts insertion in the reference.
        await router._handle_text(frames.TextFrame(first))
        tail = await router._text_aggregator.flush()
        if tail and tail.text.strip():
            await router._handle_aggregated_text(router._aggregated_text_frame(tail))

    if continuation is not None:
        # The real 400-character safety flush splits this one long sentence.
        prefix = (
            "For the evening cycle, inspect the copper pipes along the wall, clean the brass fittings "
            "on the upper shelf, check that the covers on the side vents are locked, return the spare "
            "keys to the blue box, close both the front and rear doors, verify that the warning lamp "
            "has gone out, make sure the small display is showing the target temperature and, once it "
            "is safe to use the control panel, "
        )
        first = prefix + first.lower() + continuation
    offset = 26000 if continuation is not None else 0
    try:
        call.run(deliver())
        call.at(130)
        call.bot()
        call.at(offset + 455)
        call.vad(True)
        for t in range(505, 1256, 50):
            call.at(offset + t)
            call.audio(manual.SAMPLE)
            if t == 855 and partial:
                call.at(offset + 860)
                call.receive(partial, partial=True, idx=0, bounds=(0, 12800))
        call.at(offset + 1310)
        call.vad(False)
        call.at(offset + 1400)
        call.receive(final, idx=0, bounds=(0, 25600))
        call.at(offset + 1690)
        call.bot(False)
    finally:
        for task in router.tasks:
            task.cancel()
        call.loop.drain()
    call.at(offset + 3220)
    call.finish()
    sent = [entry for entry in provider.calls if entry[0] == "text"]
    assert sent
    if continuation is not None:
        assert len(sent) == 2
    assert [f.text for f in call.audit.output if type(f) is frames.TranscriptionFrame] == (
        [] if echo else [final]
    )
    assert [e["reason"] for e in call.events("stt_realtime_transcript_dropped") if e["final"]] == (
        ["echo_text"] if echo else []
    )
    assert call.audit.cuts == ([] if echo or bare else [(offset + 1400) * MS])
    if echo:
        assert not call.events("orchestration_turn")
    assert not call.events("stt_final_missing")


@pytest.mark.parametrize("form", ["confirmation", "readback", "grouped", "unpunctuated"])
@pytest.mark.parametrize("changed", [False, True], ids=["return", "correction"])
def test_echo_keeps_the_value_of_a_single_number_with_spoken_pauses(realtime, form, changed):
    from shared.orchestration.identifier_confirmation import confirmation_prompt, spoken_readback

    if form == "confirmation":
        _check_router_return(
            realtime, confirmation_prompt("04716", "id", "en-IN"),
            "zero four seven one six", "04717" if changed else "04716", echo=not changed, bare=True,
        )
    elif form == "readback":
        _check_router_return(
            realtime, "The label is " + spoken_readback("04716") + ".",
            "the label is zero four seven one six", "the label is " + ("04717" if changed else "04716"),
            echo=not changed,
        )
    else:
        pause = "," if form == "grouped" else ""
        _check_router_return(
            realtime, f"The price is one lakh{pause} twenty thousand.",
            "the price is one lakh twenty thousand", "the price is " + ("100000" if changed else "120000"),
            echo=not changed,
        )


@pytest.mark.parametrize("first,tail,partial,final,echo", [
    pytest.param("Set minus ", "seventeen now.", "set minus seventeen now", "set -17 now", True, id="sign"),
    pytest.param("Set minus ", "seventeen now.", "set minus seventeen now", "set 17 now", False, id="opposite"),
    pytest.param("Set minus seventeen now.", None, "set minus seventeen now", "set -17 now", True, id="intact"),
    pytest.param("Set twenty ", "six fans.", "set twenty six fans", "set 26 fans", True, id="units"),
    pytest.param("Set twenty ", "six fans.", "set twenty six fans", "set 20", False, id="tens_only"),
    pytest.param("Set twenty six. Do you want more?", None, "set twenty six", "set 26", True, id="full_stop"),
    pytest.param("Set twenty six. Do you want more?", None, "set twenty six", "set 262", False, id="new_number"),
])
def test_a_length_flush_is_not_a_sentence_break_inside_a_number(realtime, first, tail, partial, final, echo):
    _check_router_return(realtime, first, partial, final, echo=echo, continuation=tail)


@pytest.mark.parametrize("line,answer", [
    pytest.param("Do not end the call.", "end the call", id="prefix"),
    pytest.param("Please do not cancel my booking.", "cancel my booking", id="after_do_not"),
    pytest.param("अभी बंद करना नहीं", "अभी बंद करना", id="postposed"),
    pytest.param("अभी बाहर जाना मना है", "अभी बाहर जाना है", id="prohibited"),
    pytest.param("abhi bahar jaana mana hai", "abhi bahar jaana hai", id="prohibited_roman"),
    pytest.param("I can hardly hear you.", "I can hear you", id="hardly"),
    pytest.param("कॉल बंद मत करना", "कॉल बंद करना", id="protected"),
])
def test_an_opposite_instruction_remains_a_correction_at_either_edge(realtime, line, answer):
    _check_router_return(realtime, line, None, answer, echo=False)


@pytest.mark.parametrize("line,answer", [
    pytest.param("Set –5 degrees here.", "set 5 degrees here", id="joined_minus"),
    pytest.param("Set – 5 degrees here.", "set 5 degrees here", id="spaced_minus"),
    pytest.param("We accept 60+ passengers.", "we accept 60 passengers", id="trailing_plus"),
    pytest.param("Select the A1+ cover.", "select the A1 cover", id="model_suffix"),
    pytest.param("Apply the 10% discount now.", "apply the discount now", id="dropped_amount"),
    pytest.param("Use 22mm guide pins here.", "use guide pins here", id="dropped_measure"),
])
def test_a_numeric_modifier_is_neither_decoration_nor_a_skippable_filler(realtime, line, answer):
    _check_router_return(realtime, line, None, answer, echo=False)


@pytest.mark.parametrize("spelling", ["no.", "no"])
def test_a_number_abbreviation_is_not_the_prohibition_no(realtime, spelling):
    # A full stop after the abbreviation disambiguates the inventory
    # label. Keep the unsignalled negative in the other utterance.
    if spelling == "no.":
        _check_router_return(
            realtime, "Please keep box no. twenty six open.", "please keep box no twenty six open",
            "please keep box 26 open", echo=True,
        )
    else:
        _check_router_return(realtime, "There are no twenty six inch covers.", None,
                       "there are twenty six inch covers", echo=False)


def test_stream_pause_hint_preserves_buffered_words_in_the_echo_reference(native):
    from pipecat.processors.frame_processor import FrameDirection
    from voice_runtime.frames import TTSFlushHintFrame

    router, provider = _echo_reference_router(native)
    try:
        native.run(router._handle_text(frames.TextFrame("Pick the green lever")))
        assert not provider.calls
        native.at(710)
        native.run(router.process_frame(TTSFlushHintFrame(), FrameDirection.DOWNSTREAM))
        assert [p[2].strip() for p in provider.calls if p[0] == "text"] == ["Pick the green lever"]
        assert native.stt._spoken_text.is_echo("pick the green lever")
    finally:
        for task in router.tasks:
            task.cancel()
        native.loop.drain()


@pytest.mark.parametrize("change", [
    "first_before", "first_after", "echo_before", "echo_after", "contact_after",
    "withdraw_return", "last_echo", "old_span", "delivered", "at_report", "cut",
])
def test_a_revision_uses_the_latest_evidence_of_the_unresolved_speech(realtime, change):
    from voice_runtime import closing_lifecycle
    from voice_runtime.stt_recovery import STTFinalMissingRevisedFrame

    call = realtime
    brain = call.pipeline.brain
    goodbye, answer = "Thanks copper group", "sky blue"
    call.patch.setattr(closing_lifecycle, "canned", lambda *_: goodbye)
    call.run(brain._begin_hangup(None))
    call.stt._spoken_text.add(goodbye)
    call.at(102)
    call.bot()
    call.at(180)
    call.vad(True)
    for t in range(235, 386, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    if not change.startswith("first"):
        call.at(397)
        initial = goodbye if change.startswith("echo") else "hello" if change == "contact_after" else answer
        call.receive(initial, partial=True, idx=0, bounds=(0, 6400))
    cut = change == "cut"
    for t in range(408, 1209 if cut else 559, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    end = call.socket.received
    call.at(1300 if cut else 700)
    call.vad(False)

    if change in ("at_report", "cut"):
        call.at(2601 if cut else 2000)
        call.receive(goodbye, idx=0, bounds=(0, end))
    elif change.startswith(("first", "echo", "contact")):
        call.at(1999 if change.endswith("before") else 2001)
        call.receive(answer, partial=True, idx=0, bounds=(0, end))
    else:
        call.at(2010)
        call.receive(goodbye, partial=True, idx=0, bounds=(0, end))
        if change == "old_span":
            call.at(2050)
            call.vad(True)
            call.at(2080)
            call.audio(manual.SAMPLE)
            call.at(2180)
            call.vad(False)
        call.at(2240 if change == "old_span" else 2040)
        call.receive(answer, partial=change != "delivered", idx=0, bounds=(0, end))
        if change == "last_echo":
            call.at(2060)
            call.receive(goodbye, partial=True, idx=0, bounds=(0, end))
    call.at(2830 if cut else 2610)
    call.bot(False)
    call.at(4860)
    committed = call.running.done() and brain._closing
    call.finish()

    evidence = [(type(f), f.generation) for f in call.audit.output
                if type(f) in (manual.MISSING, STTFinalMissingRevisedFrame)]
    assert evidence[0] == (manual.MISSING, 1)
    assert evidence.count((manual.MISSING, 1)) == 1
    if not change.endswith("before"):
        assert (STTFinalMissingRevisedFrame, 1) in evidence
    should_close = change in ("last_echo", "at_report", "old_span")
    expected = [] if should_close or change == "delivered" else [
        "resume_interrupted_reply" if cut else "ask_repeat"
    ]
    assert len(call.records("final")) == int(change == "delivered")
    assert [e["action"] for e in call.events("stt_repeat_requested")] == expected
    assert committed == should_close
    assert bool(call.events("closing_cancelled")) != should_close


@pytest.mark.parametrize("contact", ["alone", "other_first", "other_last", "late", "swap"])
def test_a_second_contact_only_utterance_cannot_retract_a_different_answer(assembled, contact):
    from voice_runtime import closing_lifecycle

    call = assembled
    goodbye = "Thanks copper group"
    call.patch.setattr(closing_lifecycle, "canned", lambda *_: goodbye)
    call.run(call.pipeline.brain._begin_hangup(None))
    call.stt._spoken_text.add(goodbye)
    call.at(102)
    call.bot()
    call.at(180)
    call.vad(True)
    for t in range(235, 536, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    if contact != "alone":
        call.at(556)
        call.receive("hello" if contact == "other_first" else "sky blue", partial=True, idx=0, bounds=(0, 11200))
        call.at(570)
        call.receive("", idx=0, bounds=(0, 11200))
    if contact == "swap":
        call.at(610)
        call.reconnect()
    start = call.socket.received
    for t in range(635, 986, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    end = call.socket.received
    if contact == "late":
        call.at(1060)
        call.vad(False)
    call.at(2390 if contact == "late" else 993)
    call.receive("sky blue" if contact == "other_first" else "hello", partial=True,
                 idx=0 if contact in ("swap", "alone") else 1, bounds=(start, end))
    if contact != "late":
        call.at(1060)
        call.vad(False)
    call.at(2670)
    call.bot(False)
    call.at(4800)
    committed = call.running.done() and call.pipeline.brain._closing
    call.finish()
    assert len(call.records("interim")) == (1 if contact == "alone" else 2)
    assert not call.audit.cuts and not call.records("final")
    assert [r["action"] for r in call.events("stt_repeat_requested")] == (
        [] if contact == "alone" else ["ask_repeat"]
    )
    assert committed == (contact == "alone")


@pytest.mark.parametrize("settled", ["normal", "cancel", "new_speech", "shutdown", "shutdown_callback"])
def test_a_waited_reply_callback_cannot_spend_a_stale_recovery(realtime, settled):
    call = realtime
    brain = call.pipeline.brain
    done = asyncio.Event()

    async def tokens(*args, **kwargs):
        yield "A pear tree stands behind this wall. "
        await done.wait()

    call.patch.setattr(brain._llm, "stream", tokens)
    call.at(1100)
    call.vad(True)
    call.at(1240)
    call.audio(manual.SAMPLE)
    call.at(1365)
    call.vad(False)
    call.at(1450)
    call.receive("find the lower ledge", idx=0, bounds=(0, 1600))
    call.at(2530)
    call.bot()
    call.at(3000)
    call.vad(True)
    start = call.socket.received
    for t in range(3050, 3251, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    call.at(3265)
    call.receive("use violet", partial=True, idx=1, bounds=(start, start + 8000))
    call.at(3310)
    call.vad(False)
    call.at(4700)
    task = brain._generation
    waiting = brain._pending_missing_stt_generation
    call.bot(False)
    early = len(call.events("stt_repeat_requested"))
    call.at(4701)
    if settled == "shutdown":
        brain.begin_shutdown()
        call.run(brain._cancel_generation("shutdown"))
    elif settled == "shutdown_callback":
        task.add_done_callback(lambda _: brain.begin_shutdown())
    elif settled == "cancel":
        task.cancel()
    elif settled == "new_speech":
        call.vad(True)
        call.at(4705)
        call.audio(manual.SAMPLE)
    done.set()
    call.loop.drain()
    if settled == "new_speech":
        start = call.socket.received - len(manual.SAMPLE)
        call.at(4800)
        call.vad(False)
        call.at(4870)
        call.receive("set the pattern", idx=2, bounds=(start, start + len(manual.SAMPLE)))
    call.at(8850)
    call.finish()
    assert waiting == 2 and not early
    assert task.done()
    assert [f.generation for f in call.audit.output if type(f) is manual.MISSING] == [2]
    assert [e["action"] for e in call.events("stt_repeat_requested")] == (
        ["ask_repeat"] if settled in ("normal", "cancel") else []
    )


@pytest.mark.parametrize("local_start", [420, 480], ids=["before_bot", "under_bot"])
@pytest.mark.parametrize("end_ms,sound", [
    (300, False), (301, False), (320, False), (350, False), (350, True),
])
def test_zeros_under_the_bot_cannot_move_earlier_speech_under_playback(assembled, local_start, end_ms, sound):
    call = assembled
    words = "brass hinge"
    for t in range(160, 411, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    if local_start < 450:
        call.at(local_start)
        call.vad(True)
    call.at(430)
    call.stt._spoken_text.add(words)  # recorded after the last caller sample
    call.at(450)
    call.bot()
    if local_start > 450:
        call.at(local_start)
        call.vad(True)
    call.at(530)
    call.audio(manual.SAMPLE if sound else bytes(len(manual.SAMPLE)))
    call.at(670)
    call.vad(False)
    call.at(750)
    call.receive(words, idx=0, bounds=(0, end_ms * 32))
    call.at(810)
    call.bot(False)
    call.at(2750)
    call.finish()
    assert [f.text for f in call.audit.output if type(f) is frames.TranscriptionFrame] == (
        [] if sound else [words]
    )
    assert len(call.events("orchestration_turn")) == int(not sound)
    assert not call.events("stt_final_missing")


@pytest.mark.parametrize("order", ["only_silence", "first_silent", "last_silent", "open", "none"])
def test_a_silent_local_edge_cannot_hide_a_different_debt_from_provider_only_admission(assembled, order):
    call = assembled
    zero = bytes(len(manual.SAMPLE))
    if order != "none":
        call.at(110)
        call.vad(True)
        call.at(160)
        call.audio(zero if order in ("first_silent", "only_silence") else manual.SAMPLE)
        call.at(210)
        call.vad(False)
    if order not in ("only_silence", "open"):
        call.at(255)
        call.vad(True)
        call.at(305)
        call.audio(zero if order == "last_silent" else manual.SAMPLE)
        call.at(345)
        call.vad(False)
    start = call.socket.received
    call.at(370)
    call.audio(manual.SAMPLE)
    call.at(380)
    call.provider(True, idx=1)
    for t in range(420, 1371, 50):
        call.at(t)
        call.audio(zero)
    call.at(1380)
    call.provider(False, idx=1, at_byte=start + 1600)
    if order == "open":
        call.at(1390)
        call.vad(True)
    call.at(1400)
    call.receive("paint a green circle", idx=1, bounds=(start, start + 1600))
    if order == "open":
        call.at(1410)
        call.vad(False)
    if order != "only_silence":
        primary = 1250 * 32 if order == "first_silent" else 0
        call.at(1450)
        call.receive("use a square", idx=0, bounds=(primary, primary + 1600))
    call.at(3700)
    call.finish()
    assert [f.result["utterance_idx"] for f in call.audit.output if type(f) is frames.TranscriptionFrame] == [
        int(order == "only_silence")
    ]
    assert len(call.events("orchestration_turn")) == 1
    assert not call.events("stt_final_missing")


@pytest.mark.parametrize("second", ["none", "empty", "zeros", "spoken"])
@pytest.mark.parametrize("arrived", ["before_report", "parked"])
def test_only_an_audible_successor_supersedes_a_lost_answer(assembled, arrived, second):
    call = assembled
    call.stt._spoken_text.add("turn the silver lever")
    call.at(120)
    call.bot()
    call.at(175)
    call.vad(True)
    for t in range(230, 431, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    call.at(450)
    call.receive("use pink", partial=True, idx=0, bounds=(0, 8000))
    call.at(470)
    call.vad(False)
    if second != "none":
        t = 1000 if arrived == "before_report" else 1950
        call.at(t)
        call.vad(True)
        start = call.socket.received
        if second != "empty":
            call.at(t + 50)
            call.audio(manual.SAMPLE if second == "spoken" else bytes(len(manual.SAMPLE)))
        call.at(t + 110)
        call.vad(False)
        if second == "spoken":
            call.at(t + 145)
            call.receive("use another style", idx=1, bounds=(start, start + 1600))
    call.at(2150)
    call.bot(False)
    call.at(4510)
    call.finish()
    assert len(call.records("final")) == int(second == "spoken")
    assert [r["action"] for r in call.events("stt_repeat_requested")] == (
        [] if second == "spoken" else ["ask_repeat"]
    )


@pytest.mark.parametrize("edge_ms", [350, 370, 371])
@pytest.mark.parametrize("reported", ["before_local", "after_local", "no_playback"])
def test_bot_start_after_the_native_lead_does_not_change_the_words_it_covered(
    assembled, reported, edge_ms,
):
    call = assembled
    call.at(115)
    call.audio(manual.SAMPLE * 2)
    call.at(120)
    call.provider(True)
    for t in range(165, 666, 50):
        call.at(t)
        call.audio(manual.SAMPLE if t <= 365 else bytes(len(manual.SAMPLE)))
    # A short endpoint window. The local pre-roll starts at 250 ms
    # on the wire. Both the lead and its returned words end inside it.
    call.at(688)
    if reported != "after_local":
        call.provider(False, at_byte=350 * 32)
    call.at(700)
    call.vad(True)
    if reported == "after_local":
        call.at(709)
        call.provider(False, at_byte=350 * 32)
    if reported != "no_playback":
        call.at(715)
        call.bot()
    for t in (750, 800, 850):
        call.at(t)
        call.audio(manual.SAMPLE)
    call.at(900)
    call.vad(False)
    call.at(970)
    call.receive("release the catch", idx=0, bounds=(0, edge_ms * 32))
    if reported != "no_playback":
        call.at(1200)
        call.bot(False)
    call.at(3430)
    call.finish()
    assert len(call.records("final")) == len(call.events("orchestration_turn")) == 1
    assert not call.events("stt_final_missing")
    assert not call.events("stt_repeat_requested")


@pytest.mark.parametrize("end_ms", [100, 350])
def test_a_lead_disproved_before_the_onset_cannot_spend_the_onsets_recovery(assembled, end_ms):
    call = assembled
    call.at(115)
    call.audio(manual.SAMPLE * 2)
    call.at(120)
    call.provider(True)
    for t in range(165, 666, 50):
        call.at(t)
        call.audio(manual.SAMPLE if t <= 365 else bytes(len(manual.SAMPLE)))
    call.at(688)
    call.provider(False, at_byte=350 * 32)
    call.at(700)
    call.vad(True)
    for t in (750, 800, 850):
        call.at(t)
        call.audio(manual.SAMPLE)
    call.at(875)
    call.receive("lower the box", idx=0, bounds=(0, end_ms * 32))
    call.at(900)
    call.vad(False)
    call.at(3430)
    call.finish()
    span, = call.stt._spans
    assert span.start_pos == 250 * 32
    if end_ms == 350:
        assert len(call.records("final")) == 1 and not call.events("stt_final_missing")
    else:
        assert not call.records("final")
        assert [f.generation for f in call.audit.output if type(f) is manual.MISSING] == [1]


@pytest.mark.parametrize("swap", [False, True], ids=["same", "new_socket"])
@pytest.mark.parametrize("receipt", ["before_stop", "after_stop", "smaller", "covered"])
def test_the_second_partial_can_establish_a_debt_after_local_stop(assembled, swap, receipt):
    call = assembled
    echo = "rotate the copper dial"
    call.stt._spoken_text.add(echo)
    call.at(110)
    call.bot()
    call.at(155)
    call.vad(True)
    for t in range(205, 706, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    call.at(720)
    call.receive("try sapphire", partial=True, idx=0, bounds=(0, 17600))
    call.at(740)
    call.receive("", idx=0, bounds=(0, 17600))
    for t in range(755, 906, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    call.at(926)
    call.receive(echo, idx=1, bounds=(17600, 24000))
    if swap:
        call.at(950)
        call.reconnect()
    start = call.socket.received
    for t in range(976, 1477, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    index = 0 if swap else 2
    bounds = (start, start + (14400 if receipt == "smaller" else 17600))
    if receipt != "before_stop":
        call.at(1500)
        call.vad(False)
    call.at(1499 if receipt == "before_stop" else 1501)
    call.receive("use the green lever", partial=True, idx=index, bounds=bounds)
    if receipt == "before_stop":
        call.at(1500)
        call.vad(False)
    call.at(1590)
    call.receive(echo if receipt == "covered" else "", idx=index, bounds=(start, start + 17600))
    call.at(1600)
    call.bot(False)
    call.at(3890)
    call.finish()
    owed = receipt in ("before_stop", "after_stop")
    assert len(call.records("interim")) == 2 and not call.records("final")
    assert len(call.events("barge_in")) == 1
    assert [f.generation for f in call.audit.output if type(f) is manual.MISSING] == ([1] if owed else [])
    assert [e["action"] for e in call.events("stt_repeat_requested")] == (["ask_repeat"] if owed else [])


@pytest.mark.parametrize("old_ms", [750, 800, 850])
@pytest.mark.parametrize("transfer", ["drained", "replayed", "not_heard_twice"])
def test_replayed_in_flight_pcm_is_one_interval_of_unanswered_speech(assembled, old_ms, transfer):
    call = assembled
    first = "orange gate"
    call.stt._spoken_text.add(first)
    call.at(110)
    call.bot()
    call.at(150)
    call.vad(True)
    for t in range(200, 351, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    call.at(370)
    call.receive(first, idx=0, bounds=(0, 6400))
    for t in range(400, 301 + old_ms, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    old = call.socket
    release = None if transfer == "drained" else old.stall_next_send("audio_input")
    last_packet = bytes([23]) * len(manual.SAMPLE)
    try:
        call.at(350 + old_ms)
        call.audio(last_packet)
        call.at(360 + old_ms)
        end = old.received - (len(last_packet) if transfer == "not_heard_twice" else 0)
        call.receive("use the purple pipe", partial=True, idx=1, bounds=(6400, end))
        call.at(387 + old_ms)
        call.reconnect()
    finally:
        if release:
            release.set()
            call.loop.drain()
    for t in range(400 + old_ms, 551 + old_ms, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    call.at(562 + old_ms)
    bounds = (0, call.socket.received)
    call.receive("purple pipe", partial=True, idx=0, bounds=bounds)
    call.at(590 + old_ms)
    call.vad(False)
    call.at(660 + old_ms)
    call.receive("", idx=0, bounds=bounds)
    call.at(710 + old_ms)
    call.bot(False)
    call.at(3999)
    call.finish()
    assert old.chunks[-1] == last_packet
    assert call.socket.chunks.count(last_packet) == int(transfer != "drained")
    # The strict 1 s threshold applies to distinct audio on the line.
    assert len(call.records("interim")) == 2
    assert len(call.events("stt_final_missing")) == int(old_ms + 200 > 1000)
    assert len(call.events("stt_repeat_requested")) == int(old_ms + 200 > 1000)


@pytest.mark.parametrize("pad_packet", [0, 1, 2])
@pytest.mark.parametrize("settlement", ["drain", "swap", "fail_once"])
def test_native_padding_after_held_trimming_preserves_the_next_speech(native, pad_packet, settlement):
    # Hold 6100 ms. The oldest 100 ms of span one fall off the 6 s bound.
    # Only the unsent, open span belongs on a replacement connection.
    call = native
    old = call.socket
    old.state = manual.State.CLOSING
    first, second, tail = [bytes([i]) * len(manual.SAMPLE) for i in (11, 17, 23)]
    call.at(150)
    call.vad(True)
    call.at(260)
    call.audio(first * 5)
    call.at(410)
    call.vad(False)
    call.at(630)
    call.vad(True)
    call.at(720)
    call.audio(second * 117)
    assert len(call.stt._held_audio) == 6000 * 32
    old.state = manual.State.OPEN
    pause_at = 3 + pad_packet
    release = None
    if settlement == "fail_once":
        old.fail_once("audio_input", after=pause_at)
    else:
        release = old.stall_next_send("audio_input", after=pause_at)
    try:
        call.at(810)
        call.audio(tail)
        if settlement == "swap":
            call.at(850)
            call.reconnect()
    finally:
        if release:
            release.set()
            call.loop.drain()
    call.at(970)
    call.vad(False)
    if settlement == "swap":
        assert old.chunks == [first] * 3 + SILENCE[:pad_packet + 1]
        prefix = []
    else:
        prefix = [first] * 3 + SILENCE
    assert call.socket.chunks == prefix + [second] * 117 + [tail] + SILENCE
    assert call.socket.received == call.stt._handed_bytes == call.stt._audio_position_bytes
    span = call.stt._spans[-1]
    assert span.start_pos == sum(map(len, prefix))
    assert span.end_pos == span.start_pos + 5900 * 32
    assert call.stt._last_span_end_pos == call.socket.received
    assert not call.stt._ends


@pytest.mark.parametrize("delayed", [False, True], ids=["normal", "waiting_observer"])
def test_a_revision_cannot_be_overtaken_by_its_own_stale_report(realtime, delayed):
    from voice_runtime import closing_lifecycle

    call = realtime
    brain = call.pipeline.brain
    goodbye = "Thanks copper group"
    call.patch.setattr(closing_lifecycle, "canned", lambda *_: goodbye)
    call.run(brain._begin_hangup(None))
    call.stt._spoken_text.add(goodbye)
    call.at(102)
    call.bot()
    call.at(180)
    call.vad(True)
    for t in range(235, 386, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    call.at(397)
    call.receive("sky blue", partial=True, idx=0, bounds=(0, 6400))
    for t in range(408, 559, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    call.at(700)
    call.vad(False)
    observer = call.stt._setup.observer
    real_push = observer.on_push_frame
    release = asyncio.Event()

    async def push(data):
        if delayed and data.source is call.stt and type(data.frame) is manual.MISSING:
            await release.wait()
        await real_push(data)

    call.patch.setattr(observer, "on_push_frame", push)
    try:
        call.at(2050)
        call.receive(goodbye, idx=0, bounds=(0, 12800))
        call.at(2090)
    finally:
        release.set()
        call.loop.drain()
    call.at(2610)
    call.bot(False)
    call.at(4800)
    committed = call.running.done() and brain._closing
    call.finish()
    assert [f.generation for f in call.audit.output if type(f) is manual.MISSING] == [1]
    assert [e["reason"] for e in call.events("stt_realtime_transcript_dropped")] == ["echo_text"]
    assert not call.events("stt_repeat_requested")
    assert committed


# Round 6. The partial and final have the same utterance index on one socket.
# These use the actual TTS router's reference, including punctuation and
# aggregation. Pair a changed value with the return it could be mistaken for.
@pytest.mark.parametrize("line,partial,final,echo", [
    pytest.param("Pick one, two or three boxes.", "pick one", "pick 1", True, id="choice_one"),
    pytest.param("Pick one, two or three boxes.", "pick one", "pick 12", False, id="not_twelve"),
    pytest.param("Choose two thousand, three thousand or eight thousand credits.",
                 "choose two thousand", "choose 2000", True, id="first_amount"),
    pytest.param("Choose two thousand, three thousand or eight thousand credits.",
                 "choose two thousand three thousand", "choose 5000", False, id="not_the_sum"),
    pytest.param("Your code is zero, three, two, eight.", "your code is zero three two eight",
                 "your code is 0 3 2 8", True, id="digits"),
    pytest.param("Your code is zero, three, two, eight.", "your code is zero three two eight",
                 "your code is 032", False, id="shorter_code"),
    pytest.param("The price is one hundred, and twelve rupees.", "the price is one hundred and twelve rupees",
                 "the price is 112 rupees", True, id="and_after_pause"),
    pytest.param("The price is one hundred, and twelve rupees.", "the price is one hundred and twelve rupees",
                 "the price is 100", False, id="not_the_hundreds_alone"),
    pytest.param("The price is one hundred and twelve rupees.", "the price is one hundred and twelve rupees",
                 "the price is 112 rupees", True, id="no_pause"),
    pytest.param("The price is two lakh, five thousand, and sixty rupees.",
                 "the price is two lakh five thousand and sixty rupees", "the price is 205060 rupees",
                 True, id="last_group"),
    pytest.param("The price is two lakh, five thousand, six hundred rupees.",
                 "the price is two lakh five thousand six hundred rupees", "the price is 205600 rupees",
                 True, id="descending_scales"),
])
def test_pauses_preserve_the_values_in_an_offer_or_a_readback(realtime, line, partial, final, echo):
    _check_router_return(realtime, line, partial, final, echo=echo)


@pytest.mark.parametrize("line,answer", [
    pytest.param("Use the 60+ package.", "use the 60 package", id="attached_plus"),
    pytest.param("Use the 60 + package.", "use the 60 package", id="separate_plus"),
    pytest.param("Check if the rate is 10%.", "check if the rate is 10", id="attached_percent"),
    pytest.param("Check if the rate is 10 %.", "check if the rate is 10", id="separate_percent"),
    pytest.param("Fit the 40mm ring.", "fit the 40 ring", id="attached_unit"),
    pytest.param("Fit the 40 mm ring.", "fit the 40 ring", id="separate_unit"),
    pytest.param("Set ‐5 degrees.", "set 5 degrees", id="attached_hyphen"),
    pytest.param("Set ‐ 5 degrees.", "set 5 degrees", id="separate_hyphen"),
])
def test_spacing_does_not_erase_a_numeric_correction(realtime, line, answer):
    _check_router_return(realtime, line, None, answer, echo=False)


@pytest.mark.parametrize("line,answer,echo", [
    pytest.param("Do not cancel the transfer.", "cancel the transfer", False, id="direct"),
    pytest.param("Do not ever cancel the transfer.", "cancel the transfer", False, id="intensified"),
    pytest.param("Never ever share the code.", "share the code", False, id="emphatic"),
    pytest.param("abhi gate kholna mana hai", "abhi gate kholna", False, id="prohibition"),
    pytest.param("abhi gate kholna bilkul mana hai", "abhi gate kholna", False, id="emphasis_after"),
    pytest.param("We seldom offer free delivery.", "we offer free delivery", False, id="seldom"),
    pytest.param("We rarely offer free delivery.", "we offer free delivery", False, id="rarely"),
    # These returns end on the affirmative clause. The qualifier contrasts
    # a different object or describes how to act. It does not invert the verb.
    pytest.param("Use the blue box, not the red one.", "use the blue box", True, id="contrast_pause"),
    pytest.param("Use the blue box not the red one.", "use the blue box", True, id="contrast"),
    pytest.param("Call me back without delay.", "call me back", True, id="manner"),
    pytest.param("Use the blue box not the red one.", "use the blue box not the red one", True, id="all"),
])
def test_only_a_change_in_polarity_breaks_a_return_at_a_negative(realtime, line, answer, echo):
    _check_router_return(realtime, line, answer if echo else None, answer, echo=echo)


# A second local worker runs the streaming TTS router, its real Pipecat
# input/processing tasks, context manager and Sarvam TTS codec. Only the
# provider's socket, configure and connect are replaced. Sample values
# distinguish the two response pieces without rendering or recording audio.
class _SynthesisSocket:
    def __init__(self):
        from shared.providers.tts.sarvam_ws import State

        self.state = State.OPEN
        self.writes = []
        self.block = None

    async def send(self, raw):
        import json

        msg = json.loads(raw)
        self.writes.append((msg["type"], msg.get("data", {}).get("text")))
        if self.block is not None:
            await self.block.wait()

    async def close(self):
        from shared.providers.tts.sarvam_ws import State

        self.state = State.CLOSED


class _SynthesisOutput(Wire):
    def __init__(self):
        super().__init__()
        self.received = []

    async def process_frame(self, frame, direction):
        self.received.append(frame)
        # Round 9 (Claude): this sink stands for the output. The reference
        # entry a text's first sound carries is published when the output
        # writes it (filler_transport); here, on receipt.
        played = getattr(frame, "echo_played", None)
        if played is not None:
            played()
        await super().process_frame(frame, direction)


class _StreamingReply:
    def __init__(self, call, pause_ms=350):
        from shared.providers.tts.sarvam_ws import SarvamWebSocketTTSProvider, State
        from tests.unit import test_tts_router_flush_finals as tts
        from voice_runtime.tts_router import StreamingTTSRouter

        self.call = call
        self.socket = _SynthesisSocket()
        self.provider = SarvamWebSocketTTSProvider(tts.FakeProvider().settings)
        self.provider._ws = self.socket
        self.provider._warm_spare = False

        async def connected():
            assert self.provider._ws is self.socket and self.socket.state is State.OPEN

        async def configure(settings):
            self.provider._settings = settings

        call.patch.setattr(self.provider, "connect", connected)
        call.patch.setattr(self.provider, "configure", configure)
        call.patch.setattr(self.provider, "_schedule_reconnect", lambda: None)
        self.router = StreamingTTSRouter(
            tts_config={"provider": "sarvam", "model": "bulbul:v3", "voice": "shubh",
                        "settings": {}, "api_key_reference": "offline", "language_map": {}, "fallback": None},
            language="en-IN", pause_ms=pause_ms, sample_rate=RATE,
            provider_factory=lambda _: self.provider, spoken_text=call.stt._spoken_text,
        )
        self.sink = _SynthesisOutput()

    def __enter__(self):
        from pipecat.pipeline.worker import PipelineWorker

        self.worker = PipelineWorker(
            Pipeline([Wire(), self.router, self.sink]),
            params=PipelineParams(audio_in_sample_rate=RATE, audio_out_sample_rate=RATE),
            enable_rtvi=False, idle_timeout_secs=None,
        )

        async def start():
            runner = WorkerRunner(name="scripted-synthesis", handle_sigint=False)
            await runner.add_workers(self.worker)
            return asyncio.create_task(runner.run())

        self.running = self.call.run(start())
        self.call.at(200)
        return self

    def __exit__(self, *exc):
        if self.socket.block is not None:
            self.socket.block.set()
            self.call.loop.drain()
        if not self.running.done():
            self.put(frames.EndWorkerFrame(reason="complete"))
        self.call.loop.drain()
        assert self.running.done()
        self.running.result()

    def put(self, frame):
        self.call.run(self.worker.queue_frame(frame))

    def audio(self, sample):
        import base64

        packet = base64.b64encode(bytes([sample, 0]) * 480).decode("ascii")
        self.call.run(self.provider._handle_message({"type": "audio", "data": {"audio": packet}}))

    def final(self):
        self.call.run(self.provider._handle_message({"type": "event", "data": {"event_type": "final"}}))

    @property
    def sent(self):
        return [text.strip() for kind, text in self.socket.writes if kind == "text"]

    @property
    def output(self):
        return [f.audio[0] for f in self.sink.received if type(f) is frames.TTSAudioRawFrame]


@pytest.mark.parametrize("pause_ms", [0, 350])
@pytest.mark.parametrize("arrives", ["before_text", "after_text", "after_end", "before_audio"])
def test_the_final_of_a_pause_flush_only_accounts_for_its_own_audio(native, pause_ms, arrives):
    from voice_runtime.frames import TTSFlushHintFrame

    call = native
    with _StreamingReply(call, pause_ms) as tts:
        tts.put(frames.LLMFullResponseStartFrame())
        tts.put(frames.TextFrame("Move the green latch "))
        call.at(900)
        tts.put(TTSFlushHintFrame())
        call.at(960)
        if arrives != "before_audio":
            tts.audio(101)
        if arrives == "before_text":
            tts.final()
        call.at(1080)
        tts.put(frames.TextFrame("away from the door."))
        if arrives == "after_text":
            call.at(1760)
            tts.put(TTSFlushHintFrame())
            tts.final()
        tts.put(frames.LLMFullResponseEndFrame())
        if arrives == "before_audio":
            tts.audio(101)
        if arrives in ("after_end", "before_audio"):
            tts.final()
        # Both flushes complete in wire order. Only the overlap between
        # synthesis and the next LLM frames changes.
        call.at(1920)
        tts.audio(102)
        tts.final()
        call.at(2010)
        assert tts.sent == ["Move the green latch", "away from the door."]
        assert tts.output == [101, 102]
        assert sum(type(f) is frames.TTSStoppedFrame for f in tts.sink.received) == 1
        assert not tts.router._generations and not tts.router._mid_turn_flush


@pytest.mark.parametrize("pause_ms", [0, 350])
@pytest.mark.parametrize("phase", ["before", "writing", "played", "pending"])
def test_an_empty_hint_and_a_cut_leave_no_late_synthesis(native, pause_ms, phase):
    from voice_runtime.frames import TTSFlushHintFrame

    call = native
    with _StreamingReply(call, pause_ms) as tts:
        tts.put(frames.LLMFullResponseStartFrame())
        tts.put(TTSFlushHintFrame())
        assert tts.socket.writes == []
        tts.put(frames.TextFrame("Lift the wooden handle "))
        if phase == "writing":
            tts.socket.block = asyncio.Event()
        call.at(880)
        if phase != "before":
            tts.put(TTSFlushHintFrame())
            assert tts.sent == ["Lift the wooden handle"]
            if phase == "writing":
                assert tts.router._mid_turn_flush
            else:
                tts.audio(101)
        if phase == "pending":
            tts.put(frames.TextFrame("at the rear."))
            call.at(1570)
            tts.put(TTSFlushHintFrame())
        tts.put(frames.InterruptionFrame())
        if tts.socket.block is not None:
            tts.socket.block.set()
            call.loop.drain()
        tts.audio(102)
        tts.final()
        assert not tts.router._mid_turn_flush and not tts.router._generations
        assert tts.output == ([101] if phase in ("played", "pending") else [])
        assert not any(type(f) is frames.TTSStoppedFrame for f in tts.sink.received)


@pytest.mark.parametrize("phase", ["buffered", "queued", "cancelled", "sounded"])
def test_a_queued_but_unsent_sentence_cannot_be_a_return_on_the_line(realtime, phase):
    from voice_runtime.frames import TTSFlushHintFrame

    call = realtime
    first, second = "Please pick a delivery point.", "Move it outside"
    with _StreamingReply(call) as tts:
        call.at(220)
        tts.put(frames.LLMFullResponseStartFrame())
        call.at(240)
        tts.put(frames.TextFrame(first + " "))
        call.at(850)
        tts.put(TTSFlushHintFrame())
        call.at(940)
        tts.audio(101)
        call.at(950)
        call.bot()
        if phase == "sounded":
            call.at(990)
            tts.final()
        call.at(1110)
        tts.put(frames.TextFrame(second + " "))
        if phase != "buffered":
            call.at(1730)
            tts.put(TTSFlushHintFrame())
        if phase == "sounded":
            call.at(1780)
            tts.audio(102)
        call.at(1800)
        call.vad(True)
        for t in range(1850, 2201, 50):
            call.at(t)
            call.audio(manual.SAMPLE)
        if phase == "cancelled":
            call.at(2230)
            tts.put(frames.InterruptionFrame())
        call.at(2300)
        call.vad(False)
        call.at(2390)
        call.receive(second, idx=0, bounds=(0, 12800))
        call.at(2610)
        call.bot(False)
        if phase != "cancelled":
            tts.put(frames.InterruptionFrame())
        call.at(4300)
    call.finish()
    echo = phase == "sounded"
    assert tts.sent == ([first, second] if echo else [first])
    assert tts.output == ([101, 102] if echo else [101])
    assert len(call.records("final")) == len(call.events("orchestration_turn")) == int(not echo)
    assert call.audit.cuts == ([] if echo else [2390 * MS])


@pytest.mark.parametrize("case,delay,echo", [
    pytest.param("quantity", 3000, True, id="joined_at_limit"),
    pytest.param("quantity", 3001, True, id="joined_after_limit"),
    pytest.param("shorter", 3001, False, id="not_a_smaller_quantity"),
    pytest.param("sign", 3000, True, id="sign_at_limit"),
    pytest.param("sign", 3001, True, id="sign_after_limit"),
    pytest.param("opposite", 3001, False, id="not_the_opposite"),
    pytest.param("other_turn", 1200, True, id="new_reply"),
    pytest.param("other_turn", 3001, True, id="new_reply_later"),
    pytest.param("punctuated", 1200, True, id="explicit_stop"),
    pytest.param("abbreviation", 1200, True, id="abbreviation_across_chunks"),
])
def test_numbers_follow_the_reply_context_across_a_stream_pause(realtime, case, delay, echo):
    from voice_runtime.frames import TTSFlushHintFrame

    call = realtime
    different = case in ("other_turn", "punctuated")
    if different:
        first = "Choose option one" + ("." if case == "punctuated" else "")
        second, partial, final = "Two pumps are available.", "two pumps are available", "2 pumps are available"
    elif case == "abbreviation":
        first, second = "Please keep box no. ", "twenty six open."
        partial, final = "please keep box no twenty six open", "please keep box 26 open"
    elif case in ("quantity", "shorter"):
        first, second = "For the evening cycle please set twenty ", "six fans."
        partial, final = "set twenty six fans", "set 20" if case == "shorter" else "set 26 fans"
    else:
        first, second = "For the evening cycle set the temperature to minus ", "seventeen degrees."
        partial, final = "minus seventeen degrees", "17 degrees" if case == "opposite" else "-17 degrees"
    with _StreamingReply(call) as tts:
        call.at(220)
        tts.put(frames.LLMFullResponseStartFrame())
        call.at(240)
        tts.put(frames.TextFrame(first))
        call.at(900)
        tts.put(frames.LLMFullResponseEndFrame() if different else TTSFlushHintFrame())
        call.at(970)
        tts.audio(101)
        call.at(980)
        call.bot()
        call.at(1050)
        tts.final()
        at = 900 + delay
        if different:
            # Two distinct replies can play within one echo-tail window.
            call.at(at - 250)
            call.bot(False)
            call.at(at - 100)
            tts.put(frames.LLMFullResponseStartFrame())
        call.at(at)
        tts.put(frames.TextFrame(second))
        tts.put(frames.LLMFullResponseEndFrame())
        call.at(at + 50)
        tts.audio(102)
        if different:
            call.at(at + 60)
            call.bot()
        call.at(at + 150)
        call.vad(True)
        for t in range(200, 851, 50):
            call.at(at + t)
            call.audio(manual.SAMPLE)
            if t == 550:
                call.at(at + 570)
                call.receive(partial, partial=True, idx=0, bounds=(0, 12800))
        call.at(at + 920)
        call.vad(False)
        call.at(at + 980)
        call.receive(final, idx=0, bounds=(0, 22400))
        call.at(at + 1010)
        tts.final()
        call.at(at + 1160)
        call.bot(False)
        call.at(at + 2400)
    call.finish()
    assert tts.sent == [first.strip(), second.strip()]
    assert tts.output == [101, 102]
    assert sum(type(f) is frames.TTSStoppedFrame for f in tts.sink.received) == 1 + int(different)
    assert [f.text for f in call.audit.output if type(f) is frames.TranscriptionFrame] == ([] if echo else [final])
    assert call.audit.cuts == ([] if echo else [(at + 980) * MS])
    assert len(call.events("orchestration_turn")) == int(not echo)


@pytest.mark.parametrize("recorded", ["already", "in_silence", "after"])
@pytest.mark.parametrize("end_ms", [400, 401, 550])
def test_trailing_zeros_cannot_make_future_text_a_return(assembled, recorded, end_ms):
    call = assembled
    line = "turn the blue latch"
    call.at(101)
    call.stt._spoken_text.add(line if recorded == "already" else "move the red chair")
    call.at(120)
    call.bot()
    call.at(230)
    call.vad(True)
    for t in range(280, 631, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    if recorded == "in_silence":
        call.at(648)
        call.stt._spoken_text.add(line)
    for t in (680, 730, 780):
        call.at(t)
        call.audio(bytes(len(manual.SAMPLE)))
    if recorded == "after":
        call.at(808)
        call.stt._spoken_text.add(line)
    assert call.socket.received == 550 * 32
    call.at(840)
    call.vad(False)
    call.at(960)
    call.receive(line, idx=0, bounds=(0, end_ms * 32))
    call.at(1050)
    call.bot(False)
    call.at(2780)
    call.finish()
    echo = recorded == "already"
    assert [e["reason"] for e in call.events("stt_realtime_transcript_dropped")] == (["echo_text"] if echo else [])
    assert len(call.records("final")) == len(call.events("orchestration_turn")) == int(not echo)
    assert call.audit.cuts == ([] if echo else [960 * MS])


def _unresolved_during_audio(call, *, heard=False, hangup=False):
    """400 ms of new audio. Local stop at 700, report due at 2000."""
    from voice_runtime import closing_lifecycle

    line = "Thanks copper group"
    if hangup:
        call.patch.setattr(closing_lifecycle, "canned", lambda *_: line)
        call.run(call.pipeline.brain._begin_hangup(None))
    call.stt._spoken_text.add(line)
    call.at(102)
    call.bot()
    call.at(180)
    call.vad(True)
    for t in range(235, 386, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    if heard:
        call.at(397)
        call.receive("violet hinge", partial=True, idx=0, bounds=(0, 6400))
    for t in range(408, 559, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    call.at(700)
    call.vad(False)
    return line


@pytest.mark.parametrize("still_playing", [True, False], ids=["audible", "quiet"])
@pytest.mark.parametrize("next_result", ["none", "empty", "answer", "echo", "retracted"])
def test_a_late_partial_cannot_spend_the_repeat_ahead_of_its_queued_result(
    realtime, still_playing, next_result,
):
    call = realtime
    answer = "violet hinge"
    echo = _unresolved_during_audio(call, hangup=True)
    if not still_playing:
        call.at(1720)
        call.bot(False)
    call.at(2060)
    # Both messages available before the reader is allowed to run. No
    # advance of the virtual clock and no waiting for a future result.
    socket = call.socket
    socket.inbox.put_nowait(socket.message(answer, partial=True, idx=0, bounds=(0, 12800)))
    if next_result != "none":
        text = answer if next_result == "answer" else "" if next_result == "empty" else echo
        socket.inbox.put_nowait(socket.message(
            text, partial=next_result == "retracted", idx=0, bounds=(0, 12800),
        ))
    call.loop.drain()
    if still_playing:
        call.at(2260)
        call.bot(False)
    call.at(4550)
    committed = call.running.done() and call.pipeline.brain._closing
    call.finish()
    assert [f.generation for f in call.audit.output if type(f) is manual.MISSING] == [1]
    assert len(call.records("final")) == int(next_result == "answer")
    assert [r["action"] for r in call.events("stt_repeat_requested")] == (
        ["ask_repeat"] if next_result in ("none", "empty") else []
    )
    if next_result in ("echo", "retracted"):
        assert len(call.audit.reply_lengths) == 1
        assert committed and not call.events("closing_cancelled")


@pytest.mark.parametrize("replacement", ["none", "speaking", "finished", "farewell", "no_revision"])
def test_the_reply_superseding_a_dormant_report_does_not_inherit_its_repeat(realtime, replacement):
    from voice_runtime import closing_lifecycle

    call = realtime
    brain = call.pipeline.brain
    _unresolved_during_audio(call)
    call.at(1690)
    call.bot(False)
    call.at(2040)
    goodbye = replacement in ("farewell", "no_revision")
    if replacement != "none":
        # Start a fresh fixed reply, with no LLM task still running when
        # the result for the preceding question arrives.
        brain._begin_reply_tracking()
        if goodbye:
            call.patch.setattr(closing_lifecycle, "canned", lambda *_: "Thanks again friends")
            call.run(brain._begin_hangup(None))
        else:
            call.run(brain._say("Choose another package."))
        call.at(2060)
        call.bot()
        if replacement == "finished":
            call.at(2180)
            call.bot(False)
    if replacement != "no_revision":
        call.at(2250)
        call.receive("violet hinge", partial=True, idx=0, bounds=(0, 12800))
    if replacement not in ("none", "finished"):
        call.at(2410)
        call.bot(False)
    call.at(4420)
    committed = call.running.done() and brain._closing
    call.finish()
    assert len(call.events("stt_final_missing")) == 1
    assert [r["action"] for r in call.events("stt_repeat_requested")] == (
        ["ask_repeat"] if replacement == "none" else []
    )
    assert len(call.audit.reply_lengths) == 1
    assert committed == goodbye


@pytest.mark.parametrize("delayed", [False, True], ids=["direct", "observer_wait"])
@pytest.mark.parametrize("change", ["positive", "partial_echo", "final_echo"])
def test_the_latest_evidence_already_at_the_adapter_wins_when_the_line_falls_quiet(
    realtime, change, delayed,
):
    call = realtime
    line = _unresolved_during_audio(call, heard=change != "positive", hangup=True)
    observer = call.stt._setup.observer
    original = observer.on_push_frame
    release = asyncio.Event()

    async def delay_report(data):
        if delayed and data.source is call.stt and type(data.frame) is manual.MISSING:
            await release.wait()
        await original(data)

    call.patch.setattr(observer, "on_push_frame", delay_report)
    try:
        call.at(2050)
        call.receive("violet hinge" if change == "positive" else line,
                     partial=change != "final_echo", idx=0, bounds=(0, 12800))
        call.at(2190)
        call.bot(False)
        call.at(2225)
    finally:
        release.set()
        call.loop.drain()
    call.at(4700)
    committed = call.running.done() and call.pipeline.brain._closing
    call.finish()
    assert [f.generation for f in call.audit.output if type(f) is manual.MISSING] == [1]
    assert [e["action"] for e in call.events("stt_repeat_requested")] == (
        ["ask_repeat"] if change == "positive" else []
    )
    assert committed == (change != "positive")


@pytest.mark.parametrize("still_playing", [False, True], ids=["quiet", "audible"])
@pytest.mark.parametrize("order", ["before", "through", "after", "settled"])
def test_a_silent_edge_straddling_the_report_does_not_decide_if_recovery_is_due(
    realtime, order, still_playing,
):
    call = realtime
    line = _unresolved_during_audio(call, heard=True)
    if not still_playing:
        call.at(1720)
        call.bot(False)
    at = 2040 if order == "after" else 1830 if order == "before" else 1940
    call.at(at)
    call.vad(True)
    call.at(at + 40)
    call.audio(bytes(len(manual.SAMPLE)))
    if order == "settled":
        call.at(2080)
        call.receive(line, idx=0, bounds=(0, 12800))
    call.at(1950 if order == "before" else 2180)
    call.vad(False)
    if still_playing:
        call.at(2500)
        call.bot(False)
    call.at(5000)
    call.finish()
    assert len(call.events("stt_final_missing")) == 1
    assert [e["action"] for e in call.events("stt_repeat_requested")] == (
        [] if order == "settled" else ["ask_repeat"]
    )


@pytest.mark.parametrize("start", [1990, 2020], ids=["before_watch", "after_watch"])
@pytest.mark.parametrize("last_silent", [False, True])
def test_only_the_latest_voiced_loss_can_spend_the_budget(realtime, start, last_silent):
    call = realtime
    _unresolved_during_audio(call, heard=True)
    start_byte = call.socket.received
    call.at(start)
    call.vad(True)
    call.at(2070)
    call.audio(manual.SAMPLE)
    call.at(2100)
    call.receive("red latch", partial=True, idx=1, bounds=(start_byte, start_byte + len(manual.SAMPLE)))
    call.at(2120)
    call.vad(False)
    if last_silent:
        call.at(2190)
        call.vad(True)
        call.at(2250)
        call.audio(bytes(len(manual.SAMPLE)))
        call.at(2300)
        call.vad(False)
    call.at(2500)
    call.bot(False)
    call.at(5000)
    attempts = call.pipeline.brain._stt_repeat_prompts
    call.finish()
    assert not call.records("final")
    assert [f.generation for f in call.audit.output if type(f) is manual.MISSING] == [1, 2]
    assert [e["action"] for e in call.events("stt_repeat_requested")] == ["ask_repeat"]
    assert len(call.audit.reply_lengths) == attempts == 1


@pytest.mark.parametrize("first,second,asks", [
    pytest.param("yes", None, True, id="answer"),
    pytest.param("yes hello", None, False, id="one_contact"),
    pytest.param("hello", "hello", False, id="two_contacts"),
    pytest.param("yes", "hello", True, id="answer_first"),
    pytest.param("hello", "yes", True, id="answer_last"),
    pytest.param("no", "hello", True, id="negative"),
    pytest.param("hello hello hello hello", "hello hello hello hello", False, id="two_long_contacts"),
])
def test_an_independent_lost_answer_is_not_part_of_another_utterances_contact_check(
    assembled, first, second, asks,
):
    from voice_runtime import closing_lifecycle

    call = assembled
    brain = call.pipeline.brain
    line = "Thanks copper group"
    call.patch.setattr(closing_lifecycle, "canned", lambda *_: line)
    call.run(brain._begin_hangup(None))
    call.stt._spoken_text.add(line)
    call.at(102)
    call.bot()
    call.at(180)
    call.vad(True)
    for t in range(235, 536, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    call.at(556)
    call.receive(first, partial=True, idx=0, bounds=(0, 11200))
    call.at(570)
    call.receive("", idx=0, bounds=(0, 11200))
    for t in range(635, 986, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    if second:
        call.at(993)
        call.receive(second, partial=True, idx=1, bounds=(11200, 24000))
    call.at(1060)
    call.vad(False)
    call.at(2670)
    call.bot(False)
    call.at(4800)
    committed = call.running.done() and brain._closing
    call.finish()
    assert len(call.records("interim")) == 1 + int(bool(second))
    assert not call.audit.cuts and not call.records("final")
    assert [e["action"] for e in call.events("stt_repeat_requested")] == (["ask_repeat"] if asks else [])
    assert committed == (not asks)


# Short native endpointing window as in the existing lead controls. Positions
# below are session-relative, including any preceding local-stop padding.
def _native_lead_packet_train(call, *, start_at, idx):
    start = call.socket.received
    call.at(start_at - 585)
    call.audio(manual.SAMPLE * 2)
    call.at(start_at - 580)
    call.provider(True, idx=idx)
    for t in range(start_at - 535, start_at - 34, 50):
        call.at(t)
        call.audio(manual.SAMPLE if t <= start_at - 335 else bytes(len(manual.SAMPLE)))
    call.at(start_at - 12)
    call.provider(False, idx=idx, at_byte=start + 350 * 32)
    return start


@pytest.mark.parametrize("receipt", [695, 705, 1480], ids=["before", "during", "after"])
@pytest.mark.parametrize("end_ms,total_ms", [
    (290, 1300), (300, 1300), (350, 1300), (369, 1370), (370, 1370), (371, 1370),
])
def test_a_delivered_lead_covers_only_the_range_of_its_own_words(assembled, receipt, end_ms, total_ms):
    call = assembled
    _native_lead_packet_train(call, start_at=700, idx=0)

    def words():
        call.at(receipt)
        call.receive("send another card", idx=0, bounds=(0, end_ms * 32))

    if receipt < 700:
        words()
    call.at(700)
    call.vad(True)
    if 700 < receipt < 750:
        words()
    for t in range(750, 1351, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    assert call.socket.received == 1300 * 32
    if total_ms == 1370:
        call.at(1400)
        call.audio(manual.SAMPLE)
        call.at(1420)
        call.audio(manual.SAMPLE[:640])
    call.at(total_ms + 70)
    call.vad(False)
    if receipt > total_ms + 70:
        words()
    call.at(4200)
    call.finish()
    assert len(call.records("final")) == 1
    # The returned words can stop short of the provider end, equal it
    # or extend past it. Apply the floor to what they actually leave.
    owed = total_ms - end_ms > 1000
    assert len(call.events("stt_final_missing")) == int(owed)
    assert len(call.events("stt_repeat_requested")) == int(owed)


@pytest.mark.parametrize("older", ["owed", "answered"])
@pytest.mark.parametrize("end_ms", [350, 370, 371])
def test_a_lead_claimed_by_the_new_speech_is_not_an_answer_to_the_previous_one(assembled, older, end_ms):
    call = assembled
    call.at(120)
    call.vad(True)
    call.at(170)
    call.audio(manual.SAMPLE)
    call.at(210)
    call.vad(False)
    if older == "answered":
        call.at(260)
        call.receive("pick a smaller cover", idx=0, bounds=(0, 1600))
    base = _native_lead_packet_train(call, start_at=900, idx=1)
    call.at(900)
    call.vad(True)
    for t in (950, 1000, 1050):
        call.at(t)
        call.audio(manual.SAMPLE)
    call.at(1060)
    call.receive("send another card", idx=1, bounds=(base, base + end_ms * 32))
    call.at(1100)
    call.vad(False)
    call.at(3550)
    call.finish()
    assert [f.result["utterance_idx"] for f in call.audit.output if type(f) is frames.TranscriptionFrame] == (
        [0, 1] if older == "answered" else [1]
    )
    assert not call.events("stt_repeat_requested")


@pytest.mark.parametrize("sound", [False, True], ids=["silence", "overlap"])
@pytest.mark.parametrize("end_ms", [250, 251, 270, 271])
def test_a_local_lead_straddling_playback_still_gets_the_local_echo_check(assembled, sound, end_ms):
    call = assembled
    call.stt._spoken_text.add("attach the silver handle")
    call.at(110)
    call.provider(True)
    for t in range(160, 361, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    call.at(380)
    call.provider(False, at_byte=250 * 32)
    call.at(390)
    call.vad(True)
    call.at(400)
    call.bot()
    call.at(450)
    call.audio(manual.SAMPLE if sound else bytes(len(manual.SAMPLE)))
    for t in (500, 550, 600):
        call.at(t)
        call.audio(manual.SAMPLE)
    call.at(620)
    call.vad(False)
    call.at(680)
    call.receive("check the window", idx=0, bounds=(0, end_ms * 32))
    call.at(920)
    call.bot(False)
    call.at(3530)
    call.finish()
    assert len(call.records("final")) == len(call.events("orchestration_turn")) == 1
    assert not call.events("stt_repeat_requested")


@pytest.mark.parametrize("at", [2799, 2800, 2801])
def test_the_last_accepted_partial_can_establish_the_first_missing_report(assembled, at):
    call = assembled
    spoken = "rotate the copper dial"
    call.stt._spoken_text.add(spoken)
    call.at(110)
    call.bot()
    call.at(155)
    call.vad(True)
    for t in range(205, 706, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    call.at(720)
    call.receive("try sapphire", partial=True, idx=0, bounds=(0, 17600))
    call.at(740)
    call.receive("", idx=0, bounds=(0, 17600))
    for t in range(755, 906, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    call.at(926)
    call.receive(spoken, idx=1, bounds=(17600, 24000))
    for t in range(976, 1477, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    call.at(1500)
    call.vad(False)
    call.at(1600)
    call.bot(False)
    # Same 550 + 550 ms unaccounted for, on either side of the watch.
    call.at(at)
    call.receive("use the green lever", partial=True, idx=2, bounds=(24000, 41600))
    call.at(at + 50)
    call.receive("", idx=2, bounds=(24000, 41600))
    call.at(5500)
    call.finish()
    assert len(call.records("interim")) == 2 and not call.records("final")
    assert [f.generation for f in call.audit.output if type(f) is manual.MISSING] == [1]
    assert [e["action"] for e in call.events("stt_repeat_requested")] == ["ask_repeat"]


@pytest.mark.parametrize("transfer", ["drained", "unrecognised", "heard_again", "answered"])
@pytest.mark.parametrize("old_ms", [800, 850])
def test_replaying_a_packet_preserves_unanswered_words_until_actually_answered(assembled, transfer, old_ms):
    call = assembled
    echo = "orange gate"
    call.stt._spoken_text.add(echo)
    call.at(110)
    call.bot()
    call.at(150)
    call.vad(True)
    for t in range(200, 351, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    call.at(370)
    call.receive(echo, idx=0, bounds=(0, 6400))
    for t in range(400, 301 + old_ms, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    old = call.socket
    last = bytes([23]) * len(manual.SAMPLE)
    release = None if transfer == "drained" else old.stall_next_send("audio_input")
    try:
        call.at(350 + old_ms)
        call.audio(last)
        call.at(360 + old_ms)
        call.receive("bring the copper latch", partial=True, idx=1, bounds=(6400, old.received))
        call.at(387 + old_ms)
        call.reconnect()
    finally:
        if release:
            release.set()
            call.loop.drain()

    # A separate, answered interval keeps the two losses disjoint. The
    # replayed prefix may never get a second partial on the new session.
    prefix = 0 if transfer == "drained" else len(last)
    for t in range(400 + old_ms, 551 + old_ms, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    if transfer == "heard_again":
        call.at(557 + old_ms)
        call.receive("latch", partial=True, idx=0, bounds=(0, prefix))
    call.at(570 + old_ms)
    call.receive(echo, idx=1, bounds=(0 if transfer == "answered" else prefix, prefix + 6400))
    for t in range(600 + old_ms, 751 + old_ms, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    call.at(762 + old_ms)
    call.receive("blue cover", partial=True, idx=2, bounds=(prefix + 6400, prefix + 12800))
    call.at(800 + old_ms)
    call.vad(False)
    call.at(860 + old_ms)
    call.receive("", idx=2, bounds=(prefix + 6400, prefix + 12800))
    call.at(900 + old_ms)
    call.bot(False)
    call.at(4250)
    call.finish()
    assert old.chunks[-1] == last
    assert call.socket.chunks.count(last) == int(transfer != "drained")
    assert len(call.events("barge_in")) == 1
    heard_ms = old_ms + 200 - (50 if transfer == "answered" else 0)
    assert len(call.events("stt_final_missing")) == int(heard_ms > 1000)
    assert len(call.events("stt_repeat_requested")) == int(heard_ms > 1000)


# Round 7. All clocks are virtual. Keep the real frame routing, STT receive
# task, turn decisions and brain. The transcriber and transports are local.


@pytest.mark.parametrize("delay", ["inline", "yielding", "pending"])
def test_a_final_already_being_re_read_precedes_its_own_recovery(realtime, delay):
    call = realtime
    _unresolved_during_audio(call, hangup=True)
    call.at(1720)
    call.bot(False)
    call.at(2060)
    brain = call.pipeline.brain
    # This fixture feeds PCM at STT. Supply the same eight packets to the
    # gate used for the brain's ordinary unsupported-language second pass.
    brain._audio_gate._retain(manual.SAMPLE * 8, RATE)
    batch = []

    async def reread(audio, rate, language):
        batch.append((len(audio), rate))
        if delay == "yielding":
            for _ in range(20):
                await asyncio.sleep(0)
        elif delay == "pending":
            await asyncio.sleep(0.065)
        return "open the other hatch"

    call.patch.setattr(brain, "_batch_transcriber", reread)
    socket = call.socket
    partial = socket.message("change the red hinge", partial=True, idx=0, bounds=(0, 12800))
    final = socket.message("நீல நிறத்தை மாற்றவும்", idx=0, bounds=(0, 12800))
    final["language"] = "ta-IN"
    # No intervening drain. The actual reader accepts the final before the
    # brain can spend the report rearmed by the partial.
    socket.inbox.put_nowait(partial)
    socket.inbox.put_nowait(final)
    call.loop.drain()
    call.at(4600)
    call.finish()
    assert batch == [(12800, RATE)]
    assert len(call.events("unsupported_language_retranscribed")) == 1
    assert len(call.records("final")) == len(call.events("orchestration_turn")) == 1
    assert [f.generation for f in call.audit.output if type(f) is manual.MISSING] == [1]
    assert not call.events("stt_repeat_requested")


@pytest.mark.parametrize("piece", ["before_write", "cancelled", "after_capture", "before_capture"])
def test_only_the_piece_with_audio_by_capture_can_explain_the_return(realtime, piece):
    import json

    from voice_runtime.frames import TTSFlushHintFrame

    call = realtime
    first, second = "The latch is under the chair.", "Use the smaller latch"
    with _StreamingReply(call) as tts:
        call.at(220)
        tts.put(frames.LLMFullResponseStartFrame())
        tts.put(frames.TextFrame(first + " "))
        call.at(800)
        tts.put(TTSFlushHintFrame())
        call.at(850)
        tts.audio(101)
        call.at(900)
        call.bot()
        call.at(980)
        tts.final()
        blocked = asyncio.Event()
        started = asyncio.Event()
        if piece == "before_write":
            send = tts.socket.send

            async def wait_before_wire(raw):
                if json.loads(raw)["type"] == "text":
                    started.set()
                    await blocked.wait()
                await send(raw)

            call.patch.setattr(tts.socket, "send", wait_before_wire)
        call.at(1240)
        tts.put(frames.TextFrame(second + " "))
        call.at(1450)
        tts.put(TTSFlushHintFrame())
        if piece == "before_capture":
            call.at(1500)
            tts.audio(102)
        cancelled = piece in ("before_write", "cancelled")
        if cancelled:
            call.at(1570)
            tts.put(frames.InterruptionFrame())
            blocked.set()
            call.loop.drain()
            call.at(1590)
            call.bot(False)
        call.at(1610)
        call.vad(True)
        for t in range(1660, 1961, 50):
            call.at(t)
            call.audio(manual.SAMPLE)
        by_capture = tts.output.copy()
        if piece == "after_capture":
            call.at(2000)
            tts.audio(102)
        call.at(2020)
        call.vad(False)
        call.at(2120)
        call.receive(second, idx=0, bounds=(0, 11200))
        if not cancelled:
            call.at(2200)
            call.bot(False)
            tts.final()
            tts.put(frames.InterruptionFrame())
        call.at(4200)
    call.finish()
    echo = piece == "before_capture"
    assert started.is_set() == (piece == "before_write")
    assert tts.sent == ([first] if piece == "before_write" else [first, second])
    assert tts.output == ([101] if cancelled else [101, 102])
    assert by_capture == ([101, 102] if echo else [101])
    assert len(call.records("final")) == len(call.events("orchestration_turn")) == int(not echo)
    assert call.audit.cuts == ([] if echo else [(1610 if cancelled else 2120) * MS])


def _locally_claimed_utterance(call):
    _native_lead_packet_train(call, start_at=700, idx=0)
    call.at(700)
    call.vad(True)
    for t in range(750, 951, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    call.at(1000)
    call.vad(False)


@pytest.mark.parametrize("end_ms", [350, 370, 371, None])
@pytest.mark.parametrize("receipt", [3500, 3501])
def test_a_locally_claimed_lead_expires_with_its_local_speech(assembled, end_ms, receipt):
    call = assembled
    _locally_claimed_utterance(call)
    call.at(receipt)
    evidence = {"positions": False} if end_ms is None else {"bounds": (0, end_ms * 32)}
    call.receive("lift the front lever", idx=0, **evidence)
    call.at(5200)
    call.finish()
    admitted = receipt == 3500
    assert len(call.records("final")) == int(admitted)
    assert len(call.events("stt_final_late")) == int(admitted)
    assert len(call.events("stt_realtime_transcript_dropped")) == int(not admitted)
    assert not call.events("orchestration_turn")


@pytest.mark.parametrize("end_ms", [350, 370, 371])
def test_an_expired_lead_cannot_borrow_a_new_turn_to_cut_and_dispatch(assembled, end_ms):
    call = assembled
    _locally_claimed_utterance(call)
    start = call.socket.received
    call.at(1240)
    call.vad(True)
    for t in range(1290, 1441, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    call.at(1500)
    call.vad(False)
    call.at(1660)
    call.receive("fit the large handle", idx=1, bounds=(start, start + 6400))
    call.at(2700)
    call.bot()
    call.at(3400)
    call.vad(True)
    call.at(3450)
    call.audio(manual.SAMPLE)
    call.at(3550)
    call.receive("lift the front lever", idx=0, bounds=(0, end_ms * 32))
    call.at(3650)
    call.vad(False)
    call.at(3955)
    call.bot(False)
    call.at(5350)
    call.finish()
    assert (call.audit.cuts, len(call.events("orchestration_turn"))) == ([700 * MS], 1)
    assert len(call.records("final")) == 1


@pytest.mark.parametrize("following,end_ms", [(7, 350), (8, 350), (8, 371)])
def test_a_lead_outliving_the_provider_cache_does_not_restart_the_reader(assembled, following, end_ms):
    call = assembled
    _locally_claimed_utterance(call)
    for idx in range(1, following + 1):
        at = 1100 + 230 * idx
        call.at(at)
        call.provider(True, idx=idx)
        for offset in (30, 80, 130, 180):
            call.at(at + offset)
            call.audio(manual.SAMPLE)
        call.at(at + 190)
        call.provider(False, idx=idx, at_byte=call.socket.received)
    call.at(3200)
    call.receive("lift the front lever", idx=0, bounds=(0, end_ms * 32))
    call.at(5100)
    call.finish()
    assert len(call.sockets) == 1
    # A present local owner and a valid interval still identify these words.
    assert len(call.records("final")) == 1


@pytest.mark.parametrize("start", [1990, 2020], ids=["already_open", "opened_after"])
@pytest.mark.parametrize("audible", [True, False])
def test_a_dormant_report_also_stands_aside_for_new_speech(realtime, start, audible):
    call = realtime
    _unresolved_during_audio(call)
    if not audible:
        call.at(1720)
        call.bot(False)
    start_byte = call.socket.received
    call.at(start)
    call.vad(True)
    call.at(2070)
    call.audio(manual.SAMPLE)
    call.at(2120)
    call.vad(False)
    # The two results arrive in utterance order. The first changes the
    # assessment of M1, but comes after a newer voiced span has finished.
    call.at(2190)
    call.receive("green hinge", partial=True, idx=0, bounds=(0, 12800))
    call.at(2220)
    call.receive("red latch", partial=True, idx=1, bounds=(start_byte, start_byte + 1600))
    if audible:
        call.at(2500)
        call.bot(False)
    call.at(5000)
    attempts = call.pipeline.brain._stt_repeat_prompts
    call.finish()
    assert [f.generation for f in call.audit.output if type(f) is manual.MISSING] == [1, 2]
    assert not call.records("final")
    assert [e["action"] for e in call.events("stt_repeat_requested")] == ["ask_repeat"]
    assert len(call.audit.reply_lengths) == attempts == 1
    assert not call.events("stt_final_missing_rearmed")


@pytest.mark.parametrize("line,partial,final,echo", [
    pytest.param("Your code is zero, three, two, eight and two tickets remain.",
                 "your code is zero three two eight", "your code is 0328", True, id="code_before_count"),
    pytest.param("Your code is zero, three, two, eight and two tickets remain.",
                 "your code is zero three two eight", "your code is 0", False, id="code_not_first_unit"),
    pytest.param("Your code is zero, three, two, eight. Two tickets remain.",
                 "your code is zero three two eight", "your code is 0328", True, id="separate_count"),
    pytest.param("Your code is zero, three, two and eight.",
                 "your code is zero three two and eight", "your code is 0328", True, id="last_digit"),
    pytest.param("Your code is zero, three, two and eight.",
                 "your code is zero three two and eight", "your code is 0329", False, id="changed_digit"),
    pytest.param("Choose one, two, three, any of those sizes.",
                 "choose one two three", "choose 123", False, id="separate_sizes"),
    pytest.param("Choose one, two, three, any of those sizes.",
                 "choose one", "choose 1", True, id="first_size"),
    pytest.param("The price is one lakh, twenty thousand, six hundred and forty rupees.",
                 "the price is one lakh twenty thousand six hundred and forty rupees",
                 "the price is 120640 rupees", True, id="amount_with_and"),
])
def test_an_identifier_and_a_menu_do_not_trade_values_at_a_conjunction(
    realtime, line, partial, final, echo,
):
    _check_router_return(realtime, line, partial, final, echo=echo)


@pytest.mark.parametrize("line,partial,final,echo", [
    pytest.param("Use the forty mm line.", "use the forty mm line",
                 "use the 40 mm line", True, id="written_with_unit"),
    pytest.param("Use the forty mm line.", "use the forty mm line",
                 "use the 40mm line", True, id="joined_unit"),
    pytest.param("Use the forty mm line.", "use the forty mm line",
                 "use the 40 line", False, id="lost_unit"),
    pytest.param("Use the forty mm line.", "use the forty mm line",
                 "use the 40 cm line", False, id="other_unit"),
    pytest.param("Use the forty mm line.", "use the forty mm line",
                 "use the 41 mm line", False, id="other_quantity"),
    pytest.param("Save the ten kg bag.", "save the ten kg bag",
                 "save the 10 kg bag", True, id="spoken_mass"),
    pytest.param("Save the ten kilogram bag.", "save the ten kilogram bag",
                 "save the 10 kilogram bag", True, id="spelled_out"),
    pytest.param("Use the 20 m line.", None, "use the 20m line", True, id="metres"),
    pytest.param("Use the 20 V line.", None, "use the 20V line", True, id="volts"),
    pytest.param("Use the 20 V line.", None, "use the 20 line", False, id="lost_volts"),
    pytest.param("Use the 20 L tank.", None, "use the 20L tank", True, id="litres"),
])
def test_a_proved_quantity_keeps_both_the_value_and_the_unit(realtime, line, partial, final, echo):
    _check_router_return(realtime, line, partial, final, echo=echo)


@pytest.mark.parametrize("line,answer,echo", [
    pytest.param("Without delay turn on the lamp.", "turn on the lamp", True, id="adverb"),
    pytest.param("Without delay, turn on the lamp.", "turn on the lamp", True, id="adverb_with_comma"),
    pytest.param("We charge no fee for this option.", "for this option", True, id="different_object"),
    pytest.param("Do not press or hold the key.", "hold the key", False, id="coordinated_prohibition"),
    pytest.param("Do not under any circumstances cancel my booking.",
                 "cancel my booking", False, id="intervening_phrase"),
    pytest.param("Do not ever cancel my booking.", "cancel my booking", False, id="short_modifier"),
])
def test_which_action_is_negated_matters_as_well_as_distance(realtime, line, answer, echo):
    _check_router_return(realtime, line, answer if echo else None, answer, echo=echo)


@pytest.mark.parametrize("first,second,partial,final,separate,echo", [
    pytest.param("I counted one hundred, and ", "seven cards remain.", "seven cards remain",
                 "7 cards remain", True, True, id="new_turn_seven"),
    pytest.param("I counted one hundred, and ", "seven cards remain.", "one hundred and seven cards remain",
                 "107 cards remain", True, False, id="cannot_compose_across_replies"),
    pytest.param("I counted one hundred, and ", "seven cards remain.", "one hundred and seven cards remain",
                 "107 cards remain", False, True, id="one_reply_composes"),
    pytest.param("Your code ends zero, three, two, eight and ", "two tickets remain.",
                 "your code ends zero three two eight", "your code ends 0328", True, True,
                 id="no_list_across_replies"),
    pytest.param("Fit the 40 ", "mm ring.", None, "fit the 40mm ring", False, True, id="unit"),
    pytest.param("Fit the 40 ", "mm ring.", None, "fit the 40 ring", False, False, id="unit_removed"),
    pytest.param("The total was 10 ", "% yesterday.", None, "the total was 10% yesterday",
                 False, True, id="percent"),
    pytest.param("The total was 10 ", "% yesterday.", None, "the total was 10 yesterday",
                 False, False, id="percent_removed"),
    pytest.param("Set the value at - ", "17 degrees.", None, "-17 degrees", False, True, id="sign"),
    pytest.param("Set the value at - ", "17 degrees.", None, "17 degrees", False, False, id="sign_removed"),
    pytest.param("Set the value at - ", "17 degrees.", None, "17 degrees", True, True, id="new_turn_no_sign"),
])
def test_numeric_binding_follows_the_reply_even_when_a_token_is_split(
    realtime, first, second, partial, final, separate, echo,
):
    from voice_runtime.frames import TTSFlushHintFrame

    call = realtime
    with _StreamingReply(call) as tts:
        call.at(220)
        tts.put(frames.LLMFullResponseStartFrame())
        call.at(240)
        tts.put(frames.TextFrame(first))
        call.at(900)
        tts.put(frames.LLMFullResponseEndFrame() if separate else TTSFlushHintFrame())
        call.at(970)
        tts.audio(101)
        call.at(980)
        call.bot()
        call.at(1050)
        tts.final()
        if separate:
            call.at(1850)
            call.bot(False)
            call.at(2000)
            tts.put(frames.LLMFullResponseStartFrame())
        call.at(2100)
        tts.put(frames.TextFrame(second))
        tts.put(frames.LLMFullResponseEndFrame())
        call.at(2150)
        tts.audio(102)
        if separate:
            call.at(2160)
            call.bot()
        call.at(2250)
        call.vad(True)
        for t in range(2300, 2951, 50):
            call.at(t)
            call.audio(manual.SAMPLE)
            if partial and t == 2650:
                call.at(2670)
                call.receive(partial, partial=True, idx=0, bounds=(0, 12800))
        call.at(3020)
        call.vad(False)
        call.at(3080)
        call.receive(final, idx=0, bounds=(0, 22400))
        call.at(3110)
        tts.final()
        call.at(3260)
        call.bot(False)
        call.at(4500)
    call.finish()
    assert tts.sent == [first.strip(), second.strip()]
    assert tts.output == [101, 102]
    assert sum(type(f) is frames.TTSStoppedFrame for f in tts.sink.received) == 1 + int(separate)
    assert len(call.records("final")) == len(call.events("orchestration_turn")) == int(not echo)
    assert call.audit.cuts == ([] if echo else [3080 * MS])


@pytest.mark.parametrize("opening", [True, False], ids=["greeting", "two_answers"])
def test_the_greeting_uses_one_reference_context_for_both_sentences(realtime, opening):
    call = realtime
    first = "The timer number is zero, three, two, eight."
    second = "Two guides are available."
    brain = call.pipeline.brain
    ids = []
    with _StreamingReply(call) as tts:
        record = call.stt._spoken_text.add
        push = brain.push_frame

        def observe(text, *args, **kwargs):
            ids.append(kwargs.get("reply", args[0] if args else None))
            return record(text, *args, **kwargs)

        async def feed_router(frame, *args, **kwargs):
            if type(frame) in (frames.LLMFullResponseStartFrame, frames.LLMFullResponseEndFrame, frames.TextFrame):
                await tts.worker.queue_frame(frame)
            await push(frame, *args, **kwargs)

        call.patch.setattr(call.stt._spoken_text, "add", observe)
        call.patch.setattr(brain, "push_frame", feed_router)
        call.at(260)
        if opening:
            call.run(brain._say_opening_greeting(first + " " + second))
        else:
            call.run(brain._say(first))
        call.at(350)
        tts.audio(101)
        call.at(410)
        call.bot()
        call.at(780)
        tts.final()
        if not opening:
            call.at(900)
            call.bot(False)
            call.at(1030)
            call.run(brain._say(second))
        call.at(1340)
        tts.audio(102)
        if not opening:
            call.at(1350)
            call.bot()
        call.at(1370)
        call.vad(True)
        for t in range(1420, 2171, 50):
            call.at(t)
            call.audio(manual.SAMPLE)
            if t == 1770:
                call.at(1780)
                call.receive("the timer number is zero three two eight", partial=True,
                             idx=0, bounds=(0, 12800))
        call.at(2220)
        call.vad(False)
        call.at(2310)
        call.receive("the timer number is 0328", idx=0, bounds=(0, 25600))
        call.at(2350)
        tts.final()
        call.at(2450)
        call.bot(False)
        call.at(3700)
    call.finish()
    assert tts.sent == [first, second]
    assert [tag for tag in tts.output if tag] == [101, 102]
    assert len(ids) == 2 and all(ids) and len(set(ids)) == (1 if opening else 2)
    assert [e["reason"] for e in call.events("stt_realtime_transcript_dropped") if e["final"]] == ["echo_text"]
    assert not call.audit.cuts
    assert not call.events("orchestration_turn")


def _first_packet_after_replay(call, front, failures, delay):
    """The first synthesis that makes audio does so at 900 + delay ms."""
    alternate = _StreamingReply(call)
    front.router._fallback_engine = {**front.router._default_engine, "voice": "rohan"}
    front.router._provider_factory = (
        lambda settings: alternate.provider if settings.voice == "rohan" else front.provider
    )
    line = "Tighten the top hinge"
    call.at(210)
    front.put(frames.LLMFullResponseStartFrame())
    call.at(260)
    front.put(frames.TextFrame(line))
    call.at(900)
    front.put(frames.LLMFullResponseEndFrame())
    for i in range(failures):
        call.at(900 + round((delay - 100) * (i + 1) / failures))
        call.run(front.provider._handle_message({
            "type": "error", "data": {"message": "upstream failure", "code": 503},
        }))
    successful = alternate if failures == 2 else front
    call.at(900 + delay)
    attempts = (front.sent, alternate.sent)
    successful.audio(101)
    call.at(920 + delay)
    successful.final()
    return line, attempts


@pytest.mark.parametrize("failures", [0, 1, 2], ids=["first", "retry", "fallback"])
@pytest.mark.parametrize("delay", [2970, 2971])
def test_a_played_retry_keeps_its_reference_when_the_first_send_has_aged(realtime, failures, delay):
    call = realtime
    with _StreamingReply(call) as tts:
        line, attempts = _first_packet_after_replay(call, tts, failures, delay)
        end = 900 + delay
        call.at(end + 30)
        call.bot()
        call.at(end + 90)
        call.vad(True)
        for t in range(140, 491, 50):
            call.at(end + t)
            call.audio(manual.SAMPLE)
        call.at(end + 570)
        call.vad(False)
        call.at(end + 700)
        call.receive(line, idx=0, bounds=(0, 12800))
        call.at(end + 820)
        call.bot(False)
        call.at(end + 2150)
    call.finish()
    assert attempts == ([line] * (1 + int(failures > 0)), [line] * int(failures == 2))
    assert tts.output == [101]
    assert (len(call.records("final")), call.audit.cuts, len(call.events("orchestration_turn"))) == (0, [], 0)
    assert [e["reason"] for e in call.events("stt_realtime_transcript_dropped")] == ["echo_text"]


@pytest.mark.parametrize("failures", [0, 2], ids=["first", "fallback"])
@pytest.mark.parametrize("delay", [2999, 3000])
def test_the_audio_context_lives_through_a_valid_first_packet_before_the_watchdog(assembled, failures, delay):
    # No fake bot start. This probes the shared output path itself, once.
    call = assembled
    with _StreamingReply(call) as tts:
        line, attempts = _first_packet_after_replay(call, tts, failures, delay)
        call.at(1100 + delay)
        if failures == 0 and len(tts.sent) > 1:
            # Exercise a real same-provider retry as well if the first
            # result was treated as empty. Even that reply must be audible.
            tts.audio(102)
            tts.final()
        call.at(1900 + delay)
    call.finish()
    assert attempts == ([line] * (1 + int(failures > 0)), [line] * int(failures == 2))
    assert tts.output == [101]
    assert sum(type(f) is frames.TTSStoppedFrame for f in tts.sink.received) == 1


@pytest.mark.parametrize("end_ms", [200, 250, 270, 271])
def test_accepted_lead_words_count_towards_the_same_unanswered_audio_floor(assembled, end_ms):
    call = assembled
    spoken = "try the coral handle"
    call.at(100)
    call.stt._spoken_text.add(spoken)
    call.at(110)
    call.provider(True, idx=0)
    for t in range(130, 381, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    call.at(390)
    call.provider(False, idx=0, at_byte=8000)
    call.at(400)
    call.vad(True)
    call.at(410)
    call.bot()
    call.at(460)
    call.audio(manual.SAMPLE)
    call.at(480)
    call.receive("silver latch", partial=True, idx=0, bounds=(0, end_ms * 32))
    call.at(495)
    call.receive("", idx=0, bounds=(0, end_ms * 32))
    for t in (510, 560, 610):
        call.at(t)
        call.audio(manual.SAMPLE)
    call.at(624)
    call.receive(spoken, idx=1, bounds=(9600, 16000))
    for t in range(660, 1411, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    call.at(1430)
    call.receive("violet badge", partial=True, idx=2, bounds=(16000, 41600))
    call.at(1460)
    call.vad(False)
    call.at(1510)
    call.bot(False)
    call.at(1630)
    call.receive("", idx=2, bounds=(16000, 41600))
    call.at(4600)
    call.finish()
    assert len(call.records("interim")) == 2 and not call.records("final")
    assert [e["reason"] for e in call.events("stt_realtime_transcript_dropped")] == ["echo_text"]
    # Two disjoint heard ranges separated by an answered interval.
    # Which side of the lead tolerance admitted P0 cannot change the sum.
    owed = end_ms + 800 > 1000
    assert len(call.events("stt_final_missing")) == int(owed)
    assert len(call.events("stt_repeat_requested")) == int(owed)


# Round 8. Number boundaries must survive both the sentence aggregator and
# the conversion from an amount to its component words.


@pytest.mark.parametrize("first,partial,final,echo", [
    pytest.param("Use slot 2.", "use slot 2", "use slot 23", False, id="prefix_only"),
    pytest.param("Use slot 2.", "use slot 2 three seats remain", "use slot 23", False, id="full_proof"),
    pytest.param("Use slot 2.", "use slot 2 three seats remain", "3 seats remain", True, id="second"),
    pytest.param("Use slot 2.", "use slot 2", "use slot 2", True, id="first"),
    pytest.param("Use slot two.", "use slot two three seats remain", "use slot 23", False, id="in_words"),
    pytest.param("Use slot two.", "use slot two three seats remain", "3 seats remain", True, id="words_second"),
])
def test_two_sounded_sentences_cannot_vouch_for_one_concatenated_number(
    realtime, first, partial, final, echo,
):
    call = realtime
    second = "Three seats remain."
    with _StreamingReply(call) as tts:
        call.at(220)
        tts.put(frames.LLMFullResponseStartFrame())
        call.at(240)
        tts.put(frames.TextFrame(first + " " + second))
        call.at(460)
        tts.put(frames.LLMFullResponseEndFrame())
        call.at(550)
        tts.audio(101)
        call.at(568)
        call.bot()
        call.at(710)
        tts.final()
        call.at(1140)
        tts.audio(102)
        call.at(1190)
        tts.final()
        call.at(1260)
        call.vad(True)
        for t in range(1310, 2061, 50):
            call.at(t)
            call.audio(manual.SAMPLE)
            if t == 1660:
                call.at(1670)
                call.receive(partial, partial=True, idx=0, bounds=(0, 12800))
        call.at(2120)
        call.vad(False)
        call.at(2210)
        call.receive(final, idx=0, bounds=(0, 25600))
        call.at(2370)
        call.bot(False)
        call.at(4260)
    call.finish()
    assert tts.sent == [first, second]
    assert tts.output == [101, 0, 102]  # the configured inter-sentence pause
    assert [e["final"] for e in call.events("stt_realtime_transcript_dropped") if e["reason"] == "echo_text"] == (
        [False, True] if echo else [False]
    )
    assert len(call.records("final")) == len(call.events("orchestration_turn")) == int(not echo)
    assert call.audit.cuts == ([] if echo else [2210 * MS])


@pytest.mark.parametrize("label", ["M", "L", "G", "V", "W", "Y"])
def test_an_initial_after_a_sentence_is_not_the_unit_of_the_previous_number(realtime, label):
    _check_router_return(
        realtime, f"Take tray 2. {label} is the next bin.", None, "take tray 2", echo=True,
    )


@pytest.mark.parametrize("line,partial,final,echo", [
    pytest.param("You pay forty per cent today.", "you pay forty per cent today",
                 "you pay 40% today", True, id="per_cent_to_symbol"),
    pytest.param("You pay 40% today.", None, "you pay 40 per cent today", True, id="symbol_to_per_cent"),
    pytest.param("You pay forty percent today.", "you pay forty percent today",
                 "you pay 40% today", True, id="single_word"),
    pytest.param("You pay forty per cent today.", "you pay forty per cent today",
                 "you pay 41% today", False, id="different_rate"),
    pytest.param("The limit is forty per cent.", "the limit is forty per cent",
                 "the limit is 40 cent", False, id="money_instead_of_rate"),
    pytest.param("Allow forty kilowatt hours.", "allow forty kilowatt hours",
                 "allow 40 kWh", True, id="energy"),
    pytest.param("Allow forty kilowatts.", "allow forty kilowatts",
                 "allow 40 kW", True, id="power"),
    pytest.param("Allow forty kilowatt hours.", "allow forty kilowatt hours",
                 "allow 40 kW", False, id="power_instead_of_energy"),
    pytest.param("The blade is forty millimetres.", "the blade is forty millimetres",
                 "the blade is 40 mm", True, id="plural"),
    pytest.param("The blade is forty millimetres.", "the blade is forty millimetres",
                 "the blade is 40 m", False, id="different_scale"),
    pytest.param("Use the 4G plan.", None, "use the 4 g plan", True, id="radio_generation"),
    pytest.param("Use the 4G plan.", None, "use the 4 GB plan", False, id="different_plan"),
])
def test_a_spelled_quantity_and_its_symbol_describe_the_same_measure(
    realtime, line, partial, final, echo,
):
    _check_router_return(realtime, line, partial, final, echo=echo)


@pytest.mark.parametrize("line,final,echo", [
    pytest.param("Set the bias at +40mm now.", "set the bias at +40 mm now", True, id="space_after_value"),
    pytest.param("Set the bias at +40 mm now.", "set the bias at +40mm now", True, id="joined_value"),
    pytest.param("Set the bias at -40mm now.", "set the bias at -40 mm now", True, id="negative"),
    pytest.param("Set the bias at +40mm now.", "set the bias at -40mm now", False, id="change_sign"),
    pytest.param("The tag is +91.", "the tag is 91", False, id="literal_prefix"),
    pytest.param("Set the bias at -4.5 mm now.", "-4.5 mm now", True, id="negative_fraction"),
    pytest.param("Set the bias at -4.5 mm now.", "4.5 mm now", False, id="unsigned_fraction"),
    pytest.param("Set the bias at -4 mm now.", "4 mm now", False, id="unsigned_integer"),
    pytest.param("Set the bias at -4.5 mm now.", "+4.5mm now", False, id="opposite_fraction"),
])
def test_a_signed_measure_keeps_its_sign_and_tolerates_a_space_before_the_unit(
    realtime, line, final, echo,
):
    _check_router_return(realtime, line, None, final, echo=echo)


@pytest.mark.parametrize("line,partial,final,echo", [
    pytest.param("The pin is seven, one, four and three.", "the pin is seven one four and three",
                 "the pin is 7143", True, id="fourth_digit"),
    pytest.param("The pin is seven, one, four and three.", "the pin is seven one four and three",
                 "the pin is 7", False, id="shortened_pin"),
    pytest.param("The pin is seven, one, four and three.", "the pin is seven one four and three",
                 "the pin is 7142", False, id="different_pin"),
    pytest.param("The pin is seven, one, four, three.", "the pin is seven one four three",
                 "the pin is 7143", True, id="no_conjunction"),
    pytest.param("The pin is zero, one, four and three.", "the pin is zero one four and three",
                 "the pin is 0143", True, id="initial_zero"),
    pytest.param("The pin is six, one, four, three and two.", "the pin is six one four three and two",
                 "the pin is 61432", True, id="fifth_digit"),
    pytest.param("Choose one, two, three, four or five.", "choose one two three four or five",
                 "choose 12345", False, id="long_disjunction"),
    pytest.param("Choose one, two, three, four or five.", "choose one",
                 "choose 1", True, id="long_first"),
    pytest.param("Choose zero, one or two.", "choose zero one or two",
                 "choose 012", False, id="zero_disjunction"),
    pytest.param("Choose zero, one or two.", "choose zero", "choose 0", True, id="zero_first"),
    pytest.param("Choose one, two or three.", "choose one", "choose 1", True, id="short_first"),
])
def test_the_last_digit_counts_toward_the_threshold_but_alternatives_are_not_digits(
    realtime, line, partial, final, echo,
):
    _check_router_return(realtime, line, partial, final, echo=echo)


def _submit_second_pass(call, *, delay_ms, answer, partial=True):
    # Match the real batch input with the 400 ms passed to STT. Only the
    # transcriber is scripted. A missing report already exists at 2000.
    call.at(2060)
    brain = call.pipeline.brain
    brain._audio_gate._retain(manual.SAMPLE * 8, RATE)
    batch = []

    async def reread(audio, rate, language):
        batch.append((len(audio), rate))
        try:
            await asyncio.sleep(delay_ms / 1000)
        except asyncio.CancelledError:
            batch.append("cancelled")
            raise
        batch.append("returned")
        return answer

    call.patch.setattr(brain, "_batch_transcriber", reread)
    socket = call.socket
    if partial:
        socket.inbox.put_nowait(socket.message(
            "open the other hatch", partial=True, idx=0, bounds=(0, 12800),
        ))
    result = socket.message("மற்ற கதவைத் திறக்கவும்", idx=0, bounds=(0, 12800))
    result["language"] = "ta-IN"
    socket.inbox.put_nowait(result)
    call.loop.drain()
    return batch


@pytest.mark.parametrize("delay_ms", [409, 411])
@pytest.mark.parametrize("accepted", [True, False], ids=["answer", "rejected"])
def test_the_played_fence_waits_for_the_same_reread_as_the_missing_prompt(
    realtime, delay_ms, accepted,
):
    from voice_runtime.frames import WorkflowClosingFrame

    call = realtime
    # Pace just the transport. Let the actual ClosingPlaybackObserver
    # issue the receipt at audio end. Its 750 ms grace expires at 2470.
    output = call.pipeline.output
    send = output.push_frame
    play = asyncio.Event()
    receipts = []

    async def paced(frame, *args, **kwargs):
        if isinstance(frame, WorkflowClosingFrame):
            await play.wait()
            receipts.append(round((call.loop.time() - call.loop.origin) * 1000))
        return await send(frame, *args, **kwargs)

    call.patch.setattr(output, "push_frame", paced)
    _unresolved_during_audio(call, hangup=True)
    call.at(1720)
    call.bot(False)
    play.set()
    call.loop.drain()
    batch = _submit_second_pass(call, delay_ms=delay_ms, answer="open the other hatch" if accepted else "")
    call.at(2060 + delay_ms - 1)
    early = len(call.events("stt_repeat_requested"))
    call.at(4900)
    ended = call.running.done()
    call.finish()
    assert receipts == [1720]
    assert batch == [(12800, RATE), "returned"]
    assert len(call.records("final")) == len(call.events("stt_final_missing_rearmed")) == 1
    assert len(call.events("stt_segment_rejected")) == int(not accepted)
    assert not early
    assert not ended
    assert len(call.events("orchestration_turn")) == int(accepted)
    assert len(call.events("stt_repeat_requested")) == int(not accepted)


@pytest.mark.parametrize("accepted", [True, False], ids=["answer", "rejected"])
@pytest.mark.parametrize("terminal", [False, True], ids=["streaming", "farewell"])
def test_the_cut_for_the_reported_utterance_is_not_new_speech_after_it(realtime, accepted, terminal):
    call = realtime
    _unresolved_during_audio(call, hangup=terminal, heard=True)
    # One physical onset and one result. The transcript itself causes the
    # strategy's logical start and cut while a recovery is parked.
    batch = _submit_second_pass(
        call, delay_ms=320, answer="open the other hatch" if accepted else "", partial=False,
    )
    call.at(2088)
    call.bot(False)
    call.at(2379)
    early = len(call.events("stt_repeat_requested"))
    call.at(5500)
    call.finish()
    assert batch == [(12800, RATE), "returned"]
    assert call.audit.cuts == [2060 * MS]
    assert [f.generation for f in call.audit.output if type(f) is manual.MISSING] == [1]
    assert len(call.events("stt_segment_rejected")) == int(not accepted)
    assert not early
    assert len(call.events("orchestration_turn")) == int(accepted)
    assert len(call.events("stt_repeat_requested")) == int(not accepted)


@pytest.mark.parametrize("detached", [False, True], ids=["waiting", "detached"])
def test_shutdown_cancels_the_reread_without_spending_its_recovery(realtime, detached):
    call = realtime
    _unresolved_during_audio(call, hangup=True)
    call.at(1720)
    call.bot(False)
    batch = _submit_second_pass(call, delay_ms=700, answer="open the other hatch")
    call.at(2110)
    if detached:
        call.vad(True)
    brain = call.pipeline.brain
    waiting = len(brain._detached_segment_tasks)
    call.at(2200)
    call.run(call.pipeline.worker.queue_frame(frames.CancelWorkerFrame()))
    call.at(4500)
    call.finish()
    assert waiting == int(detached)
    assert batch == [(12800, RATE), "cancelled"]
    assert not brain._detached_segment_tasks
    assert brain._segments_settling == 0
    assert not call.events("stt_repeat_requested") and not call.events("orchestration_turn")


@pytest.mark.parametrize("delay_ms", [400, 670, 2200])
@pytest.mark.parametrize("second_final", [True, False], ids=["correction", "lost"])
def test_an_older_detached_reread_never_answers_for_a_newer_speech(
    realtime, delay_ms, second_final,
):
    call = realtime
    _unresolved_during_audio(call, hangup=True)
    call.at(1720)
    call.bot(False)
    older, newer = "open the other hatch", "move to the violet door instead"
    batch = _submit_second_pass(call, delay_ms=delay_ms, answer=older)
    start = call.socket.received
    call.at(2110)
    call.vad(True)  # interrupts the frame handler and leaves the re-read running
    for t in range(2160, 2511, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    call.at(2580)
    call.vad(False)
    call.at(2590)
    call.receive(newer, partial=True, idx=1, bounds=(start, start + 12800))
    if second_final:
        call.at(2630)
        call.receive(newer, idx=1, bounds=(start, start + 12800))
    call.at(3879)
    early = len(call.events("stt_repeat_requested"))
    call.at(6700)
    brain = call.pipeline.brain
    heard = [row["content"] for row in brain._history if row["role"] == "user"]
    call.finish()
    assert batch == [(12800, RATE), "returned"]
    assert len(call.events("stt_segment_resumed_after_interruption")) == 1
    assert len(call.records("final")) == 1 + int(second_final)
    assert [f.generation for f in call.audit.output if type(f) is manual.MISSING] == (
        [1] if second_final else [1, 2]
    )
    assert not early
    if second_final:
        # A merge keeps speech order. After the correction is consumed,
        # the older result must never become a fresh instruction.
        history = " ".join(heard)
        assert history.count(newer) == 1
        assert history.count(older) <= 1
        assert older not in history or history.index(older) < history.index(newer)
        assert not call.events("stt_repeat_requested")
    else:
        assert [e["action"] for e in call.events("stt_repeat_requested")] == ["ask_repeat"]


@pytest.mark.parametrize("phase", ["awaiting", "queued", "cleared", "played"])
def test_a_synthesized_piece_can_only_return_after_its_first_transport_write(realtime, phase):
    import base64

    from pipecat.serializers.base_serializer import FrameSerializer
    from pipecat.transports.websocket.fastapi import FastAPIWebsocketParams

    from voice_runtime.filler_transport import FillerWebsocketOutputTransport

    call = realtime
    writes = []

    class PCM(FrameSerializer):
        async def serialize(self, frame):
            if isinstance(frame, frames.OutputAudioRawFrame):
                return frame.audio

        async def deserialize(self, data):
            raise AssertionError("output only")

    class Client:
        is_closing = False
        is_connected = True

        async def setup(self, setup):
            pass

        async def send(self, data):
            # The virtual clock still runs the transport's own pacing.
            writes.append((round((call.loop.time() - call.loop.origin) * 1000), data[0]))

        async def disconnect(self):
            self.is_connected = False

        async def cleanup(self):
            pass

    first, second = "The shelf is to the left of the desk.", "Move the spare latch"
    speaker = _StreamingReply(call)
    client = Client()
    speaker.sink = FillerWebsocketOutputTransport(client, client, FastAPIWebsocketParams(
        serializer=PCM(), audio_out_sample_rate=RATE, audio_out_enabled=True,
        audio_out_10ms_chunks=2, audio_out_end_silence_secs=0,
    ))

    def audio(tag, ms):
        block = bytes([tag, 0]) * (ms * RATE // 1000)
        payload = base64.b64encode(block).decode("ascii")
        call.run(speaker.provider._handle_message({"type": "audio", "data": {"audio": payload}}))

    with speaker as tts:
        call.at(220)
        tts.put(frames.LLMFullResponseStartFrame())
        tts.put(frames.TextFrame(first + " " + second))
        call.at(430)
        tts.put(frames.LLMFullResponseEndFrame())
        call.at(560)
        audio(101, 800)
        call.at(590)
        call.bot()
        call.at(740)
        audio(101, 800)
        call.at(860)
        tts.final()
        if phase != "awaiting":
            call.at(1030)
            audio(102, 1460)
            call.at(1090)
            tts.final()
        if phase == "cleared":
            call.at(1110)
            tts.put(frames.InterruptionFrame())
            call.bot(False)
        onset = 3360 if phase == "played" else 1120
        call.at(onset)
        call.vad(True)
        for t in range(onset + 50, onset + 401, 50):
            call.at(t)
            call.audio(manual.SAMPLE)
        call.at(onset + 460)
        call.vad(False)
        call.at(onset + 550)
        call.receive(second, idx=0, bounds=(0, 12800))
        if phase != "cleared":
            call.at(onset + 590)
            tts.put(frames.InterruptionFrame())
            call.bot(False)
        call.at(5400)
    call.finish()
    assert tts.sent == [first, second]
    assert writes[0] == (560, 101)
    echo = phase == "played"
    assert next((t for t, tag in writes if tag == 102), None) == (2500 if echo else None)
    assert len(call.records("final")) == len(call.events("orchestration_turn")) == int(not echo)
    assert call.audit.cuts == ([] if echo else [MS * (1120 if phase == "cleared" else 1670)])


@pytest.mark.parametrize("scenario", ["pending", "sent", "sending", "silent", "sounded"])
def test_a_second_stream_packet_does_not_certify_a_second_text(realtime, scenario):
    import json

    from voice_runtime.frames import TTSFlushHintFrame

    call = realtime
    first, second = "The latch is under the chair.", "Use the smaller latch"
    pause_ms = 0 if scenario in ("sent", "sending") else 350
    with _StreamingReply(call, pause_ms) as tts:
        call.at(220)
        tts.put(frames.LLMFullResponseStartFrame())
        tts.put(frames.TextFrame(first + " "))
        call.at(800)
        tts.put(TTSFlushHintFrame())
        call.at(850)
        tts.audio(101)
        call.at(900)
        call.bot()
        if scenario in ("silent", "sounded"):
            call.at(980)
            tts.final()
        entered, release = asyncio.Event(), asyncio.Event()
        if scenario == "sending":
            send = tts.socket.send

            async def wait_for_write(raw):
                if json.loads(raw)["type"] == "text":
                    entered.set()
                    await release.wait()
                await send(raw)

            call.patch.setattr(tts.socket, "send", wait_for_write)
        call.at(1240)
        tts.put(frames.TextFrame(second + " "))
        call.at(1450)
        tts.put(frames.LLMFullResponseEndFrame())
        call.at(1500)
        # No terminal between the two 101 packets. In the blocked arm
        # the provider has only the first request when it sends both.
        tag = {"silent": 0, "sounded": 102}.get(scenario, 101)
        tts.audio(tag)
        call.at(1610)
        call.vad(True)
        for t in range(1660, 1961, 50):
            call.at(t)
            call.audio(manual.SAMPLE)
        if scenario == "silent":
            call.at(2000)
            tts.audio(102)  # the first nonzero sample arrives after capture
        call.at(2020)
        call.vad(False)
        call.at(2120)
        call.receive(second, idx=0, bounds=(0, 11200))
        call.at(2140)
        tts.put(frames.InterruptionFrame())
        release.set()
        call.loop.drain()
        call.at(2180)
        call.bot(False)
        call.at(4200)
    call.finish()
    assert entered.is_set() == (scenario == "sending")
    assert tts.sent == ([first] if scenario in ("pending", "sending") else [first, second])
    assert tts.output == ([101, 0, 102] if scenario == "silent" else [101, tag])
    echo = scenario == "sounded"
    assert len(call.records("final")) == len(call.events("orchestration_turn")) == int(not echo)
    assert call.audit.cuts == ([] if echo else [2120 * MS])


@pytest.mark.parametrize("first_tag", [None, 0, 101], ids=["empty", "silence", "audible"])
def test_later_sentence_audio_cannot_credit_a_silent_predecessor(realtime, first_tag):
    from voice_runtime.frames import TTSFlushHintFrame

    call = realtime
    first, second = "The latch is under the chair.", "Use the smaller latch"
    with _StreamingReply(call) as tts:
        call.at(220)
        tts.put(frames.LLMFullResponseStartFrame())
        tts.put(frames.TextFrame(first + " "))
        call.at(800)
        tts.put(TTSFlushHintFrame())
        call.at(1240)
        tts.put(frames.TextFrame(second))
        call.at(1450)
        tts.put(frames.LLMFullResponseEndFrame())
        if first_tag is not None:
            call.at(1455)
            tts.audio(first_tag)
        call.at(1460)
        tts.final()
        call.at(1510)
        tts.audio(102)
        call.at(1540)
        call.bot()
        call.at(1610)
        call.vad(True)
        for t in range(1660, 1961, 50):
            call.at(t)
            call.audio(manual.SAMPLE)
        call.at(2020)
        call.vad(False)
        call.at(2120)
        call.receive(first, idx=0, bounds=(0, 11200))
        call.at(2140)
        tts.put(frames.InterruptionFrame())
        call.at(2180)
        call.bot(False)
        call.at(4200)
    call.finish()
    assert tts.sent == [first, second]
    assert tts.output == ([102] if first_tag is None else [first_tag, 102])
    echo = first_tag == 101
    assert len(call.records("final")) == len(call.events("orchestration_turn")) == int(not echo)
    assert call.audit.cuts == ([] if echo else [2120 * MS])


@pytest.mark.parametrize("pause_ms", [350, 0])
@pytest.mark.parametrize("phase", ["normal", "after_send", "early", "late"])
def test_a_cancelled_retry_opening_its_socket_cannot_own_the_next_reply(assembled, pause_ms, phase):
    # The transport supplies the failed connection and a fresh one. The
    # provider performs its own generation handoff and reads untagged
    # responses in the order the corresponding requests were sent.
    call = assembled
    old, fresh = "Tighten the top hinge", "Install a green cover"
    with _StreamingReply(call, pause_ms) as tts:
        call.at(230)
        tts.put(frames.LLMFullResponseStartFrame())
        tts.put(frames.TextFrame(old))
        call.at(800)
        tts.put(frames.LLMFullResponseEndFrame())
        assert tts.sent == [old]
        original = tts.socket
        connect = tts.provider.connect
        entered, release = asyncio.Event(), asyncio.Event()

        async def reconnect():
            if tts.provider._ws is None:
                entered.set()
                await release.wait()
                tts.socket = _SynthesisSocket()
                tts.provider._ws = tts.socket
            await connect()

        async def temporary_failure():
            await tts.provider._handle_message({
                "type": "error", "data": {"code": 503, "message": "upstream busy"},
            })
            await original.close()
            tts.provider._ws = None

        call.patch.setattr(tts.provider, "connect", reconnect)
        call.at(980)
        call.run(temporary_failure())
        call.at(1050)
        if phase in ("early", "late"):
            tts.put(frames.InterruptionFrame())
        call.at(1170)
        release.set()
        call.loop.drain()
        retried = tts.socket is not original and tts.sent == [old]
        if phase == "normal":
            call.at(1200)
            tts.audio(101)
            tts.final()
        else:
            if phase == "after_send":
                tts.put(frames.InterruptionFrame())
            call.at(1340)
            tts.put(frames.LLMFullResponseStartFrame())
            tts.put(frames.TextFrame(fresh))
            call.at(1510)
            tts.put(frames.LLMFullResponseEndFrame())
            if retried and phase != "after_send":
                # Only a request actually sent can produce the old packet.
                call.at(3009 if phase == "early" else 3170)
                tts.audio(101)
                tts.final()
            call.at(3290)
            tts.audio(102)
            tts.final()
        call.at(4900)
    call.finish()
    assert entered.is_set()
    assert tts.output == ([101] if phase == "normal" else [102])
    assert retried == (phase in ("normal", "after_send"))
    assert tts.sent == ([old] if phase == "normal" else [fresh])


@pytest.mark.parametrize("result", ["absent", "empty", "expired", "usable"])
def test_dropping_an_expired_final_does_not_retract_the_only_heard_partial(realtime, result):
    call = realtime
    _unresolved_during_audio(call, heard=True)
    if result != "absent":
        call.at(3200 if result == "usable" else 3201)
        call.receive(
            "" if result == "empty" else "open the violet hinge", idx=0, bounds=(0, 12800),
        )
    call.at(3600)
    call.bot(False)
    call.at(5600)
    call.finish()
    assert [f.generation for f in call.audit.output if type(f) is manual.MISSING] == [1]
    assert [e["reason"] for e in call.events("stt_realtime_transcript_dropped")] == (
        ["no_vad_speech"] if result == "expired" else []
    )
    assert len(call.records("final")) == len(call.events("orchestration_turn")) == int(result == "usable")
    assert len(call.events("stt_repeat_requested")) == int(result != "usable")
    assert not call.events("stt_final_missing_ignored")


@pytest.mark.parametrize("result", ["absent", "empty", "expired"])
def test_expiry_is_also_inert_for_a_locally_claimed_lead(assembled, result):
    call = assembled
    call.at(110)
    call.provider(True, idx=0)
    for t in range(130, 381, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    call.at(390)
    call.provider(False, idx=0, at_byte=8000)
    call.at(400)
    call.vad(True)
    call.at(410)
    call.bot()
    call.at(460)
    call.audio(manual.SAMPLE)
    call.at(480)
    call.receive("silver latch", partial=True, idx=0, bounds=(0, 8000))
    for t in range(510, 811, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    call.at(900)
    call.vad(False)
    if result != "absent":
        call.at(3401)
        call.receive("" if result == "empty" else "silver latch in the drawer", idx=0, bounds=(0, 8000))
    call.at(3800)
    call.bot(False)
    call.at(5800)
    call.finish()
    assert len(call.records("interim")) == 1 and not call.records("final")
    assert [e["reason"] for e in call.events("stt_realtime_transcript_dropped")] == (
        ["no_vad_speech"] if result == "expired" else []
    )
    assert [e["action"] for e in call.events("stt_repeat_requested")] == ["ask_repeat"]


@pytest.mark.parametrize("following,positioned", [(7, False), (8, False), (8, True)])
def test_an_evicted_lead_does_not_answer_a_future_span(assembled, following, positioned):
    call = assembled
    _locally_claimed_utterance(call)
    for idx in range(1, following + 1):
        at = 1100 + 200 * idx
        call.at(at)
        call.provider(True, idx=idx)
        for offset in (50, 100):
            call.at(at + offset)
            call.audio(manual.SAMPLE)
        call.at(at + 120)
        call.provider(False, idx=idx, at_byte=call.socket.received)
    # New sound hundreds of ms after the other episodes. Utterance zero
    # was already bound to the first speech, ending at byte 11200.
    for t in range(3060, 3311, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    call.at(3330)
    metadata = {"bounds": (0, 11200)} if positioned else {"positions": False}
    call.receive("turn the spare handle", idx=0, **metadata)
    call.at(3340)
    call.vad(True)
    for t in range(3390, 3541, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    call.at(3590)
    call.vad(False)
    call.at(5700)
    call.finish()
    assert len(call.sockets) == len(call.records("final")) == 1
    assert [f.generation for f in call.audit.output if type(f) is manual.MISSING] == [1, 2]


@pytest.mark.parametrize("arrival", [385, 395, 480])
def test_a_lead_inherits_its_partial_even_if_it_precedes_local_onset(assembled, arrival):
    call = assembled
    # Same two disjoint ranges as the 1050 ms case above. Change only
    # when the first partial arrives relative to provider end and L+.
    spoken = "try the coral handle"
    call.at(100)
    call.stt._spoken_text.add(spoken)
    call.at(110)
    call.provider(True, idx=0)
    for t in range(130, 381, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    for t in sorted((arrival, 390, 400, 410, 460)):
        call.at(t)
        if t == arrival:
            call.receive("silver latch", partial=True, idx=0, bounds=(0, 8000))
        elif t == 390:
            call.provider(False, idx=0, at_byte=8000)
        elif t == 400:
            call.vad(True)
        elif t == 410:
            call.bot()
        else:
            call.audio(manual.SAMPLE)
    call.at(495)
    call.receive("", idx=0, bounds=(0, 8000))
    for t in (510, 560, 610):
        call.at(t)
        call.audio(manual.SAMPLE)
    call.at(624)
    call.receive(spoken, idx=1, bounds=(9600, 16000))
    for t in range(660, 1411, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    call.at(1430)
    call.receive("violet badge", partial=True, idx=2, bounds=(16000, 41600))
    call.at(1460)
    call.vad(False)
    call.at(1510)
    call.bot(False)
    call.at(1630)
    call.receive("", idx=2, bounds=(16000, 41600))
    call.at(4600)
    call.finish()
    assert len(call.records("interim")) == 2 and not call.records("final")
    assert [e["reason"] for e in call.events("stt_realtime_transcript_dropped")] == ["echo_text"]
    assert len(call.events("stt_final_missing")) == len(call.events("stt_repeat_requested")) == 1


# Round 9. Keep receipt, settlement, and the later physical episodes distinct.


def _blocked_first_final(call, delay_ms, accepted):
    _unresolved_during_audio(call, hangup=True)
    call.at(1720)
    call.bot(False)
    return _submit_second_pass(
        call, delay_ms=delay_ms, answer="open the other hatch" if accepted else "",
    )


def _next_episode(call, onset, idx):
    start = call.socket.received
    call.at(onset)
    call.vad(True)
    for offset in range(50, 401, 50):
        call.at(onset + offset)
        call.audio(manual.SAMPLE)
    call.at(onset + 470)
    call.vad(False)
    bounds = (start, start + 12800)
    call.at(onset + 480)
    call.receive(
        "move to the violet door instead" if idx == 1 else "try the purple binder",
        idx=idx, bounds=bounds, partial=True,
    )
    return bounds


@pytest.mark.parametrize("delay_ms", [2519, 2521])
@pytest.mark.parametrize("interrupt_waiter", [False, True], ids=["waiting", "detached"])
def test_finals_do_not_age_out_while_queued_behind_a_reread(realtime, delay_ms, interrupt_waiter):
    call = realtime
    batch = _blocked_first_final(call, delay_ms, True)
    bounds = _next_episode(call, 2110, 1)
    correction = "move to the violet door instead"
    call.at(2630)
    call.receive(correction, idx=1, bounds=bounds)
    if interrupt_waiter:
        call.at(2710)
        call.run(call.pipeline.worker.queue_frame(frames.InterruptionFrame()))
    call.at(4500)
    brain = call.pipeline.brain
    queued = len(call.records("final")), len(call.events("orchestration_turn"))
    # The logical stop is at 3080. Only the completion time of F0 differs,
    # on either side of stop + 1500. Both finals arrived before the stop.
    stops = list(call.audit.stops)
    call.at(7200)
    words = [r["content"] for r in brain._history if r["role"] == "user"]
    call.finish()
    assert queued == (2, 0) and stops == [3080 * MS]
    assert len(call.events("stt_segment_resumed_after_interruption")) == 1 + int(interrupt_waiter)
    assert batch == [(12800, RATE), "returned"]
    assert not brain._segments_settling and not brain._detached_segment_tasks
    assert not call.events("stt_final_late")
    assert words == ["open the other hatch " + correction]
    assert not call.events("stt_repeat_requested")


@pytest.mark.parametrize("delay_ms", [2409, 2411])
@pytest.mark.parametrize("accepted", [False, True], ids=["rejected", "accepted"])
@pytest.mark.parametrize("answer", [False, True], ids=["third_lost", "third_answered"])
def test_a_report_waiting_in_the_chain_observes_real_speech_that_follows_it(
    realtime, delay_ms, accepted, answer,
):
    call = realtime
    batch = _blocked_first_final(call, delay_ms, accepted)
    _next_episode(call, 2110, 1)   # M2 at 3880, still behind F0
    call.at(3950)
    assert [f.generation for f in call.audit.output if type(f) is manual.MISSING] == [1, 2]
    bounds = _next_episode(call, 4000, 2)  # L3- at 4470, F0 settles at 4469 or 4471
    call.at(5349)
    early = len(call.events("stt_repeat_requested"))
    if answer:
        call.at(5350)
        call.receive("try the purple binder", idx=2, bounds=bounds)
    call.at(8000)
    words = [r["content"] for r in call.pipeline.brain._history if r["role"] == "user"]
    call.finish()
    assert batch == [(12800, RATE), "returned"]
    assert len(call.events("stt_segment_rejected")) == int(not accepted)
    assert [f.generation for f in call.audit.output if type(f) is manual.MISSING] == (
        [1, 2] if answer else [1, 2, 3]
    )
    assert " ".join(words).count("try the purple binder") == int(answer)
    assert not early
    assert len(call.events("stt_repeat_requested")) == int(not answer)


@pytest.mark.parametrize("revision", ["add", "withdraw", "echo", "words"])
@pytest.mark.parametrize("finish", ["accepted", "rejected", "shutdown"])
def test_a_report_and_its_revision_queued_together_settle_once(realtime, revision, finish):
    call = realtime
    brain = call.pipeline.brain
    batch = _blocked_first_final(call, 2220, finish == "accepted")
    returned = "support the copper hinge"
    start = call.socket.received
    bounds = (start, start + 12800)
    call.at(2110)
    call.vad(True)
    call.at(2120)
    call.stt._spoken_text.add(returned)
    call.at(2130)
    call.bot()
    for t in range(2160, 2511, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    call.at(2580)
    call.vad(False)
    call.at(3970 if revision == "add" else 2590)
    call.receive("violet door", partial=True, idx=1, bounds=bounds)
    if revision != "add":
        call.at(4000)
        call.receive(
            "move to the violet door" if revision == "words" else returned,
            partial=revision == "withdraw", idx=1, bounds=bounds,
        )
    call.at(4060)
    assert [f.generation for f in call.audit.output if type(f) is manual.MISSING] == [1, 2]
    queued = brain._segments_settling, len(call.events("stt_repeat_requested"))
    if finish == "shutdown":
        call.run(call.pipeline.worker.queue_frame(frames.CancelWorkerFrame()))
    else:
        call.at(4250)
        call.bot(False)
    call.at(8200)
    call.finish()
    assert not brain._segments_settling and not brain._detached_segment_tasks
    assert batch == [(12800, RATE), "cancelled" if finish == "shutdown" else "returned"]
    assert len(call.events("stt_repeat_requested")) == int(finish != "shutdown" and revision == "add")
    assert len(call.events("stt_segment_rejected")) == int(finish == "rejected")
    assert len(call.events("orchestration_turn")) == int(
        finish != "shutdown" and (finish == "accepted" or revision == "words")
    )
    assert queued == (3, 0) and brain._settle_chain.done()


def _older_word_and_new_loss(call, word):
    call.at(110)
    call.bot()
    if word:
        call.at(180)
        call.vad(True)
        for t in range(230, 581, 50):
            call.at(t)
            call.audio(manual.SAMPLE)
        call.at(650)
        call.vad(False)
        call.at(695)
        call.receive(word, idx=0, bounds=(0, 12800))
    _next_episode(call, 1040, 1)
    call.at(2890)
    assert len(call.events("stt_final_missing")) == 1
    assert not call.events("stt_repeat_requested")


@pytest.mark.parametrize("word", ["", "hello", "hmm", "green"], ids=["none", "contact", "filler", "answer"])
def test_dropping_the_older_word_does_not_leave_the_new_loss_for_the_silence_ladder(realtime, word):
    call = realtime
    brain = call.pipeline.brain
    _older_word_and_new_loss(call, word)
    call.at(3260)
    call.bot(False)
    call.at(5500)
    prompts = len(call.events("stt_repeat_requested"))
    if word in ("hello", "hmm") and not prompts:
        # Let the actual timer issue its hearing check and play it to the end.
        delay_ms = round(brain._silence_policy.delay_for(0, hold_remaining=0.0) * 1000)
        call.at(3260 + delay_ms + 100)
        call.bot()
        call.at(3260 + delay_ms + 1050)
        call.bot(False)
    call.finish()
    if word == "hello":
        assert call.events("stale_held_short_dropped")
    if word == "hmm":
        assert call.events("filler_only_dropped")
    assert len(call.events("orchestration_turn")) == int(word == "green")
    assert prompts == len(call.events("stt_repeat_requested")) == 1
    assert not call.events("silence_prompt")


@pytest.mark.parametrize("word", ["", "hello"], ids=["none", "discarded"])
def test_an_unrelated_farewell_never_spends_the_older_words_reply_exemption(realtime, word):
    from voice_runtime import closing_lifecycle

    call = realtime
    brain = call.pipeline.brain
    _older_word_and_new_loss(call, word)
    # This close discards pending words. No caller-turn producer answered
    # them, and the new reply did not come from one.
    call.patch.setattr(closing_lifecycle, "canned", lambda *_: "Goodbye from the workshop.")
    call.run(brain._begin_hangup(None))
    call.at(3260)
    call.bot(False)
    call.at(7110)
    closed = brain._closing and call.running.done()
    call.finish()
    assert not call.events("orchestration_turn")
    assert not call.events("stt_repeat_requested")
    assert closed


def _paced_reply(call, pause_ms=350):
    import base64

    from pipecat.serializers.base_serializer import FrameSerializer
    from pipecat.transports.websocket.fastapi import FastAPIWebsocketParams

    from voice_runtime.filler_transport import FillerWebsocketOutputTransport

    writes = []

    class PCM(FrameSerializer):
        async def serialize(self, frame):
            if isinstance(frame, frames.OutputAudioRawFrame):
                return frame.audio

        async def deserialize(self, data):
            raise AssertionError("output only")

    class Client:
        is_closing = False
        is_connected = True

        async def setup(self, setup):
            pass

        async def send(self, data):
            # The virtual clock still runs the transport's own pacing.
            writes.append((round((call.loop.time() - call.loop.origin) * 1000), data[0]))

        async def disconnect(self):
            self.is_connected = False

        async def cleanup(self):
            pass

    speaker = _StreamingReply(call, pause_ms)
    client = Client()
    speaker.sink = FillerWebsocketOutputTransport(client, client, FastAPIWebsocketParams(
        serializer=PCM(), audio_out_sample_rate=RATE, audio_out_enabled=True,
        audio_out_10ms_chunks=2, audio_out_end_silence_secs=0,
    ))

    def audio(tag, ms, *, source=None, lead=0):
        block = bytes(lead * RATE * 2 // 1000) + bytes([tag, 0]) * (ms * RATE // 1000)
        payload = base64.b64encode(block).decode("ascii")
        call.run((source or speaker).provider._handle_message({"type": "audio", "data": {"audio": payload}}))

    return speaker, writes, audio


def _return_while_queued(call, onset, text, duration=400):
    call.at(onset)
    call.vad(True)
    for tick in range(onset + 50, onset + duration + 1, 50):
        call.at(tick)
        call.audio(manual.SAMPLE)
    call.at(onset + duration + 60)
    call.vad(False)
    call.at(onset + duration + 150)
    call.receive(text, idx=0, bounds=(0, duration * RATE * 2 // 1000))


def _check_output_credit(call, *, echo):
    call.finish()
    drops = [e["reason"] for e in call.events("stt_realtime_transcript_dropped") if e["final"]]
    assert drops == (["echo_text"] if echo else [])
    assert len(call.records("final")) == len(call.events("orchestration_turn")) == int(not echo)


@pytest.mark.parametrize("schedule", [
    "active-at-cut", "done-early-cut", "done-between", "next-context", "next-open", "played",
])
def test_transport_clear_retires_unsounded_words_even_after_provider_final(realtime, schedule):
    call = realtime
    speaker, writes, audio = _paced_reply(call)
    first, second = "The shelf is near the little door.", "Move the spare latch"
    separate = schedule.startswith("next-")
    cut = {"active-at-cut": 2280, "done-between": 2280, "done-early-cut": 1900}.get(schedule)
    with speaker as tts:
        call.at(220)
        tts.put(frames.LLMFullResponseStartFrame())
        tts.put(frames.TextFrame(first if separate else first + " " + second))
        call.at(430)
        tts.put(frames.LLMFullResponseEndFrame())
        call.at(560)
        audio(101, 800)
        call.at(590)
        call.bot()
        call.at(740)
        audio(101, 800)
        call.at(860)
        tts.final()
        if separate:
            call.at(910)
            tts.put(frames.LLMFullResponseStartFrame())
            tts.put(frames.TextFrame(second))
            call.at(990)
            tts.put(frames.LLMFullResponseEndFrame())
        call.at(1030)
        audio(102, 1460)
        call.at(1090)
        if schedule not in ("active-at-cut", "next-open"):
            tts.final()
        if cut is not None:
            call.at(cut)
            tts.put(frames.InterruptionFrame())
            call.bot(False)
        onset = cut + 10 if cut is not None else (1120 if separate else 2700)
        _return_while_queued(call, onset, second)
        if cut is None:
            call.at(onset + 590)
            tts.put(frames.InterruptionFrame())
            call.bot(False)
        call.at(6200)
    assert tts.sent == [first, second]
    assert writes[0] == (560, 101)
    if cut == 2280:
        assert writes[-1][1] == 0  # cut in the inter-sentence pause
    reached = [ms for ms, tag in writes if tag == 102]
    assert bool(reached) == (schedule == "played")
    if reached:
        assert reached[0] < onset
    _check_output_credit(call, echo=bool(reached))


@pytest.mark.parametrize("attempt", [0, 1, 2], ids=["primary", "retry", "fallback"])
@pytest.mark.parametrize("hold", ["none", "leading-zeros", "ducked"])
def test_positive_audio_must_reach_the_output_before_the_matching_words(realtime, hold, attempt):
    call = realtime
    speaker, writes, audio = _paced_reply(call)
    fallback = _StreamingReply(call)
    speaker.router._fallback_engine = {**speaker.router._default_engine, "voice": "rohan"}
    speaker.router._provider_factory = lambda s: fallback.provider if s.voice == "rohan" else speaker.provider
    second = "Move the spare latch"
    with speaker as tts:
        call.at(220)
        tts.put(frames.LLMFullResponseStartFrame())
        tts.put(frames.TextFrame("The latch is red. " + second))
        call.at(380)
        tts.put(frames.LLMFullResponseEndFrame())
        for i in range(attempt):
            call.at(415 + 65 * i)
            call.run(tts.provider._handle_message({"type": "error", "data": {
                "message": "service busy", "code": 503,
            }}))
        response = fallback if attempt == 2 else tts
        call.at(560)
        audio(101, 200, source=response)
        call.at(590)
        call.bot()
        call.at(750)
        response.final()
        if hold == "ducked":
            call.at(770)
            tts.sink.pause_playback()
        call.at(1000)
        audio(102, 1050, source=response, lead=750 if hold == "leading-zeros" else 0)
        call.at(1090)
        response.final()
        _return_while_queued(call, 1120, second)
        call.at(1710)
        tts.put(frames.InterruptionFrame())
        call.bot(False)
        if hold == "ducked":
            tts.sink.resume_playback()
        call.at(5150)
    assert (len(speaker.sent), len(fallback.sent)) == [(2, 0), (3, 0), (2, 2)][attempt]
    assert writes[0] == (560, 101)
    heard = [ms for ms, tag in writes if tag == 102]
    assert bool(heard) == (hold == "none")
    if heard:
        assert heard[0] < 1120
    _check_output_credit(call, echo=bool(heard))


@pytest.mark.parametrize("pieces", [3, 4])
def test_unsounded_sentences_cannot_evict_the_one_still_on_the_line(realtime, pieces):
    call = realtime
    speaker, writes, audio = _paced_reply(call)
    lines = [
        "A silver button opens the panel beside the clock in the dark green room downstairs.",
        "Turn the handle to the left until the small light above the door changes from yellow to blue.",
        "Wait by the window and check that all four labels match the serial printed on your travel card before heading outside.",
        "Now release the catch and bring the folder to the bench near the top of the stairs next to the window.",
    ]
    with speaker as tts:
        call.at(220)
        tts.put(frames.LLMFullResponseStartFrame())
        tts.put(frames.TextFrame(" ".join(lines[:pieces])))
        call.at(430)
        tts.put(frames.LLMFullResponseEndFrame())
        call.at(560)
        audio(101, 2600)
        call.at(590)
        call.bot()
        call.at(750)
        audio(101, 2600)
        call.at(990)
        tts.final()
        for i in range(1, pieces):
            call.at(i * 800 + 740)
            audio(101 + i, 3600)
            call.at(i * 800 + 850)
            tts.final()
        _return_while_queued(call, 3300, "panel beside the clock", 700)
        call.at(4300)
        tts.put(frames.InterruptionFrame())
        call.bot(False)
        call.at(7800)
    assert len(tts.sent) == pieces
    assert {tag for _, tag in writes} == {101}
    assert writes[0][0] < 3300 < 4100 <= writes[-1][0]
    _check_output_credit(call, echo=True)


@pytest.mark.parametrize("flush", [
    "separate", "hint-before", "hint-again", "combined-terminal", "more-first-audio",
    "one-group", "one-group-first-only",
])
def test_flush_boundaries_and_the_audio_returned_for_each_group(realtime, flush):
    from voice_runtime.frames import TTSFlushHintFrame

    call = realtime
    first, second = "The bolt is beside the lock.", "Move the hidden handle"
    one = flush.startswith("one-group")
    reached = flush not in ("more-first-audio", "one-group-first-only")
    with _StreamingReply(call, 0) as tts:
        call.at(230)
        tts.put(frames.LLMFullResponseStartFrame())
        if flush == "hint-before":
            tts.put(TTSFlushHintFrame())
        call.at(320)
        tts.put(frames.TextFrame(first + " "))
        if not one:
            call.at(800)
            tts.put(TTSFlushHintFrame())
            if flush == "hint-again":
                tts.put(TTSFlushHintFrame())
            call.at(850)
            tts.audio(101)
            call.at(900)
            call.bot()
            if flush not in ("combined-terminal", "more-first-audio"):
                call.at(950)
                tts.final()
        call.at(1110)
        tts.put(frames.TextFrame(second + " "))
        call.at(1400)
        tts.put(frames.LLMFullResponseEndFrame())
        call.at(1500)
        if one:
            tts.audio(101)
            call.at(1510)
            call.bot()
            call.at(1545)
        tts.audio(102 if reached else 101)
        if flush != "one-group-first-only":
            call.at(1620)
            tts.final()
        _return_while_queued(call, 1690, second)
        call.at(2300)
        tts.put(frames.InterruptionFrame())
        call.bot(False)
        call.at(5000)
    assert tts.sent == [first, second]
    assert tts.output == [101, 102 if reached else 101]
    _check_output_credit(call, echo=reached)


@pytest.mark.parametrize("script,written,echo", [
    pytest.param("reserve 40 kilowatt hours", "reserve 40kWh", True, id="energy"),
    pytest.param("reserve +40 kilowatt hours", "reserve +40kWh", True, id="positive-energy"),
    pytest.param("reserve +40 kilowatt hours", "reserve +40kW", False, id="energy-vs-power"),
    pytest.param("raise to 40 per cent", "raise to 40%", True, id="percentage"),
    pytest.param("raise to +40 per cent", "raise to +40%", True, id="positive-percent"),
    pytest.param("raise to +40%", "raise to +40 per cent", True, id="positive-percent-reverse"),
    pytest.param("raise by +2.5 per cent", "raise by +2.5%", True, id="decimal-percent"),
    pytest.param("raise to 40 per cent।", "raise to 40%", True, id="percent-danda"),
    pytest.param("reserve 40 kilowatt hours।", "reserve 40kWh", True, id="energy-danda"),
    pytest.param("width 40 mm।", "width 40mm", True, id="length-danda"),
    pytest.param("width 40 mm।", "width 40m", False, id="changed-length"),
    pytest.param("width 40 mm.", "width 40mm", True, id="length-stop"),
])
def test_measurements_keep_their_spelling_equivalence_with_a_sign_and_a_terminal(
    realtime, script, written, echo,
):
    _check_router_return(realtime, script, script, written, echo=echo)


@pytest.mark.parametrize("left,right,result,echo", [
    pytest.param("raise to 40", "per cent", "raise to 40%", True, id="before-unit"),
    pytest.param("raise to 40 per", "cent", "raise to 40%", True, id="inside-percent"),
    pytest.param("reserve 40 kilowatt", "hours", "reserve 40kWh", True, id="inside-energy"),
    pytest.param("reserve 40 kilowatt", "hours", "reserve 40kW", False, id="energy-vs-power"),
    pytest.param("reserve 40 kilowatt", "hours", "reserve 41kWh", False, id="changed-value"),
    pytest.param("distance +40", "mm", "distance +40mm", True, id="signed-measure"),
])
def test_pause_inside_a_measurement_keeps_the_unit_as_a_whole(realtime, left, right, result, echo):
    from voice_runtime.frames import TTSFlushHintFrame

    call = realtime
    with _StreamingReply(call) as tts:
        tts.put(frames.LLMFullResponseStartFrame())
        tts.put(frames.TextFrame(left + " "))
        call.at(900)
        tts.put(TTSFlushHintFrame())
        call.at(970)
        tts.audio(101)
        call.at(980)
        call.bot()
        call.at(1050)
        tts.final()
        call.at(2100)
        tts.put(frames.TextFrame(right))
        tts.put(frames.LLMFullResponseEndFrame())
        call.at(2150)
        tts.audio(102)
        call.at(2250)
        call.vad(True)
        for t in range(2300, 2951, 50):
            call.at(t)
            call.audio(manual.SAMPLE)
            if t == 2650:
                call.at(2670)
                call.receive(left + " " + right, idx=0, bounds=(0, 12800), partial=True)
        call.at(3020)
        call.vad(False)
        call.at(3080)
        call.receive(result, idx=0, bounds=(0, 22400))
        call.at(3110)
        tts.final()
        call.at(3260)
        call.bot(False)
        call.at(4500)
    assert tts.sent == [left, right] and tts.output == [101, 102]
    _check_output_credit(call, echo=echo)
    assert call.audit.cuts == ([] if echo else [3080 * MS])


@pytest.mark.parametrize("join,alternative", [
    pytest.param("and", "or", id="english"),
    pytest.param("aur", "ya", id="roman-hindi"),
    pytest.param("और", "या", id="hindi"),
    pytest.param("mattu", "athava", id="roman-kannada"),
])
@pytest.mark.parametrize("form", ["readback", "choices", "both", "both-with-pause"])
def test_a_readback_connector_cannot_let_a_later_alternative_into_the_code(
    realtime, join, alternative, form,
):
    script = f"select one, two, three {alternative if form == 'choices' else join} four"
    value = "1234"
    if form.startswith("both"):
        pause = "," if form == "both-with-pause" else ""
        script += f"{pause} {alternative} five"
        value += "5"
    _check_router_return(realtime, script, script, "select " + value, echo=form == "readback")


@pytest.mark.parametrize("arrival", [1885, 1905, 1930])
@pytest.mark.parametrize("overlap", [False, True], ids=["different", "old-words"])
def test_a_quiet_lead_keeps_its_heard_range_when_a_new_reply_starts_before_the_partial(
    assembled, arrival, overlap,
):
    call = assembled
    call.at(100)
    call.bot()
    call.at(300)
    call.stt._spoken_text.add("the coral handle")
    call.at(880)
    call.bot(False)
    call.at(1610)
    call.provider(True, idx=0)
    for t in range(1630, 1881, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    # All 250 ms were in quiet, beyond the earlier reply's 600 ms tail.
    spoken = "try the copper catch"
    for t in sorted((arrival, 1890, 1900, 1910, 1960)):
        call.at(t)
        if t == arrival:
            call.receive("coral handle" if overlap else "silver latch", idx=0, bounds=(0, 8000), partial=True)
        elif t == 1890:
            call.provider(False, idx=0, at_byte=8000)
        elif t == 1900:
            call.vad(True)
        elif t == 1910:
            call.bot()
            call.at(1911)
            call.stt._spoken_text.add(spoken)
        else:
            call.audio(manual.SAMPLE)
    call.at(1995)
    call.receive("", idx=0, bounds=(0, 8000))
    for t in (2010, 2060, 2110):
        call.at(t)
        call.audio(manual.SAMPLE)
    call.at(2124)
    call.receive(spoken, idx=1, bounds=(9600, 16000))
    for t in range(2160, 2911, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    call.at(2930)
    call.receive("violet badge", idx=2, bounds=(16000, 41600), partial=True)
    call.at(2960)
    call.vad(False)
    call.at(3010)
    call.bot(False)
    call.at(3130)
    call.receive("", idx=2, bounds=(16000, 41600))
    call.at(6100)
    call.finish()
    assert len(call.records("interim")) == 2 and not call.records("final")
    assert [e["reason"] for e in call.events("stt_realtime_transcript_dropped")] == ["echo_text"]
    assert len(call.events("stt_final_missing")) == len(call.events("stt_repeat_requested")) == 1


# Round 10. Real speech may resume while an earlier final is still in the
# brain's input worker. No direct interruption or turn callback is needed.


def _quiet_second_pass(call, *, arrival=680, delay=3000, accepted=True):
    brain = call.pipeline.brain
    call.at(150)
    call.vad(True)
    for t in range(200, 551, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    call.at(620)
    call.vad(False)
    batch = []

    async def reread(audio, rate, language):
        batch.append((len(audio), rate))
        await asyncio.sleep(delay / 1000)
        batch.append("returned")
        return "open the other hatch" if accepted else ""

    call.patch.setattr(brain, "_batch_transcriber", reread)
    call.at(arrival)
    brain._audio_gate._retain(manual.SAMPLE * 8, RATE)
    result = call.socket.message("மற்ற கதவைத் திறக்கவும்", idx=0, bounds=(0, 12800))
    result["language"] = "ta-IN"
    call.socket.inbox.put_nowait(result)
    call.loop.drain()
    return batch


def _finish_user_words(call):
    brain = call.pipeline.brain
    words = [r["content"] for r in brain._history if r["role"] == "user"]
    call.finish()
    assert not brain._segments_settling and not brain._detached_segment_tasks
    return " ".join(words)


@pytest.mark.parametrize("accepted", [False, True], ids=["rejected", "accepted"])
@pytest.mark.parametrize("delay", [2639, 2641, 3900])
def test_a_timely_correction_waiting_in_the_brain_inbox_keeps_its_receipt(realtime, accepted, delay):
    call = realtime
    batch = _quiet_second_pass(call, delay=delay, accepted=accepted)
    bounds = _next_episode(call, 850, 1)
    correction = "move to the violet door instead"
    call.at(1370)
    call.receive(correction, idx=1, bounds=bounds)
    assert len(call.records("final")) == 2
    call.at(6200)
    words = _finish_user_words(call)
    # At 3319 and 3321 only the previous read's completion crosses the
    # deadline. The second result was received before the 1820 stop.
    assert batch == [(12800, RATE), "returned"]
    assert call.audit.stops == [1820 * MS]
    assert not call.events("stt_final_late")
    assert words == ("open the other hatch " if accepted else "") + correction
    assert not call.events("stt_repeat_requested")


@pytest.mark.parametrize("delay", [940, 3880])
@pytest.mark.parametrize("third", [1880, 3100])
def test_a_real_third_start_cannot_erase_the_second_accepted_final(realtime, delay, third):
    call = realtime
    batch = _quiet_second_pass(call, delay=delay)
    bounds = _next_episode(call, 850, 1)
    call.at(1370)
    call.receive("move to the violet door instead", idx=1, bounds=bounds)
    bounds = _next_episode(call, third, 2)
    call.at(third + 540)
    call.receive("try the purple binder", idx=2, bounds=bounds)
    call.at(6900)
    words = _finish_user_words(call)
    assert batch == [(12800, RATE), "returned"]
    assert len(call.records("final")) == 3
    assert call.audit.cuts == [150 * MS, third * MS]
    assert not call.events("stt_final_late")
    assert words == "open the other hatch move to the violet door instead try the purple binder"
    assert not call.events("stt_repeat_requested")


@pytest.mark.parametrize("arrival", [2719, 2721])
@pytest.mark.parametrize("following", ["none", "silent", "answered"])
def test_later_vad_does_not_make_an_already_late_result_timely(realtime, arrival, following):
    call = realtime
    batch = _quiet_second_pass(call, arrival=arrival, delay=1050)
    expected = ["open the other hatch"] if arrival == 2719 else []
    if following == "answered":
        bounds = _next_episode(call, 2800, 1)
        call.at(3380)
        call.receive("move to the violet door instead", idx=1, bounds=bounds)
        expected.append("move to the violet door instead")
    elif following == "silent":
        call.at(2800)
        call.vad(True)
        for t in range(2850, 3201, 50):
            call.at(t)
            call.audio(bytes(len(manual.SAMPLE)))
        call.at(3270)
        call.vad(False)
    call.at(6200)
    words = _finish_user_words(call)
    assert call.audit.stops[0] == 1220 * MS
    assert batch == [(12800, RATE), "returned"]
    assert len(call.events("stt_final_late")) == int(arrival == 2721)
    assert words == " ".join(expected)


@pytest.mark.parametrize("delay", [2669, 2671])
@pytest.mark.parametrize("fourth", ["silent", "lost", "answered"])
def test_the_restore_already_queued_before_more_speech_can_only_restore_its_own_gap(
    realtime, delay, fourth,
):
    call = realtime
    batch = _blocked_first_final(call, delay, False)
    _next_episode(call, 2110, 1)  # M2 at 3880
    call.at(4000)
    call.vad(True)
    call.at(4100)
    call.audio(bytes(3200))
    call.at(4200)
    call.vad(False)             # restore for M2 is now queued behind the read
    if fourth == "silent":
        call.at(4260)
        call.vad(True)
        for t in range(4310, 4661, 50):
            call.at(t)
            call.audio(bytes(len(manual.SAMPLE)))
        call.at(4730)
        call.vad(False)
    else:
        bounds = _next_episode(call, 4260, 2)
    # F0 settles one ms before/after the 4730 physical stop.
    call.at(5440)
    early = len(call.events("stt_repeat_requested"))
    if fourth == "answered":
        call.at(5500)
        call.receive("try the purple binder", idx=2, bounds=bounds)
    call.at(8000)
    words = _finish_user_words(call)
    assert batch == [(12800, RATE), "returned"]
    assert [f.generation for f in call.audit.output if type(f) is manual.MISSING] == (
        [1, 2, 4] if fourth == "lost" else [1, 2]
    )
    assert [f.generation for f in call.audit.output if getattr(f, "restore", False)] == (
        [2, 2] if fourth == "silent" else [2]
    )
    assert words == ("try the purple binder" if fourth == "answered" else "")
    assert early == int(fourth == "silent")
    assert len(call.events("stt_repeat_requested")) == int(fourth != "answered")


@pytest.mark.parametrize("held", ["green", "hmm"], ids=["answered", "discarded"])
@pytest.mark.parametrize("when", ["active", "silent", "early", "late"])
def test_the_older_reply_is_identified_even_while_the_report_cannot_speak(realtime, held, when):
    call = realtime
    call.at(110)
    call.bot()
    call.at(180)
    call.vad(True)
    for tick in range(230, 581, 50):
        call.at(tick)
        call.audio(manual.SAMPLE)
    call.at(650)
    call.vad(False)
    call.at(695)
    call.receive(held, idx=0, bounds=(0, 12800))

    start = call.socket.received
    call.at(1040)
    call.vad(True)
    for tick in range(1090, 1441, 50):
        call.at(tick)
        call.audio(manual.SAMPLE)
    call.at(1510)
    call.vad(False)
    # The partial makes the report actionable, before the dispatch of
    # the older words, or just after it. The caller sends no newer words.
    part = dict(active=1520, silent=1520, early=3259, late=3261)[when]
    for t in sorted([part, 3260] + ([3150, 3500, 3750] if when == "silent" else [])):
        call.at(t)
        if t == part:
            call.receive("move to the violet door instead", idx=1, partial=True, bounds=(start, start + 12800))
        elif t == 3260:
            call.bot(False)
        elif t == 3500:
            call.audio(bytes(len(manual.SAMPLE) * 5))
        else:
            call.vad(t == 3150)
    call.at(6900)
    _finish_user_words(call)
    assert [f.generation for f in call.audit.output if type(f) is manual.MISSING] == [2]
    assert len(call.events("orchestration_turn")) == int(held == "green")
    assert len(call.events("stt_repeat_requested")) == 1


@pytest.mark.parametrize("outcome", ["saved", "cancelled", "error", "second-loss", "answered"])
def test_a_lost_final_waits_for_the_bound_producer_and_yields_to_a_new_episode(realtime, outcome):
    call = realtime
    brain = call.pipeline.brain
    _older_word_and_new_loss(call, "green")
    original = brain._say
    started = []

    async def scripted(*args, **kwargs):
        started.append(asyncio.current_task())
        if len(started) == 1:
            await asyncio.sleep(1.46)
            if outcome == "error":
                raise RuntimeError("scripted first synthesis failure")
        return await original(*args, **kwargs)

    call.patch.setattr(brain, "_say", scripted)
    call.at(3260)
    call.bot(False)
    call.at(3760)
    producer = brain._generation
    assert started == [producer] and not producer.done() and not call.events("stt_repeat_requested")
    if outcome == "cancelled":
        producer.cancel()
        call.loop.drain()
    if outcome in ("second-loss", "answered"):
        bounds = _next_episode(call, 4000, 2)
        if outcome == "answered":
            call.at(4600)
            call.receive("try the purple binder", idx=2, bounds=bounds)
        call.at(5769)
        assert not call.events("stt_repeat_requested")
    call.at(7000)
    words = _finish_user_words(call)
    assert producer.done()
    if outcome == "cancelled":
        assert producer.cancelled()
    assert [f.generation for f in call.audit.output if type(f) is manual.MISSING] == (
        [2, 3] if outcome == "second-loss" else [2]
    )
    assert words.count("try the purple binder") == int(outcome == "answered")
    assert len(call.events("stt_repeat_requested")) == int(outcome != "answered")


# Observe PCM at the last output boundary, including the packetizers. A
# client write of a clear message or a later packet of zeros is not speech.


def _tagged_output(call, serializer=None):
    import numpy as np

    speaker, _, audio = _paced_reply(call)
    speaker.sink._params.audio_out_10ms_chunks = 4
    if serializer is not None:
        speaker.sink._params.serializer = serializer
    second_on_wire = []

    def wire_audio(data, rate):
        assert rate == speaker.sink._params.audio_out_sample_rate
        if np.any(np.frombuffer(data, dtype="<i2") > 180):
            second_on_wire.append(round((call.loop.time() - call.loop.origin) * 1000))

    speaker.sink.attach_wire_recorder(SimpleNamespace(wire_audio=wire_audio, wire_flush=lambda: None))
    return speaker, second_on_wire, audio


def _send_two_sentences(call, tts, audio):
    call.at(220)
    tts.put(frames.LLMFullResponseStartFrame())
    tts.put(frames.TextFrame("The catch is orange. Move the spare latch"))
    tts.put(frames.LLMFullResponseEndFrame())
    call.at(560)
    audio(75, 370)       # 370 + 350 ms pause = 18 complete 40 ms chunks
    call.at(590)
    call.bot()
    call.at(735)
    tts.final()


@pytest.mark.parametrize("action", [
    "clear", "flush-early", "flush-late", "complete-late", "held-release", "held-clear", "lead",
])
def test_an_incomplete_chunk_is_evidence_only_if_flushed_before_the_last_sound(realtime, action):
    call = realtime
    speaker, wire, audio = _tagged_output(call)
    with speaker as tts:
        _send_two_sentences(call, tts, audio)
        call.at(1150)
        call.vad(True)
        for t in range(1200, 1551, 50):
            call.at(t)
            call.audio(manual.SAMPLE)
            if t == 1250:
                if action.startswith("held"):
                    tts.sink.pause_playback()
                call.at(1290)
                audio(230, 20, lead=20 if action == "lead" else 0)
            if t == 1350 and action in ("flush-early", "held-release", "held-clear"):
                tts.final()
        call.at(1570)
        if action == "flush-late":
            tts.final()
        if action == "complete-late":
            audio(230, 20)
        if action in ("clear", "held-clear"):
            tts.put(frames.InterruptionFrame())
            call.bot(False)
        if action.startswith("held"):
            tts.sink.resume_playback()
        call.at(1610)
        call.vad(False)
        call.at(1700)
        call.receive("Move the spare latch", idx=0, bounds=(0, 12800))
        if action not in ("clear", "held-clear"):
            call.at(1740)
            tts.put(frames.InterruptionFrame())
            call.bot(False)
        call.at(4300)
    assert bool(wire) == (action not in ("clear", "held-clear"))
    heard = bool(wire and wire[0] < 1550)
    assert heard == (action in ("flush-early", "lead"))
    _check_output_credit(call, echo=heard)


@pytest.mark.parametrize("route", ["stream", "fork", "vaani"])
@pytest.mark.parametrize("packet_ms", [40, 80, 240])
def test_the_packetizer_must_send_the_second_sentence_before_a_clear(realtime, route, packet_ms):
    import sys

    from voice_runtime.telephony import (
        FreeSwitchAudioForkSerializer, FreeSwitchAudioStreamSerializer, VaaniFrameSerializer,
    )

    call = realtime
    serializer = {
        "stream": FreeSwitchAudioStreamSerializer,
        "fork": FreeSwitchAudioForkSerializer,
        "vaani": lambda: VaaniFrameSerializer(stream_sid="synthetic-line"),
    }[route]()
    # Only the second worker and its generated audio use the phone rate.
    # The first worker and the STT socket keep their original input rate.
    with call.patch.context() as output:
        output.setattr(sys.modules[__name__], "RATE", 8000)
        speaker, wire, audio = _tagged_output(call, serializer)
        with speaker as tts:
            _send_two_sentences(call, tts, audio)
            call.at(1300)
            audio(230, packet_ms)
            call.at(1400)
            pending = len(serializer._pending_audio)
            tts.put(frames.InterruptionFrame())
            call.bot(False)
            call.at(1410)
            call.vad(True)
            for t in range(1460, 1811, 50):
                call.at(t)
                call.audio(manual.SAMPLE)
            call.at(1870)
            call.vad(False)
            call.at(1960)
            call.receive("Move the spare latch", idx=0, bounds=(0, 12800))
            call.at(4250)
            tts.put(frames.EndWorkerFrame(reason="complete"))
            call.at(4950)
    assert tts.provider.settings.sample_rate == 8000
    assert not serializer._pending_audio
    assert bool(wire) == (route == "fork" or packet_ms == 240)
    if not wire:
        assert pending >= packet_ms * 16
    _check_output_credit(call, echo=bool(wire))


@pytest.mark.parametrize("send", ["immediate", "released", "still-pending", "failed"])
def test_a_dequeued_marker_does_not_mean_that_the_client_write_succeeded(realtime, send):
    call = realtime
    speaker, wire, audio = _tagged_output(call)
    client = speaker.sink._client
    original = client.send
    gate = asyncio.Event()

    async def send_packet(data):
        if data.startswith(bytes([230, 0])):
            if send == "failed":
                raise OSError("synthetic output write failure")
            if send != "immediate":
                await gate.wait()
        await original(data)

    call.patch.setattr(client, "send", send_packet)
    with speaker as tts:
        _send_two_sentences(call, tts, audio)
        call.at(1000)
        call.vad(True)
        for t in range(1050, 1401, 50):
            call.at(t)
            call.audio(manual.SAMPLE)
            if t == 1250:
                call.at(1270)
                audio(230, 40)
            if t == 1300 and send == "released":
                gate.set()
        call.at(1460)
        call.vad(False)
        call.at(1550)
        call.receive("Move the spare latch", idx=0, bounds=(0, 12800))
        gate.set()
        call.at(1650)
        tts.put(frames.InterruptionFrame())
        call.bot(False)
        call.at(4500)
    assert len(wire) == int(send != "failed")
    assert bool(wire and wire[0] < 1400) == (send in ("immediate", "released"))
    _check_output_credit(call, echo=send in ("immediate", "released"))


@pytest.mark.parametrize("path", ["resume", "clear", "overflow", "ordinary", "protected"])
def test_the_text_and_the_first_sound_that_survives_a_duck_or_clear_stay_together(realtime, path):
    from voice_runtime.playback_duck import PlaybackDuck

    call = realtime
    speaker, wire, audio = _tagged_output(call)
    duck = PlaybackDuck(playback_control=speaker.sink)
    router = speaker.router
    if path == "protected":
        push_frame = router.push_frame

        async def protect(frame, *args, **kwargs):
            # Test Pipecat's contract for protected PCM at the output boundary.
            if isinstance(frame, frames.TTSAudioRawFrame) and frame.audio.startswith(bytes([230, 0])):
                frame.interruptible = False
            await push_frame(frame, *args, **kwargs)

        call.patch.setattr(router, "push_frame", protect)
    credited_while_paused = False
    speaker.router = Pipeline([router, duck])
    with speaker as tts:
        _send_two_sentences(call, tts, audio)
        if path in ("ordinary", "protected"):
            call.at(830)
            audio(230, 40)
            call.at(890)
            tts.put(frames.InterruptionFrame())
        else:
            call.at(1230)
            call.run(duck.pause())
            call.at(1260)
            audio(230, 40)
            if path == "overflow":
                # The regular 30 s cap retires just the first sounding frame.
                call.at(1270)
                audio(230, 30000)
            call.at(1310)
            credited_while_paused = bool(wire) or call.stt._spoken_text.is_echo("Move the spare latch")
            if path == "clear":
                tts.put(frames.InterruptionFrame())
            else:
                call.run(duck.resume())
        _return_while_queued(call, 1410, "Move the spare latch")
        tts.put(frames.InterruptionFrame())
        call.bot(False)
        call.at(4250)
    _check_output_credit(call, echo=bool(wire))
    assert not credited_while_paused
    assert duck.stats()["cap_drops"] == int(path == "overflow")
    assert bool(wire) == (path in ("resume", "overflow", "protected"))
    if wire:
        assert wire[0] < 1410


@pytest.mark.parametrize("room", [False, True])
@pytest.mark.parametrize("path", ["queued", "cancel-filler", "resume", "clear"])
def test_filler_and_room_audio_cannot_either_credit_or_consume_the_next_text(realtime, room, path):
    import numpy as np

    from voice_runtime.ambience import AmbienceBed, AmbienceMixer
    from voice_runtime.frames import FillerAudioOwner, FillerAudioRawFrame

    call = realtime
    speaker, wire, audio = _tagged_output(call)
    if room:
        samples = np.full(48000, 3, dtype=np.int16)
        speaker.sink.attach_ambience(AmbienceMixer(
            AmbienceBed(samples, np.tile(samples, 2), RATE, "synthetic", -80.0),
            lead_s=0.1, start_after_s=0, clock=call.loop.time, start_offset=0,
        ))
    with speaker as tts:
        _send_two_sentences(call, tts, audio)
        if path in ("resume", "clear"):
            tts.sink.pause_playback()
        call.at(750)
        owner = FillerAudioOwner(turn_id=2)
        # Latency filler joins downstream of the router, before the next
        # piece of TTS. The mixed cue never reaches tag 230.
        call.run(tts.router.push_frame(FillerAudioRawFrame(
            audio=bytes([120, 0]) * (RATE * 320 // 1000), sample_rate=RATE, num_channels=1,
            owner=owner,
        )))
        call.at(800)
        audio(230, 340)
        call.at(815)
        tts.final()
        if path == "cancel-filler":
            call.at(900)
            owner.cancel()
            call.run(tts.sink.clear_filler(owner))
        if path == "resume":
            call.at(990)
            tts.sink.resume_playback()
            call.loop.drain()
        call.at(1300)
        if path == "clear":
            tts.put(frames.InterruptionFrame())
            call.bot(False)
        call.at(1410)
        reached = call.stt._spoken_text.is_echo("Move the spare latch")
        _return_while_queued(call, 2350, "Move the spare latch")
        tts.put(frames.InterruptionFrame())
        call.at(4300)
        tts.put(frames.EndWorkerFrame(reason="complete"))
        call.at(5000)
    _check_output_credit(call, echo=bool(wire))
    assert bool(wire) == (path != "clear")
    assert reached == bool(wire and wire[0] <= 1410) == (path == "cancel-filler")


def _joined_return(call, pieces, answer, *, evidence="none", coverage="all", echo):
    """Send two or three length/pause pieces of one real TTS context.

    For the two prefix schedules F has the same 400 ms of audio. Only the
    delivery time differs relative to the last piece's first sound.
    """
    from voice_runtime.frames import TTSFlushHintFrame

    offset = 1600 * (len(pieces) - 2)
    with _StreamingReply(call) as tts:
        tts.put(frames.LLMFullResponseStartFrame())
        tts.put(frames.TextFrame(pieces[0] + " "))
        call.at(900)
        tts.put(TTSFlushHintFrame())
        call.at(970)
        tts.audio(101)
        call.at(980)
        call.bot()
        call.at(1050)
        tts.final()
        if len(pieces) == 3:
            call.at(1680)
            tts.put(frames.TextFrame(pieces[1] + " "))
            call.at(2600)
            tts.put(TTSFlushHintFrame())
            call.at(2660)
            tts.audio(103)
            call.at(2750)
            tts.final()

        call.at(offset + 1530)
        call.vad(True)
        for tick in range(1580, 1931, 50):
            call.at(offset + tick)
            call.audio(manual.SAMPLE)
        if evidence != "none":
            call.at(offset + 1950)
            call.receive(pieces[0], idx=0, partial=True, bounds=(0, 12800))
        if coverage == "early":
            call.at(offset + 1970)
            call.receive(answer, idx=0, bounds=(0, 12800))
        call.at(offset + 2000)
        tts.put(frames.TextFrame(pieces[-1]))
        tts.put(frames.LLMFullResponseEndFrame())
        call.at(offset + 2050)
        tts.audio(102)
        for tick in range(2100, 2351, 50):
            call.at(offset + tick)
            call.audio(manual.SAMPLE)
        if evidence == "renewed":
            call.at(offset + 2360)
            call.receive(" ".join(pieces), idx=0, partial=True, bounds=(0, 22400))
        call.at(offset + 2370)
        call.vad(False)
        if coverage != "early":
            call.at(offset + 2420)
            call.receive(answer, idx=0, bounds=(0, 22400 if coverage == "all" else 12800))
        call.at(offset + 2450)
        tts.final()
        call.at(offset + 2500)
        call.bot(False)
        call.at(offset + 5050)
    assert tts.sent == list(pieces)
    assert tts.output == ([101, 102] if len(pieces) == 2 else [101, 103, 102])
    _check_output_credit(call, echo=echo)


@pytest.mark.parametrize("left,right,answer,echo", [
    pytest.param("restore forty per", "cent", "restore 40%", True, id="percent"),
    pytest.param("reserve forty kilowatt", "hours", "reserve 40kWh", True, id="energy"),
    pytest.param("restore forty per", "cent", "restore 41%", False, id="correction"),
    pytest.param("restore twenty six per", "cent", "restore 26%", True, id="longer-run"),
])
@pytest.mark.parametrize("evidence", ["first", "renewed"])
def test_completing_the_unit_does_not_change_the_identity_of_a_proven_amount(
    realtime, left, right, answer, echo, evidence,
):
    _joined_return(realtime, (left, right), answer, evidence=evidence, echo=echo)


@pytest.mark.parametrize("left,right,answer,echo", [
    pytest.param("reserve 40 kilowatt", "hours", "reserve 40kW", True, id="earlier-power"),
    pytest.param("reserve 40 kilowatt", "hours", "reserve 41kW", False, id="different-amount"),
    pytest.param("reserve 40 kilowatt", "hours", "reserve 40kWh", False, id="later-unit"),
    pytest.param("set the dial +40", "mm", "set the dial +40", True, id="earlier-number"),
    pytest.param("keep 40 per", "cent", "keep 40 per", True, id="earlier-words"),
])
@pytest.mark.parametrize("coverage", ["early", "delayed"])
def test_later_unit_audio_cannot_rewrite_the_reference_for_an_earlier_capture(
    realtime, left, right, answer, echo, coverage,
):
    _joined_return(realtime, (left, right), answer, coverage=coverage, echo=echo)


@pytest.mark.parametrize("pieces,answer,echo", [
    pytest.param(("take tray 2 -", "5 mm"), "take tray 2 -5mm", True, id="sign-on-next"),
    pytest.param(("take tray 2 -", "5 mm"), "take tray -2 -5mm", False, id="sign-on-both"),
    pytest.param(("take tray 2 -", "5 mm"), "take tray 2 5mm", False, id="sign-omitted"),
    pytest.param(("lift -", "5 mm"), "lift -5mm", True, id="leading-sign"),
    pytest.param(("lift -", "5 mm"), "lift 5mm", False, id="positive-instead"),
    pytest.param(("use bay no.", "26"), "use bay no 26", True, id="abbreviation"),
    pytest.param(("use bay no.", "26"), "use bay no 27", False, id="changed-bay"),
])
def test_a_lone_sign_or_an_abbreviation_at_a_flush_belongs_to_the_next_value(
    realtime, pieces, answer, echo,
):
    _joined_return(realtime, pieces, answer, echo=echo)


@pytest.mark.parametrize("pieces,answer,echo", [
    pytest.param(("reserve +40", "kilowatt", "hours"), "reserve +40kWh", True, id="three"),
    pytest.param(("reserve +40", "kilowatt", "hours"), "reserve +41kWh", False, id="new-value"),
    pytest.param(("reserve +40", "kilowatt hours"), "reserve +40kWh", True, id="two"),
    pytest.param(("reserve 40", "kilowatt", "hours"), "reserve 40kWh", True, id="unsigned"),
    pytest.param(("reserve +40", "per", "cent"), "reserve +40%", True, id="percentage"),
])
def test_a_signed_measure_can_finish_on_a_third_short_piece(realtime, pieces, answer, echo):
    _joined_return(realtime, pieces, answer, echo=echo)


@pytest.mark.parametrize("future_words", [56, 57])
@pytest.mark.parametrize("schedule", ["cleared", "before-stop", "after-stop"])
def test_the_reference_for_captured_audio_precedes_the_next_sentence_window(
    realtime, future_words, schedule,
):
    call = realtime
    speaker, wire, audio = _tagged_output(call)
    first = "Spin the outer wheel"
    following = (
        "follow the red ribbon and carry the basket along the little path under the tower then open "
        "the blue window once you find the silver flower painted above the window on the left and turn "
        "down the next alley to the market where the old clock ticks one beat at a time and the brass "
        "doors face the kitchen"
    ).split()
    second = " ".join(following[:future_words])
    with speaker as tts:
        call.at(220)
        tts.put(frames.LLMFullResponseStartFrame())
        tts.put(frames.TextFrame(first + ". " + second))
        tts.put(frames.LLMFullResponseEndFrame())
        call.at(560)
        audio(75, 370)
        call.at(590)
        call.bot()
        call.at(735)
        tts.final()
        call.at(840)
        call.vad(True)
        for t in range(890, 1241, 50):
            call.at(t)
            call.audio(manual.SAMPLE)
        if schedule != "after-stop":
            call.at(1300)
            audio(230, 20 if schedule == "cleared" else 240)
        if schedule == "cleared":
            call.at(1340)
            tts.put(frames.InterruptionFrame())
            call.bot(False)
        call.at(1370)
        call.vad(False)
        if schedule == "after-stop":
            call.at(1400)
            audio(230, 240)
        call.at(1450)
        call.receive(first, idx=0, bounds=(0, 12800))
        if schedule != "cleared":
            call.at(1490)
            tts.put(frames.InterruptionFrame())
            call.bot(False)
        call.at(4250)
    assert [len(line.split()) for line in tts.sent] == [4, future_words]
    assert bool(wire) == (schedule != "cleared")
    assert all(t > 1240 for t in wire)
    _check_output_credit(call, echo=True)


# Round 11. Real processors and the virtual worker clock. Keep an older
# admitted final queued on one side or the other of the next missing report.
@pytest.mark.parametrize("delay,answered", [(2569, False), (2571, False), (3100, False), (3100, True)])
def test_a_queued_older_final_cannot_pay_a_newer_speech_debt(realtime, delay, answered):
    call = realtime
    batch = _quiet_second_pass(call, delay=delay)
    bounds = _next_episode(call, 850, 1)
    call.at(1370)
    call.receive("move to the violet door instead", idx=1, bounds=bounds)
    bounds = _next_episode(call, 1480, 2)
    # The third speech's watch fires at 3250. F0 finishes at 680 + delay.
    if answered:
        call.at(3370)
        call.receive("try the purple binder", idx=2, bounds=bounds)
    call.at(6400)
    words = _finish_user_words(call)
    assert batch == [(12800, RATE), "returned"]
    assert len(call.records("final")) == 2 + int(answered)
    assert [f.generation for f in call.audit.output if type(f) is manual.MISSING] == [3]
    assert not call.events("stt_final_late")
    assert words == "open the other hatch move to the violet door instead" + (
        " try the purple binder" if answered else ""
    )
    assert len(call.events("stt_repeat_requested")) == int(not answered)


def _script_local_detector(call):
    """Script only the detector. PCM still takes the real gate, retention and STT path."""
    from pipecat.audio.vad.vad_analyzer import VADState

    async def quiet(data):
        return VADState.QUIET

    worker = call.pipeline.worker
    inner, = (p for p in worker.pipeline.processors if isinstance(p, Pipeline))
    detector, = (p for p in inner.processors if isinstance(p, manual.VADProcessor))
    call.patch.setattr(detector._vad_controller._vad_analyzer, "analyze_audio", quiet)


def _through_gate(call, at, *, sound=True, duration=400):
    packet = manual.SAMPLE if sound else bytes(len(manual.SAMPLE))
    for tick in range(at, at + duration, 50):
        call.at(tick)
        call.run(call.pipeline.worker.queue_frame(frames.InputAudioRawFrame(packet, RATE, 1)))


def _gate_second_pass(call, at, idx, start, text, answer, delay):
    batch = []

    async def reread(audio, rate, language):
        batch.append((len(audio), rate))
        await asyncio.sleep(delay / 1000)
        batch.append("returned")
        return answer

    call.patch.setattr(call.pipeline.brain, "_batch_transcriber", reread)
    call.at(at)
    raw = call.socket.message(text, idx=idx, bounds=(start, start + 12800))
    raw["language"] = "ta-IN"
    call.socket.inbox.put_nowait(raw)
    call.loop.drain()
    return batch


@pytest.mark.parametrize("delay,close_gate", [(309, True), (311, True), (730, True), (730, False)])
def test_native_quiet_final_keeps_the_gate_evidence_it_arrived_with(assembled, delay, close_gate):
    call = assembled
    _script_local_detector(call)
    call.at(150)
    call.vad(True)
    for tick in range(200, 551, 50):
        call.at(tick)
        call.audio(manual.SAMPLE)
    call.at(620)
    call.vad(False)
    call.at(680)
    call.receive("read out the station label", idx=0, bounds=(0, 12800))

    # This time the energy gate and Sarvam hear words, Silero does not.
    call.at(2400)
    start = call.socket.received
    call.provider(True, idx=1)
    _through_gate(call, 2550)
    call.at(3040)
    call.provider(False, idx=1, at_byte=start + 12800)
    answer = "move to the violet door instead"
    batch = _gate_second_pass(call, 3100, 1, start, "ஊதா கதவுக்கு நகரவும்", answer, delay)
    gate = call.pipeline.brain._audio_gate
    assert round((gate.last_speech_at() - call.loop.origin) * 1000) == 2650
    if close_gate:
        _through_gate(call, 3110, sound=False, duration=550)
        assert round((gate.last_speech_at() - call.loop.origin) * 1000) == 3410
    call.at(7000)
    words = _finish_user_words(call)
    assert len(call.records("final")) == 2
    assert batch == [(12800, RATE), "returned"]
    assert not call.events("stt_final_late")
    assert words == "read out the station label " + answer


@pytest.mark.parametrize("delay", [170, 1350])
@pytest.mark.parametrize("onset", [1300, 1800, 2570])
def test_a_repeated_digit_in_distinct_utterances_is_counted_once_per_utterance(realtime, delay, onset):
    call = realtime
    _script_local_detector(call)
    call.at(150)
    call.vad(True)
    _through_gate(call, 200)
    _through_gate(call, 600, sound=False)
    call.at(1000)
    call.vad(False)
    batch = _gate_second_pass(call, 1050, 0, 0, "ஏழு", "seven", delay)
    call.at(onset)
    second = call.socket.received
    call.vad(True)
    _through_gate(call, onset + 50)
    _through_gate(call, onset + 450, sound=False)
    call.at(onset + 850)
    call.vad(False)
    call.at(onset + 910)
    call.receive("seven five", idx=1, bounds=(second, second + 12800))
    call.at(7710)
    words = _finish_user_words(call)
    assert second >= 12800
    assert call.pipeline.brain._audio_gate.segments_started == 2
    assert len(call.records("final")) == 2
    assert batch == [(24000, RATE), "returned"]
    assert not call.events("stt_final_late")
    assert words == "seven seven five"


@pytest.mark.parametrize("kind", ["active", "closed", "logical"])
@pytest.mark.parametrize("n,arrival", [(15, 2760), (16, 2760), (16, 2710)])
def test_lateness_before_a_burst_survives_history_rollover(realtime, kind, n, arrival):
    call = realtime
    batch = _quiet_second_pass(call, arrival=arrival, delay=3210)
    # Exercise the two histories independently. The last physical episode
    # may still be open when the re-read completes. None existed at arrival.
    for i in range(n):
        start = 2810 + i * 65
        call.at(start)
        if kind == "logical":
            call.run(call.pipeline.worker.queue_frame(frames.UserStoppedSpeakingFrame()))
        else:
            call.vad(True)
            if i != n - 1 or kind == "closed":
                call.at(start + 35)
                call.vad(False)
    call.at(6080)
    if kind == "active":
        call.vad(False)
    call.at(7880)
    words = _finish_user_words(call)
    assert batch == [(12800, RATE), "returned"]
    assert len(call.events("stt_final_late")) == int(arrival == 2760)
    assert words == ("" if arrival == 2760 else "open the other hatch")


@pytest.mark.parametrize("processor", ["turns", "brain"])
@pytest.mark.parametrize("finish", ["interrupt", "cancel", "end"])
def test_final_burst_through_two_queue_resets_or_shutdown(realtime, processor, finish):
    call = realtime
    pending = getattr(call.pipeline, processor)
    batch = ["blue crystal crate", "bring the paper crane", "check the red star"]
    call.at(135)
    call.bot()
    call.at(200)
    call.vad(True)
    for tick in range(250, 1401, 50):
        call.at(tick)
        call.audio(manual.SAMPLE)
    call.at(1450)
    call.vad(False)
    # One frame in service, two in the real Pipecat queue.
    call.run(pending.pause_processing_frames())
    call.at(1510)
    for idx, words in enumerate(batch):
        call.socket.inbox.put_nowait(call.socket.message(
            words, idx=idx, bounds=(idx * 12800, (idx + 1) * 12800),
        ))
    call.loop.drain()
    assert len(call.records("final")) == 3
    if finish == "interrupt":
        for tick in (1540, 1560):
            call.at(tick)
            call.run(call.pipeline.worker.queue_frame(frames.InterruptionFrame()))
    else:
        call.at(1540)
        terminal = frames.CancelWorkerFrame() if finish == "cancel" else frames.EndWorkerFrame(reason="done")
        call.run(call.pipeline.worker.queue_frame(terminal))
    call.at(1615)
    call.run(pending.resume_processing_frames())
    if finish == "interrupt":
        call.at(1750)
        call.bot(False)
    call.at(4260)
    words = _finish_user_words(call)
    assert words == (" ".join(batch) if finish == "interrupt" else "")
    assert len(call.events("orchestration_turn")) == int(finish == "interrupt")
    assert not call.events("stt_repeat_requested")


@pytest.mark.parametrize("path", ["success", "raised", "wrapped", "next-reply", "fixed-packets"])
def test_browser_reference_requires_a_successful_handoff_of_its_own_pcm(realtime, path):
    from pipecat.transports.websocket.fastapi import FastAPIWebsocketClient, WebSocketState
    from voice_runtime.serializer import RawPCMSerializer

    call = realtime
    speaker, _, audio = _tagged_output(call, RawPCMSerializer())
    client = speaker.sink._client
    if path == "fixed-packets":
        # Optional Pipecat transport setting. The first 18 chunks pair
        # evenly. The marked 19th chunk alone cannot make a packet.
        speaker.sink._params.fixed_audio_packet_size = 2 * 1280
    attempted, sent = [], []

    async def write(data):
        if isinstance(data, bytes) and bytes([230, 0]) * 10 in data:
            attempted.append(True)
            if path in ("raised", "wrapped", "next-reply"):
                raise OSError("synthetic client write failed")
            sent.append(True)

    sock = SimpleNamespace(
        client_state=WebSocketState.CONNECTED, application_state=WebSocketState.CONNECTED,
        send_bytes=write, send_text=write,
    )
    wrapped = FastAPIWebsocketClient(sock, SimpleNamespace())
    call.patch.setattr(client, "send", write if path in ("raised", "next-reply") else wrapped.send)
    with speaker as tts:
        _send_two_sentences(call, tts, audio)
        call.at(1270)
        audio(230, 40)
        if path == "next-reply":
            call.at(1320)
            tts.final()
            call.at(1550)
            tts.put(frames.LLMFullResponseStartFrame())
            tts.put(frames.TextFrame("Bring the saffron ribbon."))
            tts.put(frames.LLMFullResponseEndFrame())
            call.at(1880)
            audio(105, 440)
        _return_while_queued(call, 2000 if path == "next-reply" else 1460, "Move the spare latch")
        tts.put(frames.InterruptionFrame())
        call.bot(False)
        call.at(4700)
    assert len(attempted) == int(path != "fixed-packets")
    assert len(sent) == int(path == "success")
    _check_output_credit(call, echo=bool(sent))


@pytest.mark.parametrize("cut", [1239, 1241, 1281])
def test_browser_clear_during_pacing_keeps_only_pcm_already_handed_over(realtime, cut):
    from voice_runtime.serializer import RawPCMSerializer

    call = realtime
    speaker, wire, audio = _tagged_output(call, RawPCMSerializer())
    with speaker as tts:
        _send_two_sentences(call, tts, audio)
        call.at(830)
        audio(230, 120)
        call.at(cut)
        tts.put(frames.InterruptionFrame())
        call.bot(False)
        call.at(1570)
        credited = call.stt._spoken_text.is_echo("Move the spare latch")
        call.at(3600)
    call.finish()
    assert wire == [tick for tick in (1240, 1280) if tick < cut]
    assert credited == bool(wire)


def _phone_output(call, patch, route):
    import sys

    from voice_runtime.telephony import (
        FreeSwitchAudioForkSerializer, FreeSwitchAudioStreamSerializer, VaaniFrameSerializer,
    )

    serializer = {
        "stream": FreeSwitchAudioStreamSerializer,
        "fork": FreeSwitchAudioForkSerializer,
        "vaani": lambda: VaaniFrameSerializer(stream_sid="synthetic-line"),
    }[route]()
    patch.setattr(sys.modules[__name__], "RATE", 8000)
    return _tagged_output(call, serializer)


@pytest.mark.parametrize("route", ["stream", "vaani", "fork"])
@pytest.mark.parametrize("boundary", ["reply", "flush", "end"])
def test_a_reply_boundary_on_the_phone_keeps_the_last_packet(assembled, route, boundary):
    """Positive PCM from reply one, tagged separately from the next reply."""
    import numpy as np
    from voice_runtime.frames import AUDIO_FLUSH_MESSAGE_TYPE

    call = assembled
    samples = []

    def count(data, rate):
        assert rate == 8000
        samples.append(int(np.count_nonzero(np.frombuffer(data, dtype="<i2") > 150)))

    with call.patch.context() as patch:
        speaker, _, audio = _phone_output(call, patch, route)
        speaker.sink.attach_wire_recorder(SimpleNamespace(wire_audio=count, wire_flush=lambda: None))
        with speaker as tts:
            call.at(250)
            tts.put(frames.LLMFullResponseStartFrame())
            tts.put(frames.TextFrame("Try the purple wheel with the small handle."))
            tts.put(frames.LLMFullResponseEndFrame())
            for offset in range(0, 1840, 160):
                call.at(560 + offset // 2)
                audio(230, min(1840 - offset, 160))
            call.at(1500)
            tts.final()
            call.at(2820)
            if boundary == "flush":
                tts.put(frames.OutputTransportMessageFrame(message={"type": AUDIO_FLUSH_MESSAGE_TYPE}))
            if boundary != "end":
                call.at(2850)
                tts.put(frames.LLMFullResponseStartFrame())
                tts.put(frames.TextFrame("Bring the saffron ribbon."))
                tts.put(frames.LLMFullResponseEndFrame())
                call.at(3360)
                audio(75, 300)
                tts.final()
            call.at(4200)
            tts.put(frames.EndWorkerFrame(reason="complete"))
            call.at(5400)
    call.finish()
    # The observer sees the outgoing packet PCM, after the serializer's
    # ramp. No anticipation of how many packets the serializer will make.
    assert sum(samples) == 1840 * 8


@pytest.mark.parametrize("route", ["stream", "vaani"])
@pytest.mark.parametrize("schedule", ["clear", "not-connected", "failed-flush", "flush"])
def test_packet_credit_and_the_actual_write_agree_after_a_clear_or_flush(assembled, route, schedule):
    from voice_runtime.frames import AUDIO_FLUSH_MESSAGE_TYPE

    call = assembled
    with call.patch.context() as patch:
        speaker, packetized, audio = _phone_output(call, patch, route)
        sink = speaker.sink
        client = sink._client
        send = client.send
        writes = []

        async def write(data):
            if call.loop.time() >= call.loop.origin + 1.41:
                if schedule == "failed-flush":
                    raise OSError("synthetic serializer flush failure")
                writes.append(True)
            await send(data)

        patch.setattr(client, "send", write)
        with speaker as tts:
            _send_two_sentences(call, tts, audio)
            call.at(1300)
            audio(230, 40)
            call.at(1400)
            assert not packetized
            if schedule in ("not-connected", "clear"):
                client.is_connected = schedule != "not-connected"
                tts.put(frames.InterruptionFrame())
                call.bot(False)
            call.at(1410)
            client.is_connected = True
            call.run(sink._write_frame(frames.OutputTransportMessageFrame(
                message={"type": AUDIO_FLUSH_MESSAGE_TYPE},
            )))
            sent = bool(packetized and writes)
            call.at(1550)
            credited = call.stt._spoken_text.is_echo("Move the spare latch")
            call.at(3600)
            tts.put(frames.EndWorkerFrame(reason="complete"))
            call.at(4800)
    call.finish()
    assert credited == sent
    assert sent == (schedule == "flush")


@pytest.mark.parametrize("route", ["browser", "stream", "vaani"])
@pytest.mark.parametrize("protected", [False, True], ids=["ordinary", "protected"])
@pytest.mark.parametrize("duration", [20, 340])
def test_a_protected_mark_follows_its_actual_pcm_after_a_cut(assembled, route, protected, duration):
    from voice_runtime.serializer import RawPCMSerializer

    call = assembled
    with call.patch.context() as patch:
        if route == "browser":
            speaker, wire, audio = _tagged_output(call, RawPCMSerializer())
        else:
            speaker, wire, audio = _phone_output(call, patch, route)
        push = speaker.router.push_frame

        async def protect(frame, *args, **kwargs):
            if protected and isinstance(frame, frames.TTSAudioRawFrame) and frame.audio.startswith(bytes([230, 0])):
                frame.interruptible = False
            await push(frame, *args, **kwargs)

        patch.setattr(speaker.router, "push_frame", protect)
        with speaker as tts:
            _send_two_sentences(call, tts, audio)
            call.at(1350)
            audio(230, duration)
            call.at(1420)
            tts.put(frames.InterruptionFrame())
            call.bot(False)
            # A clean, unrelated reply on the replacement scripted socket.
            call.at(1600)
            tts.socket = _SynthesisSocket()
            tts.provider._ws = tts.socket
            tts.put(frames.LLMFullResponseStartFrame())
            tts.put(frames.TextFrame("Bring the saffron ribbon."))
            tts.put(frames.LLMFullResponseEndFrame())
            call.at(1960)
            audio(112, 640)
            tts.final()
            call.at(3100)
            assert tts.sent == ["Bring the saffron ribbon."]
            assert call.stt._spoken_text.is_echo("Bring the saffron ribbon")
            credited = call.stt._spoken_text.is_echo("Move the spare latch")
            sent = bool(wire)
            call.at(4100)
            tts.put(frames.EndWorkerFrame(reason="complete"))
            call.at(5300)
    call.finish()
    assert credited == sent


@pytest.mark.parametrize("coverage", ["early", "delayed"])
@pytest.mark.parametrize("last,following", [
    ("mana.", "2 minute baad dekhiye"),
    ("nahi.", "Do minute baad dekhiye"),
    ("nahi.", "Please wait outside"),
    ("nahin.", "2 minute baad dekhiye"),
    ("mana!", "2 minute baad dekhiye"),
], ids=["number", "spoken-number", "ordinary", "long", "hard-end"])
def test_an_abbreviation_decision_cannot_change_an_earlier_negation(
    realtime, coverage, last, following,
):
    # Every final describes exactly the first 400 ms. The later number
    # cannot remove the earlier reference's governing word.
    _joined_return(
        realtime, ("Parcel kholna " + last, following), "Parcel kholna",
        coverage=coverage, echo=False,
    )


@pytest.mark.parametrize("pieces", [
    ("set dial +", "forty mm"),
    ("set dial + forty", "mm"),
    ("set dial plus", "forty mm"),
])
@pytest.mark.parametrize("polarity", ["plus", "minus"])
def test_a_spoken_quantity_with_an_explicit_positive_sign_survives_each_join(
    realtime, pieces, polarity,
):
    _joined_return(
        realtime, pieces, f"set dial {polarity} forty mm", echo=polarity == "plus",
    )


@pytest.mark.parametrize("joins", [1, 11, 47])
def test_repeated_version_changes_keep_the_original_positioned_reading(realtime, joins):
    call = realtime
    reference = call.stt._spoken_text
    phrase = "try the blue plate"
    call.at(130)
    reference.add(phrase, reply="first")
    call.at(170)
    call.bot()
    call.at(250)
    call.vad(True)
    for tick in range(300, 651, 50):
        call.at(tick)
        call.audio(manual.SAMPLE)
    # Stress just the reference pool. These are synthetic publications,
    # not a claim about the rate at which a speaker could play them.
    call.at(670)
    for _ in range(joins):
        reference.add("take 40 per", reply="next")
        reference.add("cent", reply="next")
    call.at(710)
    call.vad(False)
    call.at(720)
    call.receive(phrase, idx=0, bounds=(0, 12800))
    call.at(740)
    call.bot(False)
    call.at(3020)
    _check_output_credit(call, echo=True)


# Round 12. Check what reaches the conversation, including a final admitted by
# the provider while there is no second local VAD episode.
def _quiet_answer_after_a_turn(call, *, bursts):
    _script_local_detector(call)
    call.at(150)
    call.vad(True)
    _through_gate(call, 200)
    call.at(620)
    call.vad(False)
    call.at(680)
    call.receive("check the hatch hinge", idx=0, bounds=(0, 12800))
    # The first turn closes at 1120. One short pulse every 300 ms is
    # enough to keep the gate open without a second Silero start.
    for index, tick in enumerate(range(700, 2500, 50)):
        _through_gate(call, tick, sound=bursts and index % 6 == 5, duration=50)
    call.at(2500)
    start = call.socket.received
    call.provider(True, idx=1)
    _through_gate(call, 2550)
    _through_gate(call, 2950, sound=False, duration=100)
    call.at(3040)
    call.provider(False, idx=1, at_byte=start + 12800)
    return start


def _deliver_quiet_answer(call, start, *, when, reread):
    answer = "read the amber plate"
    if reread:
        return _gate_second_pass(call, when, 1, start, "மஞ்சள் தகடு", answer, reread)
    call.at(when)
    call.receive(answer, idx=1, bounds=(start, start + 12800))
    return []


def _check_quiet_answer(call, batch):
    call.at(7460)
    words = _finish_user_words(call)
    if batch is not None:
        assert batch[0][0] >= 12800 and batch[0][1] == RATE
        assert batch[1:] == ["returned"]
    assert len(call.records("final")) == 2
    assert not call.events("stt_final_missing")
    assert not call.events("stt_final_late")
    assert words == "check the hatch hinge read the amber plate"


@pytest.mark.parametrize("bursts", [False, True], ids=["reopened", "already-open"])
@pytest.mark.parametrize("when", [3249, 3251])
@pytest.mark.parametrize("reread", [0, 550])
def test_new_provider_audio_does_not_need_an_extra_gate_edge(assembled, bursts, when, reread):
    call = assembled
    start = _quiet_answer_after_a_turn(call, bursts=bursts)
    _through_gate(call, 3050, sound=False, duration=200)
    gate = call.pipeline.brain._audio_gate
    assert gate.segments_started == (1 if bursts else 2)
    if when > 3250:
        _through_gate(call, 3250, sound=False, duration=50)
    batch = _deliver_quiet_answer(call, start, when=when, reread=reread)
    if when < 3250:
        _through_gate(call, 3250, sound=False, duration=50)
    assert round((gate.last_speech_at() - call.loop.origin) * 1000) == 3250
    _check_quiet_answer(call, batch if reread else None)


@pytest.mark.parametrize("cycles,step", [(4, 400), (31, 38), (32, 38)])
def test_gate_activity_after_arrival_cannot_evict_the_evidence_for_a_final(assembled, cycles, step):
    call = assembled
    start = _quiet_answer_after_a_turn(call, bursts=False)
    batch = _deliver_quiet_answer(call, start, when=3100, reread=3420)
    # The last two rows deliberately deliver a backlog faster than real time.
    tick = 3110
    for _ in range(cycles):
        for packet in (bytes(12800), manual.SAMPLE * 4):
            call.at(tick)
            call.run(call.pipeline.worker.queue_frame(frames.InputAudioRawFrame(packet, RATE, 1)))
            tick += step
    assert call.pipeline.brain._audio_gate.segments_started == 2 + cycles
    _check_quiet_answer(call, batch)


@pytest.mark.parametrize("edge", ["physical", "logical"])
@pytest.mark.parametrize("count", [63, 64])
def test_a_burst_after_a_late_arrival_cannot_make_it_a_fresh_answer(realtime, edge, count):
    call = realtime
    batch = _quiet_second_pass(call, arrival=2760, delay=3210)
    # Stress the history bound with a queued burst. Each edge is strictly
    # later than the final, whose age at ingress was already 1540 ms.
    for i in range(count):
        start = 2810 + i * 40
        call.at(start)
        if edge == "logical":
            call.run(call.pipeline.worker.queue_frame(frames.UserStoppedSpeakingFrame()))
        else:
            call.vad(True)
            if i + 1 < count:
                call.at(start + 20)
                call.vad(False)
    call.at(6080)
    if edge == "physical":
        call.vad(False)
    call.at(7880)
    words = _finish_user_words(call)
    assert batch == [(12800, RATE), "returned"]
    assert len(call.events("stt_final_late")) == 1
    assert words == ""


def _send_sound_between(call, first, last):
    for tick in range(first, last + 1, 50):
        call.at(tick)
        call.audio(manual.SAMPLE)


@pytest.mark.parametrize("earlier", ["before-start", "claimed-lead", "local-split"])
@pytest.mark.parametrize("delay,tail,answered", [
    pytest.param(3279, 1150, False, id="settles-before-report"),
    pytest.param(3281, 1150, False, id="settles-after-report"),
    pytest.param(3710, 1150, False, id="backlogged"),
    pytest.param(3710, 1150, True, id="late-tail-answered"),
    pytest.param(3710, 500, False, id="short-tail"),
])
def test_only_the_final_covering_the_unanswered_continuation_retires_its_report(
    assembled, earlier, delay, tail, answered,
):
    call = assembled
    batch = _quiet_second_pass(call, delay=delay)
    first = "rotate the purple gear"
    continuation = "also open another case"
    if earlier != "local-split":
        call.at(690)
        lo = call.socket.received
        call.provider(True, idx=1)
        _send_sound_between(call, 740, 990)
        call.at(995)
        lead = (lo, lo + 9600)
        call.provider(False, idx=1, at_byte=lead[1])
        if earlier == "before-start":
            call.at(1030)
            call.receive(first, idx=1, bounds=lead)
    call.at(1100)
    start = call.socket.received
    call.vad(True)
    if earlier == "local-split":
        call.provider(True, idx=1)
    _send_sound_between(call, 1150, 1450)
    if earlier == "local-split":
        call.provider(False, idx=1, at_byte=start + 11200)
        call.receive(first, idx=1, bounds=(start, start + 11200))
    elif earlier == "claimed-lead":
        call.receive(first, idx=1, bounds=lead)
    call.provider(True, idx=2)
    _send_sound_between(call, 1500, 1450 + tail)
    call.at(1510 + tail)
    call.vad(False)
    call.at(1550 + tail)
    rest = (start + 11200, start + 11200 + tail * 32)
    call.provider(False, idx=2, at_byte=rest[1])
    call.receive(continuation, idx=2, partial=True, bounds=rest)
    # For the long tail M2 is at 3960. F1 was on the wire before P2.
    if answered:
        call.at(2960 + tail)
        call.receive(continuation, idx=2, bounds=rest)
    call.at(7250)
    words = _finish_user_words(call)
    assert batch == [(12800, RATE), "returned"]
    assert len(call.records("final")) == 2 + int(answered)
    assert words == "open the other hatch " + first + (" " + continuation if answered else "")
    assert not call.events("stt_final_late")
    reports = [f for f in call.audit.output if type(f) is manual.MISSING]
    assert [f.generation for f in reports] == ([2] if tail == 1150 else [])
    if reports:
        assert reports[0].heard == continuation
    assert len(call.events("stt_repeat_requested")) == int(bool(reports) and not answered)


@pytest.mark.parametrize("lost,offset", [(950, 370), (1150, -1), (1150, 1), (1150, 370)])
def test_words_from_the_replacement_socket_cannot_retire_lost_prefix_audio(
    realtime, lost, offset,
):
    call = realtime
    # One local episode spans the disconnect. Its only final covers the
    # last 400 ms. The first connection heard the prefix but never answered.
    deadline = 1550 + lost + 1300
    batch = _quiet_second_pass(call, delay=deadline + offset - 680)
    call.at(1100)
    start = call.socket.received
    call.vad(True)
    _send_sound_between(call, 1150, 1100 + lost)
    call.receive("move the amber switch", idx=1, partial=True, bounds=(start, start + lost * 32))
    call.at(1102 + lost)
    call.reconnect()
    _send_sound_between(call, 1150 + lost, 1500 + lost)
    call.at(1550 + lost)
    call.vad(False)
    call.at(1600 + lost)
    call.receive("look below it", idx=0, bounds=(0, 12800))
    call.at(7140)
    words = _finish_user_words(call)
    assert batch == [(12800, RATE), "returned"]
    assert len(call.records("final")) == 2
    assert words == "open the other hatch look below it"
    assert [f.generation for f in call.audit.output if type(f) is manual.MISSING] == (
        [2] if lost > 1000 else []
    )
    assert len(call.events("stt_repeat_requested")) == int(lost > 1000)


def _reconnect_with_session_name(call, name):
    # Only session.begin supplies the name. The two transcripts arrive
    # without request_id, even on the fresh-connection control.
    socket = manual.ScriptedSocket
    with call.patch.context() as patch:
        patch.setattr(manual, "ScriptedSocket", lambda _name, callback: socket(name, callback))
        call.reconnect()


@pytest.mark.parametrize("session", [
    "fresh", "stale-named-first", "reuse-name", "empty-first", "empty-second", "empty-same",
])
def test_a_new_socket_can_restart_utterance_numbers_without_eating_a_digit(realtime, session):
    call = realtime
    _script_local_detector(call)
    if session in ("empty-first", "empty-same"):
        call.at(120)
        _reconnect_with_session_name(call, "")
    call.at(150)
    call.vad(True)
    _through_gate(call, 200)
    _through_gate(call, 600, sound=False)
    call.at(1000)
    call.vad(False)
    batch = _gate_second_pass(call, 1050, 0, 0, "ஏழு", "seven", 1350)
    call.at(1150)
    previous = call.socket
    if session == "reuse-name":
        _reconnect_with_session_name(call, previous.request_id)
    elif session == "empty-second":
        _reconnect_with_session_name(call, "")
    elif session != "empty-same":
        call.reconnect()
    call.at(1300)
    start = call.socket.received
    call.vad(True)
    _through_gate(call, 1350)
    _through_gate(call, 1750, sound=False)
    call.at(2150)
    call.vad(False)
    call.at(2210)
    if session == "stale-named-first":
        stale = previous.message("stale marker", idx=4, bounds=(0, 12800), named=True)
        call.socket.inbox.put_nowait(stale)
        call.loop.drain()
    call.receive("seven five", idx=int(previous is call.socket), bounds=(start, start + 12800))
    call.at(7710)
    words = _finish_user_words(call)
    assert [e["reason"] for e in call.events("stt_realtime_transcript_dropped")] == (
        ["stale_connection"] if session == "stale-named-first" else []
    )
    assert batch == [(24000, RATE), "returned"]
    assert call.pipeline.brain._audio_gate.segments_started == 2
    assert len(call.records("final")) == 2
    assert not call.events("stt_final_late")
    assert words == "seven seven five"
    assert not call.events("stt_cumulative_final_merged")


@pytest.mark.parametrize("pieces", [
    pytest.param(("Set probe no.", "+ twenty", "per cent"), id="sign-with-word"),
    pytest.param(("Set probe no. +", "twenty", "per cent"), id="sign-before-word"),
    pytest.param(("Set probe no.", "+20", "per cent"), id="written-amount"),
])
@pytest.mark.parametrize("changed", [False, True], ids=["same", "opposite"])
def test_signed_measure_after_an_abbreviation_retains_its_proof(realtime, pieces, changed):
    _joined_return(
        realtime, pieces, "Set probe no. " + ("-20%" if changed else "+20%"),
        evidence="renewed", echo=not changed,
    )


@pytest.mark.parametrize("pieces", [
    pytest.param(("Guard hatana mana.", "+40 mm gap chahiye"), id="whole-measure"),
    pytest.param(("Guard hatana mana.", "+40", "mm gap chahiye"), id="completed-measure"),
    pytest.param(("Guard hatana mana.", "plus forty", "mm gap chahiye"), id="spelled-sign"),
    pytest.param(("Guard hatana mana!", "+40", "mm gap chahiye"), id="hard-end"),
])
def test_completing_a_signed_measure_restores_the_preceding_sentence_boundary(realtime, pieces):
    # Cover the whole reply. The second piece alone could be a dialling
    # prefix. With the unit present the parsed measure begins with "plus".
    _joined_return(realtime, pieces, "Guard hatana", echo=False)


@pytest.mark.parametrize("label", ["no.", "ref."])
def test_an_abbreviation_keeps_its_original_polarity_for_older_audio(assembled, label):
    call = assembled
    reference = call.stt._spoken_text
    call.at(220)
    reference.add("panel " + label, reply="measure")
    capture = call.loop.time()
    earlier = reference.as_of()
    call.at(510)
    reference.add("40 per", reply="measure")
    call.at(680)
    reference.add("cent", reply="measure")
    previous = reference.as_of(moment=capture)
    call.finish()
    # Exclude the validity interval itself. Resolving an abbreviation
    # cannot turn an ordinary noun into a negation at an earlier instant.
    assert [entry[:6] for entry in previous] == [entry[:6] for entry in earlier]


# Round 13. Decide freshness on the actual input and recovery on the user
# words and repeat count. A provider partial is never a second local start.
@pytest.mark.parametrize("start_kind", ["none", "open", "closed", "later"])
@pytest.mark.parametrize("located", [False, True], ids=["no-range", "positioned"])
def test_a_native_partial_only_becomes_a_local_lead_when_claimed(assembled, start_kind, located):
    call = assembled
    start = _quiet_answer_after_a_turn(call, bursts=True)
    bounds = start, start + 12800
    answer = "read the amber plate"
    call.at(3050)
    call.receive(answer, idx=1, bounds=bounds, partial=True)
    claimed = start_kind in ("open", "closed")
    if claimed:
        call.at(3070)
        call.vad(True)
        if start_kind == "closed":
            call.at(3150)
            call.vad(False)
    call.at(3170)
    call.receive(answer, idx=1, bounds=bounds, positions=located)
    if start_kind == "later":
        call.at(3220)
        call.vad(True)
    if start_kind in ("open", "later"):
        call.at(3340)
        call.vad(False)
    call.at(8100)
    words = _finish_user_words(call)
    finals = [f for f in call.audit.output if type(f) is frames.TranscriptionFrame]
    assert [f.speech_generation for f in finals] == [1, 2 if claimed else None]
    assert not call.events("stt_final_missing")
    assert not call.events("stt_repeat_requested")
    # After the late window a partial's positions, like a later local
    # start, are not independent evidence for an unlocated final.
    fresh = located or claimed
    assert len(call.events("stt_final_late")) == int(not fresh)
    assert words == "check the hatch hinge" + (" " + answer if fresh else "")


@pytest.mark.parametrize("split", [False, True], ids=["browser-packet", "split-at-sound"])
@pytest.mark.parametrize("quiet_packets,end_ms", [(0, 0), (0, 16), (0, 20), (0, 22), (5, 16)])
def test_only_sound_in_the_final_range_can_reopen_a_closed_turn(
    assembled, split, quiet_packets, end_ms,
):
    from voice_runtime.serializer import RawPCMSerializer

    call = assembled
    codec = RawPCMSerializer()
    _script_local_detector(call)

    async def feed(packet):
        await call.pipeline.worker.queue_frame(await codec.deserialize(packet))

    def send(tick, packet):
        call.at(tick)
        call.run(feed(packet))

    # 512 samples per browser message. One continuous gate opening. The
    # previous logical turn closes between the 1102 and 1134 packets.
    packet = manual.SAMPLE[:1024]
    call.at(150)
    call.vad(True)
    for i in range(12):
        send(200 + i * 32, packet)
    call.at(620)
    call.vad(False)
    call.at(680)
    call.receive("check the hatch hinge", idx=0, bounds=(0, 12 * 1024))
    call.at(714)
    lo = call.socket.received
    call.provider(True, idx=1)
    for i in range(12):
        send(750 + i * 32, packet)
    for i in range(quiet_packets):
        send(1134 + i * 32, bytes(1024))
    edge = lo + (12 + quiet_packets) * 1024
    at = 1134 + 32 * quiet_packets
    head, tail = bytes(20 * 32), packet[20 * 32:]
    for piece in ((head, tail) if split else (head + tail,)):
        send(at, piece)
    # Later sound keeps the gate open. It cannot supply evidence to F1.
    pulse = (6200).to_bytes(2, "little") * 512
    send(at + 32, pulse)
    send(at + 64, pulse)
    call.at(at + 70)
    hi = edge + end_ms * 32
    call.provider(False, idx=1, at_byte=hi)
    for i, tick in enumerate(range(at + 96, 2860, 32)):
        send(tick, pulse if i % 7 < 3 else bytes(1024))
    call.at(2860)
    assert call.audit.stops == [1120 * MS]
    gate = call.pipeline.brain._audio_gate
    assert gate.segments_started == 1
    assert not gate.speech_marked_between(call.loop.origin + 1.120, call.loop.time())
    wire = b"".join(call.socket.chunks)
    assert wire[edge:edge + 1024] == head + tail
    assert any(wire[lo + 12 * 1024:hi]) == (end_ms > 20)
    call.receive("tap the cobalt switch", idx=1, bounds=(lo, hi))
    call.at(6710)
    words = _finish_user_words(call)
    assert len(call.records("final")) == 2
    assert len(call.events("stt_final_late")) == int(end_ms <= 20)
    assert words == "check the hatch hinge" + (" tap the cobalt switch" if end_ms > 20 else "")


@pytest.mark.parametrize("located", [False, True], ids=["bound-no-range", "positioned"])
@pytest.mark.parametrize("offset", [-60, 60], ids=["before-watch", "after-watch"])
@pytest.mark.parametrize("gap,covered", [(950, False), (1000, False), (1050, False), (1050, True)])
def test_a_claimed_lead_only_pays_for_its_part_while_an_earlier_read_waits(
    assembled, located, offset, gap, covered,
):
    call = assembled
    deadline = 1160 + gap + 1300
    batch = _quiet_second_pass(call, delay=deadline + 370 - 680)
    call.at(690)
    lo = call.socket.received
    call.provider(True, idx=1)
    _send_sound_between(call, 740, 990)
    call.at(995)
    lead = lo, lo + 9600
    call.provider(False, idx=1, at_byte=lead[1])
    first = "touch the mauve panel"
    call.at(1030)
    call.receive(first, partial=True, idx=1, bounds=lead)
    call.at(1100)
    rest = call.socket.received
    call.vad(True)
    call.provider(True, idx=2)
    _send_sound_between(call, 1150, 1100 + gap)
    call.at(1160 + gap)
    call.vad(False)
    call.at(1190 + gap)
    call.provider(False, idx=2, at_byte=rest + gap * 32)
    call.at(deadline + offset)
    call.receive(first, idx=1, positions=located, bounds=lead)
    if covered:
        call.at(deadline + 155)
        call.receive("look below it", idx=2, bounds=(rest, rest + gap * 32))
    call.at(7600)
    words = _finish_user_words(call)
    assert batch == [(12800, RATE), "returned"]
    assert words == "open the other hatch " + first + (" look below it" if covered else "")
    assert not call.events("stt_final_late")
    assert [f.speech_generation for f in call.audit.output if type(f) is frames.TranscriptionFrame] == (
        [1, 2] + ([2] if covered else [])
    )
    # The watch sees either a wholly unanswered speech or just its tail.
    reported = offset > 0 or gap > 1000
    assert [f.generation for f in call.audit.output if type(f) is manual.MISSING] == (
        [2] if reported else []
    )
    assert len(call.events("stt_repeat_requested")) == int(gap > 1000 and not covered)


@pytest.mark.parametrize("lost,offset", [(950, 60), (1000, 60), (1050, -60), (1050, 60)])
def test_an_index_reset_twice_does_not_reset_final_order_while_a_report_waits(realtime, lost, offset):
    call = realtime
    deadline = 1550 + lost + 1300
    batch = _quiet_second_pass(call, delay=deadline + 370 - 680)
    call.at(1100)
    start = call.socket.received
    call.vad(True)
    _send_sound_between(call, 1150, 1100 + lost)
    call.receive("move the green wheel", idx=1, partial=True, bounds=(start, start + lost * 32))
    call.at(1102 + lost)
    call.reconnect()
    call.reconnect()
    _send_sound_between(call, 1150 + lost, 1500 + lost)
    call.at(1550 + lost)
    call.vad(False)
    call.at(deadline + offset)
    call.receive("look below it", idx=0, bounds=(0, 12800))
    call.at(7140)
    words = _finish_user_words(call)
    assert batch == [(12800, RATE), "returned"]
    assert words == "open the other hatch look below it"
    assert not call.events("stt_final_late")
    order = [type(f) for f in call.audit.output if type(f) in (manual.MISSING, frames.TranscriptionFrame)]
    final = frames.TranscriptionFrame
    assert order == ([final, final, manual.MISSING] if offset < 0 else [final, manual.MISSING, final])
    assert len(call.events("stt_repeat_requested")) == int(lost > 1000)


@pytest.mark.parametrize("session", ["same-socket", "new-name", "reused-name"])
def test_two_spoken_identical_digits_are_distinct_even_if_the_session_name_repeats(realtime, session):
    call = realtime
    _script_local_detector(call)
    for i, onset in enumerate((150, 1300)):
        if i:
            call.at(1150)
            if session == "reused-name":
                _reconnect_with_session_name(call, call.socket.request_id)
            elif session == "new-name":
                call.reconnect()
        call.at(onset)
        lo = call.socket.received
        call.vad(True)
        _through_gate(call, onset + 50)
        _through_gate(call, onset + 450, sound=False)
        call.at(onset + 850)
        call.vad(False)
        call.at(onset + 910)
        idx = i if session == "same-socket" else 0
        call.receive("seven", idx=idx, bounds=(lo, lo + 12800))
    call.at(7710)
    words = _finish_user_words(call)
    assert call.pipeline.brain._audio_gate.segments_started == 2
    assert len(call.records("final")) == 2
    assert not call.events("stt_final_late")
    assert not call.events("stt_cumulative_final_merged")
    assert not call.events("stt_duplicate_final_dropped")
    assert words == "seven seven"


@pytest.mark.parametrize("lead", [False, True], ids=["earlier-episode", "claimed-lead"])
@pytest.mark.parametrize("located", [False, True], ids=["no-range", "positioned"])
@pytest.mark.parametrize("during", [False, True], ids=["closed", "open"])
def test_a_known_provider_end_cannot_move_into_later_local_speech(assembled, lead, located, during):
    call = assembled
    call.at(130)
    call.provider(True, idx=0)
    _send_sound_between(call, 180, 480)
    text = "close the side hatch"
    bounds = 0, 11200
    call.at(490)
    call.receive(text, idx=0, partial=True, bounds=bounds)
    call.at(500)
    call.provider(False, idx=0, at_byte=bounds[1])
    onset = 600 if lead else 1200
    if not lead:
        for tick in range(530, 1181, 50):
            call.at(tick)
            call.audio(bytes(len(manual.SAMPLE)))
    call.at(onset)
    call.vad(True)
    _send_sound_between(call, onset + 50, onset + 250)
    if during:
        call.receive(text, idx=0, bounds=bounds, positions=located)
    _send_sound_between(call, onset + 300, onset + 350)
    call.at(onset + 380)
    call.vad(False)
    if not during:
        call.at(onset + 450)
        call.receive(text, idx=0, bounds=bounds, positions=located)
    call.at(7210)
    words = _finish_user_words(call)
    assert [f.text for f in call.audit.output if type(f) is frames.InterimTranscriptionFrame] == [text]
    # In the separated arm even the end reported by the provider precedes
    # the new speech's pre-roll. Only a true lead can pay for that speech.
    assert words == (text if lead else "")
    assert len(call.records("final")) == int(lead)
    assert len(call.events("stt_final_missing")) == int(not lead)
    assert len(call.events("stt_repeat_requested")) == int(not lead)


@pytest.mark.parametrize("claim", [False, True], ids=["only-provider", "new-local-owner"])
@pytest.mark.parametrize("arrival", [2430, 3030], ids=["before-report", "after-report"])
def test_a_fresh_correction_on_a_new_socket_supersedes_the_previous_loss(assembled, claim, arrival):
    call = assembled
    batch = _quiet_second_pass(call, delay=2900)
    call.at(1030)
    start = call.socket.received
    call.vad(True)
    _send_sound_between(call, 1080, 1380)
    call.at(1430)
    call.vad(False)
    call.at(1490)
    call.receive("check a different bin", idx=1, partial=True, bounds=(start, start + 11200))
    call.at(1570)
    call.reconnect()

    # This answer was captured wholly after the lost speech stopped. It
    # arrives on either side of 2730, always before the old read settles.
    call.at(1680)
    call.provider(True, idx=0)
    _send_sound_between(call, 1730, 2080)
    call.at(2085)
    call.provider(False, idx=0, at_byte=12800)
    if claim:
        call.at(2090)
        call.vad(True)
        call.at(2160)
        call.vad(False)
    call.at(arrival)
    call.receive("I meant the green shelf", idx=0, bounds=(0, 12800))
    call.at(7180)
    words = _finish_user_words(call)
    assert batch == [(12800, RATE), "returned"]
    assert words == "open the other hatch I meant the green shelf"
    assert len(call.records("final")) == 2
    assert not call.events("stt_final_late")
    assert not call.events("stt_repeat_requested")


# Round 14. Compare the audio interval the server actually names, including
# when only part of a web packet belongs to that interval.
@pytest.mark.parametrize("split", [False, True], ids=["browser-packet", "split-at-silence"])
@pytest.mark.parametrize("start,partial,changed", [
    pytest.param(14, True, False, id="actual-overlap"),
    pytest.param(16, True, False, id="first-silent-sample"),
    pytest.param(20, False, False, id="inside-silence"),
    pytest.param(32, False, False, id="next-packet"),
    pytest.param(14, False, True, id="changed-answer"),
])
def test_the_sound_before_a_native_result_cannot_make_the_answer_echo(
    assembled, split, start, partial, changed,
):
    from voice_runtime.serializer import RawPCMSerializer

    call = assembled
    _script_local_detector(call)
    codec = RawPCMSerializer()

    async def feed(packet):
        await call.pipeline.worker.queue_frame(await codec.deserialize(packet))

    def send(tick, packet):
        call.at(tick)
        call.run(feed(packet))

    call.at(110)
    call.stt._spoken_text.add("Choose silver lamp or copper tray")
    call.at(120)
    call.bot()
    call.at(1950)
    call.bot(False)  # return guard ends at 2550
    earlier = (6500).to_bytes(2, "little") * 512
    for i in range(8):
        send(2278 + 32 * i, earlier)
    call.at(2520)
    call.vad(True)
    head = (6200).to_bytes(2, "little") * 256
    tail = bytes(512)
    for packet in ((head, tail) if split else (head + tail,)):
        send(2534, packet)
    call.at(2544)
    call.provider(True, idx=0)
    later = (5400).to_bytes(2, "little") * 512
    for i in range(16):
        send(2566 + 32 * i, later)
    call.at(3260)
    call.vad(False)

    # A single gate opening, identical bytes and timestamps either way.
    # Earlier energy can end at the first sample of the provider range.
    wire = b"".join(call.socket.chunks)
    lo, hi = (256 + start) * 32, 800 * 32
    assert call.pipeline.brain._audio_gate.segments_started == 1
    assert wire[:hi] == 8 * earlier + head + tail + 16 * later
    assert any(wire[lo:288 * 32]) == (start < 16)
    call.at(3290)
    call.provider(False, idx=0, at_byte=hi)
    answer = "blue tray" if changed else "copper tray"
    call.at(3320)
    if partial:
        call.receive(answer, idx=0, bounds=(lo, hi), partial=True)
    call.receive(answer, idx=0, bounds=(lo, hi))
    call.at(6030)
    words = _finish_user_words(call)
    echo = start < 16 and not changed
    assert words == ("" if echo else answer)
    assert len(call.records("final")) == int(not echo)
    assert len(call.records("interim")) == int(partial and not echo)
    assert [e["reason"] for e in call.events("stt_realtime_transcript_dropped")] == (
        ["echo_text"] * (1 + int(partial)) if echo else []
    )
    assert not call.events("stt_final_missing")


@pytest.mark.parametrize("piece,swaps", [
    ("sent", 1), ("kept", 1), ("both", 1), ("sent", 2), ("kept", 2),
])
def test_only_sound_in_the_unsent_tail_moves_to_the_new_connection(realtime, piece, swaps):
    call = realtime
    answer = "copper tray"
    call.at(110)
    call.stt._spoken_text.add("Choose silver lamp or copper tray")
    call.at(120)
    call.bot()
    call.at(950)
    call.bot(False)
    call.at(1450)
    call.vad(True)
    first = manual.SAMPLE[:32 * 32]
    prefix = first[:18 * 32] if piece != "kept" else bytes(18 * 32)
    suffix = first[18 * 32:] if piece != "sent" else bytes(14 * 32)
    call.at(1486)
    call.audio(first)
    call.at(1518)
    captured = call.loop.time()
    call.audio(prefix + suffix)
    # 50 ms went out, crossing the 32 ms packet boundary. The next
    # connection must describe just the 14 ms from this packet it sends.
    assert b"".join(call.socket.chunks) == first + prefix
    for i in range(swaps):
        call.at(1523 + 2 * i)
        call.reconnect()
    native_mode = isinstance(call, NativeCall)
    if native_mode:
        call.at(1528)
        call.provider(True, idx=0)
    for i in range(12):
        call.at(1558 + 32 * i)
        call.audio(first)
    call.at(2130)
    call.vad(False)
    end = len(suffix) + 12 * len(first)
    assert b"".join(call.socket.chunks)[:end] == suffix + first * 12
    if native_mode:
        call.at(2175)
        call.provider(False, idx=0, at_byte=end)
    last = call.stt._last_sound((0, len(suffix)))
    call.at(2220)
    call.receive(answer, idx=0, bounds=(0, end))
    call.at(6100)
    words = _finish_user_words(call)
    assert (last, words) == (
        (True, captured if any(suffix) else None), "" if any(suffix) else answer,
    )
    assert len(call.records("final")) == int(not any(suffix))


@pytest.fixture
def awaiting_session(monkeypatch, record_property):
    yield from manual.worker_script(manual.DeferredBegin, monkeypatch, record_property)


@pytest.mark.parametrize("sound", ["trimmed", "kept", "both"])
def test_trimming_the_preconnect_buffer_rebases_the_first_retained_sample(awaiting_session, sound):
    call = awaiting_session
    call.at(1450)
    call.vad(True)
    call.at(1518)
    captured = call.loop.time()
    head = manual.SAMPLE[:18 * 32] if sound != "kept" else bytes(18 * 32)
    tail = manual.SAMPLE[:14 * 32] if sound != "trimmed" else bytes(14 * 32)
    call.audio(head + tail)
    # Feed 6018 ms in total. The 6 s bound falls inside the first packet.
    call.at(1558)
    call.audio(manual.SAMPLE[:36 * 32])
    _send_sound_between(call, 1608, 7508)
    call.at(7530)
    call.ready()
    call.at(7680)
    call.vad(False)
    wire = b"".join(call.socket.chunks)
    assert len(wire) == 6 * RATE * 2
    assert wire[:len(tail)] == tail
    last = call.stt._last_sound((0, len(tail)))
    call.at(7750)
    call.receive("move the marker", idx=0)
    call.at(10800)
    assert _finish_user_words(call) == "move the marker"
    assert last == (True, captured if any(tail) else None)


@pytest.mark.parametrize("socket", ["same", "fresh", "reused-name"])
@pytest.mark.parametrize("replay", ["wire", "brain"])
def test_replays_and_new_digits_while_two_rereads_settle(realtime, socket, replay):
    from copy import copy

    call = realtime
    _script_local_detector(call)
    digit = "ஐந்து"

    def send(idx, offset):
        event = call.socket.message(digit, idx=idx, bounds=(offset, offset + 12800))
        event["language"] = "ta-IN"
        call.socket.inbox.put_nowait(event)
        call.loop.drain()

    def repeat(frame, idx, offset):
        if replay == "wire":
            send(idx, offset)
        else:
            call.run(call.pipeline.brain.queue_frame(copy(frame)))

    call.at(150)
    call.vad(True)
    _through_gate(call, 200)
    _through_gate(call, 600, sound=False)
    call.at(1000)
    call.vad(False)
    batch = _gate_second_pass(call, 1050, 0, 0, digit, "five", 1350)
    call.at(1070)
    first, = (x for x in call.audit.output if type(x) is frames.TranscriptionFrame)
    call.run(call.pipeline.worker.queue_frame(frames.InterruptionFrame()))
    repeat(first, 0, 0)

    # Keep the first re-read outstanding while a fresh digit with identical
    # raw spelling arrives. Replay each event within its own epoch.
    call.at(1150)
    if socket == "reused-name":
        _reconnect_with_session_name(call, call.socket.request_id)
    elif socket == "fresh":
        call.reconnect()
    start = call.socket.received
    idx = int(socket == "same")
    call.at(1300)
    call.vad(True)
    _through_gate(call, 1350)
    _through_gate(call, 1750, sound=False)
    call.at(2150)
    call.vad(False)
    call.at(2210)
    send(idx, start)
    second = [x for x in call.audit.output if type(x) is frames.TranscriptionFrame][-1]
    settling = call.pipeline.brain._segments_settling
    call.at(2220)
    repeat(second, idx, start)
    call.at(7910)
    words = _finish_user_words(call)
    assert first.utterance_identity != second.utterance_identity
    assert settling == 2 and batch == [(24000, RATE), (25600, RATE), "returned", "returned"]
    assert len(call.events("stt_segment_resumed_after_interruption")) == 1
    assert len(call.events("stt_duplicate_final_dropped")) == (2 if replay == "brain" else 0)
    assert [e["reason"] for e in call.events("stt_realtime_transcript_dropped")] == (
        ["duplicate_final"] * 2 if replay == "wire" else []
    )
    assert len(call.records("final")) == 2
    assert not call.events("stt_cumulative_final_merged")
    assert not call.events("stt_final_late")
    assert words == "five five"


@pytest.mark.parametrize("owner", ["bound-first", "claimed-second", "neither"])
@pytest.mark.parametrize("positioned", [False, True], ids=["known-end-only", "full-range"])
@pytest.mark.parametrize("during", [True, False], ids=["local-open", "local-closed"])
def test_a_provider_result_between_spans_cannot_pay_for_either_of_them(
    assembled, owner, positioned, during,
):
    call = assembled
    first, middle = "earlier panel", "extend the ladder"
    call.at(130)
    call.vad(True)
    call.at(140)
    call.provider(True, idx=0)
    _send_sound_between(call, 180, 330)
    call.at(350)
    call.receive(first, idx=0, partial=True, bounds=(0, 6400))
    call.at(380)
    call.vad(False)
    call.at(390)
    call.provider(False, idx=0, at_byte=6400)
    # Leave L1 owed. P1 is entirely after L1 and its native padding.
    lo = call.socket.received
    call.at(430)
    call.provider(True, idx=1)
    _send_sound_between(call, 480, 630)
    hi = call.socket.received
    assert (lo, hi) == (1400 * 32, 1600 * 32)
    call.at(640)
    call.receive(middle, idx=1, partial=True, bounds=(lo, hi))
    call.at(650)
    call.provider(False, idx=None, at_byte=hi)  # one open provider episode
    lead = owner == "claimed-second"
    if not lead:
        for tick in range(680, 1231, 50):
            call.at(tick)
            call.audio(bytes(len(manual.SAMPLE)))
    start = 740 if lead else 1250
    call.at(start)
    call.vad(True)
    _send_sound_between(call, start + 50, start + 200)
    if not during:
        call.at(start + 250)
        call.vad(False)
    call.at(start + (210 if during else 290))
    if owner == "bound-first":
        call.receive(first, idx=0, bounds=(0, 6400), positions=positioned)
    else:
        call.receive(middle, idx=1, bounds=(lo, hi), positions=positioned)
    if during:
        call.at(start + 250)
        call.vad(False)

    call.at(6320)
    words = _finish_user_words(call)
    delivered = [
        (x.speech_generation, x.text) for x in call.audit.output
        if type(x) is frames.TranscriptionFrame
    ]
    expected = {"bound-first": [(1, first)], "claimed-second": [(2, middle)], "neither": []}
    assert delivered == expected[owner]
    assert words == " ".join(text for _, text in expected[owner])
    assert [x.generation for x in call.audit.output if type(x) is manual.MISSING] == (
        [] if lead else [2]
    )
    assert [e["reason"] for e in call.events("stt_realtime_transcript_dropped")] == (
        ["no_vad_speech"] if owner == "neither" else []
    )


@pytest.mark.parametrize("shape", ["one-packet", "two-edges", "split-at-sound"])
def test_an_interior_silence_has_no_last_sounding_sample(native, shape):
    # The two boundary samples have energy in opposite bytes of 16-bit PCM.
    # Sliding either edge by one sample must include exactly that sample.
    head = b"\x00\x01" * 128
    gap = bytes(512)
    tail = b"\x01\x00" * 128
    packets = {
        "one-packet": [head + gap + tail],
        "two-edges": [head + gap[:256], gap[256:] + tail],
        "split-at-sound": [head, gap, tail],
    }[shape]
    times = []
    for i, part in enumerate(packets):
        native.at(150 + 32 * i)
        times.append(native.loop.time())
        native.audio(part)
    native.at(250)
    native.audio(bytes(576))
    wire = b"".join(native.socket.chunks)
    assert wire == head + gap + tail + bytes(576)
    lo, hi = len(head), len(head + gap)
    assert not any(wire[lo:hi])
    last = native.stt._last_sound
    assert last((lo - 2, hi)) == (True, times[0])
    assert last((lo, hi + 2)) == (True, times[-1])
    assert last((lo - 2, hi + 2)) == (True, times[-1])
    assert last((lo, hi)) == (True, None)


@pytest.mark.parametrize("end,overlap", [
    pytest.param(448, False, id="before-next-packet"),
    pytest.param(450, False, id="wire-ends-in-silence"),
    pytest.param(450, True, id="wire-ends-in-sound"),
])
def test_buffered_audio_beyond_the_socket_cannot_veto_a_stable_interruption(
    realtime, end, overlap,
):
    call = realtime
    answer = "copper tray"
    call.at(120)
    call.bot()
    call.at(150)
    call.stt._spoken_text.add("Choose silver lamp or copper tray")
    call.at(950)
    call.bot(False)
    # The answer starts in quiet. The local edge arrives just after
    # another stretch of bot audio begins.
    for i in range(14):
        call.at(1580 + i * 32)
        call.audio(manual.SAMPLE[:1024])
    call.at(2034)
    call.bot()
    call.at(2038)
    call.vad(True)
    call.at(2040)
    call.stt._spoken_text.add("Finish with the other choices")
    call.at(2050)
    prefix = manual.SAMPLE[:512] if overlap else bytes(512)
    call.audio(prefix + (2000).to_bytes(2, "little") * 256)
    call.at(2140)
    call.receive(answer, idx=0, partial=True, bounds=(0, 400 * 32))
    call.at(2370)
    # Nine 50 ms sends. Only the first 2 ms of the mixed packet
    # have crossed the wire. Its final 16 ms cannot explain P0.
    wire = b"".join(call.socket.chunks)
    assert len(wire) == 450 * 32
    assert any(wire[448 * 32:]) == overlap
    call.receive(answer, idx=0, partial=True, bounds=(0, end * 32))
    call.at(2450)
    call.vad(False)
    call.at(2650)
    call.receive(answer + " instead", idx=0, bounds=(0, 480 * 32))
    call.at(2850)
    call.bot(False)
    call.at(5700)
    assert _finish_user_words(call) == answer + " instead"
    assert call.audit.cuts == [(2650 if overlap else 2370) * MS]
    assert len(call.records("interim")) == (1 if overlap else 2)
    assert [e["reason"] for e in call.events("stt_realtime_transcript_dropped")] == (
        ["echo_text"] if overlap else []
    )


# Round 15. Native may hear an answer the local detector did not hear.
# A guarded packet can contain sound on only one side of a result edge.
@pytest.mark.parametrize("held_gap", [True, False], ids=["tail-of-guard", "head-of-quiet"])
@pytest.mark.parametrize("start", [14, 16, 20, 32])
def test_provider_only_admission_uses_the_sound_inside_the_guarded_range(
    assembled, held_gap, start,
):
    from voice_runtime.serializer import RawPCMSerializer

    call = assembled
    codec = RawPCMSerializer()
    _script_local_detector(call)

    async def feed(packet):
        await call.pipeline.worker.queue_frame(await codec.deserialize(packet))

    def send(tick, packet):
        call.at(tick)
        call.run(feed(packet))

    call.at(120)
    call.bot()
    call.at(160)
    call.stt._spoken_text.add("Take the red envelope")
    call.at(1950)
    call.bot(False)  # the guard ends at 2550
    old = (6500).to_bytes(2, "little") * 512
    tone = (6200).to_bytes(2, "little") * 256
    gap = bytes(512)
    answer = (5400).to_bytes(2, "little") * 512
    for i in range(8):
        send(2278 + 32 * i, old)
    send(2534, tone + gap if held_gap else tone)
    send(2566, answer if held_gap else gap + answer)
    send(2598, answer)
    call.at(2600)
    call.provider(True, idx=0)
    for i in range(2, 16):
        send(2566 + 32 * i, answer)
    lo, hi = (256 + start) * 32, 800 * 32
    wire = b"".join(call.socket.chunks)
    assert wire == old * 8 + tone + gap + answer * 16
    # Both entire wire images and all nonzero capture times agree.
    # Only the placement of the 16 ms of zeros differs.
    guarded_sound = any(wire[lo:288 * 32])
    assert guarded_sound == (start < 16)
    call.at(3290)
    call.provider(False, idx=None, at_byte=hi)
    text = "select amber shelf"
    call.at(3320)
    call.receive(text, idx=0, bounds=(lo, hi), partial=True)
    call.at(3400)
    call.receive(text, idx=0, bounds=(lo, hi))
    call.at(7000)
    words = _finish_user_words(call)
    assert call.pipeline.brain._audio_gate.segments_started == 1
    assert not call.audit.cuts
    assert words == ("" if guarded_sound else text)
    assert len(call.records("interim")) == len(call.records("final")) == int(not guarded_sound)
    assert [e["reason"] for e in call.events("stt_realtime_transcript_dropped")] == (
        ["no_vad_speech"] if guarded_sound else []
    )


@pytest.mark.parametrize("packet_ms,end_ms,two_releases", [
    (10, 160, False), (20, 80, False), (20, 160, False),
    (25, 80, False), (25, 160, False), (32, 160, False),
    (32, 224, True), (32, 256, True), (32, 288, True), (48, 224, True),
])
def test_packet_count_cannot_turn_an_entirely_guarded_return_into_a_native_answer(
    assembled, packet_ms, end_ms, two_releases,
):
    call = assembled
    text = "skip"

    def release(start, length, level, released, silence):
        for offset in range(0, length, packet_ms):
            call.at(start + offset)
            samples = min(packet_ms, length - offset) * 16
            call.audio(level.to_bytes(2, "little") * samples)
        call.at(released)
        call.audio(bytes(silence * 32))

    call.at(120)
    call.bot()
    call.at(180)
    call.stt._spoken_text.add(text)
    if two_releases:
        call.at(650)
        call.bot(False)
        release(864, 384, 6300, 1260, 16)
        call.at(1290)
        call.bot()
        call.at(1380)
        call.stt._spoken_text.add("Verify the second shape")
        call.at(1880)
        call.bot(False)
        release(2082, 384, 6310, 2481, 16)
    else:
        call.at(1950)
        call.bot(False)
        release(2158, 400, 6300, 2557, 50)

    # The provider starts reporting in quiet. Every sample in its range
    # came from the first release, captured inside the return guard.
    bounds = 0, end_ms * 32
    wire = b"".join(call.socket.chunks)
    assert wire[:bounds[1]] == (6300).to_bytes(2, "little") * (end_ms * 16)
    assert call.stt._captured_under_bot(bounds)
    call.at(2610)
    call.provider(True, idx=0)
    call.at(2640)
    call.provider(False, idx=None, at_byte=bounds[1])
    call.at(2680)
    call.receive(text, idx=0, bounds=bounds, partial=True)
    call.at(2695)
    call.receive(text, idx=0, bounds=bounds)
    call.at(6340)
    assert _finish_user_words(call) == ""
    assert not call.records("interim") and not call.records("final")
    assert not call.events("orchestration_turn")
    assert [e["reason"] for e in call.events("stt_realtime_transcript_dropped")] == ["no_vad_speech"]


def _session_prefix(call, duration_ms, *, silent):
    # Establish a real session coordinate using PCM, without moving any
    # counter or constructing an adapter mark by hand.
    for offset in range(0, duration_ms, 50):
        call.at(120 + offset)
        size = min(50, duration_ms - offset) * 32
        call.audio(bytes(size) if silent else manual.SAMPLE[:size])


@pytest.fixture
def manual_session(monkeypatch, record_property):
    yield from manual.worker_script(manual.ManualCall, monkeypatch, record_property)


@pytest.mark.parametrize("edge,changed", [
    (4000, False), (4020, False), (4040, False), (4060, False), (4020, True),
])
def test_manual_wire_boundary_does_not_borrow_a_byte_of_the_previous_return(
    manual_session, edge, changed,
):
    call = manual_session
    previous = "choose white cord or silver ribbon"
    answer = "emerald pebble" if changed else "silver ribbon"
    _session_prefix(call, edge - 320, silent=False)
    stop = edge + 480
    call.at(stop - 600)
    call.bot()
    call.at(stop - 520)
    call.stt._spoken_text.add(previous)
    call.at(stop - 335)
    call.vad(True)
    for offset in range(0, 320, 20):
        call.at(stop - 320 + offset)
        call.audio(manual.SAMPLE[:640])
    call.at(stop)
    call.vad(False)
    call.at(stop + 60)
    call.bot(False)
    call.at(stop + 120)
    call.receive(previous, idx=0)
    # All the answer audio came in quiet. A new stretch began just before
    # its local detection. Both finals use the socket's own closed ranges.
    for offset in range(0, 400, 20):
        call.at(stop + 750 + offset)
        call.audio((2000).to_bytes(2, "little") * 320)
    call.at(stop + 1160)
    call.bot()
    call.at(stop + 1165)
    call.vad(True)
    call.at(stop + 1190)
    call.stt._spoken_text.add("Pick the side box")
    call.at(stop + 1280)
    call.vad(False)
    lo = edge * 32
    assert call.socket.closed == [(0, lo), (lo, lo + 12800)]
    assert not call.stt._captured_under_bot(call.socket.closed[1])
    call.at(stop + 1350)
    call.receive(answer, idx=1)
    call.at(stop + 1460)
    call.bot(False)
    call.at(stop + 4910)
    assert _finish_user_words(call) == answer
    assert len(call.records("final")) == 1
    assert [e["reason"] for e in call.events("stt_realtime_transcript_dropped")] == ["echo_text"]


@pytest.mark.parametrize("edge,samples", [
    (4000, 0), (4020, -1), (4020, 0), (4020, 1), (4040, 0), (4060, 0),
])
def test_native_answer_start_at_the_first_quiet_sample(assembled, edge, samples):
    call = assembled
    _session_prefix(call, edge - 320, silent=True)
    quiet = edge + 1200
    call.at(quiet - 1100)
    call.bot()
    call.at(quiet - 1080)
    call.stt._spoken_text.add("Choose white cord or silver ribbon")
    call.at(quiet - 600)
    call.bot(False)
    for offset in range(-320, 0, 20):
        call.at(quiet + offset + 1)
        call.audio(manual.SAMPLE[:640])
    call.at(quiet - 3)
    call.vad(True)
    for offset in range(0, 480, 20):
        call.at(quiet + offset + 1)
        call.audio((2300).to_bytes(2, "little") * 320)
        if offset == 0:
            call.at(quiet + 3)
            call.provider(True, idx=0)
    call.at(quiet + 540)
    call.vad(False)
    boundary = edge * 32
    bounds = boundary + samples * 2, boundary + 12800
    wire = b"".join(call.socket.chunks)
    assert wire[boundary - 2:boundary + 2] == manual.SAMPLE[:2] + (2300).to_bytes(2, "little")
    assert call.stt._captured_under_bot(bounds) == (samples < 0)
    call.at(quiet + 555)
    call.provider(False, idx=0, at_byte=bounds[1])
    call.at(quiet + 600)
    call.receive("silver ribbon", idx=0, bounds=bounds, partial=True)
    call.at(quiet + 670)
    call.receive("silver ribbon", idx=0, bounds=bounds)
    call.at(quiet + 4100)
    assert _finish_user_words(call) == ("silver ribbon" if samples >= 0 else "")
    assert len(call.records("interim")) == len(call.records("final")) == int(samples >= 0)


@pytest.mark.parametrize("edge,extra_samples", [
    (4000, 0), (4020, -1), (4020, 0), (4020, 1), (4040, 0), (4060, 0),
])
def test_native_split_remainder_is_strictly_over_one_second_on_the_wire(
    assembled, edge, extra_samples,
):
    call = assembled
    start = edge - 400
    _session_prefix(call, start, silent=True)
    t = 210 + start
    call.at(t)
    call.vad(True)
    call.at(t + 10)
    call.provider(True, idx=0)
    _send_sound_between(call, t + 50, t + 400)
    for i in range(20):
        call.at(t + 450 + 50 * i)
        call.audio(bytes(1600 + (2 * extra_samples if i == 19 else 0)))
    call.at(t + 1430)
    call.vad(False)
    bounds = start * 32, edge * 32
    # The adapter pads by 1200 ms after the local stop in native mode.
    assert call.socket.received - 1200 * 32 - bounds[1] == 32000 + 2 * extra_samples
    call.at(t + 1450)
    call.provider(False, idx=0, at_byte=bounds[1])
    call.at(t + 1500)
    call.receive("press the side latch", idx=0, bounds=bounds)
    call.at(t + 6000)
    assert _finish_user_words(call) == "press the side latch"
    reports = [f.generation for f in call.audit.output if type(f) is manual.MISSING]
    actions = [e["action"] for e in call.events("stt_repeat_requested")]
    assert (reports, actions) == (([1], ["ask_repeat"]) if extra_samples > 0 else ([], []))


@pytest.mark.parametrize("edge", [2010, 2020, 2030, 2040])
@pytest.mark.parametrize("swaps", [1, 2])
def test_a_final_inside_an_in_flight_write_never_splits_a_replayed_sample(
    assembled, edge, swaps,
):
    call = assembled
    call.at(130)
    call.vad(True)
    _send_sound_between(call, 180, 2130)
    cut = (edge - 2000) * 32
    packet = (1600).to_bytes(2, "little") * (cut // 2)
    packet += (2580).to_bytes(2, "little") * (800 - cut // 2)
    buffered = (6700).to_bytes(2, "little") * 256
    first = call.socket
    release = first.stall_next_send("audio_input")
    try:
        call.at(2180)
        call.audio(packet + buffered)
        assert first.received == 2050 * 32
        # The server has the 50 ms packet. The local write is still awaiting
        # completion when the server answers part of it and the socket goes.
        call.at(2210)
        call.receive("take the inner path", idx=0, bounds=(0, edge * 32))
        call.at(2240)
        call.reconnect()
        second = call.socket
        if swaps == 2:
            call.at(2290)
            call.reconnect()
    finally:
        release.set()
        call.loop.drain()
    fresh = (3200).to_bytes(2, "little") * 560
    call.at(2410)
    call.audio(fresh)
    call.at(2560)
    call.vad(False)
    packets = (second.chunks if swaps == 2 else []) + call.socket.chunks
    audio = b"".join(packets)[:-1200 * 32]
    expected = packet[cut:] + buffered + fresh
    end = call.socket.received - 1200 * 32
    call.at(2720)
    call.receive("pick the outer path", idx=0, bounds=(0, end))
    call.at(5930)
    assert _finish_user_words(call) == "take the inner path pick the outer path"
    assert (len(audio), audio == expected, all(len(p) % 2 == 0 for p in packets)) == (
        len(expected), True, True,
    )


@pytest.mark.parametrize("sounding_tail", [False, True])
def test_two_consecutive_writes_in_flight_keep_their_own_capture_edges(
    realtime, sounding_tail,
):
    call = realtime
    first = (3600).to_bytes(2, "little") * 512
    second = (3200).to_bytes(2, "little") * 288 + (2400).to_bytes(2, "little") * 224
    third = (4300).to_bytes(2, "little") * 512
    last = (3800).to_bytes(2, "little") * 64
    last += second[18 * 32:] if sounding_tail else bytes(14 * 32)

    def disconnect_in_write(tick, packet):
        socket = call.socket
        release = socket.stall_next_send("audio_input")
        try:
            call.at(tick)
            call.audio(packet)
            call.at(tick + 3)
            call.reconnect()
        finally:
            release.set()
            call.loop.drain()
        return b"".join(socket.chunks)

    call.at(120)
    call.bot()
    call.at(930)
    call.bot(False)
    call.at(1360)
    call.vad(True)
    call.at(1390)
    call.audio(first)
    sent = disconnect_in_write(1422, second)
    call.at(1454)
    call.audio(third)
    sent_again = disconnect_in_write(1486, last)
    original = first + second + third + last
    assert sent == original[:1600] and sent_again == original[:3200]
    # The first 50 ms was still in flight on socket 1, then written on
    # socket 2. Only the second 50 ms was in flight on socket 2.
    if isinstance(call, NativeCall):
        call.at(1510)
        call.provider(True, idx=0)
    _send_sound_between(call, 1540, 1890)
    call.at(1930)
    call.vad(False)
    expected = original[1600:] + manual.SAMPLE * 8
    assert b"".join(call.socket.chunks)[:len(expected)] == expected
    under = call.stt._captured_under_bot((1600, len(expected)))
    sounded = call.stt._last_sound((1600, 64 * 32))
    if isinstance(call, NativeCall):
        call.at(1960)
        call.provider(False, idx=0, at_byte=len(expected))
    call.at(1990)
    call.receive("roll the other drum", idx=0, bounds=(0, len(expected)))
    call.at(5450)
    assert _finish_user_words(call) == "roll the other drum"
    assert len(call.records("final")) == 1
    assert not call.events("stt_final_missing")
    assert under == sounding_tail
    assert sounded == (True, call.loop.origin + 1.486 if sounding_tail else None)


def test_range_edges_with_sound_only_at_the_seam_of_two_packets(native):
    call = native
    call.at(120)
    call.bot()
    call.at(950)
    call.bot(False)
    call.at(1520)
    call.vad(True)
    # The return guard ends at 1550. Sound spans the middle 32 ms.
    stamps = []
    tone = manual.SAMPLE[:512]
    for tick, packet in ((1534, bytes(512) + tone), (1566, tone + bytes(512))):
        call.at(tick)
        stamps.append(call.loop.time())
        call.audio(packet)
    call.at(1602)
    call.audio(bytes(36 * 32))
    wire = b"".join(call.socket.chunks)
    assert wire == bytes(512) + tone * 2 + bytes(52 * 32)
    # Probe one sample to either side of the sound and packet edges.
    edges = (0, 510, 512, 514, 1022, 1024, 1026, 1534, 1536, 1538, 2048)
    for lo in edges:
        for hi in edges:
            if lo < hi:
                guarded = any(wire[lo:min(hi, 1024)])
                quiet = any(wire[max(lo, 1024):hi])
                when = stamps[1] if quiet else stamps[0] if guarded else None
                assert call.stt._captured_under_bot((lo, hi)) == guarded
                assert call.stt._last_sound((lo, hi)) == (True, when)
    call.at(1620)
    call.vad(False)


# Round 16. The socket speaks in seconds. Only the reported timestamp,
# never the PCM written on the wire, can sit between two sample positions.
def _end_at_sample(call, position):
    assert 0 <= position * 2 <= call.socket.received
    call.socket.inbox.put_nowait({
        "event": "vad.speech_end", "speech_end_s": position / RATE,
    })
    call.loop.drain()


def _result_at_samples(call, text, lo, hi, *, partial=False):
    assert 0 <= lo < hi <= call.socket.received / 2
    msg = call.socket.message(text, idx=0, partial=partial, positions=False)
    msg.update(speech_start_s=lo / RATE, speech_end_s=hi / RATE)
    call.socket.inbox.put_nowait(msg)
    call.loop.drain()


@pytest.mark.parametrize("offset,shift", [
    (-0.51, -1), (-0.50, 0), (0, 0), (0.49, 0), (0.50, 0), (0.51, 1),
])
def test_a_fractional_end_cannot_take_half_of_a_return_sample(realtime, offset, shift):
    call = realtime
    answer = "teal receipt"
    call.at(120)
    call.bot()
    call.at(150)
    call.stt._spoken_text.add("Choose pink box or teal receipt")
    call.at(950)
    call.bot(False)
    call.at(1570)
    call.vad(True)
    _send_sound_between(call, 1580, 1930)
    if isinstance(call, NativeCall):
        call.at(1955)
        call.provider(True, idx=0)
    call.at(1956)
    call.bot()
    call.at(1970)
    call.stt._spoken_text.add("Show the options")
    _send_sound_between(call, 1980, 2030)
    call.at(2060)
    call.vad(False)
    # The quiet 400 ms end on an even sample. At this mark either exact
    # half-sample tie rounds to it. The next sample is under the bot.
    end = 6400 + offset
    hi = (6400 + shift) * 2
    if isinstance(call, NativeCall):
        call.at(2100)
        _end_at_sample(call, end)
        provider_end = call.stt._provider_episodes[0].end_pos
    call.at(2210)
    _result_at_samples(call, answer, 0, end)
    call.at(2500)
    call.bot(False)
    call.at(6200)
    assert _finish_user_words(call) == ("" if shift > 0 else answer)
    if isinstance(call, NativeCall):
        assert provider_end == hi
    assert [e["reason"] for e in call.events("stt_realtime_transcript_dropped")] == (
        ["echo_text"] if shift > 0 else []
    )
    assert not call.events("stt_final_missing")


@pytest.mark.parametrize("mark,offset,shift", [
    (6400, -0.51, -1), (6400, -0.5, 0), (6400, 0, 0), (6400, 0.5, 0), (6400, 0.51, 1),
    (6401, -0.5, -1), (6401, -0.49, 0), (6401, 0, 0), (6401, 0.49, 0), (6401, 0.5, 1),
])
def test_unkeyed_end_exactly_at_the_first_local_mark_cannot_claim_it(
    assembled, mark, offset, shift,
):
    call = assembled
    call.at(110)
    call.provider(True, idx=0)
    _send_sound_between(call, 150, 450)
    call.at(500)
    older = call.loop.time()
    call.audio(manual.SAMPLE + manual.SAMPLE[:2 * (mark - 6400)])
    call.at(780)
    newer = call.loop.time()
    call.audio(manual.SAMPLE * 2)
    call.at(885)
    call.audio(manual.SAMPLE * 2)
    call.at(955)
    _end_at_sample(call, mark + offset)
    end = call.stt._provider_episodes[0].end_pos
    call.at(1070)
    call.vad(True)
    span = call.stt._span
    placement = (span.start_pos, span.led_by, span.lead_end, call.stt._capture_time(end))
    call.at(1130)
    _result_at_samples(call, "mark the upper box", 0, mark + offset)
    _send_sound_between(call, 1160, 1210)
    call.at(1290)
    call.vad(False)
    call.at(1340)
    call.receive("store the next parcel", idx=1, bounds=(2 * mark, 2 * mark + 9600))
    call.at(4750)
    words = _finish_user_words(call)
    lead = shift > 0
    assert end == (mark + shift) * 2
    assert placement == (2 * mark, 0 if lead else None, end if lead else None, newer if lead else older)
    assert words == ("mark the upper box " if lead else "") + "store the next parcel"
    assert [f.speech_generation for f in call.audit.output if type(f) is frames.TranscriptionFrame] == (
        [1, 1] if lead else [1]
    )
    assert len(call.events("orchestration_turn")) == 1
    assert not call.events("stt_final_missing")


@pytest.mark.parametrize("widths", [(64,), (32, 32), (24, 16, 24)], ids=["one", "two", "three"])
@pytest.mark.parametrize("start,guarded", [
    (224 * 16, True), (3840 - 0.51, True), (3840 - 0.50, False), (3840, False), (256 * 16, False),
])
def test_native_guarded_sound_can_straddle_packet_edges(assembled, widths, start, guarded):
    call = assembled
    text = "route the metal sphere"
    call.at(120)
    call.bot()
    call.at(152)
    call.stt._spoken_text.add(text)
    call.at(950)
    call.bot(False)
    block = manual.SAMPLE[:1024]
    for i in range(6):
        call.at(1294 + i * 32)
        call.audio(block)
    # Sound in [208,240) ms. Every partition contains some sound in
    # each packet, so the ring sends exactly the same bytes in all three.
    seam = bytes(512) + block + bytes(512)
    at = 0
    for width in widths:
        call.at(1486 + at)
        call.audio(seam[32 * at:32 * (at + width)])
        at += width
    answer = (3750).to_bytes(2, "little") * 512
    for i in range(17):
        call.at(1552 + i * 32)
        call.audio(answer)
        if i == 2:
            call.at(1617)
            call.provider(True, idx=0)
    end = 800 * 16
    assert b"".join(call.socket.chunks) == block * 6 + seam + answer * 17
    call.at(2080)
    _result_at_samples(call, text, start, end, partial=True)
    for i in range(33):
        call.at(2096 + 32 * i)
        call.audio(bytes(1024))
    call.at(3180)
    _end_at_sample(call, end)
    call.at(3270)
    _result_at_samples(call, text, start, end)
    call.at(6920)
    assert _finish_user_words(call) == ("" if guarded else text)
    assert len(call.records("interim")) == len(call.records("final")) == int(not guarded)
    assert [e["reason"] for e in call.events("stt_realtime_transcript_dropped")] == (
        ["no_vad_speech"] if guarded else []
    )


@pytest.mark.parametrize("delay,start,admit", [
    (0, 0, False), (1, 0, False), (1, 199, False), (1, 200, True),
    (51, 0, False), (51, 200, True),
])
def test_an_aged_guarded_prefix_is_not_cleared_by_a_recent_sound(assembled, delay, start, admit):
    call = assembled
    text = "divide the yellow blocks"
    # Keep the brain's silence ladder out of the history boundary.
    call.at(110)
    call.run(call.pipeline.brain._acknowledge_hold(SimpleNamespace(kind=SimpleNamespace(value="workflow"))))
    call.at(120)
    call.bot()
    call.at(130)
    call.stt._spoken_text.add(text)
    call.at(940)
    call.bot(False)
    for t in range(1350, 1501, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    # The first 200 ms are guarded. Vary only the last, silent packet's
    # capture time. The latest SOUND and all wire bytes stay identical.
    quiet = (190).to_bytes(2, "little") * 800
    for i in range(400):
        call.at(1550 + i * 50 + (delay if i == 399 else 0))
        call.audio(quiet if i < 376 else bytes(1600))
        if i == 1:
            call.provider(True, idx=0)
            call.at(1610)
            call.receive(text, idx=0, bounds=(0, 200 * 32), partial=True)
    assert b"".join(call.socket.chunks) == manual.SAMPLE * 4 + quiet * 376 + bytes(1200 * 32)
    bounds = start * 32, 19000 * 32
    call.at(21600)
    call.provider(False, idx=None, at_byte=bounds[1])
    call.at(21640)
    call.receive(text, idx=0, bounds=bounds, partial=True)
    call.at(21700)
    call.receive(text, idx=0, bounds=bounds)
    call.at(25400)
    assert _finish_user_words(call) == (text if admit else "")
    assert len(call.records("interim")) == len(call.records("final")) == int(admit)
    assert bool(call.events("hold_ended")) is admit


@pytest.mark.parametrize("layout,lo,hi,audible,admit", [
    ("one", 16, 48, False, False),
    ("split", 16, 48, False, False),
    ("split", 15, 48, True, False),
    ("split", 16, 49, True, False),
    ("tail", 16, 336, False, False),
    ("answer", 16, 336, True, True),
    ("quiet", 0, 320, False, False),
])
def test_positioned_native_words_need_sound_somewhere_in_their_own_audio(
    assembled, layout, lo, hi, audible, admit,
):
    call = assembled
    text = "turn the dial"
    call.at(110)
    call.bot()
    call.at(120)
    call.stt._spoken_text.add(text)
    call.at(950)
    call.bot(False)
    # The 32 ms gap has exactly the same PCM in the one- and two-packet
    # arms. The longer gap crosses from guarded to unguarded samples.
    tone = manual.SAMPLE[:512]
    left, right = tone + bytes(512), bytes(512) + tone
    if layout != "quiet":
        call.at(1486)
        call.audio(left + right if layout == "one" else left)
    if layout == "split":
        call.at(1518)
        call.audio(right)
    call.at(1552)
    call.audio(bytes(1600))
    call.at(1610)
    call.provider(True, idx=0)
    for t in range(1650, 2050, 50):
        call.at(t)
        call.audio(manual.SAMPLE if layout == "answer" and t <= 1850 else bytes(1600))
    bounds = lo * 32, hi * 32
    wire = b"".join(call.socket.chunks)
    assert 0 <= bounds[0] < bounds[1] <= len(wire)
    assert any(wire[bounds[0]:bounds[1]]) is audible
    call.at(2051)
    call.receive(text, idx=0, bounds=bounds, partial=True)
    for t in range(2100, 3010, 50):
        call.at(t)
        call.audio(bytes(1600))
    call.at(3050)
    call.provider(False, idx=None, at_byte=bounds[1])
    call.at(3130)
    call.receive(text, idx=0, bounds=bounds)
    call.at(7070)
    assert _finish_user_words(call) == (text if admit else "")
    assert len(call.records("interim")) == len(call.records("final")) == int(admit)


@pytest.mark.parametrize("gap,early,start,admit", [
    (18016, False, 0, False), (18560, False, 0, False), (21024, False, 0, False),
    (21024, True, 0, False), (21024, False, 160, True),
])
def test_a_short_provider_turn_cannot_reuse_a_return_after_a_long_bot_reply(
    assembled, gap, early, start, admit,
):
    from voice_runtime.serializer import RawPCMSerializer

    call = assembled
    _script_local_detector(call)
    codec = RawPCMSerializer()
    word = "cancel"
    old = (2000).to_bytes(2, "little") * 512
    new = (1800).to_bytes(2, "little") * 512
    silence = bytes(1024)

    async def receive_pcm(data):
        await call.pipeline.worker.queue_frame(await codec.deserialize(data))

    def feed(tick, data):
        call.at(tick)
        call.run(receive_pcm(data))

    call.at(120)
    call.bot()
    call.at(140)
    call.stt._spoken_text.add(word)
    call.at(940)
    call.bot(False)
    for tick in range(1402, 1531, 32):
        feed(tick, old)
    feed(1556, silence)
    if early:
        call.at(1557)
        call.provider(True, idx=0)
    call.at(1560)
    call.bot()
    call.at(1564)
    call.stt._spoken_text.add("follow the second blue ribbon")
    # The socket stays up on pings. The line clock advances during this
    # reply, but the server's audio clock stands still.
    resume = 1556 + gap
    before = call.socket.received
    for tick in range(1588, resume, 32):
        if tick - 32 < resume - 601 < tick:
            call.at(resume - 601)
            call.bot(False)
        feed(tick, silence)
    assert call.socket.received == before > 0
    for i in range(13):
        feed(resume + i * 32, new if i < 5 else silence)
    bounds = start * 32, 544 * 32
    assert b"".join(call.socket.chunks)[:bounds[1]] == old * 5 + silence * 7 + new * 5
    now = resume + 416
    if not early:
        call.at(now)
        call.provider(True, idx=0)
    call.at(now + 1)
    call.receive(word, idx=0, bounds=bounds, partial=True)
    for tick in range(now + 32, now + 1201, 32):
        feed(tick, silence)
    call.at(now + 1210)
    call.provider(False, idx=None, at_byte=bounds[1])
    call.at(now + 1270)
    call.receive(word, idx=0, bounds=bounds)
    call.at(now + 5000)
    assert _finish_user_words(call) == (word if admit else "")
    assert len(call.records("interim")) == len(call.records("final")) == int(admit)
    assert len(call.events("orchestration_turn")) == int(admit)


# Round 17. Feed both the synthesis and recognition workers. A lost
# caller option is different from a genuine return of the current prompt.
@pytest.mark.parametrize("gap,answer,own_audio,echo", [
    pytest.param(800, "copper key", False, False, id="option-from-earlier-reply"),
    pytest.param(3400, "copper key", False, False, id="same-option-longer-gap"),
    pytest.param(800, "copper key", True, False, id="only-the-answer"),
    pytest.param(800, "one item", False, False, id="earlier-first-sentence"),
    pytest.param(800, "copper tray", False, False, id="new-option"),
    pytest.param(800, "tell me which item", False, True, id="return-of-current-prompt"),
])
def test_a_flushed_return_cannot_borrow_the_previous_replys_options(
    realtime, gap, answer, own_audio, echo,
):
    call = realtime
    native_mode = isinstance(call, NativeCall)
    with _StreamingReply(call) as tts:
        call.at(220)
        tts.put(frames.LLMFullResponseStartFrame())
        tts.put(frames.TextFrame("Choose one item. Copper key or red lid?"))
        tts.put(frames.LLMFullResponseEndFrame())
        call.at(290)
        tts.audio(101)
        call.at(300)
        call.bot()
        call.at(420)
        tts.final()
        call.at(1080)
        tts.audio(102)
        call.at(1160)
        tts.final()
        call.at(2010)
        call.bot(False)
        # Reply one contributed no microphone audio, even in its tail.
        t = 2010 + gap
        call.at(t - 165)
        tts.put(frames.LLMFullResponseStartFrame())
        tts.put(frames.TextFrame("Please tell me which item."))
        tts.put(frames.LLMFullResponseEndFrame())
        call.at(t - 10)
        tts.audio(103)
        call.at(t)
        call.bot()
        call.at(t + 180)
        tts.final()
        call.at(t + 800)
        call.bot(False)
        assert [tag for tag in tts.output if tag] == [101, 102, 103]
        assert not call.socket.received
        for offset in range(1240, 1400, 32):
            call.at(t + offset)
            call.audio(manual.SAMPLE[:1024])
        call.at(t + 1432)
        call.audio(manual.SAMPLE[:1280])
        assert call.socket.received == 200 * 32
        if native_mode:
            call.at(t + 1450)
            call.provider(True, idx=0)
        for offset in range(1480, 1880, 50):
            call.at(t + offset)
            call.audio(bytes(1600))
        call.at(t + 1930)
        call.vad(True)
        assert not call.stt._span.bot_overlap
        for offset in range(1950, 2350, 50):
            call.at(t + offset)
            call.audio((3800).to_bytes(2, "little") * 800)
        end = call.socket.received
        assert end == (1000 if native_mode else 600) * 32
        bounds = (end - 400 * 32 if own_audio else 0, end)
        call.at(t + 2410)
        call.receive(answer, partial=True, idx=0, bounds=bounds)
        heard = call.stt._span.heard
        call.at(t + 2510)
        call.vad(False)
        if native_mode:
            call.at(t + 2590)
            call.provider(False, idx=None, at_byte=end)
        call.at(t + 2640)
        call.receive(answer, idx=0, bounds=bounds)
        call.at(t + 6100)
    words = _finish_user_words(call)
    assert (words, heard) == (("", "") if echo else (answer, answer))
    assert len(call.records("final")) == len(call.records("interim")) == int(not echo)
    assert not call.events("stt_final_missing")


@pytest.mark.parametrize("start", [1355, 1373], ids=["release-before-start", "release-after-start"])
@pytest.mark.parametrize("answer,echo", [
    ("switch latch", True), ("change latch", False), ("read the middle panel", False),
], ids=["return", "changed", "next-reply"])
def test_kept_sound_uses_the_reply_at_capture_even_if_another_reply_starts_before_release(
    realtime, start, answer, echo,
):
    call = realtime
    call.at(115)
    call.stt._spoken_text.add("switch latch", reply="first")
    call.at(120)
    call.bot()
    call.at(760)
    call.bot(False)
    for t in range(1010, 1360, 50):
        call.at(t)
        call.audio(manual.SAMPLE)
    assert not call.socket.received
    for t in sorted((start, 1364, 1369)):
        call.at(t)
        if t == start:
            call.vad(True)
        elif t == 1364:
            call.bot()
        else:
            call.stt._spoken_text.add("read the middle panel", reply="next")
    # All the sound predates reply two. Moving the detector by 18 ms
    # changes neither the audio nor the transcript range.
    assert b"".join(call.socket.chunks) == manual.SAMPLE * 7
    bounds = (0, call.socket.received)
    if isinstance(call, NativeCall):
        call.at(1390)
        call.provider(True, idx=0)
    call.at(1595)
    call.vad(False)
    if isinstance(call, NativeCall):
        call.at(1640)
        call.provider(False, idx=None, at_byte=bounds[1])
    call.at(1670)
    call.receive(answer, partial=True, idx=0, bounds=bounds)
    call.at(1748)
    call.receive(answer, idx=0, bounds=bounds)
    call.at(2200)
    call.bot(False)
    call.at(5810)
    assert _finish_user_words(call) == ("" if echo else answer)
    assert len(call.records("interim")) == len(call.records("final")) == int(not echo)
    assert [e["reason"] for e in call.events("stt_realtime_transcript_dropped")] == (
        ["echo_text", "echo_text"] if echo else []
    )
    if echo:
        assert all(at < 1364 * MS for at in call.audit.cuts)


@pytest.mark.parametrize("resume,back,admit", [
    pytest.param(18000, 160, True, id="still-marked"),
    pytest.param(19000, 160, True, id="mark-expires-between-partial-and-final"),
    pytest.param(21100, 1, True, id="last-sample-of-pad"),
    pytest.param(21100, 160, True, id="last-ten-ms-of-pad"),
    pytest.param(21100, 0, True, id="after-pad"),
    pytest.param(21100, 19200, True, id="whole-pad"),
    pytest.param(21100, 19201, False, id="one-return-sample-before-pad"),
])
def test_native_inserted_silence_never_becomes_an_aged_return(assembled, resume, back, admit):
    call = assembled
    echo, answer = "pack the bronze crate", "send the marble crate"
    call.at(130)
    call.bot()
    call.at(131)
    call.stt._spoken_text.add(echo)
    call.at(210)
    call.provider(True, idx=0)
    call.at(230)
    call.vad(True)
    _send_sound_between(call, 250, 500)
    end = call.socket.received
    call.at(520)
    call.vad(False)
    after_pad = call.socket.received
    assert end == 300 * 32
    assert b"".join(call.socket.chunks)[end:] == bytes(1200 * 32)
    call.at(545)
    call.provider(False, idx=None, at_byte=end)
    call.at(565)
    call.receive(echo, idx=0, bounds=(0, end))
    # While the bot plays through, zeros cause pings and add no audio.
    for t in range(850, resume - 600, 80):
        call.at(t)
        call.audio(bytes(80 * 32))
    call.at(resume - 600)
    call.bot(False)
    for t in range(resume - 570, resume, 50):
        call.at(t)
        call.audio(bytes(1600))
    assert call.socket.received == after_pad
    for t in range(resume + 10, resume + 480, 50):
        call.at(t)
        call.audio((700).to_bytes(2, "little") * 800)
    bounds = (after_pad - 2 * back, call.socket.received)
    assert any(b"".join(call.socket.chunks)[bounds[0]:after_pad]) is (not admit)
    t = resume + 550
    call.at(t)
    call.provider(True, idx=1)
    call.at(t + 20)
    call.receive(answer, idx=1, bounds=bounds, partial=True)
    for tick in range(t + 115, t + 1266, 50):
        call.at(tick)
        call.audio(bytes(1600))
    call.at(t + 1280)
    call.provider(False, idx=None, at_byte=bounds[1])
    call.at(t + 1350)
    call.receive(answer, idx=1, bounds=bounds)
    call.at(t + 5300)
    assert _finish_user_words(call) == (answer if admit else "")
    assert len(call.records("final")) == len(call.records("interim")) == int(admit)
    assert [e["reason"] for e in call.events("stt_realtime_transcript_dropped")] == (
        ["echo_text"] if admit else ["echo_text", "no_vad_speech"]
    )
    assert not call.events("stt_final_missing")


def _two_bot_returns(call, earlier, current, *, ownership, first_sound=True):
    """A single server utterance can contain returns of two different replies."""
    native_mode = isinstance(call, NativeCall)
    call.at(115)
    call.stt._spoken_text.add(earlier, reply="first")
    call.at(120)
    call.bot()
    call.at(750)
    call.bot(False)
    if first_sound:
        _send_sound_between(call, 1000, 1300)
    call.at(1360)
    call.audio(manual.SAMPLE if first_sound else manual.SAMPLE * 8)
    if native_mode:
        call.at(1400)
        call.provider(True, idx=0)
        call.at(1410)
        call.audio(bytes(1600))
    call.at(1425)
    call.stt._spoken_text.add(current, reply="second")
    call.at(1430)
    call.bot()
    for t in range(1450, 4400, 100):
        call.at(t)
        call.audio(bytes(3200))
    # Neither the gate's zeros under the second reply nor the wall clock
    # between the two replies separated the returns on the wire.
    assert call.socket.received == (450 if native_mode else 400) * 32
    if ownership == "overlap":
        call.at(4400)
        call.vad(True)
        _send_sound_between(call, 4450, 4800)
        now = 4850
    else:
        call.at(4400)
        call.bot(False)
        _send_sound_between(call, 4650, 4950)
        call.at(5035)
        call.audio(manual.SAMPLE)
        for t in range(5100, 5501, 50):
            call.at(t)
            call.audio(bytes(1600))
        if ownership == "local":
            call.at(5550)
            call.vad(True)
        _send_sound_between(call, 5600, 5900)
        now = 5930
        if ownership == "lead":
            # Exercise the provider-end-before-local-start branch directly.
            call.at(now)
            call.provider(False, idx=None, at_byte=call.socket.received)
            call.at(now + 10)
            call.vad(True)
    assert (call.stt._span.led_by == 0) is (ownership == "lead")
    assert call.stt._span.bot_overlap is (ownership == "overlap")
    return now, (0, call.socket.received)


def _finish_two_returns(call, ownership, now, bounds, partial, final):
    call.at(now + 30)
    call.receive(partial, idx=0, bounds=bounds, partial=True)
    heard = call.stt._span.heard
    if ownership == "lead":
        call.at(now + 90)
        call.audio(manual.SAMPLE * 2)
    call.at(now + 200)
    call.vad(False)
    if isinstance(call, NativeCall) and ownership != "lead":
        call.at(now + 220)
        call.provider(False, idx=None, at_byte=bounds[1])
    if final is not None:
        call.at(now + 260)
        call.receive(final, idx=0, bounds=bounds)
    if ownership == "overlap":
        call.at(now + 460)
        call.bot(False)
    call.at(now + 4000)
    return _finish_user_words(call), heard


@pytest.mark.parametrize("partial,expected", [
    pytest.param("silver key", True, id="opposite-order"),
    pytest.param("silver peg", True, id="new-word"),
    pytest.param("lid", False, id="current-fragment"),
    pytest.param("key", False, id="earlier-fragment"),
])
def test_lost_partial_cannot_be_explained_by_a_later_reply_then_an_earlier_one(
    realtime, partial, expected,
):
    call = realtime
    now, bounds = _two_bot_returns(call, "copper key", "silver lid", ownership="overlap")
    words, heard = _finish_two_returns(call, "overlap", now, bounds, partial, None)
    assert not words and len(call.records("interim")) == 1 and not call.audit.cuts
    assert heard == (partial if expected else "")
    assert [(f.during_reply, f.heard) for f in call.audit.output if type(f) is manual.MISSING] == [
        (True, heard),
    ]
    assert [e["action"] for e in call.events("stt_repeat_requested")] == (
        ["ask_repeat"] if expected else []
    )


@pytest.mark.parametrize("echo", [True, False], ids=["both-in-order", "caller-changes-one"])
def test_returns_in_wire_order_cannot_cut_the_second_reply(realtime, echo):
    call = realtime
    now, bounds = _two_bot_returns(call, "copper key", "silver lid", ownership="overlap")
    text = "copper key silver lid" if echo else "copper key silver tray"
    words, _ = _finish_two_returns(call, "overlap", now, bounds, "copper key", text)
    assert words == ("" if echo else text)
    assert len(call.records("final")) == int(not echo)
    assert call.audit.cuts == ([] if echo else [(now + 260) * MS])


@pytest.mark.parametrize("first_sound,text,echo", [
    pytest.param(True, "copper key silver lid", True, id="two-returns"),
    pytest.param(True, "silver lid copper key", False, id="reverse"),
    pytest.param(True, "copper key", True, id="only-the-first"),
    pytest.param(True, "silver lid", True, id="only-the-second"),
    pytest.param(False, "copper key silver lid", False, id="only-second-on-wire"),
])
def test_claimed_lead_checks_the_returns_in_the_audio_it_covers(assembled, first_sound, text, echo):
    call = assembled
    now, bounds = _two_bot_returns(
        call, "copper key", "silver lid", ownership="lead", first_sound=first_sound,
    )
    words, _ = _finish_two_returns(call, "lead", now, bounds, text, text)
    assert words == ("" if echo else text)
    assert len(call.records("final")) == len(call.records("interim")) == int(not echo)
    assert not call.events("stt_final_missing")


@pytest.mark.parametrize("ownership,first,partial,final,echo", [
    pytest.param("local", "twenty six wheels", "twenty six", "26 crates", True, id="second"),
    pytest.param("overlap", "twenty six wheels", "twenty six", "26 wheels", True, id="first"),
    pytest.param("local", "twenty four wheels", "twenty six", "26 crates", True, id="unique"),
    pytest.param("local", "twenty six wheels", "twenty six crates", "26 crates", True, id="full"),
    pytest.param("local", "twenty six wheels", "twenty six", "27 crates", False, id="correction"),
    pytest.param("local", "twenty six wheels", "twenty six", "26 pallets", False, id="novel"),
])
def test_a_repeated_number_in_two_returns_keeps_its_proof_for_each_matching_occurrence(
    realtime, ownership, first, partial, final, echo,
):
    call = realtime
    now, bounds = _two_bot_returns(call, first, "twenty six crates", ownership=ownership)
    words, _ = _finish_two_returns(call, ownership, now, bounds, partial, final)
    assert words == ("" if echo else final)
    assert not call.records("interim")
    assert len(call.records("final")) == int(not echo)
    assert not call.events("stt_final_missing")


@pytest.mark.parametrize("age,extra,variant,admit", [
    pytest.param(2500, 320, "plain", (1, 1), id="at-limit"),
    pytest.param(2501, 320, "plain", (1, 0), id="one-ms-late"),
    pytest.param(4000, 0, "plain", (0, 0), id="ends-at-sound"),
    pytest.param(4000, 1, "plain", (0, 0), id="one-silent-sample"),
    pytest.param(4000, 320, "plain", (0, 0), id="one-silent-packet"),
    pytest.param(4000, 320, "early", (0, 0), id="already-on-record"),
    pytest.param(4000, 320, "swap", (0, 0), id="fresh-socket"),
    pytest.param(4000, 320, "new", (1, 1), id="actual-new-sound"),
    pytest.param(22000, 320, "plain", (0, 0), id="out-of-history"),
    pytest.param(22000, 320, "new", (1, 1), id="fresh-ending-old-start"),
])
def test_provider_only_silence_cannot_renew_the_time_of_the_last_sound(
    assembled, age, extra, variant, admit,
):
    call = assembled
    if variant == "swap":
        call.at(108)
        call.audio(manual.SAMPLE)
        call.at(130)
        call.reconnect()
    if variant == "early":
        call.at(140)
        call.provider(True, idx=0)
    quiet = (520).to_bytes(2, "little") * 320
    for tick in range(220, 401, 20):
        call.at(tick)
        call.audio(quiet)
    call.at(420)
    call.bot()
    resume = 400 + age - 1240
    for tick in range(460, resume - 610, 40):
        call.at(tick)
        call.audio(bytes(1280))
    call.at(resume - 610)
    call.bot(False)
    for tick in range(resume - 590, resume - 19, 30):
        call.at(tick)
        call.audio(bytes(960))
    assert call.socket.received == 200 * 32
    # The next provider packet starts right after the old word on its clock.
    # The server reports the start after receiving that packet, then needs
    # a second of wire silence to end its utterance.
    for i in range(1, 61):
        call.at(resume + 20 * i)
        call.audio(quiet if variant == "new" and i == 1 else bytes(640))
        if i == 5 and variant != "early":
            call.at(resume + 105)
            call.provider(True, idx=0)
    bounds = (0, 200 * 32 + extra * 2)
    wire = b"".join(call.socket.chunks)
    assert wire[:6400] == quiet * 10
    assert any(wire[6400:]) is (variant == "new")
    call.at(resume + 1205)
    call.provider(False, idx=None, at_byte=bounds[1])
    call.at(resume + 1210)
    call.receive("hold", partial=True, idx=0, bounds=bounds)
    call.at(400 + age)
    call.receive("hold", idx=0, bounds=bounds)
    call.at(resume + 4600)
    words = _finish_user_words(call)
    assert (len(call.records("interim")), len(call.records("final"))) == admit
    assert words == ("hold" if admit[1] else "")
    assert len(call.events("orchestration_turn")) == admit[1]


@pytest.mark.parametrize("swap", [False, True])
def test_a_long_quiet_line_utterance_with_fresh_sound_is_not_stale(assembled, swap):
    call = assembled
    if swap:
        call.at(108)
        call.audio(manual.SAMPLE)
        call.at(130)
        call.reconnect()
    call.at(155)
    call.provider(True, idx=0)
    for t in range(200, 25451, 50):
        call.at(t)
        call.audio((520).to_bytes(2, "little") * 800)
    bounds = (0, call.socket.received)
    assert bounds[1] == 25300 * 32
    assert call.stt._marks[0][1] > 0
    call.at(25510)
    call.receive("keep the red panel", idx=0, bounds=bounds, partial=True)
    for t in range(25560, 26561, 50):
        call.at(t)
        call.audio(bytes(1600))
    call.at(26570)
    call.provider(False, idx=None, at_byte=bounds[1])
    call.at(26630)
    call.receive("keep the red panel", idx=0, bounds=bounds)
    call.at(30310)
    assert _finish_user_words(call) == "keep the red panel"
    assert len(call.records("interim")) == len(call.records("final")) == 1


@pytest.mark.parametrize("quiet_packets", [118, 119, 120, 121])
def test_a_discarded_onset_cannot_veto_the_first_words_on_the_new_socket(
    realtime, quiet_packets,
):
    call = realtime
    call.run(call.socket.close())
    call.at(115)
    call.stt._spoken_text.add("Choose the gold or silver key", reply="options")
    call.at(120)
    call.bot()
    call.at(600)
    call.bot(False)
    call.at(1100)
    call.vad(True)
    for t in (1115, 1165):
        call.at(t)
        call.audio(manual.SAMPLE)
    quiet = (770).to_bytes(2, "little") * 800
    t = 1215
    for _ in range(quiet_packets):
        call.at(t)
        call.audio(quiet)
        t += 50
    assert call.stt._held_dropped_bytes == (quiet_packets - 118) * 1600
    call.at(t + 50)
    call.reconnect()
    if isinstance(call, NativeCall):
        call.at(t + 80)
        call.provider(True, idx=0)
    bound = 6 * 32000
    wire = b"".join(call.socket.chunks)
    kept = max(120 - quiet_packets, 0)
    assert wire == manual.SAMPLE * kept + quiet * (120 - kept)
    assert [run[:2] for run in call.stt._under_ranges] == ([(0, kept * 1600)] if kept else [])
    call.at(t + 120)
    call.receive("silver key", idx=0, bounds=(0, bound), partial=True)
    call.at(t + 210)
    call.vad(False)
    if isinstance(call, NativeCall):
        call.at(t + 225)
        call.provider(False, idx=None, at_byte=bound)
    call.at(t + 265)
    call.receive("silver key", idx=0, bounds=(0, bound))
    call.at(t + 4600)
    assert _finish_user_words(call) == ("" if kept else "silver key")
    assert len(call.records("interim")) == len(call.records("final")) == int(not kept)


@pytest.mark.parametrize("gap,start_samples,admit", [
    pytest.param(17760, 144 * 16, True, id="kept-tail"),
    pytest.param(18560, 144 * 16, True, id="aged-at-final"),
    pytest.param(21024, 144 * 16, True, id="aged-at-partial"),
    pytest.param(21024, 144 * 16 - 1, False, id="actual-guarded-sample"),
    pytest.param(21024, 160 * 16, True, id="following-packet"),
])
def test_age_cannot_turn_a_guarded_packets_silent_tail_into_sound(assembled, gap, start_samples, admit):
    from voice_runtime.serializer import RawPCMSerializer

    call = assembled
    _script_local_detector(call)
    codec = RawPCMSerializer()
    old = (2000).to_bytes(2, "little") * 512
    new = (1800).to_bytes(2, "little") * 512
    silence = bytes(1024)
    last = old[:512] + silence[512:]

    async def deliver(data):
        await call.pipeline.worker.queue_frame(await codec.deserialize(data))

    def feed(t, data):
        call.at(t)
        call.run(deliver(data))

    call.at(120)
    call.bot()
    call.at(140)
    call.stt._spoken_text.add("return the lantern")
    call.at(940)
    call.bot(False)
    for tick in range(1402, 1531, 32):
        feed(tick, last if tick == 1530 else old)
    feed(1556, silence)
    call.at(1560)
    call.bot()
    before = call.socket.received
    resume = 1556 + gap
    for tick in range(1588, resume, 32):
        if tick - 32 < resume - 601 < tick:
            call.at(resume - 601)
            call.bot(False)
        feed(tick, silence)
    assert call.socket.received == before > 0
    for i in range(16):
        feed(resume + i * 32, new if i < 8 else silence)
    bounds = 2 * start_samples, 640 * 32
    wire = b"".join(call.socket.chunks)
    assert wire[:bounds[1]] == old * 4 + last + silence * 7 + new * 8
    assert any(wire[bounds[0]:160 * 32]) is (not admit)
    now = resume + 512
    call.at(now)
    call.provider(True, idx=0)
    call.at(now + 1)
    call.receive("pickup", idx=0, bounds=bounds, partial=True)
    for tick in range(now + 32, now + 1201, 32):
        feed(tick, silence)
    call.at(now + 1210)
    call.provider(False, idx=None, at_byte=bounds[1])
    call.at(now + 1270)
    call.receive("pickup", idx=0, bounds=bounds)
    call.at(now + 5000)
    assert _finish_user_words(call) == ("pickup" if admit else "")
    assert len(call.records("interim")) == len(call.records("final")) == int(admit)
    assert len(call.events("orchestration_turn")) == int(admit)


@pytest.mark.parametrize("first,second,partial,final", [
    pytest.param("mark 40 per", "cent", None, "mark 40 percent", id="unit"),
    pytest.param("send forty", "six", "send forty", "send 46", id="amount"),
    pytest.param("box no.", "twenty six", "box no twenty six", "box no 26", id="abbreviation"),
])
@pytest.mark.parametrize("join", [840, 860])
def test_a_flushed_return_reads_the_version_at_its_own_last_sound(
    realtime, first, second, partial, final, join,
):
    call = realtime
    call.at(120)
    call.bot()
    call.at(125)
    call.stt._spoken_text.add(first, reply="label")
    call.at(300)
    call.bot(False)
    _send_sound_between(call, 550, 800)
    for t in sorted((join, 850)):
        call.at(t)
        if t == join:
            call.stt._spoken_text.add(second, reply="label")
        else:
            call.audio(manual.SAMPLE)
    call.at(925)
    call.audio(manual.SAMPLE)
    if isinstance(call, NativeCall):
        call.at(935)
        call.provider(True, idx=0)
    for t in range(960, 1701, 50):
        call.at(t)
        call.audio(bytes(1600))
    call.at(1740)
    call.vad(True)
    assert not call.stt._span.bot_overlap
    _send_sound_between(call, 1790, 2090)
    bounds = 0, call.socket.received
    if partial:
        call.at(2110)
        call.receive(partial, idx=0, bounds=bounds, partial=True)
    call.at(2140)
    call.vad(False)
    if isinstance(call, NativeCall):
        call.at(2150)
        call.provider(False, idx=None, at_byte=bounds[1])
    call.at(2220)
    call.receive(final, idx=0, bounds=bounds)
    call.at(5900)
    assert _finish_user_words(call) == ("" if join < 850 else final)
    assert len(call.records("final")) == int(join > 850)


def test_retained_runs_join_adjacent_capture_and_evict_the_oldest_complete_run(native):
    call = native
    for i in range(34):
        t = 120 + 800 * i
        call.at(t)
        call.bot()
        call.at(t + 90)
        call.bot(False)
        for offset in (620, 650):
            call.at(t + offset)
            call.audio(manual.SAMPLE[:800])
        call.at(t + 705)
        call.audio(manual.SAMPLE)
        assert call.socket.received == (i + 1) * 3200
        runs = call.stt._under_ranges
        assert [run[:2] for run in runs] == [
            (j * 3200, j * 3200 + 1600) for j in range(max(i - 31, 0), i + 1)
        ]
        first = runs[0][0]
        assert call.stt._captured_under_bot((first, first + 1600))
        assert not call.stt._captured_under_bot((first + 1600, first + 3200))


@pytest.mark.parametrize("covered,swaps,retained", [(0, 1, 75), (0, 2, 25), (125, 1, 50), (125, 2, 0)])
def test_the_guarded_run_tracks_only_the_unsent_suffix_after_each_swap(
    realtime, covered, swaps, retained,
):
    call = realtime
    call.at(115)
    call.stt._spoken_text.add("attach the lens")
    call.at(120)
    call.bot()
    call.at(175)
    call.vad(True)
    _send_sound_between(call, 190, 240)
    release = call.socket.stall_next_send("audio_input")
    marked = (310).to_bytes(2, "little") * 16
    try:
        call.at(290)
        call.audio(marked * 75)
        if covered:
            call.at(305)
            call.receive("use another handle", idx=0, bounds=(0, covered * 32))
        for i in range(swaps):
            call.at(325 + i * 25)
            call.reconnect()
    finally:
        release.set()
        call.loop.drain()
    assert [run[:2] for run in call.stt._under_ranges] == ([(0, retained * 32)] if retained else [])
    call.at(385)
    call.bot(False)
    _send_sound_between(call, 1010, 1360)
    call.at(1440)
    call.vad(False)
    wire = marked * retained + manual.SAMPLE * 8
    assert b"".join(call.socket.chunks)[:len(wire)] == wire
    call.at(1530)
    call.receive("attach the lens", idx=1, bounds=(0, len(wire)))
    call.at(5700)
    call.finish()
    assert len(call.records("final")) == int(bool(covered)) + int(not retained)
    assert [e["reason"] for e in call.events("stt_realtime_transcript_dropped")] == (
        ["echo_text"] if retained else []
    )


@pytest.mark.parametrize("second_at,extra_sound,echo", [
    pytest.param(790, False, True, id="before-last-guarded-sound"),
    pytest.param(820, False, False, id="during-microphone-gap"),
    pytest.param(820, True, True, id="more-guarded-sound"),
])
def test_a_quiet_answer_after_a_packet_gap_cannot_date_the_earlier_return(
    realtime, second_at, extra_sound, echo,
):
    call = realtime
    call.at(115)
    call.stt._spoken_text.add("pick the cable", reply="choice")
    call.at(120)
    call.bot()
    if isinstance(call, NativeCall):
        call.at(130)
        call.provider(True, idx=0)
    _send_sound_between(call, 500, 750)
    for t in sorted((second_at, 800, 810)):
        call.at(t)
        if t == second_at:
            call.stt._spoken_text.add("solid blue", reply="choice")
        elif t == 800:
            call.audio(manual.SAMPLE)
        else:
            call.vad(True)
    call.at(920)
    call.bot(False)
    if extra_sound:
        call.at(1100)
        call.audio(manual.SAMPLE)
    # No microphone frames during the gap, so no local stop until
    # after the following sound. It starts 30 ms outside the tail.
    assert call.socket.received == (7 + int(extra_sound)) * 1600
    _send_sound_between(call, 1550, 1900)
    bounds = 0, call.socket.received
    call.at(1930)
    call.receive("solid blue", idx=0, bounds=bounds, partial=True)
    call.at(1990)
    call.vad(False)
    if isinstance(call, NativeCall):
        call.at(2020)
        call.provider(False, idx=None, at_byte=bounds[1])
    call.at(2050)
    call.receive("solid blue", idx=0, bounds=bounds)
    call.at(5400)
    assert _finish_user_words(call) == ("" if echo else "solid blue")
    assert len(call.records("final")) == len(call.records("interim")) == int(not echo)


# Round 18. Keep each returned packet tied to what was actually on the line.
# All times below are milliseconds on the virtual call clock.


@pytest.mark.parametrize("gap, start, credit, echo", [
    pytest.param(800, 1768, -10, False, id="one-packet-in-preroll"),
    pytest.param(800, 1769, -10, False, id="outside-preroll"),
    pytest.param(800, 1768, 40, False, id="credited-after-start"),
    pytest.param(800, 1769, 40, False, id="after-start-outside-preroll"),
    pytest.param(599, 1769, -10, False, id="new-context-inside-tail"),
    pytest.param(601, 1769, -10, False, id="new-context-outside-tail"),
    pytest.param(599, 1769, 40, False, id="late-credit-inside-tail"),
    pytest.param(599, 1769, -10, True, id="current-reminder"),
    pytest.param(800, 1768, 40, True, id="current-reminder-in-preroll"),
])
def test_only_the_reminder_returned_before_the_selection(realtime, gap, start, credit, echo):
    """No input at all for the choices. A different reply prompts the answer."""
    call = realtime
    native_mode = isinstance(call, NativeCall)
    _script_local_detector(call)

    def put_input(at, packet):
        call.at(at)
        call.run(call.pipeline.worker.queue_frame(frames.InputAudioRawFrame(packet, RATE, 1)))

    def say(text):
        tts.put(frames.LLMFullResponseStartFrame())
        tts.put(frames.TextFrame(text))
        tts.put(frames.LLMFullResponseEndFrame())

    with _StreamingReply(call) as tts:
        call.at(220)
        say("Choose one item. Copper key or red lid?")
        call.at(290)
        tts.audio(101)
        call.at(300)
        call.bot()
        call.at(420)
        tts.final()
        call.at(1080)
        tts.audio(102)
        call.at(1160)
        tts.final()
        call.at(2010)
        call.bot(False)
        t = 2010 + gap
        call.at(t - 165)
        say("Please tell me which item.")
        for at, action in sorted([(t, call.bot), (t + credit, lambda: tts.audio(103))]):
            call.at(at)
            action()
        call.at(t + 180)
        tts.final()
        call.at(t + 800)
        call.bot(False)
        assert [v for v in tts.output if v] == [101, 102, 103]
        assert not call.socket.received
        for at in range(t + 1240, t + 1400, 32):
            put_input(at, manual.SAMPLE[:1024])
        put_input(t + 1432, manual.SAMPLE[:1280])
        assert call.socket.received == 200 * 32
        if native_mode:
            call.at(t + 1450)
            call.provider(True, idx=0)
            put_input(t + 1480, bytes(1600))
        for offset in range(1550, 1950, 50):
            if offset == 1800:
                call.at(t + start)
                call.vad(True)
            put_input(t + offset, (3800).to_bytes(2, "little") * 800)
        end = call.socket.received
        assert end == (650 if native_mode else 600) * 32
        text = "tell me which item" if echo else "copper key"
        call.at(t + 1960)
        call.receive(text, partial=True, idx=0, bounds=(0, end))
        heard = call.stt._span.heard
        call.at(t + 2100)
        call.vad(False)
        if native_mode:
            call.at(t + 2120)
            call.provider(False, idx=None, at_byte=end)
        call.at(t + 2210)
        call.receive(text, idx=0, bounds=(0, end))
        call.at(t + 6400)
    words = _finish_user_words(call)
    assert (words, heard) == (("", "") if echo else (text, text))
    assert len(call.records("final")) == len(call.records("interim")) == int(not echo)


@pytest.mark.parametrize("first_credit, partial, recover", [
    pytest.param(115, "silver key", True, id="first-credit-before-bot-start"),
    pytest.param(175, "silver key", True, id="first-credit-after-bot-start"),
    pytest.param(175, "copper lid", False, id="wire-order"),
    pytest.param(175, "silver peg", True, id="new-word"),
])
def test_overlapping_speech_cannot_put_a_first_return_after_the_second(
    realtime, first_credit, partial, recover,
):
    call = realtime
    for at, action in sorted([
        (120, call.bot),
        (first_credit, lambda: call.stt._spoken_text.add("copper key", reply="first")),
    ]):
        call.at(at)
        action()
    call.at(750)
    call.bot(False)
    _send_sound_between(call, 1000, 1300)
    call.at(1360)
    call.audio(manual.SAMPLE)
    if isinstance(call, NativeCall):
        call.at(1400)
        call.provider(True, idx=0)
        call.at(1410)
        call.audio(bytes(1600))
    call.at(1425)
    call.stt._spoken_text.add("silver lid", reply="second")
    call.at(1430)
    call.bot()
    call.at(4400)
    call.vad(True)
    _send_sound_between(call, 4450, 4800)
    words, heard = _finish_two_returns(
        call, "overlap", 4850, (0, call.socket.received), partial, None,
    )
    assert not words and len(call.records("interim")) == 1 and not call.audit.cuts
    assert heard == (partial if recover else "")
    assert [e["action"] for e in call.events("stt_repeat_requested")] == (
        ["ask_repeat"] if recover else []
    )


def _gate_piece(call, at, *, sound=True, duration=50):
    packet = (5400).to_bytes(2, "little") * 800 if sound else bytes(1600)
    for tick in range(at, at + duration, 50):
        call.at(tick)
        call.run(call.pipeline.worker.queue_frame(frames.InputAudioRawFrame(packet, RATE, 1)))


@pytest.mark.parametrize("gap, phrase, echo", [
    pytest.param(0, "keep the first parcel", False, id="one-run"),
    pytest.param(50, "keep the first parcel", False, id="crossed-phrases"),
    pytest.param(50, "keep the last parcel", True, id="actual-return"),
    pytest.param(50, "keep the fifth parcel", False, id="new-word"),
    pytest.param(50, "keep the last parcel keep the last parcel", False, id="reused-once"),
])
def test_a_gap_in_the_mic_does_not_reorder_one_spoken_instruction(realtime, gap, phrase, echo):
    call = realtime
    native_mode = isinstance(call, NativeCall)
    _script_local_detector(call)
    call.at(150)
    call.stt._spoken_text.add("Cancel the first parcel and keep the last parcel.", reply="one")
    call.at(160)
    call.bot()
    if native_mode:
        call.at(230)
        call.provider(True, idx=0)
    call.at(300)
    call.vad(True)
    _gate_piece(call, 320, sound=False)
    _gate_piece(call, 370, duration=350)
    _gate_piece(call, 720, sound=False, duration=gap)
    _gate_piece(call, 720 + gap, duration=350)
    end = call.socket.received
    assert end >= 700 * 32
    call.at(1090 + gap)
    call.receive(phrase, partial=True, idx=0, bounds=(0, end))
    call.at(1220 + gap)
    call.vad(False)
    if native_mode:
        call.at(1260 + gap)
        call.provider(False, idx=None, at_byte=end)
    call.at(1310 + gap)
    call.receive(phrase, idx=0, bounds=(0, end))
    call.at(1470 + gap)
    call.bot(False)
    call.at(5400)
    words = _finish_user_words(call)
    assert words == ("" if echo else phrase)
    assert len(call.records("final")) == int(not echo)
    assert call.audit.cuts == ([] if echo else [(1310 + gap) * MS])


@pytest.mark.parametrize("first, second, answer, echo", [
    pytest.param("send the yellow parts", "do not send the blue parts",
                 "send the blue parts", False, id="governing-negation"),
    pytest.param("send the yellow parts", "do not send the blue parts",
                 "do not send the blue parts", True, id="unchanged-refusal"),
    pytest.param("send the yellow parts", "do not send the blue parts",
                 "send the new parts", False, id="new-operation"),
    pytest.param("send the yellow parts", "do not send the blue parts",
                 "send the yellow parts do not send the blue parts", True, id="both-returns"),
    pytest.param("move to the top", "move to the left",
                 "move to the top move to the left", True, id="both-options"),
    pytest.param("move to the top", "move to the left",
                 "move to the left move to the top", False, id="reverse-options"),
])
def test_a_join_does_not_undo_a_protected_negation(realtime, first, second, answer, echo):
    call = realtime
    now, bounds = _two_bot_returns(call, first, second, ownership="overlap")
    words, _ = _finish_two_returns(call, "overlap", now, bounds, answer, answer)
    assert words == ("" if echo else answer)
    assert len(call.records("final")) == int(not echo)
    assert call.audit.cuts == ([] if echo else [(now + 260) * MS])


@pytest.mark.parametrize("first, second, partial, final, echo", [
    pytest.param("twenty six", "green knob", "twenty six green knob",
                 "26 green knob", True, id="left-digit"),
    pytest.param("red knob", "twenty six", "red knob twenty six",
                 "red knob 26", True, id="right-digit"),
    pytest.param("forty six", "twenty six", "forty six twenty six",
                 "46 26", True, id="two-digits"),
    pytest.param("forty six", "twenty six", "forty six twenty six",
                 "46 28", False, id="correction"),
    pytest.param("twenty six", "green knob", "green knob",
                 "26 green knob", False, id="not-proved"),
    pytest.param("check twenty six", "weigh forty six", "check twenty six weigh forty six",
                 "check 26 weigh 46", True, id="longer-parts"),
    pytest.param("check twenty six", "weigh forty six", "check twenty six weigh forty six",
                 "check 46 weigh 26", False, id="wrong-context"),
    pytest.param("ship twenty six trays", "ship twenty nine crates", "ship twenty",
                 "ship 29 crates", True, id="shared-prefix"),
    pytest.param("ship twenty six trays", "ship twenty nine crates", "ship twenty six",
                 "ship 29 crates", False, id="distinct-prefix"),
    pytest.param("ship twenty six trays", "ship twenty nine crates", "ship twenty",
                 "ship 27 crates", False, id="neither-value"),
    pytest.param("open left twenty six", "twenty six crates", "open left twenty six",
                 "open left 26 crates", True, id="partial-also-fits-first"),
    pytest.param("open left", "twenty six crates", "open left twenty six",
                 "open left 26 crates", True, id="partial-only-fits-join"),
])
def test_a_returned_amount_at_the_join_counts_in_spoken_words(
    realtime, first, second, partial, final, echo,
):
    call = realtime
    now, bounds = _two_bot_returns(call, first, second, ownership="overlap")
    words, _ = _finish_two_returns(call, "overlap", now, bounds, partial, final)
    assert words == ("" if echo else final)
    assert len(call.records("final")) == int(not echo)
    assert call.audit.cuts == ([] if echo else [(now + 260) * MS])


@pytest.mark.parametrize("prompts, partial, final, echo", [
    pytest.param(("pine shelf", "green fern", "silver leaf"),
                 "pine shelf green fern", "pine shelf green fern silver leaf", True, id="all"),
    pytest.param(("pine shelf", "green fern", "silver leaf"),
                 "pine shelf silver leaf", "pine shelf silver leaf", True, id="first-and-third"),
    pytest.param(("pine shelf", "green fern", "silver leaf"),
                 "pine shelf green fern", "pine shelf green fern silver lamp", False, id="correction"),
    pytest.param(("pine shelf", "green fern", "silver leaf"),
                 "silver leaf pine shelf", "silver leaf pine shelf", False, id="out-of-order"),
    pytest.param(("open left", "twenty six trays", "twenty six crates"),
                 "open left twenty six", "open left 26 trays", True, id="first-proof"),
    pytest.param(("open left", "twenty six trays", "twenty six crates"),
                 "open left twenty six", "open left 26 crates", True, id="second-proof"),
    pytest.param(("open left", "twenty six trays", "twenty six crates"),
                 "open left twenty six", "open left 28 crates", False, id="different-value"),
    pytest.param(("open left", "open left twenty six", "twenty six crates"),
                 "open left twenty six", "open left 26 crates", True, id="single-and-pair"),
    pytest.param(("open left", "open left twenty six", "twenty six crates"),
                 "open left twenty six crates", "open left 26 crates", True, id="full-pair"),
    pytest.param(("open left", "open left twenty six", "twenty six crates"),
                 "open left twenty six", "open left 28 crates", False, id="changed-pair"),
])
def test_three_distinct_returns_on_one_utterance(realtime, prompts, partial, final, echo):
    """The first two tails flush before any local start. The third has local VAD."""
    call = realtime
    native_mode = isinstance(call, NativeCall)
    for index, text in enumerate(prompts):
        start = 200 + 1850 * index
        if index:
            call.at(start - 130)
            call.audio(bytes(1600))
        call.at(start - 15)
        call.stt._spoken_text.add(text, reply=f"context-{index}")
        call.at(start)
        call.bot()
        if index == 2:
            break
        call.at(start + 650)
        call.bot(False)
        _send_sound_between(call, start + 900, start + 1200)
        call.at(start + 1260)
        call.audio(manual.SAMPLE)
        if index == 0 and native_mode:
            call.at(start + 1270)
            call.provider(True, idx=0)
    call.at(4550)
    call.vad(True)
    _send_sound_between(call, 4600, 4900)
    bounds = (0, call.socket.received)
    assert bounds[1] == (1250 if native_mode else 1150) * 32
    call.at(4950)
    call.receive(partial, idx=0, bounds=bounds, partial=True)
    call.at(5080)
    call.vad(False)
    if native_mode:
        call.at(5130)
        call.provider(False, idx=None, at_byte=bounds[1])
    call.at(5170)
    call.receive(final, idx=0, bounds=bounds)
    call.at(5400)
    call.bot(False)
    call.at(8900)
    words = _finish_user_words(call)
    assert words == ("" if echo else final)
    assert len(call.records("final")) == int(not echo)
    assert call.audit.cuts == ([] if echo else [5170 * MS])


@pytest.mark.parametrize("pieces, length", [(1, 3150), (8, 350), (16, 150), (32, 50)])
def test_a_rejected_first_word_is_not_rematched_for_every_later_gap(assembled, pieces, length):
    """Same 3.5 s and unrelated partial. Count recognizer comparisons, never wall time."""
    call = assembled
    ref = call.stt._spoken_text
    call.at(110)
    ref.add("The left window has the lighter blue frame and the shelf on its right "
            "has three small round keys.", reply="one")
    call.at(120)
    call.bot()
    call.at(180)
    call.vad(True)
    call.at(200)
    call.provider(True, idx=0)
    _script_local_detector(call)
    _gate_piece(call, 235, sound=False)
    _gate_piece(call, 285, duration=300)
    t = 585
    for i in range(pieces):
        if i:
            _gate_piece(call, t, sound=False)
            t += 50
        _gate_piece(call, t, duration=length)
        t += length
    assert t == 3735
    bounds = (0, call.socket.received)
    phrase = "bring a different panel from another section with a handle"
    comparisons = 0
    match = ref.echo_match

    def count(*args, **kwargs):
        nonlocal comparisons
        comparisons += 1
        return match(*args, **kwargs)

    with call.patch.context() as patch:
        patch.setattr(ref, "echo_match", count)
        call.at(t + 1)
        call.receive(phrase, partial=True, idx=0, bounds=bounds)
    call.at(t + 100)
    call.vad(False)
    call.at(t + 160)
    call.bot(False)
    call.at(t + 220)
    call.provider(False, idx=None, at_byte=bounds[1])
    call.at(t + 240)
    call.receive(phrase, idx=0, bounds=bounds)
    call.at(t + 4100)
    assert _finish_user_words(call) == phrase
    assert len(call.records("interim")) == 1
    # Even testing every prefix, suffix and whole text for each piece plus
    # the speech's own view requires no more than this. No prefix matches.
    assert comparisons <= (pieces + 1) * (2 * len(phrase.split()) - 1)


@pytest.mark.parametrize("partial, final, echo", [
    pytest.param("twenty six", "26 trays", True, id="earlier-amount"),
    pytest.param("twenty six", "26 crates", True, id="later-amount"),
    pytest.param("twenty six crates", "26 crates", True, id="noun-in-partial"),
    pytest.param("twenty six", "27 crates", False, id="changed-amount"),
    pytest.param("twenty six", "26 barrels", False, id="changed-noun"),
])
def test_a_partial_can_vouch_for_either_equal_amount_in_one_reply(realtime, partial, final, echo):
    call = realtime
    call.at(150)
    call.stt._spoken_text.add("Load twenty six trays then twenty six crates.", reply="list")
    call.at(160)
    call.bot()
    if isinstance(call, NativeCall):
        call.at(230)
        call.provider(True, idx=0)
    call.at(300)
    call.vad(True)
    _send_sound_between(call, 320, 970)
    now = 1000
    assert call.socket.received == 700 * 32
    words, _ = _finish_two_returns(call, "overlap", now, (0, 700 * 32), partial, final)
    assert words == ("" if echo else final)
    assert len(call.records("final")) == int(not echo)
    assert call.audit.cuts == ([] if echo else [(now + 260) * MS])


@pytest.mark.parametrize("separate, text, echo", [
    pytest.param(False, "copper key", True, id="one-gap-filled"),
    pytest.param(True, "copper key", True, id="one-more-gap"),
    pytest.param(True, "copper tray", False, id="real-change"),
    pytest.param(True, "silver lid", True, id="latest-return"),
])
def test_short_gaps_cannot_remove_an_earlier_return_still_in_capture_marks(
    assembled, separate, text, echo,
):
    call = assembled
    call.at(115)
    call.stt._spoken_text.add("Copper key.", reply="earlier")
    call.at(120)
    call.bot()
    call.at(750)
    call.bot(False)
    _send_sound_between(call, 1000, 1300)
    call.at(1360)
    call.audio(manual.SAMPLE)
    call.at(1400)
    call.provider(True, idx=0)
    call.at(1410)
    call.audio(bytes(1600))
    call.at(1425)
    call.stt._spoken_text.add("Silver lid.", reply="later")
    call.at(1430)
    call.bot()
    call.at(1650)
    call.vad(True)
    for index in range(63):
        tick = 1700 + index * 20
        if index == 37:
            call.at(tick - 1)
            call.bot(False)
        call.at(tick)
        quiet = index % 2 and (separate or index != 1)
        call.audio(bytes(640) if quiet else manual.SAMPLE[:640])
    bounds = (0, call.socket.received)
    assert bounds[1] == 1700 * 32
    assert call.stt._captured_under_bot((0, 350 * 32))
    call.at(3000)
    call.receive(text, partial=True, idx=0, bounds=bounds)
    call.at(3060)
    call.vad(False)
    call.at(3090)
    call.provider(False, idx=None, at_byte=bounds[1])
    call.at(3140)
    call.receive(text, idx=0, bounds=bounds)
    call.at(6800)
    words = _finish_user_words(call)
    assert words == ("" if echo else text)
    assert len(call.records("final")) == len(call.records("interim")) == int(not echo)


@pytest.mark.parametrize("swap", [False, True], ids=["same-socket", "new-socket"])
@pytest.mark.parametrize("release", ["onset", "next-packet"])
@pytest.mark.parametrize("answer,echo", [
    pytest.param("switch latch", True, id="retained-option"),
    pytest.param("send the little parcel", False, id="later-words"),
])
def test_capture_floor_follows_the_trimmed_head_through_release_and_swap(
    realtime, swap, release, answer, echo,
):
    call = realtime
    call.at(115)
    call.stt._spoken_text.add("Switch latch.", reply="early")
    call.at(120)
    call.bot()
    call.at(760)
    call.bot(False)
    head = (795).to_bytes(2, "little") * 1760
    call.at(1000)
    call.audio(head)
    _send_sound_between(call, 1050, 1300)
    if swap:
        call.at(1320)
        call.reconnect()
    call.at(1364)
    if release == "onset":
        call.bot()
        call.at(1369)
        call.stt._spoken_text.add("Send the little parcel.", reply="late")
    else:
        call.audio(manual.SAMPLE)
    call.at(1373)
    call.vad(True)
    size = 400 * 32
    assert b"".join(call.socket.chunks)[:size] == head[320:] + manual.SAMPLE * 6
    if isinstance(call, NativeCall):
        call.at(1390)
        call.provider(True, idx=0)
    call.at(1595)
    call.vad(False)
    if isinstance(call, NativeCall):
        call.at(1640)
        call.provider(False, idx=None, at_byte=size)
    call.at(1670)
    call.receive(answer, idx=0, partial=True, bounds=(0, size))
    call.at(1748)
    call.receive(answer, idx=0, bounds=(0, size))
    if release == "onset":
        call.at(2200)
        call.bot(False)
    call.at(5800)
    words = _finish_user_words(call)
    assert words == ("" if echo else answer)
    assert len(call.records("final")) == len(call.records("interim")) == int(not echo)


@pytest.mark.parametrize("packet", [0, 1, 2])
def test_a_failed_pad_releases_just_its_hole_between_two_guarded_speeches(native, packet):
    call = native
    call.at(115)
    call.stt._spoken_text.add("Brake handle.", reply="one")
    call.at(130)
    call.bot()
    call.at(140)
    call.vad(True)
    send = call.socket.send

    async def unavailable(_message):
        raise OSError("scripted backpressure")

    call.socket.send = unavailable
    call.at(210)
    call.audio(manual.SAMPLE)
    call.at(280)
    call.vad(False)
    call.at(405)
    call.vad(True)
    call.at(470)
    call.audio(manual.SAMPLE)
    assert not call.socket.received
    call.socket.send = send
    call.socket.fail_once("audio_input", after=1 + packet)
    call.at(520)
    call.audio(manual.SAMPLE)
    after = (50 + 500 * packet) * 32
    assert call.socket.received == after
    assert call.stt._handed_bytes == after + 3200
    assert call.stt._captured_under_bot((after, after + 2))
    assert call.stt._captured_under_bot((1598, 1600))
    if packet:
        assert not call.stt._captured_under_bot((1600, after))
    call.at(790)
    call.vad(False)
    assert call.socket.chunks == [manual.SAMPLE, *SILENCE, manual.SAMPLE, manual.SAMPLE, *SILENCE]
    assert call.stt._handed_bytes == call.socket.received == 2550 * 32
    # Include a check after the detailed packet marks expire.
    for expired in (False, True):
        if expired:
            call.at(21050)
            call.vad(True)
            call.at(21100)
            call.audio(bytes(1600))
        assert call.stt._captured_under_bot((1598, 1600))
        assert not call.stt._captured_under_bot((1600, 1250 * 32))
        assert call.stt._captured_under_bot((1250 * 32, 1250 * 32 + 2))
        assert call.stt._captured_under_bot((1350 * 32 - 2, 1350 * 32))
        assert not call.stt._captured_under_bot((1350 * 32, 2550 * 32))


@pytest.mark.parametrize("age,new_sound,admit", [
    pytest.param(2499, False, True, id="just-inside"),
    pytest.param(2500, False, True, id="inclusive"),
    pytest.param(2501, False, False, id="late-by-one"),
    pytest.param(3180, False, False, id="slow-final"),
    pytest.param(3180, True, True, id="genuine-continuation"),
])
def test_a_quiet_provider_only_partial_does_not_renew_its_final(assembled, age, new_sound, admit):
    call = assembled
    call.at(120)
    call.provider(True, idx=0)
    quiet = (540).to_bytes(2, "little") * 800
    for t in range(200, 1701, 50):
        call.at(t)
        call.audio(quiet if t <= 500 or (new_sound and t == 1250) else bytes(1600))
    bounds = (0, 1550 * 32)
    assert bounds[1] == call.socket.received
    call.at(1720)
    call.provider(False, idx=None, at_byte=bounds[1])
    call.at(1740)
    call.receive("close spare door", partial=True, idx=0, bounds=bounds)
    call.at(500 + age)
    call.receive("close spare door", idx=0, bounds=bounds)
    call.at(3600 + age)
    words = _finish_user_words(call)
    assert words == ("close spare door" if admit else "")
    assert len(call.records("interim")) == 1 and len(call.records("final")) == int(admit)
    assert not call.audit.cuts


@pytest.mark.parametrize("held", [119, 120], ids=["return-remains", "return-discarded"])
@pytest.mark.parametrize("positioned", [True, False], ids=["range", "fallback"])
def test_unpositioned_fallback_can_only_consider_audio_on_the_new_wire(
    realtime, held, positioned,
):
    call = realtime
    call.run(call.socket.close())
    call.at(115)
    call.stt._spoken_text.add("Choose the gold or silver key.", reply="options")
    call.at(120)
    call.bot()
    call.at(600)
    call.bot(False)
    call.at(1100)
    call.vad(True)
    _send_sound_between(call, 1115, 1165)
    outside = (770).to_bytes(2, "little") * 800
    t = 1215
    for _ in range(held):
        call.at(t)
        call.audio(outside)
        t += 50
    call.at(t + 50)
    call.reconnect()
    kept = 120 - held
    assert b"".join(call.socket.chunks) == manual.SAMPLE * kept + outside * held
    if isinstance(call, NativeCall):
        call.at(t + 80)
        call.provider(True, idx=0)
    call.at(t + 120)
    evidence = {"bounds": (0, 6000 * 32)} if positioned else {"positions": False}
    call.receive("silver key", idx=0, partial=True, **evidence)
    call.at(t + 210)
    call.vad(False)
    if isinstance(call, NativeCall):
        call.at(t + 225)
        call.provider(False, idx=None, at_byte=6000 * 32)
    call.at(t + 265)
    call.receive("silver key", idx=0, **evidence)
    call.at(t + 4300)
    words = _finish_user_words(call)
    assert words == ("" if kept else "silver key")
    assert len(call.records("final")) == len(call.records("interim")) == int(not kept)


@pytest.mark.parametrize("context,echo", [
    pytest.param("new", False, id="distinct-reply"),
    pytest.param("continuation", True, id="same-context"),
    pytest.param(None, True, id="unnamed"),
])
def test_only_a_distinct_reminder_separates_the_earlier_text(realtime, context, echo):
    call = realtime
    call.at(115)
    call.stt._spoken_text.add("Choose a token.", reply="continuation")
    call.at(120)
    call.bot()
    call.at(675)
    call.stt._spoken_text.add("Copper key.", reply="continuation")
    call.at(750)
    call.bot(False)
    call.at(1425)
    call.stt._spoken_text.add("Silver lid.", reply=context)
    call.at(1430)
    call.bot()
    call.at(2000)
    call.bot(False)
    _send_sound_between(call, 2300, 2550)
    call.at(2620)
    call.audio(manual.SAMPLE)
    if isinstance(call, NativeCall):
        call.at(2650)
        call.provider(True, idx=0)
    for t in range(2690, 3201, 50):
        call.at(t)
        call.audio(bytes(1600))
    call.at(3250)
    call.vad(True)
    _send_sound_between(call, 3300, 3600)
    bounds = (0, call.socket.received)
    call.at(3610)
    call.receive("copper key", partial=True, idx=0, bounds=bounds)
    call.at(3650)
    call.vad(False)
    if isinstance(call, NativeCall):
        call.at(3680)
        call.provider(False, idx=None, at_byte=bounds[1])
    call.at(3730)
    call.receive("copper key", idx=0, bounds=bounds)
    call.at(7250)
    words = _finish_user_words(call)
    assert words == ("" if echo else "copper key")
    assert len(call.records("final")) == len(call.records("interim")) == int(not echo)


# Round 19. Use the wire that reached each socket and only the output credits
# that could have come back on that wire.


@pytest.mark.parametrize("gap, distinct, phrase, echo", [
    pytest.param(350, False, "copper key", False, id="two-sentences-one-reminder"),
    pytest.param(599, False, "copper key", False, id="resume-inside-tail"),
    pytest.param(601, False, "copper key", False, id="resume-outside-tail"),
    pytest.param(350, True, "copper key", False, id="fresh-context"),
    pytest.param(350, False, "pick one item", True, id="second-sentence-return"),
    pytest.param(350, False, "courier is here", True, id="first-sentence-return"),
])
def test_a_pause_in_a_reminder_does_not_restore_an_unheard_menu(
    realtime, gap, distinct, phrase, echo,
):
    call = realtime
    native_mode = isinstance(call, NativeCall)
    _script_local_detector(call)

    def put(at, packet):
        call.at(at)
        call.run(call.pipeline.worker.queue_frame(frames.InputAudioRawFrame(packet, RATE, 1)))

    def say(text):
        tts.put(frames.LLMFullResponseStartFrame())
        tts.put(frames.TextFrame(text))
        tts.put(frames.LLMFullResponseEndFrame())

    with _StreamingReply(call) as tts:
        call.at(220)
        say("Choose one item. Copper key or red lid?")
        call.at(290)
        tts.audio(101)
        call.at(300)
        call.bot()
        call.at(420)
        tts.final()
        call.at(1080)
        tts.audio(102)
        call.at(1160)
        tts.final()
        call.at(2010)
        call.bot(False)
        call.at(2645)
        say("The courier is here." if distinct else "The courier is here. Pick one item.")
        call.at(2800)
        tts.audio(103)
        call.at(2810)
        call.bot()
        call.at(2910)
        tts.final()
        call.at(3460)
        call.bot(False)
        if distinct:
            call.at(3605)
            say("Pick one item.")
        t = 3460 + gap
        call.at(t - 10)
        tts.audio(104)
        call.at(t)
        call.bot()
        call.at(t + 100)
        tts.final()
        call.at(t + 750)
        call.bot(False)
        assert [v for v in tts.output if v] == [101, 102, 103, 104]
        assert not call.socket.received
        # First input of this call. Only the reminder can be in these samples.
        for at in range(t + 1190, t + 1350, 32):
            put(at, manual.SAMPLE[:1024])
        put(t + 1382, manual.SAMPLE[:1280])
        if native_mode:
            call.at(t + 1400)
            call.provider(True, idx=0)
            put(t + 1430, bytes(1600))
        for offset in range(1500, 1900, 50):
            if offset == 1750:
                call.at(t + 1719)
                call.vad(True)
            put(t + offset, (3800).to_bytes(2, "little") * 800)
        end = call.socket.received
        assert end == (650 if native_mode else 600) * 32
        call.at(t + 1910)
        call.receive(phrase, partial=True, idx=0, bounds=(0, end))
        heard = call.stt._span.heard
        call.at(t + 2050)
        call.vad(False)
        if native_mode:
            call.at(t + 2070)
            call.provider(False, idx=None, at_byte=end)
        call.at(t + 2160)
        call.receive(phrase, idx=0, bounds=(0, end))
        call.at(t + 6200)
    assert (_finish_user_words(call), heard) == (("", "") if echo else (phrase, phrase))
    assert len(call.records("final")) == len(call.records("interim")) == int(not echo)


@pytest.mark.parametrize("sent, count, reminder, phrase, echo", [
    pytest.param(False, 119, True, "silver key", True, id="some-onset-survived"),
    pytest.param(False, 120, True, "silver key", False, id="trimmed-old-voice"),
    pytest.param(False, 120, True, "pick one item", True, id="surviving-voice"),
    pytest.param(True, 22, True, "silver key", False, id="old-voice-sent"),
    pytest.param(True, 22, False, "silver key", False, id="no-voice-left"),
])
@pytest.mark.parametrize("positioned", [True, False], ids=["range", "fallback"])
def test_a_surviving_return_cannot_restore_a_lost_onset(
    realtime, sent, count, reminder, phrase, echo, positioned,
):
    call = realtime
    if not sent:
        call.run(call.socket.close())
    call.at(115)
    call.stt._spoken_text.add("Choose the gold or silver key.", reply="options")
    call.at(120)
    call.bot()
    call.at(600)
    call.bot(False)
    call.at(1100)
    call.vad(True)
    _send_sound_between(call, 1115, 1165)
    if sent:
        assert call.socket.received == 100 * 32
        call.run(call.socket.close())
    outside = (770).to_bytes(2, "little") * 800
    for i in range(count):
        at = 1215 + 50 * i
        if reminder and i == count - 12:
            call.at(at - 5)
            call.stt._spoken_text.add("Pick one item.", reply="reminder")
            call.at(at - 3)
            call.bot()
        call.at(at)
        call.audio(outside)
    t = 1215 + 50 * count
    if reminder:
        call.at(t + 15)
        call.bot(False)
    call.at(t + 50)
    call.reconnect()
    kept = 0 if sent else 120 - count
    assert b"".join(call.socket.chunks) == manual.SAMPLE * kept + outside * count
    end = call.socket.received
    if isinstance(call, NativeCall):
        call.at(t + 80)
        call.provider(True, idx=0)
    evidence = {"bounds": (0, end)} if positioned else {"positions": False}
    call.at(t + 120)
    call.receive(phrase, partial=True, idx=0, **evidence)
    call.at(t + 210)
    call.vad(False)
    if isinstance(call, NativeCall):
        call.at(t + 225)
        call.provider(False, idx=None, at_byte=end)
    call.at(t + 265)
    call.receive(phrase, idx=0, **evidence)
    call.at(t + 4300)
    assert _finish_user_words(call) == ("" if echo else phrase)
    assert len(call.records("final")) == len(call.records("interim")) == int(not echo)


# Two independent returns occupy one server utterance. Each side of a join
# needs its own positive match, even when the other side is long.


@pytest.mark.parametrize("first, second, phrase, echo", [
    pytest.param("send marked boxes", "to depot", "send boxes to depot", False,
                 id="borrow-from-right"),
    pytest.param("send boxes", "to north depot", "send boxes to depot", False,
                 id="borrow-from-left"),
    pytest.param("send marked boxes", "to the depot", "send marked boxes to depot", False,
                 id="borrow-from-three"),
    pytest.param("send the marked boxes", "to depot", "send marked boxes to depot", True,
                 id="ordinary-skip-on-left"),
    pytest.param("send boxes", "to the north depot", "send boxes to north depot", True,
                 id="ordinary-skip-on-right"),
    pytest.param("send marked boxes", "to depot", "send marked boxes to depot", True,
                 id="intact-both"),
    pytest.param("open side door", "choose new route", "open side new route", False,
                 id="two-interior-cuts"),
    pytest.param("open side door", "choose new route", "side door new route", True,
                 id="first-ends"),
    pytest.param("open side door", "choose new route", "open side choose new", True,
                 id="second-begins"),
    pytest.param("open side door", "choose new route", "door choose new route", False,
                 id="one-on-left"),
    pytest.param("open side door", "choose new route", "open side door choose", False,
                 id="one-on-right"),
    pytest.param("open side door", "choose new route", "new route side door", False,
                 id="reversed"),
])
def test_each_return_must_satisfy_its_own_stretch_limit(realtime, first, second, phrase, echo):
    call = realtime
    now, bounds = _two_bot_returns(call, first, second, ownership="overlap")
    words, _ = _finish_two_returns(call, "overlap", now, bounds, phrase, phrase)
    assert words == ("" if echo else phrase)
    assert len(call.records("interim")) == len(call.records("final")) == int(not echo)
    assert call.audit.cuts == ([] if echo else [(now + 260) * MS])


@pytest.mark.parametrize("first, second, partial, final, echo", [
    pytest.param("keep green", "seventeen", "keep green seventeen", "keep green 17", False,
                 id="one-number-word"),
    pytest.param("keep green", "twenty six", "keep green twenty six", "keep green 2 6", True,
                 id="one-amount-two-groups"),
    pytest.param("keep green", "twenty six", "keep green twenty six", "keep green 26", True,
                 id="one-amount-two-words"),
    pytest.param("keep green", "twenty six", "keep green forty six", "keep green 26", False,
                 id="value-not-proved"),
    pytest.param("keep green", "minus twenty six", "keep green minus twenty six", "keep green 26",
                 False, id="missing-sign"),
    pytest.param("keep green", "minus twenty six", "keep green minus twenty six", "keep green -26",
                 True, id="with-sign"),
    pytest.param("use twenty six mm", "keep speed", "use twenty six keep speed",
                 "use 26 keep speed", False, id="missing-unit"),
    pytest.param("use twenty six mm", "keep speed", "use twenty six mm keep speed",
                 "use 26 mm keep speed", True, id="intact-unit"),
    pytest.param("choose copper boxes", "do not choose copper lamps online",
                 "choose copper lamps online", "choose copper lamps online", False,
                 id="negated-middle"),
    pytest.param("choose copper", "do not choose copper lamps online",
                 "do not choose copper lamps online", "do not choose copper lamps online", True,
                 id="unchanged-prohibition"),
    pytest.param("open right", "do not use the side door",
                 "open right use the side door", "open right use the side door", False,
                 id="negated-right"),
])
def test_protected_edges_and_proved_word_counts_on_the_wire(
    realtime, first, second, partial, final, echo,
):
    call = realtime
    now, bounds = _two_bot_returns(call, first, second, ownership="overlap")
    words, _ = _finish_two_returns(call, "overlap", now, bounds, partial, final)
    assert words == ("" if echo else final)
    assert len(call.records("final")) == int(not echo)
    assert call.audit.cuts == ([] if echo else [(now + 260) * MS])


@pytest.mark.parametrize("said, reading, lost", [
    pytest.param("ten", "teen", True, id="ten-to-three"),
    pytest.param("teen", "ten", True, id="three-to-ten"),
    pytest.param("ten", "three", True, id="non-colliding-three"),
    pytest.param("ten", "ten", False, id="unchanged-ten"),
    pytest.param("teen", "teen", False, id="unchanged-three"),
])
def test_number_value_matters_for_a_passed_partial_without_a_final(realtime, said, reading, lost):
    """The echo matcher already distinguishes the two numbers with key 'ten'."""
    call = realtime
    call.at(150)
    call.stt._spoken_text.add(f"Show {said} copies.", reply="count")
    call.at(160)
    call.bot()
    if isinstance(call, NativeCall):
        call.at(230)
        call.provider(True, idx=0)
    call.at(300)
    call.vad(True)
    _send_sound_between(call, 320, 770)
    phrase = f"show {reading} copies"
    words, heard = _finish_two_returns(call, "overlap", 810, (0, 500 * 32), phrase, None)
    assert not words and not call.audit.cuts
    assert len(call.records("interim")) == int(lost)
    assert heard == (phrase if lost else "")
    assert [e["action"] for e in call.events("stt_repeat_requested")] == (
        ["ask_repeat"] if lost else []
    )


@pytest.mark.parametrize("copies, final, echo", [
    pytest.param(4, "read code A A A key 26 crates", True, id="four-first-letters"),
    pytest.param(5, "read code A A A key 26 crates", True, id="five-first-letters"),
    pytest.param(5, "read code A A A key 26 trays", True, id="earlier-suffix"),
    pytest.param(5, "read code A A A key 29 crates", False, id="different-value"),
    pytest.param(5, "read code A A A key 26 bags", False, id="different-noun"),
])
def test_repeated_letters_before_one_amount_do_not_displace_another(realtime, copies, final, echo):
    call = realtime
    second = "A " * copies + "key twenty six trays. A A A key twenty six crates."
    now, bounds = _two_bot_returns(call, "read code", second, ownership="overlap")
    partial = "read code A A A key twenty six"
    words, _ = _finish_two_returns(call, "overlap", now, bounds, partial, final)
    assert words == ("" if echo else final)
    assert len(call.records("final")) == int(not echo)
    assert call.audit.cuts == ([] if echo else [(now + 260) * MS])


@pytest.mark.parametrize("n, protect", [
    pytest.param(7, False, id="amount-eight"),
    pytest.param(8, False, id="amount-nine"),
    pytest.param(7, True, id="eligible-eight"),
    pytest.param(8, True, id="eligible-nine"),
])
def test_an_exact_later_return_survives_other_readings(realtime, n, protect):
    """The last suffix still has its own value or its own affirmative clause."""
    call = realtime
    if protect:
        second = "Do not start again. " * n + "Start again."
        partial = final = "open left start again"
    else:
        nouns = "bars trays doors walls sticks skies beams tiles".split()
        second = "".join(f"Twenty six {noun}. " for noun in nouns[:n]) + "Twenty six cups."
        partial, final = "open left twenty six", "open left 26 cups"
    now, bounds = _two_bot_returns(call, "open left", second, ownership="overlap")
    words, _ = _finish_two_returns(call, "overlap", now, bounds, partial, final)
    assert words == "" and not call.records("final") and not call.audit.cuts


@pytest.mark.parametrize("first, second, partial, final, echo", [
    pytest.param("ship twenty", "six crates today", "ship twenty six crates today",
                 "ship 20 crates today", False, id="twenty-is-only-a-prefix"),
    pytest.param("ship twenty", "six crates today", "ship twenty six crates today",
                 "ship 26 crates today", True, id="twenty-six-intact"),
    pytest.param("ship twenty", "six crates today", "ship twenty six crates today",
                 "ship 29 crates today", False, id="new-amount"),
    pytest.param("send one hundred", "and twelve sheets tomorrow",
                 "send one hundred and twelve sheets tomorrow", "send 100 sheets tomorrow",
                 False, id="magnitude-prefix"),
    pytest.param("open code zero three", "five four this afternoon",
                 "open code zero three five four this afternoon", "open code 03 this afternoon",
                 False, id="identifier-prefix"),
    pytest.param("load twenty six", "mm tubing right here",
                 "load twenty six mm tubing right here", "load 26 tubing right here",
                 False, id="unit-cut"),
    pytest.param("leave gate", "locked and do not leave gate open please",
                 "leave gate open please", "leave gate open please",
                 False, id="negation-in-the-same-sentence"),
    pytest.param("do not", "close shutter", "close shutter", "close shutter",
                 False, id="negation-at-flush"),
])
@pytest.mark.parametrize("credit", [800, 860], ids=["adjacent-views", "overlapping-views"])
def test_one_sentence_keeps_its_meaning_when_its_prefix_is_in_both_returns(
    realtime, first, second, partial, final, echo, credit,
):
    """The first output can be credited just before or just after bot start."""
    _flushed_sentence_return(realtime, first, second, partial, final, credit, echo)


@pytest.mark.parametrize("first, second, partial, final, separate, echo", [
    pytest.param("ship twenty", "six crates today", "ship twenty six crates today",
                 "ship 26 crates today", True, False, id="different-replies"),
    pytest.param("ship twenty.", "six crates today", "ship twenty six crates today",
                 "ship 26 crates today", False, False, id="full-stop"),
    pytest.param("do not", "close shutter", "close shutter", "close shutter",
                 True, True, id="different-replies-at-negation"),
    pytest.param("do not.", "close shutter", "close shutter", "close shutter",
                 False, True, id="full-stop-at-negation"),
])
def test_a_real_sentence_boundary_ends_the_number_or_prohibition(
    realtime, first, second, partial, final, separate, echo,
):
    _flushed_sentence_return(realtime, first, second, partial, final, 800, echo, separate=separate)


def _flushed_sentence_return(call, first, second, partial, final, credit, echo, *, separate=False):
    from voice_runtime.frames import TTSFlushHintFrame

    native_mode = isinstance(call, NativeCall)
    with _StreamingReply(call) as tts:
        call.at(210)
        tts.put(frames.LLMFullResponseStartFrame())
        tts.put(frames.TextFrame(first + " "))
        call.at(770)
        tts.put(frames.LLMFullResponseEndFrame() if separate else TTSFlushHintFrame())
        for t, action in sorted([(810, call.bot), (credit, lambda: tts.audio(120))]):
            call.at(t)
            action()
        call.at(1100)
        tts.final()
        call.at(1400)
        call.bot(False)
        call.at(1600)
        if separate:
            tts.put(frames.LLMFullResponseStartFrame())
        tts.put(frames.TextFrame(second + "."))
        tts.put(frames.LLMFullResponseEndFrame())
        _send_sound_between(call, 1650, 1950)
        call.at(2010)
        call.audio(manual.SAMPLE)
        if native_mode:
            call.at(2030)
            call.provider(True, idx=0)
            call.at(2040)
            call.audio(bytes(1600))
        call.at(2085)
        tts.audio(121)
        call.at(2090)
        call.bot()
        call.at(2460)
        tts.final()
        assert [v for v in tts.output if v] == [120, 121]
        assert len({reply for _, reply in call.stt._spoken_text._credits}) == 1 + int(separate)
        call.at(3500)
        call.vad(True)
        _send_sound_between(call, 3550, 3900)
        end = call.socket.received
        assert end == (850 if native_mode else 800) * 32
        call.at(3970)
        call.receive(partial, partial=True, idx=0, bounds=(0, end))
        call.at(4100)
        call.vad(False)
        if native_mode:
            call.at(4130)
            call.provider(False, idx=None, at_byte=end)
        call.at(4170)
        call.receive(final, idx=0, bounds=(0, end))
        call.at(4380)
        call.bot(False)
        call.at(7900)
    assert _finish_user_words(call) == ("" if echo else final)
    assert len(call.records("final")) == int(not echo)
    assert call.audit.cuts == ([] if echo else [4170 * MS])


@pytest.fixture(params=["manual", "vad"], ids=["manual", "native"])
def threshold_call(request, monkeypatch, record_property, confirmation):
    endpoint = request.param

    class ThresholdCall(NativeCall if endpoint == "vad" else manual.ManualCall):
        async def start(self, guard):
            config = local._config
            overrides = {"telephony": {"turn_detection": {"start_secs": confirmation}}}
            with self.patch.context() as patch:
                patch.setattr(local, "_config", lambda unused: config({
                    "mode": "custom", "overrides": overrides,
                }))
                self.pipeline = manual.build(self.patch, endpointing=endpoint)
            assert self.pipeline.admission.turn["start_secs"] == confirmation
            await self.start_worker()

    yield from manual.worker_script(ThresholdCall, monkeypatch, record_property)


@pytest.mark.parametrize("confirmation", [0.2, 1.0], ids=["default", "maximum"])
@pytest.mark.parametrize("playback", [None, 190, 486], ids=["quiet", "under-bot", "bot-after-onset"])
def test_sustained_input_used_to_confirm_speech_reaches_the_socket(
    threshold_call, confirmation, playback,
):
    """Exercise the actual gate and Pipecat confirmation counter, with scripted confidence."""
    import math
    import struct

    call = threshold_call
    inner, = (p for p in call.pipeline.worker.pipeline.processors if isinstance(p, Pipeline))
    detector, = (p for p in inner.processors if isinstance(p, manual.VADProcessor))
    analyzer = detector._vad_controller._vad_analyzer
    assert analyzer.params.start_secs == confirmation
    assert analyzer.num_frames_required() == 512

    async def measure(data):
        # Keep the analyzer on the virtual loop instead of using an executor.
        return analyzer._run_analyzer(data)

    call.patch.setattr(analyzer, "voice_confidence", lambda raw: float(any(raw)))
    call.patch.setattr(analyzer, "analyze_audio", measure)
    packets = [
        struct.pack("<512h", *(round((8300 + i) * math.sin(2 * math.pi * 430 * k / RATE))
                              for k in range(512)))
        for i in range(41)
    ]
    if playback == 190:
        call.at(playback)
        call.bot()
    started = None
    for i in range(-4, 73):
        t = 360 + 32 * i
        if playback == 486 and i == 4:
            call.at(playback)
            call.bot()
        call.at(t)
        packet = packets[i] if 0 <= i < len(packets) else bytes(1024)
        call.run(call.pipeline.worker.queue_frame(frames.InputAudioRawFrame(packet, RATE, 1)))
        if call.stt._span is not None and started is None:
            started = i
    assert started is not None and call.stt._span is None
    assert call.stt._span_seq == 1
    # Every 32 ms block in this confirmation interval was continuous speech.
    # This deliberately asks for less than the full pre-roll.
    first = started + 1 - round(confirmation / 0.032)
    assert 0 <= first <= started < len(packets)
    confirmed = b"".join(packets[first:started + 1])
    wire = b"".join(call.socket.chunks)
    if playback is not None:
        call.at(2710)
        call.bot(False)
    call.finish()
    assert wire.count(confirmed) == 1
    assert wire.count(b"".join(packets[started + 1:])) == 1


@pytest.mark.parametrize("parts, duration", [(1, 3150), (8, 350), (16, 150), (32, 50)])
def test_one_unrelated_partial_checks_its_fragmented_return_once(assembled, parts, duration):
    """Count calls through the current matcher entrance, including a lower bound."""
    call = assembled
    ref = call.stt._spoken_text
    call.at(110)
    ref.add("The left window has the lighter blue frame and the shelf on its right "
            "has three small round keys.", reply="one")
    call.at(120)
    call.bot()
    call.at(180)
    call.vad(True)
    call.at(200)
    call.provider(True, idx=0)
    _script_local_detector(call)
    _gate_piece(call, 235, sound=False)
    _gate_piece(call, 285, duration=300)
    t = 585
    for i in range(parts):
        if i:
            _gate_piece(call, t, sound=False)
            t += 50
        _gate_piece(call, t, duration=duration)
        t += duration
    assert t == 3735
    bounds = (0, call.socket.received)
    phrase = "bring a different panel from another section with a handle"
    entrance = "echo_match_returns" if hasattr(ref, "echo_match_returns") else "echo_match"
    match = getattr(ref, entrance)
    comparisons = 0

    def count(*args, **kwargs):
        nonlocal comparisons
        comparisons += 1
        return match(*args, **kwargs)

    with call.patch.context() as patch:
        patch.setattr(ref, entrance, count)
        call.at(t + 1)
        call.receive(phrase, partial=True, idx=0, bounds=bounds)
    call.at(t + 100)
    call.vad(False)
    call.at(t + 160)
    call.bot(False)
    call.at(t + 220)
    call.provider(False, idx=None, at_byte=bounds[1])
    call.at(t + 240)
    call.receive(phrase, idx=0, bounds=bounds)
    call.at(t + 4100)
    assert _finish_user_words(call) == phrase
    assert len(call.records("interim")) == 1 and comparisons == 1


# Round 20. Same two output packets and server positions on each side.
# Credit at 800 makes the views adjacent, 860 repeats some earlier serials.
# The second packet can continue the sentence or start the next one.


@pytest.mark.parametrize("first, second, partial, final, echo", [
    pytest.param("seal the boxes.", "check the blue labels",
                 "seal the boxes blue labels", "seal the boxes blue labels", True,
                 id="first-reaches-period"),
    pytest.param("close the cabinet.", "then leave the four keys here",
                 "close the cabinet four keys here", "close the cabinet four keys here", True,
                 id="longer-clip-at-period"),
    pytest.param("close the cabinet.", "then leave the four keys here",
                 "close the four keys here", "close the four keys here", False,
                 id="both-interior"),
    pytest.param("use express.", "delivery costs extra",
                 "express delivery", "express delivery", False, id="one-word-from-each"),
    pytest.param("use express", "delivery costs extra",
                 "express delivery", "express delivery", True, id="same-sentence"),
    pytest.param("mark these boxes.", "wrap all trays",
                 "mark boxes wrap all trays", "mark boxes wrap all trays", False,
                 id="no-borrowing-across-period"),
    pytest.param("keep the red box.", "do not pick a blue box",
                 "keep the red box pick a blue box", "keep the red box pick a blue box", False,
                 id="second-sentence-prohibition"),
    pytest.param("ship twenty.", "six crates today",
                 "ship twenty six crates today", "ship 26 crates today", False,
                 id="two-amounts"),
])
@pytest.mark.parametrize("credit", [800, 860], ids=["adjacent", "shared"])
def test_a_period_at_a_return_edge_survives_an_overlapping_view(
    realtime, first, second, partial, final, echo, credit,
):
    _flushed_sentence_return(realtime, first, second, partial, final, credit, echo)


@pytest.mark.parametrize("first, second, partial, final, echo", [
    pytest.param("select locker no.", "17 today", "17 today", "17 today", True,
                 id="number-after-abbreviation"),
    pytest.param("select locker no.", "seventeen tomorrow", "seventeen tomorrow", "17 tomorrow",
                 True, id="proved-number-after-abbreviation"),
    pytest.param("select locker no.", "seventeen tomorrow",
                 "select locker no seventeen tomorrow", "select locker no 17 tomorrow",
                 True, id="complete-abbreviation"),
    pytest.param("select locker no.", "seventeen tomorrow",
                 "seventeen tomorrow", "19 tomorrow", False, id="changed-locker"),
    pytest.param("select locker no.", "17 today",
                 "select locker 17 today", "select locker 17 today", True,
                 id="abbreviation-can-be-skipped"),
    pytest.param("set the latch to -", "25 degrees", "set the latch to -25 degrees",
                 "set the latch to -25 degrees", True, id="lone-sign"),
    pytest.param("set the latch to -", "25 degrees", "set the latch to -25 degrees",
                 "set the latch to 25 degrees", False, id="lone-sign-missing"),
    pytest.param("shift by +40", "mm along rail", "shift by +40 mm along rail",
                 "shift by +40 mm along rail", True, id="signed-unit"),
    pytest.param("shift by +40", "mm along rail", "shift by +40 mm along rail",
                 "shift by +40 along rail", False, id="signed-unit-missing"),
    pytest.param("shift by +40", "mm along rail", "shift by +40 mm along rail",
                 "shift by 40 mm along rail", False, id="positive-sign-missing"),
    pytest.param("shift by -40", "mm along rail", "shift by -40 mm along rail",
                 "shift by -40 along rail", False, id="negative-unit-missing"),
    pytest.param("use 40 kilowatt", "hours in total", "use 40 kilowatt hours in total",
                 "use 40 kilowatt hours in total", True, id="joined-energy-unit"),
    pytest.param("use 40 kilowatt", "hours in total", "use 40 kilowatt hours in total",
                 "use 40 kilowatt in total", False, id="changed-energy-to-power"),
    pytest.param("pay 40 per", "cent in cash", "pay 40 per cent in cash",
                 "pay 40 per cent in cash", True, id="joined-percentage"),
])
@pytest.mark.parametrize("credit", [800, 860], ids=["adjacent", "shared"])
def test_a_result_covering_both_outputs_uses_the_completed_reading(
    realtime, first, second, partial, final, echo, credit,
):
    _flushed_sentence_return(realtime, first, second, partial, final, credit, echo)


def _confirm_on_input(call, *, confidence=None):
    """Run the local confirmation counter synchronously, scripting only confidence."""
    inner, = (p for p in call.pipeline.worker.pipeline.processors if isinstance(p, Pipeline))
    processor, = (p for p in inner.processors if isinstance(p, manual.VADProcessor))
    analyzer = processor._vad_controller._vad_analyzer

    async def measure(data):
        return analyzer._run_analyzer(data)

    call.patch.setattr(analyzer, "voice_confidence", confidence or (lambda block: float(any(block))))
    call.patch.setattr(analyzer, "analyze_audio", measure)
    return analyzer.params.start_secs


def _at_mic(call, t, data):
    call.at(t)
    call.run(call.pipeline.worker.queue_frame(frames.InputAudioRawFrame(data, RATE, 1)))


@pytest.mark.parametrize("x, y, flush, partial, final, echo", [
    pytest.param("seal the boxes.", "check the blue labels", False,
                 "seal the boxes blue labels", "seal the boxes blue labels", True,
                 id="clipped-at-period"),
    pytest.param("seal the boxes.", "check the blue labels", False,
                 "seal the boxes check the blue labels", "seal the boxes check the blue labels",
                 True, id="complete"),
    pytest.param("use express.", "delivery costs extra", False,
                 "express delivery", "express delivery", False, id="two-short-pieces"),
    pytest.param("select locker no.", "17 today", True, "17 today", "17 today",
                 True, id="abbreviation"),
    pytest.param("select locker no.", "17 today", True, "17 today", "19 today",
                 False, id="different-number"),
    pytest.param("use 40 kilowatt", "hours in total", True, "use 40 kilowatt hours in total",
                 "use 40 kilowatt in total", False, id="different-unit"),
    pytest.param("use 40 kilowatt", "hours in total", True, "use 40 kilowatt hours in total",
                 "use 40 kilowatt hours in total", True, id="same-unit"),
    pytest.param("shift by +40", "mm along rail", True, "shift by +40 mm along rail",
                 "shift by +40 along rail", False, id="unit-missing"),
])
def test_an_earlier_tail_expires_inside_one_playing_reply(realtime, x, y, flush, partial, final, echo):
    """No bot stop at the sentence seam. The previous reply's tail expires at 1450."""
    from voice_runtime.frames import TTSFlushHintFrame

    call = realtime
    native_mode = isinstance(call, NativeCall)
    _confirm_on_input(call)
    block = (4880).to_bytes(2, "little") * 800
    with _StreamingReply(call) as tts:
        call.at(210)
        tts.put(frames.LLMFullResponseStartFrame())
        tts.put(frames.TextFrame("Start here."))
        tts.put(frames.LLMFullResponseEndFrame())
        call.at(250)
        call.bot()
        tts.audio(101)
        call.at(850)
        tts.final()
        call.bot(False)
        call.at(935)
        tts.put(frames.LLMFullResponseStartFrame())
        if flush:
            tts.put(frames.TextFrame(x + " "))
            call.at(973)
            tts.put(TTSFlushHintFrame())
        else:
            tts.put(frames.TextFrame(x + " " + y + "."))
            tts.put(frames.LLMFullResponseEndFrame())
        call.at(1010)
        call.bot()
        tts.audio(102)
        if flush:
            call.at(1120)
            tts.put(frames.TextFrame(y + "."))
            tts.put(frames.LLMFullResponseEndFrame())
        for t in range(1150, 1501, 50):
            _at_mic(call, t, block)
        call.at(1545)
        tts.final()
        for t in range(1550, 1900, 50):
            _at_mic(call, t, block)
        if native_mode:
            call.at(1891)
            assert call.socket.received > 0
            call.provider(True, idx=0)
        call.at(1900)
        tts.audio(103)
        assert tts.output == ([101, 102, 103] if flush else [101, 102, 0, 103])
        for t in range(1910, 2261, 50):
            _at_mic(call, t, block)
        end = call.socket.received
        assert call.stt._span is not None and end == 950 * 32
        call.at(2280)
        call.receive(partial, partial=True, idx=0, bounds=(0, end))
        for t in range(2310, 2511, 50):
            _at_mic(call, t, bytes(1600))
        assert call.stt._span is None and call.stt._span_seq == 1
        if native_mode:
            call.at(2520)
            call.provider(False, idx=None, at_byte=end)
        call.at(2540)
        call.receive(final, idx=0, bounds=(0, end))
        call.at(2690)
        tts.final()
        call.bot(False)
        call.at(6200)
    assert _finish_user_words(call) == ("" if echo else final)
    assert len(call.records("final")) == int(not echo)
    assert call.audit.cuts == ([] if echo else [2540 * MS])


@pytest.mark.parametrize("first_count, later_count, ending, echo", [
    (8, 6, "26 crates", True), (9, 6, "26 crates", True),
    (8, 7, "26 crates", True), (9, 7, "26 crates", True),
    (9, 7, "26 trays", True), (9, 7, "29 crates", False),
])
def test_equal_alignments_at_the_first_amount_leave_room_for_a_later_one(
    realtime, first_count, later_count, ending, echo,
):
    call = realtime
    prefix = "A " * first_count + "key twenty six trays. "
    exact = "A " * later_count + "key "
    second = prefix + exact + "twenty six crates."
    now, bounds = _two_bot_returns(call, "read code", second, ownership="overlap")
    phrase = "read code " + exact
    final = phrase + ending
    words, _ = _finish_two_returns(call, "overlap", now, bounds, phrase + "twenty six", final)
    assert words == ("" if echo else final)
    assert len(call.records("final")) == int(not echo)
    assert call.audit.cuts == ([] if echo else [(now + 260) * MS])


@pytest.mark.parametrize("first, second, partial, final, echo", [
    ("order the twenty six", "pack bolts", "order twenty six pack bolts",
     "order 26 pack bolts", False),
    ("order the twenty six", "pack bolts", "order twenty six pack bolts",
     "order 2 6 pack bolts", True),
    ("enter the zero four seven one", "pack bolts", "enter zero four seven one pack bolts",
     "enter 04 71 pack bolts", True),
    ("pack bolts", "enter the zero four seven one", "pack bolts enter zero four seven one",
     "pack bolts enter 04 71", True),
    ("check the prepared zero four seven one", "pack bolts",
     "check the prepared zero four seven one pack bolts", "check 04 71 pack bolts", False),
    ("enter zero four seven one", "pack bolts", "enter zero four seven one pack bolts",
     "enter 04 17 pack bolts", False),
    ("enter zero four seven one", "pack bolts", "enter zero four seven one pack bolts",
     "enter 04 pack bolts", False),
    ("bring the one hundred and five cups", "pack bolts", "bring one hundred five cups pack bolts",
     "bring 105 cups pack bolts", True),
    ("bring the one hundred and five", "pack bolts", "bring one hundred five pack bolts",
     "bring 105 pack bolts", False),
    ("one hundred and five", "pack bolts", "one hundred five pack bolts",
     "one hundred five pack bolts", True),
    ("keep marked tiles", "select three hundred and seven bolts",
     "keep tiles select three hundred seven bolts", "keep tiles select 307 bolts", False),
    ("select three hundred and seven bolts", "keep marked tiles",
     "select three hundred seven bolts keep tiles", "select 307 bolts keep tiles", False),
    ("we ship the boxes", "paint the lower door", "we ship boxes paint lower door",
     "we ship boxes paint lower door", True),
], ids=["two-words", "three-words", "code-first", "code-last", "two-gaps", "changed-code",
        "prefix", "free-and", "paid-gap", "words", "first-too-short", "last-too-short", "both"])
def test_each_half_of_a_repeated_amount_has_its_own_allowance(
    realtime, first, second, partial, final, echo,
):
    call = realtime
    now, bounds = _two_bot_returns(call, first, second, ownership="overlap")
    words, _ = _finish_two_returns(call, "overlap", now, bounds, partial, final)
    assert words == ("" if echo else final)
    assert len(call.records("final")) == int(not echo)
    assert call.audit.cuts == ([] if echo else [(now + 260) * MS])


@pytest.mark.parametrize("said, reading, lost", [
    ("07 15", "07 15", False), ("07 15", "07 51", True),
    ("07 15", "07 15 52", True), ("0 7 1 5", "0 7 5 1", True),
    ("ten 10", "teen 10", True), ("one hundred and five", "one hundred five", False),
    ("07 15", "07 52 15", True), ("07 15", "15 07", True),
    ("A12 18", "A12 19", True), ("A12 18", "A13 18", True),
])
def test_a_different_digit_or_order_remains_evidence_without_a_final(
    realtime, said, reading, lost,
):
    call = realtime
    call.at(150)
    call.stt._spoken_text.add(f"Confirm {said} today.", reply="ticket")
    call.at(160)
    call.bot()
    call.at(300)
    call.vad(True)
    _send_sound_between(call, 320, 770)
    if isinstance(call, NativeCall):
        call.at(790)
        call.provider(True, idx=0)
    phrase = f"confirm {reading} today"
    words, heard = _finish_two_returns(call, "overlap", 810, (0, 500 * 32), phrase, None)
    assert not words and not call.audit.cuts
    assert len(call.records("interim")) == int(lost)
    assert heard == (phrase if lost else "")
    assert [e["action"] for e in call.events("stt_repeat_requested")] == (
        ["ask_repeat"] if lost else []
    )


@pytest.mark.parametrize("dropped", [False, True], ids=["sent", "held-overflow"])
@pytest.mark.parametrize("positions", [False, True], ids=["fallback", "timed"])
@pytest.mark.parametrize("reminder, phrase, echo", [
    (False, "silver key", False), (True, "silver key", False),
    (True, "pick one item", True), (True, "open now", False),
], ids=["no-further-reply", "old-choice", "current-echo", "new-request"])
def test_a_third_socket_uses_just_the_speech_on_that_socket(
    realtime, dropped, positions, reminder, phrase, echo,
):
    call = realtime
    if dropped:
        call.run(call.socket.close())
    call.at(115)
    call.stt._spoken_text.add("Choose the gold or silver key", reply="options")
    call.at(120)
    call.bot()
    call.at(600)
    call.bot(False)
    call.at(1100)
    call.vad(True)
    _send_sound_between(call, 1115, 1165)
    if not dropped:
        call.run(call.socket.close())
    count = 120 if dropped else 4
    packet = (770).to_bytes(2, "little") * 800
    for i in range(count):
        call.at(1215 + i * 50)
        call.audio(packet)
    t = 1215 + count * 50
    call.at(t + 50)
    first = call.reconnect()
    assert first.received == (0 if dropped else 100 * 32)
    assert b"".join(call.socket.chunks) == packet * count
    call.run(call.socket.close())
    t += 800
    if reminder:
        call.at(t + 5)
        call.stt._spoken_text.add("Pick one item", reply="reminder")
        call.at(t + 15)
        call.bot()
    fresh = (940).to_bytes(2, "little") * 800
    for i in range(8):
        call.at(t + 30 + i * 50)
        call.audio(fresh)
    if reminder:
        call.at(t + 450)
        call.bot(False)
    call.at(t + 495)
    call.reconnect()
    assert b"".join(call.socket.chunks) == fresh * 8
    end = call.socket.received
    if isinstance(call, NativeCall):
        call.at(t + 550)
        call.provider(True, idx=0)
    evidence = {"bounds": (0, end)} if positions else {"positions": False}
    call.at(t + 585)
    call.receive(phrase, partial=True, idx=0, **evidence)
    call.at(t + 610)
    call.vad(False)
    if isinstance(call, NativeCall):
        call.at(t + 685)
        call.provider(False, idx=None, at_byte=end)
    call.at(t + 755)
    call.receive(phrase, idx=0, **evidence)
    call.at(t + 5100)
    assert _finish_user_words(call) == ("" if echo else phrase)
    assert len(call.records("final")) == len(call.records("interim")) == int(not echo)
    # A whole unanswered six seconds really did leave on socket two.
    assert [e["action"] for e in call.events("stt_repeat_requested")] == (
        ["ask_repeat"] if dropped else []
    )


@pytest.mark.parametrize("positions", [False, True], ids=["fallback", "timed"])
@pytest.mark.parametrize("swaps", [1, 2])
@pytest.mark.parametrize("stall", [False, True], ids=["completed", "in-flight"])
def test_a_covered_prefix_does_not_move_its_echo_window_to_the_new_wire(
    realtime, positions, swaps, stall,
):
    """The server saw the exact same bytes whether the local send completed or stalled."""
    call = realtime
    call.at(115)
    call.stt._spoken_text.add("Choose the gold or silver key", reply="options")
    call.at(120)
    call.bot()
    call.at(600)
    call.bot(False)
    call.at(1100)
    call.vad(True)
    old = call.socket
    release = old.stall_next_send("audio_input") if stall else None
    try:
        call.at(1115)
        call.audio(manual.SAMPLE)
        assert old.received == 50 * 32
        if isinstance(call, NativeCall):
            call.at(1130)
            call.provider(True, idx=0)
            call.at(1170)
            call.provider(False, idx=None, at_byte=old.received)
        call.at(1205)
        call.receive("go", idx=0, bounds=(0, old.received))
        assert len(call.records("final")) == 1
        for i in range(swaps):
            call.at(1240 + i * 10)
            call.reconnect()
            assert call.socket.received == 0
    finally:
        if release is not None:
            release.set()
            call.loop.drain()
    _send_sound_between(call, 1260, 1710)
    end = call.socket.received
    assert end == 500 * 32
    if isinstance(call, NativeCall):
        call.at(1730)
        call.provider(True, idx=0)
    evidence = {"bounds": (0, end)} if positions else {"positions": False}
    call.at(1775)
    call.receive("silver key", partial=True, idx=0, **evidence)
    call.at(1850)
    call.vad(False)
    if isinstance(call, NativeCall):
        call.at(1900)
        call.provider(False, idx=None, at_byte=end)
    call.at(1930)
    call.receive("silver key", idx=0, **evidence)
    call.at(6360)
    assert _finish_user_words(call) == "go silver key"
    assert len(call.records("final")) == 2 and len(call.records("interim")) == 1


@pytest.fixture(params=["manual", "vad"], ids=["manual", "native"])
def channel_call(request, monkeypatch, record_property, channel, confirmation):
    """Resolve actual defaults when no override was supplied. Keep the socket offline."""
    endpoint = request.param

    class ChannelCall(NativeCall if endpoint == "vad" else manual.ManualCall):
        async def start(self, guard):
            build = pipeline.build_voice_pipeline
            config = local._config

            def for_channel(**kwargs):
                return build(**{**kwargs, "transport_kind": channel})

            with self.patch.context() as patch:
                if confirmation is not None:
                    profile = {channel: {"turn_detection": {"start_secs": confirmation}}}
                    patch.setattr(local, "_config", lambda unused: config({
                        "mode": "custom", "overrides": profile,
                    }))
                patch.setattr(pipeline, "build_voice_pipeline", for_channel)
                self.pipeline = manual.build(self.patch, endpointing=endpoint)
            expected = confirmation if confirmation is not None else (
                0.3 if channel == "browser" else 0.2
            )
            assert self.pipeline.admission.turn["start_secs"] == expected
            await self.start_worker()

    yield from manual.worker_script(ChannelCall, monkeypatch, record_property)


def _tone20(index):
    import math
    import struct

    return struct.pack("<512h", *(round((8300 + index) * math.sin(2 * math.pi * 430 * k / RATE))
                                 for k in range(512)))


@pytest.mark.parametrize("channel", ["telephony", "browser"])
@pytest.mark.parametrize("confirmation, low_frames", [(0.65, 8), (0.70, 0), (0.70, 8), (0.75, 8)])
def test_confirming_while_the_guarded_ring_is_full_preserves_sample_alignment(
    channel_call, channel, confirmation, low_frames,
):
    call = channel_call
    packets = [_tone20(i) for i in range(55)]
    candidates = 0

    def confidence(data):
        nonlocal candidates
        if not any(data):
            return 0.0
        candidates += 1
        return float(candidates > low_frames)

    assert _confirm_on_input(call, confidence=confidence) == confirmation
    call.at(190)
    call.bot()
    for i in range(-9, 80):
        data = packets[i] if 0 <= i < len(packets) else bytes(1024)
        _at_mic(call, 1400 + 32 * i, data)
    assert call.stt._span_seq == 1 and call.stt._span is None
    call.at(3998)
    call.bot(False)
    call.finish()
    chunks = call.socket.chunks
    wire = b"".join(chunks)
    # Even the last packet, well past confirmation, must decode on a PCM16 boundary.
    final = wire.index(packets[-1])
    assert (final % 2, [len(chunk) for chunk in chunks if len(chunk) % 2]) == (0, [])


@pytest.mark.parametrize("channel, confirmation, limit_ms", [
    ("telephony", None, 400), ("browser", None, 500),
    ("telephony", 0.70, 900), ("telephony", 1.0, 1200),
])
@pytest.mark.parametrize("release", [False, True], ids=["onset", "release"])
def test_guarded_audio_has_one_sample_aligned_window_in_both_paths(
    channel_call, channel, confirmation, limit_ms, release,
):
    call = channel_call
    call.at(110)
    call.bot()
    packets = [(6144 + i).to_bytes(2, "little") * 800 for i in range(25)]
    for i, packet in enumerate(packets):
        if release and i == 13:
            call.at(970)
            call.bot(False)
        call.at(350 + i * 50)
        call.audio(packet)
    assert call.socket.received == 0
    wait = (9472).to_bytes(2, "little") * 800
    if release:
        call.at(1584)
        call.audio(wait)
    call.at(1610 if release else 1584)
    call.vad(True)
    fresh = (9984).to_bytes(2, "little") * 800
    call.at(1660)
    call.audio(fresh)
    call.at(1710)
    call.vad(False)
    if not release:
        call.at(1800)
        call.bot(False)
    call.finish()
    expected = b"".join(packets[-(limit_ms // 50):]) + (wait if release else b"") + fresh
    if isinstance(call, NativeCall):
        expected += b"".join(SILENCE)
    wire = b"".join(call.socket.chunks)
    assert (len(wire), wire == expected, all(len(p) % 2 == 0 for p in call.socket.chunks)) == (
        len(expected), True, True,
    )


@pytest.mark.parametrize("channel_call", ["vad"], indirect=True)
@pytest.mark.parametrize("channel, confirmation", [
    ("browser", None), ("telephony", None), ("telephony", 1.0),
])
@pytest.mark.parametrize("head_ms, spacing", [
    (0, 32), (640, 32), (800, 32), (1024, 32), (0, 4),
], ids=["whole", "short", "below-floor", "above-floor", "quiet-backlog"])
def test_gate_silence_before_the_first_sound_cannot_put_the_gap_over_a_second(
    channel_call, channel, confirmation, head_ms, spacing,
):
    """Forty quiet blocks. Only their delivery cadence varies. No earlier partial or loss."""
    call = channel_call
    _confirm_on_input(call)
    packets = [_tone20(i) for i in range(45)]
    for i in range(-40, 58):
        data = packets[i] if 0 <= i < len(packets) else bytes(1024)
        at = 1400 + i * (spacing if i < 0 else 32)
        _at_mic(call, at, data)
        if i == head_ms // 32 + 7:
            assert call.socket.received >= len(packets[0])
            call.provider(True, idx=0)
        if i == 47:
            end = b"".join(call.socket.chunks).index(packets[-1]) + 1024
            call.provider(False, idx=None, at_byte=end)
    wire = b"".join(call.socket.chunks)
    start = wire.index(b"".join(packets))
    assert start > 0 and not any(wire[:start])
    assert end == start + 45 * 1024 and not any(wire[end:])
    assert call.stt._span_seq == 1 and call.stt._span is None
    call.at(3274)
    call.receive("open top drawer", idx=0, bounds=(start + head_ms * 32, end))
    call.at(8424)
    assert _finish_user_words(call) == "open top drawer"
    assert len(call.records("final")) == 1
    owed = int(head_ms > 1000)
    assert (len(call.events("stt_final_missing")), len(call.events("stt_repeat_requested"))) == (
        owed, owed,
    )


@pytest.mark.parametrize("channel_call", ["vad"], indirect=True)
@pytest.mark.parametrize("channel, confirmation, distance", [
    ("browser", None, 450), ("browser", None, 550), ("telephony", 1.0, 1000),
])
@pytest.mark.parametrize("early_end", [True, False], ids=["lead", "ordinary-binding"])
@pytest.mark.parametrize("sound", [False, True], ids=["gate-silence", "soft-words"])
def test_the_new_onset_margin_cannot_relabel_known_silence_as_local_words(
    channel_call, channel, confirmation, distance, early_end, sound,
):
    call = channel_call
    t = 2100 - distance - 200
    for i in range(4):
        call.at(t + i * 50)
        call.audio((950).to_bytes(2, "little") * 800 if sound else bytes(1600))
        if i == 1:
            call.provider(True, idx=0)
    end = call.socket.received
    assert end == 200 * 32 and any(b"".join(call.socket.chunks)) == sound
    call.at(t + 202)
    if early_end:
        call.provider(False, idx=None, at_byte=end)
    for tick in range(t + 210, 2085, 50):
        call.at(tick)
        call.audio(bytes(1600) if tick < 1950 else manual.SAMPLE)
    call.at(2100)
    call.vad(True)
    call.at(2105)
    call.audio(manual.SAMPLE)
    call.at(2115)
    call.receive("keep left", partial=True, idx=0, bounds=(0, end))
    if not early_end:
        call.at(2118)
        call.provider(False, idx=None, at_byte=end)
    call.at(2120)
    call.receive("keep left", idx=0, bounds=(0, end))
    _send_sound_between(call, 2155, 2405)
    call.at(2490)
    call.vad(False)
    call.at(5920)
    words = _finish_user_words(call)
    inside = distance < (500 if channel == "browser" else 1200)
    admitted = inside and sound
    assert (len(call.records("interim")), len(call.records("final")), words) == (
        int(admitted), int(admitted), "keep left" if admitted else "",
    )
    assert len(call.events("stt_final_missing")) == int(not admitted or distance == 1000)


@pytest.mark.parametrize("gap, unnamed, choice, echo", [
    pytest.param(1, "before", "silver key", False, id="unnamed-before-reminder"),
    pytest.param(7, "before", "silver key", False, id="oldest-stop-still-kept"),
    pytest.param(7, "before", "see the items", True, id="current-text"),
    pytest.param(1, "during", "silver key", True, id="unknown-continuation"),
    pytest.param(7, "during", "see the items", True, id="tail-of-unknown-continuation"),
])
def test_one_unidentified_credit_only_disqualifies_stops_before_it(
    realtime, gap, unnamed, choice, echo,
):
    call = realtime
    ref = call.stt._spoken_text
    call.at(120)
    call.bot()
    call.at(121)
    ref.add("Red box", reply="A")
    call.at(640)
    ref.add("silver key", reply="A")
    call.at(751)
    call.bot(False)
    if unnamed == "before":
        call.at(835)
        ref.add("Press the button")
        call.at(841)
        call.bot()
        call.at(1088)
        call.bot(False)
    call.at(1711)
    ref.add("Cargo has arrived", reply="B")
    call.at(1720)
    call.bot()
    t = 1760
    for i in range(gap):
        call.at(t + 50)
        call.bot(False)
        call.at(t + 70)
        ref.add("See the items", reply=None if unnamed == "during" and i == 0 else "B")
        call.at(t + 75)
        call.bot()
        t += 90
    assert not call.socket.received
    t += 675
    call.at(t)
    call.vad(True)
    _send_sound_between(call, t + 10, t + 310)
    end = call.socket.received
    if isinstance(call, NativeCall):
        call.at(t + 330)
        call.provider(True, idx=0)
    call.at(t + 355)
    call.receive(choice, partial=True, idx=0, bounds=(0, end))
    call.at(t + 430)
    call.vad(False)
    if isinstance(call, NativeCall):
        call.at(t + 440)
        call.provider(False, idx=None, at_byte=end)
    call.at(t + 450)
    call.receive(choice, idx=0, bounds=(0, end))
    call.at(t + 530)
    call.bot(False)
    call.at(t + 3700)
    assert _finish_user_words(call) == ("" if echo else choice)
    assert len(call.records("final")) == int(not echo)


# Round 21. Keep the wire, turn strategy and words fixed while moving a
# TTS boundary, the window end or the point where a connection changes.

@pytest.mark.parametrize("signed", [False, True], ids=["digit", "signed"])
@pytest.mark.parametrize("version", ["joined", "split"])
@pytest.mark.parametrize("read", ["full", "omit", "change", "twice", "unit"])
@pytest.mark.parametrize("unit", ["per cent", "mm", "kilowatt hours"])
def test_a_signed_amount_still_has_one_reading_at_a_sentence_start(realtime, signed, version, read, unit):
    """Only the boundary between the second and third TTS pieces changes."""
    from voice_runtime.frames import TTSFlushHintFrame

    call = realtime
    native_mode = isinstance(call, NativeCall)
    intro = "Extra charge." if unit == "per cent" else "Update measurements."
    amount = "+40" if signed else "40"
    tail = "at checkout" if unit == "per cent" else "in total"
    lead = intro[:-1]
    partial = f"{lead} {amount} {unit} {tail}"
    final = {
        "full": partial,
        "omit": f"{lead} {amount} {tail}",
        "change": partial.replace("40", "47"),
        "twice": f"{lead} {amount} {amount} {unit} {tail}",
        "unit": f"{lead} {amount} mm {tail}" if unit != "mm" else f"{lead} {amount} m {tail}",
    }[read]
    echo = read == "full"
    with _StreamingReply(call) as tts:
        call.at(210)
        tts.put(frames.LLMFullResponseStartFrame())
        tts.put(frames.TextFrame(intro + " "))
        tts.put(TTSFlushHintFrame())
        call.at(310)
        call.bot()
        tts.audio(119)
        call.at(750)
        tts.final()
        call.at(820)
        tts.put(frames.TextFrame(amount + " " + (unit + " " if version == "joined" else "")))
        tts.put(TTSFlushHintFrame())
        call.at(1150)
        tts.audio(120)
        call.at(1550)
        tts.final()
        call.at(1710)
        call.bot(False)
        call.at(1850)
        tts.put(frames.TextFrame((unit + " " if version == "split" else "") + tail + "."))
        tts.put(frames.LLMFullResponseEndFrame())
        _send_sound_between(call, 1960, 2260)
        call.at(2320)
        call.audio(manual.SAMPLE)
        if native_mode:
            call.at(2340)
            call.provider(True, idx=0)
            call.at(2350)
            call.audio(bytes(1600))
        call.at(2395)
        tts.audio(121)
        call.at(2400)
        call.bot()
        call.at(2770)
        tts.final()
        assert [v for v in tts.output if v] == [119, 120, 121]
        assert " ".join(tts.sent) == f"{intro} {amount} {unit} {tail}."
        assert len({reply for _, reply in call.stt._spoken_text._credits}) == 1
        call.at(3810)
        call.vad(True)
        _send_sound_between(call, 3860, 4210)
        end = call.socket.received
        assert end == (850 if native_mode else 800) * 32
        call.at(4280)
        call.receive(partial, partial=True, idx=0, bounds=(0, end))
        call.at(4410)
        call.vad(False)
        if native_mode:
            call.at(4440)
            call.provider(False, idx=None, at_byte=end)
        call.at(4480)
        call.receive(final, idx=0, bounds=(0, end))
        call.at(4690)
        call.bot(False)
        call.at(8300)
    got = _finish_user_words(call)
    assert call.stt._spoken_text.is_echo(final, whole=True) == echo
    assert got == ("" if echo else final), (len(call.records("final")), call.audit.cuts, tts.sent)
    assert len(call.records("final")) == int(not echo)
    assert call.audit.cuts == ([] if echo else [4480 * MS])


def _panel_directions(size):
    x = "Open the blue panel near the shelf then"
    sentence = (
        "check the level of the water in the narrow channel running underneath the cabinet "
        "and place a small dry towel on the floor before slowly turning the handle towards "
        "the wall until the green indicator on the far side of the display lights up "
        "and the tone at the top of the control box sounds twice in a row as a signal"
    )
    y = " ".join(sentence.split()[:size - len(x.split())])
    assert len(x.split()) + len(y.split()) == size
    return x, y


@pytest.mark.parametrize("credit", [800, 860, None], ids=["adjacent", "shared", "continuous"])
@pytest.mark.parametrize("size", [59, 60, 61, 68])
@pytest.mark.parametrize("what", ["early", "suffix", "other"])
def test_a_continuation_cannot_evict_a_return_heard_in_its_own_window(realtime, credit, size, what):
    """The first return has evidence in its own window at its capture."""
    x, y = _panel_directions(size)
    heard = {
        "early": "open the blue panel",
        "suffix": " ".join(y.split()[-4:]),
        "other": "open the brown panel",
    }[what]
    if credit is None:
        test_an_earlier_tail_expires_inside_one_playing_reply(
            realtime, x, y, True, heard, heard, what != "other",
        )
    else:
        _flushed_sentence_return(realtime, x, y, heard, heard, credit, what != "other")


@pytest.mark.parametrize("channel_call", ["vad"], indirect=True)
@pytest.mark.parametrize("channel, confirmation", [("browser", None), ("telephony", None)])
@pytest.mark.parametrize("head_ms", [640, 800, 1024])
@pytest.mark.parametrize("reset", ["none", "open", "closed", "twice"])
def test_a_swap_does_not_count_the_quiet_before_the_first_sound_again(
    channel_call, channel, confirmation, head_ms, reset,
):
    """The final covers the same suffix of the sound across all connection schedules."""
    call = channel_call
    _confirm_on_input(call)
    packets = [_tone20(i) for i in range(45)]
    lost_head = 0
    for i in range(-40, 58):
        _at_mic(call, 1400 + 32 * i, packets[i] if 0 <= i < len(packets) else bytes(1024))
        if reset in ("open", "twice") and i == 16:
            assert call.stt._span is not None
            lost_head = call.socket.received
            call.reconnect()
        if i == max(16, head_ms // 32) + 5:
            assert call.socket.received > 0
            call.provider(True, idx=0)
        if i == 47:
            wire = b"".join(call.socket.chunks)
            end = wire.index(packets[-1]) + 1024
            call.provider(False, idx=None, at_byte=end)
    assert call.stt._span_seq == 1 and call.stt._span is None
    span = call.stt._spans[-1]
    start = end - (45 - head_ms // 32) * 1024
    assert start > 0
    assert wire[start:end] == b"".join(packets)[-(end - start):]
    assert start + lost_head >= head_ms * 32
    call.at(3274)
    call.receive("open top drawer", idx=0, bounds=(start, end))
    before = call.stt._longest_unanswered(span)
    if reset in ("closed", "twice"):
        call.at(3414)
        call.reconnect()
    call.at(8424)
    assert _finish_user_words(call) == "open top drawer"
    assert len(call.records("final")) == 1
    req = len(call.events("stt_repeat_requested"))
    reports = len(call.events("stt_final_missing"))
    owed = int(head_ms > 1000)
    assert (reports, req) == (owed, owed), (
        lost_head // 32, start // 32, before / 32, span.lost_tail / 32, span.lost / 32, reports, req,
    )


@pytest.mark.parametrize("route", ["stream", "vaani"])
@pytest.mark.parametrize("room", [False, True], ids=["plain", "ambience"])
@pytest.mark.parametrize("edge", [
    "stop", "idle", "empty", "cut-before", "cut-at-stop", "cut-after",
    "cue-ahead", "cue-after", "cut-cue",
])
def test_the_uncut_phone_tail_reaches_both_the_recorder_and_the_client(assembled, route, room, edge):
    import base64
    import json

    import numpy as np

    from voice_runtime.ambience import AmbienceBed, AmbienceMixer
    from voice_runtime.frames import FillerAudioOwner, FillerAudioRawFrame

    call = assembled
    sent, recorded, clears = [], [], []
    held, release = asyncio.Event(), asyncio.Event()
    with call.patch.context() as patch:
        speaker, _, _ = _phone_output(call, patch, route)
        sink = speaker.sink
        serializer = sink._params.serializer
        if room:
            samples = np.full(16000, 2, dtype=np.int16)
            mixer = AmbienceMixer(
                AmbienceBed(samples, np.tile(samples, 2), RATE, "synthetic", -80.0),
                lead_s=0.1, start_after_s=0, clock=call.loop.time, start_offset=0,
            )
            sink.attach_ambience(mixer)

        async def send(data):
            packet = json.loads(data)
            if packet.get("type") == "streamAudio":
                sent.append(base64.b64decode(packet["data"]["audioData"]))
            elif packet.get("event") == "media":
                sent.append(base64.b64decode(packet["media"]["payload"]))
            elif packet.get("event") == "clear" or packet.get("type") == "killAudio":
                clears.append(len(sent))

        def record(pcm, rate):
            assert rate == 8000
            recorded.append(bytes(pcm))

        patch.setattr(sink._client, "send", send)
        recorder_clears = []
        sink.attach_wire_recorder(SimpleNamespace(
            wire_audio=record, wire_flush=lambda: recorder_clears.append(len(recorded)),
        ))
        if edge == "cut-at-stop":
            # Stop has fired but its upstream notification hasn't returned.
            # Let an actual interruption and serializer clear finish first.
            original = sink.push_frame

            async def pause_stop(frame, *args, **kwargs):
                await original(frame, *args, **kwargs)
                if isinstance(frame, frames.BotStoppedSpeakingFrame) and not held.is_set():
                    held.set()
                    await release.wait()

            patch.setattr(sink, "push_frame", pause_stop)

        with speaker as tts:
            def push(frame):
                call.run(tts.router.push_frame(frame))

            def cue():
                push(FillerAudioRawFrame(
                    audio=bytes([100, 0]) * (8 * 20), sample_rate=RATE, num_channels=1,
                    owner=FillerAudioOwner(turn_id=1),
                ))

            # 40, 80, 160 ms first. The last 160 ms needs the stop to
            # complete the packet. With 480 ms it fills the packet itself.
            size = 480 if edge == "empty" else 440
            call.at(600)
            push(frames.TTSStartedFrame())
            push(frames.TTSAudioRawFrame(
                audio=bytes([230, 0]) * (8 * size), sample_rate=RATE, num_channels=1,
            ))
            if edge in ("cue-ahead", "cut-cue"):
                call.at(710)
                cue()
            call.at(810)
            if edge != "idle":
                push(frames.TTSStoppedFrame())
            if edge == "cue-after":
                cue()
            if edge.startswith("cut-"):
                # Halfway through a paced cue the InterruptionFrame retires
                # its owner immediately, before the sender drains the stop.
                call.at({"cut-before": 999, "cut-at-stop": 1001, "cut-after": 1001, "cut-cue": 1005}[edge])
                if edge == "cut-at-stop":
                    assert held.is_set() and len(serializer._pending_audio) == 160 * 16
                push(frames.InterruptionFrame())
                release.set()
                call.loop.drain()
            call.at(4250)
            left = len(serializer._pending_audio)
            push(frames.TTSStoppedFrame())  # repeated stop must not duplicate the packet
            call.at(4350)
            tts.put(frames.EndWorkerFrame(reason="complete"))
            call.at(5410)
    call.finish()
    assert not left and not serializer.stale_audio_dropped
    assert sent == recorded
    assert clears == recorder_clears and len(clears) == int(edge.startswith("cut-"))
    values = np.frombuffer(b"".join(sent), dtype="<i2")
    cut = edge in ("cut-before", "cut-at-stop", "cut-cue")
    assert np.count_nonzero(values > 180) == (280 if cut else size) * 8
    if clears:
        assert not np.any(np.frombuffer(b"".join(sent[clears[0]:]), dtype="<i2") > 180)
    if edge in ("cue-ahead", "cue-after"):
        assert np.count_nonzero((values > 80) & (values < 120)) == 20 * 8
    if room:
        assert mixer._remnant_flushes == int(not cut and edge != "empty")


@pytest.mark.parametrize("second", ["unheard", "played", "cut"])
def test_two_clarifications_restore_the_same_fragment_only_once(realtime, second):
    call = realtime
    brain = call.pipeline.brain
    fragments = ("cedar", "orange", "stencil for the blue kit")
    asks = []
    for idx, words in enumerate(fragments):
        at = 120 + idx * 1510
        call.at(at)
        start = call.socket.received
        call.vad(True)
        for j in range(1, 10):
            call.at(at + j * 50)
            call.audio(manual.SAMPLE)
            if idx == 2 and second == "cut" and j == 3:
                call.receive(words, partial=True, idx=idx, bounds=(start, start + 4800))
        call.at(at + 480)
        call.vad(False)
        call.at(at + 535)
        call.receive(words, idx=idx, bounds=(start, start + 14400))
        if idx == 2 and second == "cut":
            call.at(at + 710)
            call.bot(False)
        call.at(at + 1250)
        if idx < 2:
            saved = brain._clarify_rollback
            asks.append((saved[0], saved[1].route) if saved else None)
        if idx == 1 and second != "unheard":
            call.bot()
            if second == "played":
                call.at(at + 1350)
                call.bot(False)
    call.at(7400)
    users = [r.text for r in brain._recorder.turns if r.role == "user"]
    result = _finish_user_words(call)
    assert asks == [("cedar", "clarify"), ("cedar orange", "clarify")]
    assert brain._clarify_rollback is None
    assert users == [result] == [" ".join(fragments)]
    assert len(call.events("turn_merged_late_final")) == 1 + int(second == "unheard")
    assert len(call.events("clarify_fragment_merged")) == int(second != "unheard")
    assert len(call.events("barge_in")) == int(second == "cut")


@pytest.mark.parametrize("other", ["same-value", "new-words"])
def test_rewinding_a_different_record_keeps_the_pending_clarification(assembled, other):
    from dataclasses import replace
    from voice_runtime.recording import TurnRecord

    call = assembled
    brain = call.pipeline.brain
    fragment = TurnRecord(role="user", text="violet")
    question = TurnRecord(role="bot", text="Which sample?")
    later = replace(fragment, text="violet" if other == "same-value" else "marker")
    assert later is not fragment and (later == fragment) == (other == "same-value")
    saved = (fragment.text, fragment, question, time.monotonic() + 5)
    brain._clarify_rollback = saved
    for item in (fragment, question, later):
        brain._recorder.turns.append(item)
        brain._history.append({"role": "assistant" if item.role == "bot" else "user", "content": item.text})
    brain._open_turn.text, brain._open_turn.record = later.text, later
    call.run(brain._rollback_open_turn())
    assert brain._clarify_rollback is saved
    assert brain._pending_segments == [later.text]
    assert brain._recorder.turns[-2] is fragment
    merged = call.run(brain._merge_clarified_fragment(brain._pending_segments.pop()))
    assert merged == f"{fragment.text} {later.text}"
    assert not brain._recorder.turns and not brain._history
    call.finish()


@pytest.mark.parametrize("kind", [
    "complete", "partial", "silent-prefix", "under-reply", "lost", "successor",
    "repaired-range", "expired",
])
def test_silence_inside_a_mixed_pcm_packet_cannot_be_a_turn(realtime, kind):
    """The gate drops whole silent packets on manual. Here 30 ms of
    zeros start one non-empty packet, in both modes. Nothing was said there.
    """
    call = realtime
    answer = "please turn the orange wheel"
    ghost = "rotate the blue switch"
    if kind == "under-reply":
        call.at(100)
        call.bot()
    call.at(160)
    call.vad(True)
    for i in range(9):
        call.at(210 + 50 * i)
        call.audio(manual.SAMPLE if i else bytes(960) + manual.SAMPLE[960:])
        if i == 1 and isinstance(call, NativeCall):
            call.provider(True, idx=0)
    wire = b"".join(call.socket.chunks)
    quiet, speech = (0, 960), (0, len(wire))
    assert len(wire) == 14400 and not any(wire[:960]) and any(wire[960:])
    prior = kind in ("lost", "successor", "repaired-range", "expired")
    if prior:
        call.at(620)
        call.receive(answer, partial=True, idx=0, bounds=speech)
    elif kind != "complete":
        call.at(640)
        call.receive(ghost, partial=True, idx=0, bounds=quiet)
    call.at(680)
    call.vad(False)
    if isinstance(call, NativeCall):
        call.at(688)
        call.provider(False, idx=None, at_byte=len(wire))
    call.at(750)
    if kind in ("complete", "partial"):
        call.receive(answer, idx=0, bounds=speech)
    else:
        call.receive(ghost, idx=0, bounds=quiet)
    if kind in ("successor", "repaired-range", "expired"):
        # A valid index on the next result, a correction of the impossible
        # range under the same index, and one already beyond 2.5 seconds.
        call.at(3220 if kind == "expired" else 815)
        call.receive(answer, idx=int(kind == "successor"), bounds=speech)
    if kind == "under-reply":
        call.at(1060)
        call.bot(False)
    call.at(5400)
    got = _finish_user_words(call)
    delivered = kind in ("complete", "partial", "successor", "repaired-range")
    assert got == (answer if delivered else "")
    assert len(call.records("final")) == int(delivered)
    assert len(call.records("interim")) == int(prior)
    missing = [f for f in call.audit.output if type(f) is manual.MISSING]
    assert len(missing) == int(not delivered)
    if prior and not delivered:
        assert missing[0].heard == answer
    if kind == "under-reply":
        assert not call.audit.cuts


@pytest.mark.parametrize("channel_call", ["vad"], indirect=True)
@pytest.mark.parametrize("channel, confirmation", [("browser", None), ("telephony", None)])
@pytest.mark.parametrize("first", ["sound", "lead", "answered", "blank"])
@pytest.mark.parametrize("head_ms", [960, 992, 1024])
def test_the_evidence_sum_cannot_count_gate_zeros_as_lost_words(
    channel_call, channel, confirmation, first, head_ms,
):
    call = channel_call
    _confirm_on_input(call)
    packets = [_tone20(i) for i in range(45)]
    for i in range(-40, 58):
        now = 1400 + 32 * i
        _at_mic(call, now, packets[i] if 0 <= i < len(packets) else bytes(1024))
        if i == 16:
            call.provider(True, idx=0)
        if i == head_ms // 32 + 3:
            wire = b"".join(call.socket.chunks)
            heard = wire.index(packets[0])
            stop = heard + head_ms * 32
            assert len(wire) >= stop and not any(wire[heard - 1024:heard])
            bounds = (heard if first == "sound" else heard - 1024, stop)
            call.at(now + 4)
            call.receive("left front", partial=True, idx=0, bounds=bounds)
            if first != "answered":
                call.at(now + 8)
                call.provider(False, idx=None, at_byte=stop)
                if first == "blank":
                    call.at(now + 12)
                    call.receive("", idx=0, bounds=bounds)
                call.at(now + 16)
                call.provider(True, idx=1)
        if i == 47:
            end = b"".join(call.socket.chunks).index(packets[-1]) + 1024
            call.provider(False, idx=None, at_byte=end)
    assert call.stt._span_seq == 1 and call.stt._span is None
    span = call.stt._spans[-1]
    assert span.start_pos <= heard - 1024
    assert end - heard == 45 * 1024
    call.at(3274)
    call.receive("open top drawer", idx=int(first != "answered"), bounds=(stop, end))
    gap = call.stt._longest_unanswered(span)
    evidence = call.stt._heard_unanswered(span)
    call.at(8424)
    assert _finish_user_words(call) == "open top drawer"
    assert len(call.records("interim")) == len(call.records("final")) == 1
    reports = len(call.events("stt_final_missing"))
    repeats = len(call.events("stt_repeat_requested"))
    expected = int(head_ms > 1000)
    assert (reports, repeats) == (expected, expected), (gap / 32, evidence / 32, head_ms)


@pytest.mark.parametrize("n", [8, 9, 12])
@pytest.mark.parametrize("reading", ["26 crates", "26 trays", "29 crates", "twenty six crates"])
def test_an_extra_spelling_repeat_cannot_hide_the_proof_on_the_last_return(
    realtime, n, reading,
):
    # The partial and final are invariant. Only the intermediate
    # spelling has an extra letter. Neither spoken amount changes.
    prompts = (
        "read code.",
        "A " * n,
        "A. A. A. key twenty six trays. A A A A key twenty six crates.",
    )
    prefix = "read code A A A A key "
    test_three_distinct_returns_on_one_utterance(
        realtime, prompts, prefix + "twenty six", prefix + reading, reading != "29 crates",
    )


@pytest.mark.parametrize("confirmation", [1.0])
@pytest.mark.parametrize("last", ["shared", "separate", "later-credit"])
@pytest.mark.parametrize("left, right, words, echo", [
    ("Use express.", "Delivery costs extra.", "express delivery", False),
    ("Use express.", "Delivery costs extra.", "use express delivery costs", True),
    ("Use express.", "Delivery costs extra.", "express delayed", False),
    ("Mark these boxes.", "Wrap all trays.", "mark boxes wrap all trays", False),
    ("Seal the boxes.", "Check the blue labels.", "seal the boxes blue labels", True),
    ("Close the cabinet.", "Then leave the four keys here.", "close the four keys here", False),
], ids=["singletons", "pairs", "change", "budget", "clipped", "both-interiors"])
def test_a_third_view_must_preserve_the_first_two_returns_sentence_edge(
    threshold_call, confirmation, last, left, right, words, echo,
):
    """Three reference windows. The last can start *before* the last
    established seam. It still cannot erase a seam in the same serials.
    """
    call = threshold_call
    native_mode = isinstance(call, NativeCall)
    ref = call.stt._spoken_text
    call.at(120)
    ref.add("Introduction.", reply="intro")
    call.at(130)
    call.bot()
    call.at(850)
    call.bot(False)
    call.at(910)
    call.bot()
    call.at(950)
    ref.add(left, reply="main")
    _send_sound_between(call, 1320, 1420)
    call.at(1550)  # previous tail has expired
    ref.add(right, reply="main")
    _send_sound_between(call, 1610, 1810)
    call.at(1880)
    call.bot(False)
    _send_sound_between(call, 2070, 2470)
    call.at(2500)
    call.audio(manual.SAMPLE)
    if native_mode:
        call.at(2510)
        call.provider(True, idx=0)
    call.at(2660)
    call.bot()
    call.at(2710)
    if last != "later-credit":
        ref.add("Confirm tomorrow.", reply="other" if last == "separate" else "main")
    _send_sound_between(call, 2740, 3690)
    call.at(3710)
    call.vad(True)
    _send_sound_between(call, 3750, 3900)
    bounds = (0, call.socket.received)
    if last == "later-credit":
        call.at(3925)
        ref.add("Confirm tomorrow.", reply="main")
    call.at(3950)
    call.receive(words, partial=True, idx=0, bounds=bounds)
    call.at(4090)
    call.vad(False)
    if native_mode:
        call.at(4100)
        call.provider(False, idx=None, at_byte=bounds[1])
    call.at(4130)
    call.receive(words, idx=0, bounds=bounds)
    call.at(4320)
    call.bot(False)
    call.at(7900)
    assert _finish_user_words(call) == ("" if echo else words)
    assert len(call.records("final")) == int(not echo)
    assert call.audit.cuts == ([] if echo else [4130 * MS])


@pytest.fixture(params=["manual", "vad"], ids=["manual", "native"])
def phone_rate_call(request, monkeypatch, record_property, confirmation, rate):
    """The timing of the scripted socket is computed at the negotiated rate."""
    endpoint = request.param

    class PhoneCall(NativeCall if endpoint == "vad" else manual.ManualCall):
        async def start(self, guard):
            config = local._config
            overrides = {"telephony": {"turn_detection": {"start_secs": confirmation}}}
            self.patch.setattr(manual, "RATE", rate)
            with self.patch.context() as patch:
                patch.setattr(local, "_config", lambda unused: config({
                    "mode": "custom", "overrides": overrides,
                }))
                self.pipeline = manual.build(self.patch, endpointing=endpoint)
            await self.start_worker()

    yield from manual.worker_script(PhoneCall, monkeypatch, record_property)


@pytest.mark.parametrize("confirmation", [0.7, 0.70007, 0.703125, 1.0])
@pytest.mark.parametrize("rate", [8000, 16000])
@pytest.mark.parametrize("release", [False, True], ids=["onset", "release"])
def test_both_wire_rates_preserve_the_exact_kept_samples(
    phone_rate_call, confirmation, rate, release,
):
    from decimal import Decimal

    call = phone_rate_call
    assert call.pipeline.admission.turn["start_secs"] == confirmation
    assert call.stt.sample_rate == rate
    call.at(120)
    call.bot()
    # Use distinct samples across every cut, even within a packet.
    packets = []
    for i in range(35):
        if i == 20 and release:
            call.at(982)
            call.bot(False)
        call.at(220 + i * 40)
        n = rate // 25
        packets.append(b"".join((j + 1).to_bytes(2, "little") for j in range(i * n, (i + 1) * n)))
        call.audio(packets[-1])
    size = 2 * round(rate * (Decimal(str(confirmation)) + Decimal("0.2")))
    kept = [count for _, count, _ in call.stt._ring_stamps]
    assert call.socket.received == 0
    next_packet = b"\x04\x21" * (rate // 25)
    if release:
        call.at(1584)
        call.audio(next_packet)
    call.at(1586)
    call.vad(True)
    if not release:
        call.at(1590)
        call.audio(next_packet)
    call.at(1630)
    call.vad(False)
    if not release:
        call.at(1680)
        call.bot(False)
    call.finish()
    expected = b"".join(packets)[-size:] + next_packet
    assert sum(kept) == size and all(count % 2 == 0 for count in kept)
    if isinstance(call, NativeCall):
        expected += bytes(12 * rate // 5)
    assert b"".join(call.socket.chunks) == expected
    assert all(not len(packet) % 2 and len(packet) <= 16000 for packet in call.socket.chunks)


@pytest.mark.parametrize("channel_call", ["vad"], indirect=True)
@pytest.mark.parametrize("channel, confirmation", [("browser", None), ("telephony", None)])
@pytest.mark.parametrize("head_ms", [0, 800, 1024])
@pytest.mark.parametrize("later", ["no-more-input", "gate-quiet"])
def test_silence_after_an_answer_cannot_change_its_already_measured_first_gap(
    channel_call, channel, confirmation, head_ms, later,
):
    """A long explanation is complete when the final is received. The
    first marks are evicted only if quiet PCM continues until the watch.
    """
    call = channel_call
    _confirm_on_input(call)
    blocks = 585  # 18.72 s
    speech = (
        "There is a small cedar drawer next to the tall cabinet. "
        "I have checked the handle and the hinges on both sides of the frame. "
        "One of the screws is loose but the latch still works. "
        "Please tell me how to take the drawer out to check the runners."
    )
    packets = [_tone20(i) for i in range(blocks)]
    for i in range(-40, blocks + 13):
        at = 1400 + 32 * i
        _at_mic(call, at, packets[i] if 0 <= i < blocks else bytes(1024))
        if i == 36:
            call.provider(True, idx=0)
        if i in (200, 400):
            wire = b"".join(call.socket.chunks)
            start = wire.index(packets[0]) + head_ms * 32
            call.receive(" ".join(speech.split()[:i // 10]), idx=0, partial=True, bounds=(start, len(wire)))
        if i == blocks + 2:
            end = b"".join(call.socket.chunks).index(packets[-1]) + 1024
            call.provider(False, idx=None, at_byte=end)
    now = 1400 + 32 * blocks
    assert call.stt._span is None and call.stt._span_seq == 1
    span = call.stt._spans[-1]
    call.at(now + 430)
    call.receive(speech, idx=0, bounds=(start, end))
    before = call.stt._longest_unanswered(span)
    owed = span.owed
    if later == "gate-quiet":
        for i in range(14, 60):
            _at_mic(call, now + 32 * i, bytes(1024))
    call.at(now + 4300)
    after = call.stt._longest_unanswered(span)
    got = _finish_user_words(call)
    reports = len(call.events("stt_final_missing"))
    repeats = len(call.events("stt_repeat_requested"))
    assert got == speech and len(call.records("final")) == 1
    assert owed == (head_ms > 1000)
    assert (reports, repeats) == (int(owed), int(owed)), (before / 32, after / 32, reports, repeats)


@pytest.mark.parametrize("over", [0, 200, 250])
@pytest.mark.parametrize("stall", [False, True])
def test_a_held_drop_after_an_answered_write_preserves_only_the_remaining_sound(realtime, over, stall):
    """Slice one packet at a stalled write, then take the front of the
    held queue off inside a second one. The marks follow the retained PCM.
    """
    call = realtime
    call.at(120)
    call.stt._spoken_text.add("gold or silver key", reply="options")
    call.bot()
    call.at(600)
    call.bot(False)
    call.at(1100)
    call.vad(True)
    sock = call.socket
    pending = sock.stall_next_send("audio_input") if stall else None
    # A single chunk of 50 ms is all the server has answered. A quiet
    # 14 ms remains in the input buffer on this connection.
    try:
        call.at(1110)
        call.audio(manual.SAMPLE[:1024])
        call.at(1142)
        call.audio(manual.SAMPLE[:576] + bytes(448))
        if isinstance(call, NativeCall):
            call.at(1145)
            call.provider(True, idx=0)
            call.at(1150)
            call.provider(False, idx=None, at_byte=1600)
        call.at(1160)
        call.receive("go", idx=0, bounds=(0, 1600))
        call.at(1180)
        call.reconnect()
    finally:
        if pending is not None:
            pending.set()
            call.loop.drain()
    call.run(call.socket.close())
    # Lose 200 or 250 samples from the beginning of the next packet.
    lead = bytes(450) + manual.SAMPLE[450:]
    source = lead + manual.SAMPLE * 119 + manual.SAMPLE[:2 * over]
    for i in range(0, len(source), 1600):
        call.at(1210 + i // 32)
        call.audio(source[i:i + 1600])
    before = call.stt._first_sound_from(0, call.stt._handed_bytes)
    call.at(7350)
    call.reconnect()
    after = call.stt._first_sound_from(0, call.stt._handed_bytes)
    call.at(7470)
    call.audio(manual.SAMPLE)
    call.at(7520)
    call.vad(False)
    expected = bytes(448) + source[-192000:] + manual.SAMPLE
    wire = b"".join(call.socket.chunks)
    stop = len(expected)
    if isinstance(call, NativeCall):
        call.at(7530)
        call.provider(True, idx=0)
        call.provider(False, idx=None, at_byte=stop)
    call.at(7550)
    call.receive("silver key", idx=0, bounds=(0, stop))
    call.at(11000)
    words = _finish_user_words(call)
    assert sock.received == 1600
    assert before == after == 448 + max(0, 450 - 2 * over)
    assert words == "go silver key"
    assert wire == expected + (b"".join(SILENCE) if isinstance(call, NativeCall) else b"")
    assert not call.events("stt_final_missing")


@pytest.mark.parametrize("floor", ["both", "early", "late", "neither"])
@pytest.mark.parametrize("gap", [False, True])
@pytest.mark.parametrize("after", [False, True])
def test_a_later_unit_completion_cannot_change_an_earlier_partial(realtime, floor, gap, after):
    call = realtime
    stt = call.stt
    ref = stt._spoken_text
    call.at(100)
    call.bot()
    call.at(120)
    call.vad(True)
    if isinstance(call, NativeCall):
        call.at(135)
        call.provider(True, idx=0)
    moments = []
    for i, part in enumerate(["check box no.", "26 and use", "40 per", "cent clearance"]):
        at = 150 + (500 if gap else 150) * i
        call.at(at)
        ref.add(part, reply="sequence")
        call.at(at + 30)
        moments.append(call.loop.time())
        call.audio(manual.SAMPLE)
    closed = moments[-1] if after else moments[-2]
    end = 6400 if after else 4800
    # Evaluate separate windows after all credits, including the version
    # that finishes the unit. Also check the actual wire-based lookup.
    windows = []
    for i, t in enumerate(moments[:4 if after else 3]):
        unbounded = floor in ("both", "early" if not i else "late")
        lo = None if unbounded else t - 0.05
        windows.append((ref.as_of(ref.entries_between(lo, t), t), lo, t))
    joined = stt._join_continuations(windows)
    sequence = ref.merged(*joined)
    expected = ref.as_of(ref.entries_between(None, closed), closed)
    backed = stt._echo_views(stt._span, (0, end), call.loop.time())
    merged = ref.merged(*backed)
    example = "check box no. 26 and use 40 per" + (" cent clearance" if after else "")
    flag = stt._bots_words_only(stt._span, (0, end), example, call.loop.time())
    call.at(1800)
    call.vad(False)
    if isinstance(call, NativeCall):
        call.at(1820)
        call.provider(False, idx=None, at_byte=end)
    call.at(1830)
    call.receive(example, idx=0, bounds=(0, end), partial=True)
    call.receive(example, idx=0, bounds=(0, end))
    call.at(1880)
    call.bot(False)
    call.at(4510)
    result = _finish_user_words(call)
    assert sequence == expected == merged
    assert flag and not result and not call.records("final") and not call.records("interim")


@pytest.mark.parametrize("kind", ["lost", "another", "corrected", "valid-first", "expired"])
def test_an_impossible_result_cannot_answer_or_consume_a_claimed_lead(assembled, kind):
    call = assembled
    answer = "bring the red card"
    for i in range(6):
        call.at(120 + 50 * i)
        call.audio(bytes(1600) if i == 0 else manual.SAMPLE)
        if i == 1:
            call.provider(True, idx=0)
    call.at(390)
    call.receive(answer, idx=0, partial=True, bounds=(1600, 9600))
    call.at(405)
    call.provider(False, idx=None, at_byte=9600)
    call.at(434)
    call.vad(True)
    span = call.stt._span
    call.at(446)
    call.audio(manual.SAMPLE)
    call.at(471)
    call.vad(False)
    if kind == "valid-first":
        call.at(484)
        call.receive(answer, idx=0, bounds=(1600, 9600))
    call.at(500)
    call.receive("release the keys", idx=0, bounds=(0, 1600))
    still = span.heard
    if kind != "lost":
        call.at(3020 if kind == "expired" else 570)
        call.receive(answer, idx=int(kind == "another"), bounds=(1600, 9600))
    call.at(5150)
    got = _finish_user_words(call)
    reports = [f for f in call.audit.output if type(f) is manual.MISSING]
    assert span.led_by == 0
    assert still == ("" if kind == "valid-first" else answer)
    delivered = kind not in ("expired", "lost")
    assert got == (answer if delivered else "")
    assert [f.heard for f in reports] == ([] if delivered else [answer])


@pytest.mark.parametrize("channel, confirmation", [("browser", None)])
@pytest.mark.parametrize("size", [60, 61, 68])
@pytest.mark.parametrize("result", ["prefix", "early-end", "suffix", "changed"])
def test_one_browser_return_keeps_the_words_backed_at_its_beginning(
    channel_call, channel, confirmation, size, result,
):
    """All packets are captured in one bot stretch. A second credit can
    extend the reference but cannot withdraw a still-valid earlier word.
    """
    from voice_runtime.frames import TTSFlushHintFrame

    call = channel_call
    stt = call.stt
    native_mode = isinstance(call, NativeCall)
    first, second = _panel_directions(size)
    text = {
        "prefix": "open the blue panel",
        "early-end": "open the blue panel",
        "suffix": " ".join(second.split()[-4:]),
        "changed": "open the bronze panel",
    }[result]
    _confirm_on_input(call)
    with _StreamingReply(call) as tts:
        call.at(250)
        tts.put(frames.LLMFullResponseStartFrame())
        tts.put(frames.TextFrame(first + " "))
        call.at(455)
        tts.put(TTSFlushHintFrame())
        call.at(650)
        call.bot()
        tts.audio(111)
        call.at(765)
        tts.put(frames.TextFrame(second + "."))
        tts.put(frames.LLMFullResponseEndFrame())
        for i in range(22):
            _at_mic(call, 1600 + 32 * i, _tone20(i))
            if i == 21 and native_mode:
                call.provider(True, idx=0)
        call.at(2325)
        tts.final()
        for i in range(22, 32):
            _at_mic(call, 1630 + 32 * i, _tone20(i))
        prefix_end = call.socket.received
        call.at(2675)
        tts.audio(112)
        for i in range(32, 40):
            _at_mic(call, 1660 + 32 * i, _tone20(i))
        end = call.socket.received
        bounds = (0, prefix_end if result == "early-end" else end)
        run_count = len(stt._under_ranges)
        call.at(2930)
        call.receive(text, partial=True, bounds=bounds, idx=0)
        for i in range(12):
            _at_mic(call, 2940 + 32 * i, bytes(1024))
        if native_mode:
            call.at(3300)
            call.provider(False, idx=None, at_byte=bounds[1])
        call.at(3340)
        call.receive(text, bounds=bounds, idx=0)
        call.at(3500)
        tts.final()
        call.bot(False)
        call.at(8850)
    got = _finish_user_words(call)
    assert 0 < prefix_end < end and stt._span_seq == 1 and run_count == 1
    assert got == (text if result == "changed" else "")
    assert len(call.records("final")) == int(result == "changed")
    assert call.audit.cuts == ([3340 * MS] if result == "changed" else [])


# Sarvam realtime repair, round 22. Synthetic socket and playback schedules.
def _sounding_boundary(size, kind, heard):
    """Append one optional word well after the range being recognised."""
    start, leading, core = {
        "polarity": ("When the lamp turns blue please do", "not", "remove the green tag"),
        "number": ("At the end please bring", "four", "small steel trays"),
    }[kind]
    rest = (
        "and keep the box with the other tools on the work bench until the small lamp on "
        "the far side goes out and the fan stops so that our team can look at the parts "
        "in the front of the case in good light before the next group arrives from the "
        "main hall on the other side of the test site"
    )
    following = " ".join((leading + " " + core + " " + rest).split()[:size])
    assert len(following.split()) == size and len(following) < 390
    prefix = " ".join(start.split()[-2:])
    phrase = f"{prefix} {core}" if heard == "omitted" else f"{prefix} {leading} {core}"
    if heard == "changed":
        phrase = phrase.replace("green", "amber").replace("four", "nine")
    return start, following, phrase


@pytest.mark.parametrize("size", [60, 61])
@pytest.mark.parametrize("kind", ["polarity", "number"])
@pytest.mark.parametrize("heard", ["exact", "omitted", "changed"])
def test_a_later_window_must_not_splice_out_a_protected_word(realtime, size, kind, heard):
    first, second, phrase = _sounding_boundary(size, kind, heard)
    _flushed_sentence_return(realtime, first, second, phrase, phrase, 860, heard == "exact")


@pytest.mark.parametrize("channel, confirmation", [("browser", None)])
@pytest.mark.parametrize("size", [60, 61])
@pytest.mark.parametrize("kind", ["polarity", "number"])
@pytest.mark.parametrize("heard", ["exact", "omitted", "changed"])
def test_one_continuous_browser_return_keeps_the_first_word_after_a_flush(
    channel_call, channel, confirmation, size, kind, heard,
):
    """Both halves sound during one local speech. Only the very last
    word, outside the phrase under test, varies at the 60-word boundary.
    """
    from voice_runtime.frames import TTSFlushHintFrame

    call = channel_call
    native_mode = isinstance(call, NativeCall)
    first, second, text = _sounding_boundary(size, kind, heard)
    assert _confirm_on_input(call) == 0.3
    with _StreamingReply(call) as tts:
        call.at(250)
        tts.put(frames.LLMFullResponseStartFrame())
        tts.put(frames.TextFrame(first + " "))
        call.at(455)
        tts.put(TTSFlushHintFrame())
        call.at(650)
        call.bot()
        tts.audio(111)
        call.at(765)
        tts.put(frames.TextFrame(second + "."))
        tts.put(frames.LLMFullResponseEndFrame())
        for i in range(40):
            if i == 8:
                call.at(1840)
                tts.final()
                call.at(1850)
                tts.audio(112)
            _at_mic(call, 1600 + 32 * i, _tone20(i))
            if i == 21 and native_mode:
                call.provider(True, idx=0)
        end = call.socket.received
        run_count = len(call.stt._under_ranges)
        call.at(2930)
        call.receive(text, partial=True, bounds=(0, end), idx=0)
        for i in range(12):
            _at_mic(call, 2940 + 32 * i, bytes(1024))
        if native_mode:
            call.at(3300)
            call.provider(False, idx=None, at_byte=end)
        call.at(3340)
        call.receive(text, bounds=(0, end), idx=0)
        call.at(3500)
        tts.final()
        call.bot(False)
        call.at(8850)
    got = _finish_user_words(call)
    assert call.stt._span_seq == 1 and run_count == 1
    assert tts.sent == [first, second + "."]
    echo = heard == "exact"
    assert got == ("" if echo else text)
    assert len(call.records("final")) == int(not echo)
    assert call.audit.cuts == ([] if echo else [3340 * MS])


@pytest.mark.parametrize("channel, confirmation", [("browser", None)])
@pytest.mark.parametrize("credit", ["whole", "before-tail", "after-tail", "between"])
@pytest.mark.parametrize("reading", ["complete", "repeat", "omit", "prefix", "change"])
def test_one_measure_does_not_become_two_when_both_old_words_retire(
    channel_call, channel, confirmation, credit, reading,
):
    """One reply, one physical start. The last credit replaces two tokens.
    The previous playback's tail expires at 1450. In the two later arms
    the second provisional token was never part of that earlier view.
    """
    from voice_runtime.frames import TTSFlushHintFrame

    call = channel_call
    native_mode = isinstance(call, NativeCall)
    assert _confirm_on_input(call) == 0.3
    block = (4880).to_bytes(2, "little") * 512
    phrase = "Set limit +40 per cent for today"
    final = {
        "complete": phrase,
        "repeat": "Set limit +40 +40 per cent for today",
        "omit": "Set limit +40 for today",
        "prefix": "Set limit +40",
        "change": "Set limit +37 per cent for today",
    }[reading]
    with _StreamingReply(call) as tts:
        call.at(210)
        tts.put(frames.LLMFullResponseStartFrame())
        tts.put(frames.TextFrame("Start here."))
        tts.put(frames.LLMFullResponseEndFrame())
        call.at(250)
        call.bot()
        tts.audio(101)
        call.at(850)
        tts.final()
        call.bot(False)
        call.at(935)
        tts.put(frames.LLMFullResponseStartFrame())
        tts.put(frames.TextFrame("Set limit +40 "))
        tts.put(TTSFlushHintFrame())
        call.at(1010)
        call.bot()
        tts.audio(102)
        call.at(1090)
        if credit != "whole":
            tts.put(frames.TextFrame("per "))
            tts.put(TTSFlushHintFrame())
        for i in range(16):
            if i == 6 and credit == "before-tail":
                call.at(1272)
                tts.final()
                call.at(1280)
                tts.audio(103)
            _at_mic(call, 1100 + 32 * i, block)
        if credit != "before-tail":
            call.at(1590)
            tts.final()
        if native_mode:
            call.at(1595)
            call.provider(True, idx=0)
        if credit == "after-tail":
            call.at(1600)
            tts.audio(103)
        for i in range(10):
            _at_mic(call, 1612 + 32 * i, block)
        if credit == "between":
            call.at(1904)
            tts.audio(103)
        call.at(1910)
        tts.put(frames.TextFrame(("per " if credit == "whole" else "") + "cent for today."))
        tts.put(frames.LLMFullResponseEndFrame())
        for i in range(5):
            _at_mic(call, 1932 + 32 * i, bytes(1024))
        if credit != "whole":
            call.at(2065)
            tts.final()
        call.at(2110)
        tts.audio(104)
        for i in range(12):
            _at_mic(call, 2120 + 32 * i, block)
        end = call.socket.received
        call.at(2499)
        call.receive(phrase, partial=True, idx=0, bounds=(0, end))
        for i in range(12):
            _at_mic(call, 2504 + 32 * i, bytes(1024))
        if native_mode:
            call.at(2875)
            call.provider(False, idx=None, at_byte=end)
        call.at(2910)
        call.receive(final, idx=0, bounds=(0, end))
        call.at(2990)
        tts.final()
        call.bot(False)
        call.at(7150)
    got = _finish_user_words(call)
    assert " ".join(tts.sent[1:]) == phrase + "."
    assert call.stt._span_seq == 1
    assert len({reply for _, reply in list(call.stt._spoken_text._credits)[1:]}) == 1
    assert not call.records("interim")
    echo = reading == "complete"
    assert got == ("" if echo else final)
    assert len(call.records("final")) == int(not echo)
    assert call.audit.cuts == ([] if echo else [2910 * MS])


# Sarvam realtime review 22. Wide alignments use the production search budget.
@pytest.mark.parametrize("location", ["next-piece", "continued-end"])
@pytest.mark.parametrize("n", [15, 16])
@pytest.mark.parametrize("available", [True, False], ids=["valid-last", "all-governed"])
def test_a_last_unguarded_alignment_survives_the_path_cap(realtime, location, n, available):
    """At 16, thirty-two earlier paths all omit a prohibition. Only
    the last path can be an echo. No number distinguishes these paths.
    """
    if location == "next-piece":
        first = "Read code."
        repeated = "Blue tray mana. " * n
        last = "Blue tray." if available else "Blue tray mana."
        words = "read code blue tray"
    else:
        # Long first piece skips 'extra' and ends just before 'mana'.
        # Short first piece hands 'card' to a later return and is valid.
        first = "Read the extra card mana."
        repeated = "Blue tray. " * n
        last = "Card blue tray." if available else "Card blue tray mana."
        words = "read the card blue tray"
    test_three_distinct_returns_on_one_utterance(
        realtime, (first, repeated, repeated + last), words, words, available,
    )


@pytest.mark.parametrize("later_words", [60, 236, 237, 240])
@pytest.mark.parametrize("changed", [False, True])
def test_a_closed_return_keeps_its_snapshot_if_later_credits_fill_the_deque(
    realtime, later_words, changed,
):
    """Stress eviction, with no new sound or socket positions on this speech."""
    call = realtime
    ref = call.stt._spoken_text
    phrase = "Raise the violet screen"
    final = "Raise the coral screen" if changed else phrase
    call.at(120)
    ref.add(phrase + ".", reply="screen")
    call.at(135)
    call.bot()
    call.at(210)
    call.vad(True)
    _send_sound_between(call, 260, 610)
    end = call.socket.received
    if isinstance(call, NativeCall):
        call.at(625)
        call.provider(True, idx=0)
    call.at(660)
    call.receive(phrase, partial=True, bounds=(0, end), idx=0)
    call.at(690)
    call.vad(False)
    span = call.stt._spans[-1]
    if isinstance(call, NativeCall):
        call.at(705)
        call.provider(False, idx=None, at_byte=end)
    for i in range(0, later_words, 60):
        call.at(740 + i)
        ref.add(" ".join(("keep the case dry " * 15).split()[:later_words - i]), reply="case")
    assert len(span.ref) == 4
    assert ref.is_echo(phrase, span.ref, whole=True)
    call.at(1050)
    call.receive(final, idx=0, bounds=(0, end))
    call.at(1280)
    call.bot(False)
    call.at(5400)
    got = _finish_user_words(call)
    assert got == (final if changed else "")
    assert len(call.records("final")) == int(changed)
    assert call.audit.cuts == ([1050 * MS] if changed else [])


@pytest.mark.parametrize("revision", [False, True], ids=["first-reading", "changed-reading"])
@pytest.mark.parametrize("ending", ["valid", "absent", "blank", "new-index"])
def test_a_silent_replay_neither_claims_the_utterance_nor_erases_its_last_words(
    realtime, revision, ending,
):
    call = realtime
    first, second, ghost = "attach the blue plate", "use the red apron", "undo the door lock"
    call.at(160)
    call.vad(True)
    span = call.stt._span
    for i in range(9):
        call.at(210 + 50 * i)
        call.audio(manual.SAMPLE if i else bytes(960) + manual.SAMPLE[960:])
        if i == 1 and isinstance(call, NativeCall):
            call.provider(True, idx=0)
    quiet, all_audio = (0, 960), (0, 14400)
    call.at(620)
    call.receive(first, partial=True, idx=0, bounds=all_audio)
    call.at(630)
    call.receive(ghost, partial=True, idx=0, bounds=quiet)
    seen = [span.heard]
    call.at(640)
    call.receive("   ", partial=True, idx=0, bounds=quiet)
    if revision:
        call.at(655)
        call.receive(second, partial=True, idx=0, bounds=all_audio)
    call.at(680)
    call.vad(False)
    if isinstance(call, NativeCall):
        call.at(688)
        call.provider(False, idx=None, at_byte=all_audio[1])
    for t in (715, 730):
        call.at(t)
        call.receive(ghost, idx=0, bounds=quiet)
        seen.append(span.heard)
    latest = second if revision else first
    if ending == "blank":
        call.at(750)
        call.receive(" ", idx=0, bounds=quiet)
    if ending != "absent":
        idx = int(ending == "new-index")
        call.at(815)
        call.receive(latest, idx=idx, bounds=all_audio)
        call.at(870)
        call.receive(ghost, idx=idx, bounds=quiet)
        call.at(900)
        call.receive(latest, idx=idx, bounds=all_audio)
    call.at(5400)
    got = _finish_user_words(call)
    delivered = ending in ("valid", "new-index")
    assert seen == [first, latest, latest]
    assert got == (latest if delivered else "")
    assert len(call.records("final")) == int(delivered)
    assert len(call.records("interim")) == 1 + int(revision)
    reports = [f.heard for f in call.audit.output if type(f) is manual.MISSING]
    assert reports == ([] if delivered else [latest])
    reasons = [e["reason"] for e in call.events("stt_realtime_transcript_dropped")]
    expected = ["no_vad_speech"] * 2
    if ending == "blank":
        expected.append("duplicate_final")
    if ending != "absent":
        expected.extend(["no_vad_speech", "duplicate_final"])
    assert reasons == expected


@pytest.mark.parametrize("revision", ["none", "silent-partial", "silent-final", "blank-partial", "renew"])
def test_the_number_proof_only_belongs_to_the_immediately_following_result(realtime, revision):
    call = realtime
    first = "pick twenty six cards"
    final = "pick 26 cards"
    call.at(110)
    call.stt._spoken_text.add(first, reply="deck")
    call.at(140)
    call.bot()
    call.at(150)
    call.vad(True)
    for i in range(9):
        call.at(210 + 50 * i)
        call.audio(manual.SAMPLE if i else bytes(960) + manual.SAMPLE[960:])
        if i == 1 and isinstance(call, NativeCall):
            call.provider(True, idx=0)
    call.at(620)
    call.receive(first, partial=True, idx=0, bounds=(0, 14400))
    if revision != "none":
        call.at(645)
        call.receive(
            "  " if revision == "blank-partial" else first,
            partial=revision != "silent-final", idx=0, bounds=(0, 960),
        )
    if revision == "renew":
        call.at(665)
        call.receive(first, partial=True, idx=0, bounds=(0, 14400))
    call.at(680)
    call.vad(False)
    if isinstance(call, NativeCall):
        call.at(690)
        call.provider(False, idx=None, at_byte=14400)
    call.at(735)
    call.receive(final, idx=0, bounds=(0, 14400))
    call.at(1120)
    call.bot(False)
    call.at(5400)
    got = _finish_user_words(call)
    proved = revision in ("none", "renew")
    assert got == ("" if proved else final)
    assert not call.records("interim")
    assert len(call.records("final")) == int(not proved)
    assert call.audit.cuts == ([] if proved else [735 * MS])


@pytest.mark.parametrize("expired", [False, True])
@pytest.mark.parametrize("extent", ["known-silent", "crosses", "later-sound"])
def test_the_last_kept_packet_cannot_disprove_earlier_sound(realtime, expired, extent):
    call = realtime
    call.at(100)
    call.vad(True)
    for i in range(43 if expired else 40):
        call.at(150 + 500 * i)
        payload = manual.SAMPLE * 10
        if i == 2:
            payload = bytes(960) + payload[960:]
        call.audio(payload)
        if i == 1 and isinstance(call, NativeCall):
            call.provider(True, idx=0)
    first = call.stt._marks[0][1]
    bounds = {
        "known-silent": (32000, 32960),
        "crosses": (25600, 32960),
        "later-sound": (25600, 43200),
    }[extent]
    wire = b"".join(call.socket.chunks)
    assert first == (32000 if expired else 0)
    assert not any(wire[32000:32960]) and any(wire[25600:32000])
    evidence = call.stt._last_sound(bounds)
    at = 150 + 500 * i
    call.at(at + 100)
    call.receive("turn the handle", idx=0, partial=True, bounds=bounds)
    call.at(at + 500)
    call.vad(False)
    if isinstance(call, NativeCall):
        call.at(at + 515)
        call.provider(False, idx=None, at_byte=len(wire))
    call.at(at + 540)
    call.receive("turn the handle", idx=0, bounds=bounds)
    call.at(at + 600)
    call.receive("check the seal", idx=1, bounds=(bounds[1], len(wire)))
    call.at(at + 4100)
    got = _finish_user_words(call)
    dropped = extent == "known-silent"
    if dropped:
        assert evidence == (True, None)
    elif expired and extent == "crosses":
        assert evidence == (False, None)
    else:
        assert evidence[0] and evidence[1] is not None
    assert got == ("check the seal" if dropped else "turn the handle check the seal")
    assert len(call.records("interim")) == int(not dropped)
    assert len(call.records("final")) == 1 + int(not dropped)
    # A range covering only the 30 ms of zeros pays for no speech.
    # Without the earlier answer the gap is 1 s plus those 30 ms.
    assert len(call.events("stt_final_missing")) == int(dropped)


@pytest.mark.parametrize("removed", [398, 400, 402, 404])
@pytest.mark.parametrize("swaps", [0, 1, 2])
@pytest.mark.parametrize("head", [32000, 32002])
def test_the_first_sounding_sample_after_a_held_trim_bounds_the_gap(realtime, removed, swaps, head):
    """Remove up to, then through, the very first sample on a held wire.
    The first sound of the surviving 6 s is found from the actual PCM.
    """
    call = realtime
    stt = call.stt
    call.socket.state = manual.State.CLOSING
    first = bytes(400) + b"\x11\x01" + bytes(1198)
    second = bytes(450) + manual.SAMPLE[450:]
    source = first + second + manual.SAMPLE * 118 + manual.SAMPLE[:removed]
    call.at(150)
    call.vad(True)
    for offset in range(0, len(source), 1600):
        call.at(175 + offset // 32)
        call.audio(source[offset:offset + 1600])
    kept = source[removed:]
    assert bytes(stt._held_audio) == kept
    begin = next(i for i in range(0, len(kept), 2) if any(kept[i:i + 2]))
    call.socket.state = manual.State.OPEN
    call.at(6200)
    if swaps:
        if swaps == 2:
            release = call.socket.stall_next_send("audio_input")
            try:
                call.audio(manual.SAMPLE)
                call.at(6220)
                call.reconnect()
            finally:
                release.set()
                call.loop.drain()
            kept += manual.SAMPLE
            # The entire retained prefix reached the second socket.
            # Settle its suffix there. The third socket owes no repeat
            # of bytes already acknowledged on the second.
            assert b"".join(call.socket.chunks) == kept
            call.at(6230)
            call.receive("lift the narrow latch", idx=0, bounds=(begin + head, len(kept)))
        call.at(6240)
        call.reconnect()
    call.at(6350)
    call.vad(False)
    span = stt._spans[-1]
    if swaps == 2:
        assert not call.socket.chunks
    else:
        pad = b"".join(SILENCE) if isinstance(call, NativeCall) else b""
        assert b"".join(call.socket.chunks) == kept + pad
        call.at(6400)
        call.receive("lift the narrow latch", idx=0, bounds=(begin + head, len(kept)))
    gap = max(span.lost, stt._longest_unanswered(span))
    call.at(10020)
    got = _finish_user_words(call)
    assert got == "lift the narrow latch"
    assert span.sound_from == (0 if swaps == 2 else begin)
    assert gap == head
    assert len(call.events("stt_final_missing")) == int(head > 32000)


@pytest.mark.parametrize("pad_packet", [0, 1, 2])
@pytest.mark.parametrize("settlement", ["drain", "swap", "fail-once"])
@pytest.mark.parametrize("head", [32000, 32002])
def test_only_sound_after_the_earlier_padding_counts_against_the_remainder(
    assembled, pad_packet, settlement, head,
):
    call = assembled
    old = call.socket
    old.state = manual.State.CLOSING
    first = manual.SAMPLE * 5
    later = bytes(6400 + 256) + manual.SAMPLE[256:] + manual.SAMPLE * 28
    call.at(150)
    call.vad(True)
    call.at(260)
    call.audio(first)
    call.at(410)
    call.vad(False)
    call.at(630)
    call.vad(True)
    call.at(720)
    call.audio(later)
    old.state = manual.State.OPEN
    release = None
    if settlement == "fail-once":
        old.fail_once("audio_input", after=5 + pad_packet)
    else:
        release = old.stall_next_send("audio_input", after=5 + pad_packet)
    try:
        call.at(810)
        call.audio(manual.SAMPLE)
        if settlement == "swap":
            call.at(850)
            call.reconnect()
    finally:
        if release:
            release.set()
            call.loop.drain()
    call.at(970)
    call.vad(False)
    prefix = b"" if settlement == "swap" else first + b"".join(SILENCE)
    expected = prefix + later + manual.SAMPLE
    span = call.stt._spans[-1]
    assert b"".join(call.socket.chunks) == expected + b"".join(SILENCE)
    origin = len(prefix) + 6656
    call.at(1010)
    call.receive("pick the blue gear", idx=1, bounds=(origin + head, len(expected)))
    gap = call.stt._longest_unanswered(span)
    call.at(5400)
    got = _finish_user_words(call)
    reports = [f.generation for f in call.audit.output if type(f) is manual.MISSING]
    assert got == "pick the blue gear"
    assert span.sound_from == origin and gap == head
    assert reports == ([span.id] if head > 32000 else [])


@pytest.mark.parametrize("route", ["stream", "vaani"])
@pytest.mark.parametrize("room", [False, True], ids=["plain", "ambience"])
@pytest.mark.parametrize("edge", ["plain", "idle-cut", "between", "cue-between", "one", "two", "cue-two", "end-cut"])
def test_two_queued_phone_cuts_and_cues_leave_the_next_reply_whole(assembled, route, room, edge):
    import base64
    import json

    import numpy as np

    from voice_runtime.ambience import AmbienceBed, AmbienceMixer
    from voice_runtime.frames import FillerAudioOwner, FillerAudioRawFrame

    call = assembled
    sent, recorded, clears = [], [], []
    with call.patch.context() as patch:
        speaker, _, _ = _phone_output(call, patch, route)
        sink = speaker.sink
        serializer = sink._params.serializer
        if room:
            samples = np.full(16000, 2, dtype=np.int16)
            mixer = AmbienceMixer(
                AmbienceBed(samples, np.tile(samples, 2), RATE, "synthetic", -80.0),
                lead_s=0.1, start_after_s=0, clock=call.loop.time, start_offset=0,
            )
            sink.attach_ambience(mixer)

        async def send(data):
            packet = json.loads(data)
            if packet.get("type") == "streamAudio":
                sent.append(base64.b64decode(packet["data"]["audioData"]))
            elif packet.get("event") == "media":
                sent.append(base64.b64decode(packet["media"]["payload"]))
            elif packet.get("event") == "clear" or packet.get("type") == "killAudio":
                clears.append(len(sent))

        def record(pcm, rate):
            assert rate == 8000
            recorded.append(bytes(pcm))

        patch.setattr(sink._client, "send", send)
        recorder_clears = []
        sink.attach_wire_recorder(SimpleNamespace(
            wire_audio=record, wire_flush=lambda: recorder_clears.append(len(recorded)),
        ))
        with speaker as tts:
            def push(frame):
                call.run(tts.router.push_frame(frame))

            def burst(value):
                push(frames.TTSStartedFrame())
                push(frames.TTSAudioRawFrame(
                    audio=bytes([value, 0]) * (8 * 440), sample_rate=RATE, num_channels=1,
                ))

            def cue():
                push(FillerAudioRawFrame(
                    audio=bytes([42, 0]) * (8 * 20), sample_rate=RATE, num_channels=1,
                    owner=FillerAudioOwner(turn_id=1),
                ))

            async def cuts(count):
                for _ in range(count):
                    await tts.router.push_frame(frames.InterruptionFrame())

            if edge == "idle-cut":
                call.at(525)
                call.run(cuts(1))
            call.at(600)
            burst(230)
            if edge in ("one", "cue-two"):
                call.at(710)
                cue()
            call.at(810)
            push(frames.TTSStoppedFrame())
            cut = edge in ("one", "two", "cue-two", "end-cut")
            if cut:
                call.at(1005 if edge in ("one", "cue-two") else 999)
                call.run(cuts(2 if edge in ("two", "cue-two") else 1))
            if edge == "end-cut":
                call.at(1040)
            else:
                if edge in ("between", "cue-between"):
                    call.at(1290)
                    cue()
                    if edge == "cue-between":
                        call.at(1295)
                        call.run(cuts(1))
                call.at(1850)
                burst(145)
                call.at(2080)
                push(frames.TTSStoppedFrame())
                call.at(3100)
            left = len(serializer._pending_audio)
            generations = sink._reply_generation, sink._cut_generation
            tts.put(frames.EndWorkerFrame(reason="complete"))
            call.at(4900)
    call.finish()
    values = np.frombuffer(b"".join(sent), dtype="<i2")
    assert sent == recorded and clears == recorder_clears
    assert not left and not serializer.stale_audio_dropped
    assert generations == (1 if edge == "end-cut" else 2, None)
    expected_clears = {
        "plain": 0, "between": 0, "two": 2, "cue-two": 2,
    }.get(edge, 1)
    assert len(clears) == expected_clears
    assert np.count_nonzero(values > 180) == (280 if cut else 440) * 8
    assert np.count_nonzero((110 < values) & (values < 180)) == (0 if edge == "end-cut" else 440 * 8)
    cue_ms = 20 if edge in ("one", "between", "cue-between", "cue-two") else 0
    assert np.count_nonzero((23 < values) & (values < 64)) == cue_ms * 8
    if cut:
        following = np.frombuffer(b"".join(sent[clears[0]:]), dtype="<i2")
        assert not np.any(following > 180)


@pytest.mark.parametrize("limit", [4, 5])
def test_the_budget_counts_the_terminal_read_too(realtime, limit):
    """Two words take two reads, two continuations and the end check.
    Force exhaustion on just the last read. A result unproved within
    the configured work bound has to pass, exactly as on other exits.
    """
    from voice_runtime import spoken_text

    call = realtime
    phrase = "check lights"
    call.at(110)
    call.stt._spoken_text.add(phrase, reply="switches")
    call.at(150)
    call.bot()
    call.at(200)
    call.vad(True)
    _send_sound_between(call, 250, 650)
    if isinstance(call, NativeCall):
        call.at(680)
        call.provider(True, idx=0)
    with call.patch.context() as patch:
        patch.setattr(spoken_text, "_MATCH_WORK", limit)
        words, _ = _finish_two_returns(call, "overlap", 720, (0, call.socket.received), phrase, phrase)
    assert words == (phrase if limit == 4 else "")
    assert len(call.records("final")) == len(call.records("interim")) == int(limit == 4)
    assert call.audit.cuts == ([980 * MS] if limit == 4 else [])


@pytest.mark.parametrize("onset", ["open-first", "first-on-wire", "lookback"])
@pytest.mark.parametrize("swaps", [0, 1, 2])
@pytest.mark.parametrize("delta", [-2, 0, 2])
def test_two_unanswered_partials_span_the_same_second_on_one_or_more_connections(
    assembled, onset, swaps, delta,
):
    """Two half-second gaps separated by a real answer. Only their
    evidence sum can exceed the floor. The first partial reaches into
    the gate zeros and the second one can be on another connection.
    """
    call = assembled
    call.at(100)
    if onset == "open-first":
        call.vad(True)
    for t in (120, 170, 220, 270):
        call.at(t)
        call.audio(bytes(1600))
    if onset == "first-on-wire":
        call.at(280)
        call.vad(True)
    call.at(290)
    call.provider(True, idx=0)
    _send_sound_between(call, 320, 420)
    if onset == "lookback":
        call.at(430)
        call.vad(True)
    _send_sound_between(call, 470, 770)
    span = call.stt._span
    assert span.start_pos < span.sound_from == 6400
    call.at(790)
    call.receive("first panel", idx=0, bounds=(span.start_pos, 22400), partial=True)
    call.at(810)
    call.provider(False, idx=None, at_byte=22400)
    call.at(815)
    call.provider(True, idx=1)
    _send_sound_between(call, 820, 970)
    call.at(985)
    call.provider(False, idx=None, at_byte=28800)
    call.at(1010)
    call.receive("mark the blue bin", idx=1, bounds=(22400, 28800))
    prior = call.stt._heard_unanswered(span)
    if swaps:
        call.at(1025)
        call.reconnect()
    start = call.socket.received
    call.at(1050)
    call.provider(True, idx=2)
    _send_sound_between(call, 1070, 1520)
    call.at(1570)
    call.audio(manual.SAMPLE)
    call.at(1580)
    stop = start + 16000 + delta
    call.receive("second panel", idx=2, bounds=(start, stop), partial=True)
    call.at(1590)
    call.provider(False, idx=None, at_byte=stop)
    call.at(1600)
    call.provider(True, idx=3)
    _send_sound_between(call, 1620, 1820)
    end = call.socket.received
    call.at(1840)
    call.provider(False, idx=None, at_byte=end)
    call.at(1850)
    call.receive("use the short ruler", idx=3, bounds=(stop, end))
    call.at(1890)
    call.vad(False)
    if swaps == 2:
        call.at(1920)
        call.reconnect()
    evidence = span.lost_heard + call.stt._heard_unanswered(span)
    call.at(6900)
    call.finish()
    reports = [f for f in call.audit.output if type(f) is manual.MISSING]
    assert prior == 16000 and evidence == 32000 + delta
    assert len(call.records("final")) == len(call.records("interim")) == 2
    assert len(reports) == int(delta > 0)
    if reports:
        assert reports[0].heard == "first panel second panel"


@pytest.mark.parametrize("channel, confirmation", [("browser", None)])
@pytest.mark.parametrize("size", [60, 61])
@pytest.mark.parametrize("reading", ["return", "opposite", "different"])
def test_the_start_of_one_sounding_sentence_is_available_without_a_flush_hint(
    channel_call, channel, confirmation, size, reading,
):
    """The only credit is one sentence, well below the aggregator's
    character limit. The first five words and the returned sound stay
    fixed. Lengthening the last clause cannot remove a prohibition.
    """
    call = channel_call
    native_mode = isinstance(call, NativeCall)
    _, script, _ = _sounding_boundary(size, "polarity", "exact")
    script = "Never " + script.split(" ", 1)[1] + "."
    phrase = {
        "return": "never remove the green tag",
        "opposite": "remove the green tag",
        "different": "never remove the orange tag",
    }[reading]
    assert _confirm_on_input(call) == 0.3
    with _StreamingReply(call) as tts:
        call.at(250)
        tts.put(frames.LLMFullResponseStartFrame())
        tts.put(frames.TextFrame(script))
        tts.put(frames.LLMFullResponseEndFrame())
        call.at(650)
        call.bot()
        tts.audio(111)
        for i in range(40):
            _at_mic(call, 880 + 32 * i, _tone20(i))
            if i == 21 and native_mode:
                call.provider(True, idx=0)
        end = call.socket.received
        call.at(2210)
        call.receive(phrase, idx=0, partial=True, bounds=(0, end))
        for i in range(12):
            _at_mic(call, 2220 + 32 * i, bytes(1024))
        if native_mode:
            call.at(2580)
            call.provider(False, idx=None, at_byte=end)
        call.at(2620)
        call.receive(phrase, idx=0, bounds=(0, end))
        call.at(2780)
        tts.final()
        call.bot(False)
        call.at(8000)
    got = _finish_user_words(call)
    assert tts.sent == [script] and call.stt._span_seq == 1
    echo = reading == "return"
    assert got == ("" if echo else phrase)
    assert len(call.records("final")) == int(not echo)
    assert call.audit.cuts == ([] if echo else [2620 * MS])


@pytest.mark.parametrize("n", [15, 16])
@pytest.mark.parametrize("valid", [False, True], ids=["all-governed", "valid-middle"])
def test_invalid_sentence_starts_do_not_consume_the_only_unopposed_middle_match(
    realtime, n, valid,
):
    """The first piece ends a sentence. The next one may therefore start
    inside a later sentence. Every earlier location omits 'mana'.
    """
    earlier = "Blue tray mana. " * n
    last = "Try the blue tray." if valid else "Try the blue tray mana."
    phrase = "read code blue tray"
    test_three_distinct_returns_on_one_utterance(
        realtime, ("Read code.", earlier, earlier + last), phrase, phrase, valid,
    )


# Sarvam realtime repair, round 23. The result can start after the
# first flush of a sentence while still including its trailing sound.
def _long_continuation_at_flush(kind, size):
    first, following = {
        "negation": ("For now please do not", "remove the green tag"),
        "sign": ("Keep the dial at minus", "twenty six degrees"),
        "number": ("Please bring twenty", "six silver clips"),
        "unit": ("Set the level at 40", "per cent in the lounge"),
        "new-sentence": ("Please do not.", "remove the green tag"),
        "emphasis": ("For now please do not ever", "remove the green tag"),
        "inner": ("Keep the dial at minus twenty", "six degrees"),
        "group": ("Please bring one hundred and", "twenty six silver clips"),
        "abbreviation": ("Check shelf no.", "26 for the green tag"),
    }[kind]
    tail = (
        "and keep the box with the other tools on the work bench until the small lamp on "
        "the far side goes out and the fan stops so that our team can look at the parts "
        "in the front of the case in good light before the next group arrives from the "
        "main hall"
    )
    # Only lengthen the last clause, out of the returned sound.
    extension = size - len(following.split()) - len(tail.split())
    endings = ("", " today", " for lunch", " for lunch today", " for lunch at noon", " for lunch at noon today")
    assert 0 <= extension < len(endings)
    second = following + " " + tail + endings[extension] + "."
    assert len(second.split()) == size and len(second) < 390
    return first, second


@pytest.mark.parametrize("channel, confirmation", [("browser", None)])
@pytest.mark.parametrize("extra", [0, 1])
@pytest.mark.parametrize("kind, partial, final, echo", [
    ("negation", "not remove the green tag", "not remove the green tag", True),
    ("negation", "remove the green tag", "remove the green tag", False),
    ("sign", "minus twenty six degrees", "-26 degrees", True),
    ("sign", "twenty six degrees", "26 degrees", False),
    ("number", "twenty six silver clips", "26 silver clips", True),
    ("number", "six silver clips", "6 silver clips", False),
    ("number", "six silver clips", "7 silver clips", False),
    ("unit", "40 per cent in the lounge", "40 percent in the lounge", True),
    ("new-sentence", "remove the green tag", "remove the green tag", True),
    ("emphasis", "remove the green tag", "remove the green tag", False),
    ("emphasis", "not ever remove the green tag", "not ever remove the green tag", True),
    ("inner", "twenty six degrees", "26 degrees", False),
    ("inner", "minus twenty six degrees", "-26 degrees", True),
    ("group", "one hundred and twenty six silver clips", "126 silver clips", True),
    ("group", "twenty six silver clips", "26 silver clips", False),
    ("abbreviation", "26 for the green tag", "26 for the green tag", True),
], ids=[
    "full", "opposite", "negative", "positive", "twenty-six", "six", "seven", "two-word-unit",
    "period", "emphasis-change", "emphasis-echo", "sign-change", "sign-echo", "126", "26", "abbreviation",
])
def test_a_long_continuation_keeps_its_governing_words(
    channel_call, channel, confirmation, extra, kind, partial, final, echo,
):
    """The first sound on the microphone follows the second output by
    70 ms. Lengthening the unrelated end must not change the meaning of
    the beginning, or let a partial prove just the six in twenty six.
    """
    from voice_runtime.frames import TTSFlushHintFrame
    from voice_runtime.serializer import RawPCMSerializer

    call = channel_call
    native_mode = isinstance(call, NativeCall)
    assert _confirm_on_input(call) == 0.3
    speaker, wire, audio = _tagged_output(call, RawPCMSerializer())
    base = {"inner": 58, "emphasis": 58, "unit": 60, "group": 57 if echo else 58}.get(kind, 59)
    first, second = _long_continuation_at_flush(kind, base + extra)
    with speaker as tts:
        call.at(250)
        tts.put(frames.LLMFullResponseStartFrame())
        tts.put(frames.TextFrame(first + " "))
        call.at(550)
        tts.put(TTSFlushHintFrame())
        call.at(650)
        call.bot()
        audio(225, 1080)
        call.at(810)
        tts.put(frames.TextFrame(second))
        tts.put(frames.LLMFullResponseEndFrame())
        call.at(1570)
        tts.final()
        call.at(1740)
        audio(226, 2040)
        for i in range(40):
            _at_mic(call, 1810 + 32 * i, _tone20(i))
            if i == 21 and native_mode:
                call.provider(True, idx=0)
        end = call.socket.received
        call.at(3100)
        call.receive(partial, idx=0, partial=True, bounds=(0, end))
        for i in range(12):
            _at_mic(call, 3110 + 32 * i, bytes(1024))
        if native_mode:
            call.at(3490)
            call.provider(False, idx=None, at_byte=end)
        call.at(3510)
        call.receive(final, idx=0, bounds=(0, end))
        call.at(3840)
        tts.final()
        call.bot(False)
        call.at(8950)
    got = _finish_user_words(call)
    assert tts.sent == [first, second] and call.stt._span_seq == 1
    assert len(wire) == 78
    credits = list(call.stt._spoken_text._credits)
    assert [round((t - call.loop.origin) * 1000) for t, _ in credits] == [650, 1740]
    assert credits[0][1] == credits[1][1]
    assert got == ("" if echo else final)
    assert len(call.records("final")) == int(not echo)
    assert call.audit.cuts == ([] if echo else [3510 * MS])


@pytest.mark.parametrize("channel, confirmation", [("browser", None)])
@pytest.mark.parametrize("size", [59, 60])
@pytest.mark.parametrize("timing", ["one-run", "tail-expires", "sound-throughout"])
@pytest.mark.parametrize("reading", ["exact", "correction", "different"])
def test_expiry_of_an_earlier_reply_does_not_erase_a_middle_word(
    channel_call, channel, confirmation, size, timing, reading,
):
    """One sentence over three credits. In the second schedule only,
    the earlier tail runs out between two captures with no intervening
    sound. A change of the lower time bound must not make a new sentence.
    """
    from voice_runtime.frames import TTSFlushHintFrame
    from voice_runtime.serializer import RawPCMSerializer

    call = channel_call
    native_mode = isinstance(call, NativeCall)
    assert _confirm_on_input(call) == 0.3
    first, middle = "Please do", "not"
    _, last = _long_continuation_at_flush("negation", size)
    phrase = {
        "exact": "please do not remove the green tag",
        "correction": "please do remove the green tag",
        "different": "please do remove the blue tag",
    }[reading]
    speaker, _, audio = _tagged_output(call, RawPCMSerializer())
    with speaker as tts:
        if timing != "one-run":
            call.at(210)
            tts.put(frames.LLMFullResponseStartFrame())
            tts.put(frames.TextFrame("Start here."))
            tts.put(frames.LLMFullResponseEndFrame())
            call.at(250)
            call.bot()
            audio(231, 400)
            call.at(700)
            tts.final()
            call.at(850)
            call.bot(False)
        call.at(965)
        tts.put(frames.LLMFullResponseStartFrame())
        tts.put(frames.TextFrame(first + " "))
        tts.put(TTSFlushHintFrame())
        call.at(1010)
        call.bot()
        audio(232, 400)
        call.at(1030)
        tts.put(frames.TextFrame(middle + " "))
        tts.put(TTSFlushHintFrame())
        for i in range(13):
            _at_mic(call, 1040 + 32 * i, _tone20(i))
        call.at(1430)
        tts.final()
        call.at(1452)
        audio(233, 120)
        call.at(1454)
        tts.put(frames.TextFrame(last))
        tts.put(frames.LLMFullResponseEndFrame())
        for i in range(5):
            packet = _tone20(13 + i) if timing == "sound-throughout" else bytes(1024)
            _at_mic(call, 1456 + 32 * i, packet)
        call.at(1587)
        tts.final()
        call.at(1600)
        audio(234, 1120)
        for i in range(21):
            _at_mic(call, 1616 + 32 * i, _tone20(18 + i))
            if i == 8 and native_mode:
                call.provider(True, idx=0)
        end = call.socket.received
        for i in range(12):
            _at_mic(call, 2300 + 32 * i, bytes(1024))
        if native_mode:
            call.at(2670)
            call.provider(False, idx=None, at_byte=end)
        call.at(2690)
        call.receive(phrase, idx=0, bounds=(0, end))
        call.at(2820)
        tts.final()
        call.bot(False)
        call.at(7710)
    got = _finish_user_words(call)
    assert tts.sent[-3:] == [first, middle, last] and call.stt._span_seq == 1
    credits = list(call.stt._spoken_text._credits)[-3:]
    assert [round((t - call.loop.origin) * 1000) for t, _ in credits] == [1010, 1452, 1600]
    assert len({key for _, key in credits}) == 1
    echo = reading == "exact"
    assert got == ("" if echo else phrase)
    assert len(call.records("final")) == int(not echo)
    assert call.audit.cuts == ([] if echo else [2690 * MS])


@pytest.mark.parametrize("change", ["keep", "first-gone", "all-gone", "complete", "no-positions"])
@pytest.mark.parametrize("late", [False, True], ids=["before-update", "after-update"])
@pytest.mark.parametrize("origin", ["first", "last", "caller"])
def test_a_closed_snapshot_also_protects_one_word_evidence(realtime, change, late, origin):
    """A single returned word is passed as an interim. It does not
    become evidence of lost caller speech when the live reference moves.
    """
    call = realtime
    ref = call.stt._spoken_text
    finish_unit = change in ("complete", "no-positions")
    call.at(120)
    ref.add("Raise the dial +40" if finish_unit else "Raise the violet screen.", reply="screen")
    call.at(135)
    call.bot()
    call.at(210)
    call.vad(True)
    _send_sound_between(call, 260, 610)
    end = call.socket.received
    if isinstance(call, NativeCall):
        call.at(630)
        call.provider(True, idx=0)
    call.at(690)
    call.vad(False)
    span = call.stt._spans[-1]
    if isinstance(call, NativeCall):
        call.at(705)
        call.provider(False, idx=None, at_byte=end)
    text = {
        "first": "dial" if finish_unit else "raise",
        "last": "+40" if finish_unit else "screen",
        "caller": "bronze",
    }[origin]

    def partial(t):
        call.at(t)
        call.receive(text, partial=True, idx=0, bounds=(0, end), positions=change != "no-positions")

    if not late:
        partial(725)
    if finish_unit:
        call.at(790)
        ref.add("per cent today", reply="screen")
    else:
        # Force eviction of none, one or all of the four frozen words.
        count = {"keep": 236, "first-gone": 237, "all-gone": 240}[change]
        for i in range(0, count, 60):
            call.at(740 + i)
            ref.add(" ".join(("keep the case dry " * 15).split()[:count - i]), reply="case")
    if late:
        partial(1050)
    words = span.heard
    call.at(1280)
    call.bot(False)
    call.at(5400)
    assert _finish_user_words(call) == ""
    assert not call.audit.cuts and len(call.records("interim")) == 1
    assert len(span.ref) == 4
    reports = [f.heard for f in call.audit.output if type(f) is manual.MISSING]
    expected = text if origin == "caller" else ""
    assert (words, reports) == (expected, [expected])
    assert len(call.events("stt_repeat_requested")) == int(bool(expected))


@pytest.mark.parametrize("copies", [15, 16])
@pytest.mark.parametrize("anchor", [True, False], ids=["sentence", "inside"])
@pytest.mark.parametrize("reading", ["digits", "spoken", "changed"])
def test_a_proof_on_the_last_amount_survives_other_valid_places(realtime, copies, anchor, reading):
    """All earlier locations are valid for the partial. Only the last
    location can give evidence for the digit final beside 'plates'.
    """
    repeated = "Twenty six trays. " * copies
    prefix = "" if anchor else "Use "
    prompts = "Read code.", repeated, repeated + prefix + "twenty six plates."
    final = {
        "digits": "read code 26 plates",
        "spoken": "read code twenty six plates",
        "changed": "read code 28 plates",
    }[reading]
    test_three_distinct_returns_on_one_utterance(
        realtime, prompts, "read code twenty six", final, reading != "changed",
    )


@pytest.mark.parametrize("delay", ["while-open", "closed", "closed-evicted"])
@pytest.mark.parametrize("order", [(0, 1, 2), (2, 1, 0), (1, 2, 0)], ids=["ordered", "reversed", "middle-first"])
@pytest.mark.parametrize("form", ["energy", "percent", "ordinal"])
def test_each_span_reads_its_own_version_at_its_own_sound(realtime, delay, order, form):
    """The first two positions belong to closed spans. Send the last
    three results out of order, also while the third span is still open.
    """
    call = realtime
    native_mode = isinstance(call, NativeCall)
    ref = call.stt._spoken_text
    parts, heard = {
        "percent": (
            ("Check the limit +40", "per", "cent for today."),
            ("check the limit +40", "check the limit +40 per", "check the limit +40% for today"),
        ),
        "energy": (
            ("Check the limit +40", "kilowatt", "hours for today."),
            ("check the limit +40", "check the limit +40kW", "check the limit +40kWh for today"),
        ),
        "ordinal": (
            ("Select shelf no.", "26 and take", "six small pins."),
            ("select shelf no", "select shelf no 26 and take", "take six small pins"),
        ),
    }[form]
    spans, bounds = [], []
    call.at(110)
    call.bot()
    for i, part in enumerate(parts):
        start = 160 + 400 * i
        call.at(start)
        ref.add(part, reply="current")
        call.at(start + 20)
        call.vad(True)
        spans.append(call.stt._span)
        lo = call.socket.received
        _send_sound_between(call, start + 60, start + 260)
        end = call.socket.received
        bounds.append((lo, end))
        if native_mode:
            call.at(start + 275)
            call.provider(True, idx=i)
        if i < 2 or delay != "while-open":
            call.at(start + 320)
            call.vad(False)
        if native_mode:
            call.at(start + 335)
            call.provider(False, idx=None, at_byte=end)
    if delay == "closed-evicted":
        for i in range(4):
            call.at(1300 + 10 * i)
            ref.add("keep the case dry " * 15, reply="spill")
    for j, i in enumerate(order):
        call.at(1350 + 40 * j)
        call.receive(heard[i], idx=i, bounds=bounds[i])
    if delay == "while-open":
        call.at(1480)
        call.vad(False)
    call.at(1580)
    call.bot(False)
    call.at(5400)
    assert _finish_user_words(call) == ""
    assert [s.echo for s in spans] == [1, 1, 1] and not call.records("final")
    assert not call.events("stt_final_missing") and not call.audit.cuts


@pytest.mark.parametrize("prefix, end, whole, clipped", [
    ("Set the limit +40", "per cent for today", "set the limit +40%", "set the limit +40"),
    ("Reserve +40", "kilowatt hours in total", "reserve +40kWh", "reserve +40"),
    ("Reserve 40 kilowatt", "hours in total", "reserve 40kWh", "reserve 40kW"),
], ids=["percent", "signed-energy", "power-or-energy"])
@pytest.mark.parametrize("separate", [False, True], ids=["same-reply", "next-reply"])
@pytest.mark.parametrize("completed", [False, True], ids=["old-reading", "completed"])
def test_a_later_reply_cannot_revise_an_earlier_amount(
    realtime, prefix, end, whole, clipped, separate, completed,
):
    text = whole if completed else clipped
    _flushed_sentence_return(realtime, prefix, end, text, text, 860, completed != separate, separate=separate)


@pytest.mark.parametrize("line, partial, final, echo", [
    ("Do not select twenty six trays.", "select twenty six", "select 26 trays", False),
    ("Do not select twenty six trays.", "select twenty six", "do not select 26 trays", True),
    ("Set the strip at twenty six mm.", "set the strip at twenty six", "set the strip at 26", False),
    ("Set the strip at twenty six mm.", "set the strip at twenty six", "set the strip at 26 mm", True),
    ("Set the dial to minus twenty six.", "twenty six", "-26", False),
    ("Set the dial to minus twenty six.", "minus twenty six", "-26", True),
    ("Set the dial to minus twenty six.", "minus twenty six", "26 degrees", False),
], ids=["opposite", "governed", "unit-lost", "unit-present", "sign-unproved", "sign-proved", "other"])
def test_partial_proof_does_not_displace_the_final_guards(realtime, line, partial, final, echo):
    call = realtime
    call.at(110)
    call.stt._spoken_text.add(line, reply="control")
    call.at(150)
    call.bot()
    call.at(200)
    call.vad(True)
    _send_sound_between(call, 250, 650)
    if isinstance(call, NativeCall):
        call.at(680)
        call.provider(True, idx=0)
    result, _ = _finish_two_returns(call, "overlap", 720, (0, call.socket.received), partial, final)
    assert not call.records("interim")
    assert result == ("" if echo else final)
    assert len(call.records("final")) == int(not echo)


# Sarvam realtime repair, round 24. The first text is credited before
# the first sound the provider returns. Give the router its real flushes.
def _continuation_after_amount(words, count):
    # Only the end of the instruction varies, well past the microphone return.
    tail = (
        "and keep the box with the tools on the bench until the small lamp on the far "
        "side goes out and the fan stops so that the team can look at the parts in "
        "the front of the case in good light before the next group arrives"
    )
    endings = {
        2: "after lunch", 3: "after lunch today", 4: "at the front desk",
        5: "at the front desk today", 6: "at the front desk after lunch",
        7: "at the front desk after lunch today",
        8: "at the main front desk after lunch today",
        9: "at the main front desk for the next session",
        10: "at the main front desk for the next session today",
    }
    length = count - len(words.split()) - len(tail.split())
    text = f"{words} {tail} {endings[length]}."
    assert len(text.split()) == count and len(text) < 390
    return text


@pytest.mark.parametrize("channel, confirmation", [("browser", None)])
@pytest.mark.parametrize("extra", [0, 1])
@pytest.mark.parametrize("first, rest, size, partial, final, echo", [
    ("Set the dial to plus", "forty millimetres on the large scale", 59,
     "plus forty millimetres", "+40 mm", True),
    ("Set the dial to plus", "forty millimetres on the large scale", 59,
     "plus forty millimetres", "plus forty millimetres", True),
    ("Set the dial to plus", "forty millimetres on the large scale", 59,
     "plus forty millimetres", "-40 mm", False),
    ("Set the dial to +", "forty millimetres on the large scale", 59,
     "plus forty millimetres", "+40 mm", True),
    ("Set the dial to +40mm", "on the large scale", 57,
     "+40 mm on the large scale", "+40 mm on the large scale", True),
    ("Set the dial to +40 mm", "on the large scale", 58,
     "+40 mm on the large scale", "+40 mm on the large scale", True),
    ("Set the dial to +40 mm", "on the large scale", 58,
     "+40 mm on the large scale", "-40 mm on the large scale", False),
    ("Set the dial to -40 mm", "on the large scale", 58,
     "-40 mm on the large scale", "-40 mm on the large scale", True),
    ("Set the level to +2.5 per cent", "on the large scale", 57,
     "+2.5 per cent on the large scale", "+2.5 per cent on the large scale", True),
    ("Set the level to -2.5 per cent", "on the large scale", 57,
     "-2.5 per cent on the large scale", "-2.5 per cent on the large scale", True),
    ("Keep the total at plus", "forty kilowatt hours on the display", 60,
     "plus forty kilowatt hours", "+40 kilowatt hours", True),
    ("Keep the total at minus", "forty kilowatt hours on the display", 60,
     "minus forty kilowatt hours", "-40 kilowatt hours", True),
], ids=[
    "spoken-to-digits", "spoken", "opposite", "lone-sign", "attached", "spaced",
    "change", "negative", "percent", "negative-percent", "energy", "negative-energy",
])
def test_the_amount_at_the_window_edge_keeps_its_positive_sign(
    channel_call, channel, confirmation, extra, first, rest, size, partial, final, echo,
):
    """Retain the sign when the raw edge lands on the number or its unit."""
    from voice_runtime.frames import TTSFlushHintFrame
    from voice_runtime.serializer import RawPCMSerializer

    call = channel_call
    second = _continuation_after_amount(rest, size + extra)
    native_mode = isinstance(call, NativeCall)
    assert _confirm_on_input(call) == 0.3
    speaker, wire, audio = _tagged_output(call, RawPCMSerializer())
    with speaker as tts:
        call.at(250)
        tts.put(frames.LLMFullResponseStartFrame())
        tts.put(frames.TextFrame(first + " "))
        call.at(550)
        tts.put(TTSFlushHintFrame())
        call.at(650)
        call.bot()
        audio(225, 1080)
        call.at(810)
        tts.put(frames.TextFrame(second))
        tts.put(frames.LLMFullResponseEndFrame())
        call.at(1570)
        tts.final()
        call.at(1740)
        audio(226, 2040)
        for i in range(40):
            _at_mic(call, 1810 + 32 * i, _tone20(i))
            if i == 21 and native_mode:
                call.provider(True, idx=0)
        end = call.socket.received
        call.at(3100)
        call.receive(partial, idx=0, partial=True, bounds=(0, end))
        for i in range(12):
            _at_mic(call, 3110 + 32 * i, bytes(1024))
        if native_mode:
            call.at(3490)
            call.provider(False, idx=None, at_byte=end)
        call.at(3510)
        call.receive(final, idx=0, bounds=(0, end))
        call.at(3840)
        tts.final()
        call.bot(False)
        call.at(8950)
    got = _finish_user_words(call)
    assert tts.sent == [first, second] and call.stt._span_seq == 1
    assert len(wire) == 78
    credits = list(call.stt._spoken_text._credits)
    assert [round((t - call.loop.origin) * 1000) for t, _ in credits] == [650, 1740]
    assert credits[0][1] == credits[1][1]
    assert got == ("" if echo else final)
    assert len(call.records("final")) == int(not echo)
    assert call.audit.cuts == ([] if echo else [3510 * MS])


@pytest.mark.parametrize("channel, confirmation", [("browser", None)])
@pytest.mark.parametrize("size", [59, 60])
@pytest.mark.parametrize("timing", ["one-run", "tail-expires", "sound-throughout"])
@pytest.mark.parametrize("first, middle, words, partial, phrase, echo", [
    ("Open box twenty", "six,", "please check the tape",
     "open box twenty six", "open box 26", True),
    ("Open box twenty", "six,", "please check the tape",
     "open box twenty", "open box 26", True),
    ("Open box twenty", "six,", "please check the tape",
     "open box twenty", "open box 20", False),
    ("Open box twenty", "six,", "please check the tape",
     "open box twenty six", "open box 27", False),
    ("Use forty", "mm,", "please place a mark",
     None, "use forty mm please place a mark", True),
    ("Use forty", "mm,", "please place a mark",
     None, "use forty", False),
    ("Seal hatana", "mana hai,", "please leave the strip in place",
     None, "seal hatana mana hai please leave the strip", True),
    ("Seal hatana", "mana hai,", "please leave the strip in place",
     None, "seal hatana", False),
    ("Seal hatana", "mana hai.", "Please leave the strip in place",
     None, "seal hatana mana hai please leave the strip", True),
    ("Seal hatana", "mana hai.", "Please leave the strip in place",
     None, "seal hatana", False),
], ids=[
    "full-26", "lagging-26", "changed-20", "changed-27", "unit", "no-unit",
    "prohibition", "opposite", "prohibition-period", "opposite-period",
])
def test_the_end_of_an_amount_or_prohibition_between_two_captures(
    channel_call, channel, confirmation, size, timing, first, middle, words, partial, phrase, echo,
):
    """The previous reply's tail expires while the mic is silent. The
    middle credit completes the first one, even without a word in the
    last credit that independently needs it. All three are one reply.
    """
    from voice_runtime.frames import TTSFlushHintFrame
    from voice_runtime.serializer import RawPCMSerializer

    call = channel_call
    last = _continuation_after_amount(words, size)
    native_mode = isinstance(call, NativeCall)
    assert _confirm_on_input(call) == 0.3
    speaker, _, audio = _tagged_output(call, RawPCMSerializer())
    with speaker as tts:
        if timing != "one-run":
            call.at(210)
            tts.put(frames.LLMFullResponseStartFrame())
            tts.put(frames.TextFrame("Start here."))
            tts.put(frames.LLMFullResponseEndFrame())
            call.at(250)
            call.bot()
            audio(231, 400)
            call.at(700)
            tts.final()
            call.at(850)
            call.bot(False)
        call.at(965)
        tts.put(frames.LLMFullResponseStartFrame())
        tts.put(frames.TextFrame(first + " "))
        tts.put(TTSFlushHintFrame())
        call.at(1010)
        call.bot()
        audio(232, 400)
        call.at(1030)
        tts.put(frames.TextFrame(middle + " "))
        tts.put(TTSFlushHintFrame())
        for i in range(13):
            _at_mic(call, 1040 + 32 * i, _tone20(i))
        call.at(1430)
        tts.final()
        call.at(1452)
        audio(233, 120)
        call.at(1454)
        tts.put(frames.TextFrame(last))
        tts.put(frames.LLMFullResponseEndFrame())
        for i in range(5):
            packet = _tone20(13 + i) if timing == "sound-throughout" else bytes(1024)
            _at_mic(call, 1456 + 32 * i, packet)
        call.at(1587)
        tts.final()
        call.at(1600)
        audio(234, 1120)
        for i in range(21):
            _at_mic(call, 1616 + 32 * i, _tone20(18 + i))
            if i == 8 and native_mode:
                call.provider(True, idx=0)
        end = call.socket.received
        if partial:
            call.at(2280)
            call.receive(partial, idx=0, partial=True, bounds=(0, end))
        for i in range(12):
            _at_mic(call, 2300 + 32 * i, bytes(1024))
        if native_mode:
            call.at(2670)
            call.provider(False, idx=None, at_byte=end)
        call.at(2690)
        call.receive(phrase, idx=0, bounds=(0, end))
        call.at(2820)
        tts.final()
        call.bot(False)
        call.at(7710)
    got = _finish_user_words(call)
    assert tts.sent[-3:] == [first, middle, last] and call.stt._span_seq == 1
    credits = list(call.stt._spoken_text._credits)[-3:]
    assert [round((t - call.loop.origin) * 1000) for t, _ in credits] == [1010, 1452, 1600]
    assert len({key for _, key in credits}) == 1
    assert got == ("" if echo else phrase)
    assert len(call.records("final")) == int(not echo)
    assert call.audit.cuts == ([] if echo else [2690 * MS])


@pytest.mark.parametrize("copies", [15, 16])
@pytest.mark.parametrize("part, inside, partial, final, echo", [
    ("Take twenty six crates.", "Now take twenty six plates.",
     "take twenty six", "take 26 plates", True),
    ("Take twenty six crates.", "Now take twenty six plates.",
     "take twenty six", "take 28 plates", False),
    ("Take twenty six crates.", "Now take twenty six plates.",
     "take twenty six", "take twenty six plates", True),
    ("Two trays two things.", "Set two trays two trays two plates.",
     "two trays two", "2 trays 2 plates", True),
    ("Two trays two things.", "Set two trays two trays two plates.",
     "two trays two", "2 trays 3 plates", False),
    ("Minus five minus six.", "Use minus five minus five minus eleven.",
     "minus five minus", "-5 minus eleven", True),
    ("Minus five minus seven.", "Use minus five minus five minus eleven.",
     "minus five minus", "-6 minus eleven", False),
    ("Minus twenty six.", "Now minus twenty six plates.",
     "minus twenty six", "-26 plates", True),
    ("Zero, six, eight, two.", "Use zero, six, eight, two plates.",
     "zero six eight two", "0682 plates", True),
    ("One hundred, and two.", "Use one hundred, and two plates.",
     "one hundred and two", "102 plates", True),
], ids=[
    "prefix", "prefix-change", "prefix-spoken", "overlap", "overlap-change",
    "sign-only", "sign-change", "signed", "read-back", "connector",
])
def test_a_later_start_can_prove_an_amount_beyond_the_first_one(
    realtime, copies, part, inside, partial, final, echo,
):
    """At 32 fits a later start can be on a verb before an amount,
    on a number matched earlier, or on a sign already heard at the
    end of a match. Only that start covers the end of the final.
    """
    section = (part + " ") * copies
    test_three_distinct_returns_on_one_utterance(
        realtime, ("Read code.", section, section + inside),
        "read code " + partial, "read code " + final, echo,
    )


def _four_returns_over_one_speech(call, sections, partial, final, echo):
    native_mode = isinstance(call, NativeCall)
    for index, text in enumerate(sections):
        start = 200 + 1850 * index
        if index:
            call.at(start - 130)
            call.audio(bytes(1600))
        call.at(start - 15)
        call.stt._spoken_text.add(text, reply=f"menu-{index}")
        call.at(start)
        call.bot()
        if index == 3:
            break
        call.at(start + 650)
        call.bot(False)
        _send_sound_between(call, start + 900, start + 1200)
        call.at(start + 1260)
        call.audio(manual.SAMPLE)
        if index == 0 and native_mode:
            call.at(start + 1270)
            call.provider(True, idx=0)
    call.at(6400)
    call.vad(True)
    _send_sound_between(call, 6450, 6750)
    bounds = (0, call.socket.received)
    call.at(6800)
    call.receive(partial, idx=0, partial=True, bounds=bounds)
    call.at(6930)
    call.vad(False)
    if native_mode:
        call.at(6970)
        call.provider(False, idx=None, at_byte=bounds[1])
    call.at(7020)
    call.receive(final, idx=0, bounds=bounds)
    call.at(7330)
    call.bot(False)
    call.at(11000)
    words = _finish_user_words(call)
    assert words == ("" if echo else final)
    assert len(call.records("final")) == int(not echo)
    assert call.audit.cuts == ([] if echo else [7020 * MS])


@pytest.mark.parametrize("length", [5, 6])
@pytest.mark.parametrize("ending, echo", [
    ("choose 1 press 2 now", True),
    ("choose 1 press 3 now", False),
    ("choose one press two now", True),
])
def test_two_short_lists_can_exhaust_the_starts_before_the_last_answer(realtime, length, ending, echo):
    """The two lists make 25 or 36 fits for the partial. The last
    return is the only one that contains the end of the final.
    """
    colours = "red green blue yellow orange black".split()[:length]
    sections = (
        "Read code.",
        " ".join(f"Choose one {colour}." for colour in colours),
        " ".join(f"Press two {colour}." for colour in colours),
        "For help choose one press two now.",
    )
    _four_returns_over_one_speech(
        realtime, sections, "read code choose one press two", "read code " + ending, echo,
    )


@pytest.mark.parametrize("places", [3000, 300000])
@pytest.mark.parametrize("change", [False, True])
def test_an_exhausted_places_budget_does_not_defeat_a_genuine_change(realtime, places, change):
    """Weigh a deliberately repetitive input. Fail open on exhaustion,
    and even with room to find a match keep an actual change.
    """
    from voice_runtime import spoken_text

    body = "One two. " * 12
    sections = ("Read code. " + body, body, body, body + "Now one two on the last shelf.")
    partial = "read code " + " ".join(["one two"] * 4)
    final = partial + " cancel" if change else partial
    with realtime.patch.context() as patch:
        patch.setattr(spoken_text, "_MATCH_PLACES", places)
        _four_returns_over_one_speech(realtime, sections, partial, final, not change and places == 300000)


@pytest.mark.parametrize("first, following, partial, final, echo", [
    ("Use one lakh,", "twenty thousand for the estimate", "one lakh twenty thousand", "120000", True),
    ("Use one lakh,", "twenty thousand for the estimate", "twenty thousand", "20000", False),
    ("Bring one hundred,", "and twelve green trays", "one hundred and twelve green trays", "112 green trays", True),
    ("Enter zero, six,", "eight, two at the first gate", "zero six eight two", "0 6 8 2", True),
    ("Enter zero, six,", "eight, two at the first gate", "eight two", "82", False),
    ("Enter zero, six,", "eight, two at the first gate", "eight two at the first gate", "82 at the first gate", False),
    ("Use one lakh,", "twenty thousand for the estimate",
     "twenty thousand for the estimate", "20000 for the estimate", False),
    ("Select one, two,", "three or four blue trays", "three or four blue trays", "3 or 4 blue trays", True),
    ("Keep it at minus", "4.5 volts on the left", "minus 4.5 volts", "-4.5 volts", True),
    ("Keep it at minus", "4.5 volts on the left", "4.5 volts", "4.5 volts", False),
    ("Lock kholna", "bilkul mana hai please wait", "lock kholna", "lock kholna", False),
    ("Please do not ever", "remove the last strip", "remove the last strip", "remove the last strip", False),
    ("Please do not ever,", "remove the last strip", "remove the last strip", "remove the last strip", True),
    ("Please do not ever.", "remove the last strip", "remove the last strip", "remove the last strip", True),
], ids=[
    "scale", "changed-scale", "connector", "code", "shorter-code",
    "shorter-code-context", "changed-scale-context", "choices", "decimal",
    "changed-decimal", "after", "before", "pause", "hard",
])
def test_a_window_outside_a_group_or_inside_its_number(realtime, first, following, partial, final, echo):
    call = realtime
    ref = call.stt._spoken_text
    call.at(110)
    ref.add(first, reply="join")
    call.at(130)
    call.bot()
    call.at(410)
    ref.add(_continuation_after_amount(following, 60), reply="join")
    call.at(480)
    call.vad(True)
    _send_sound_between(call, 530, 1030)
    if isinstance(call, NativeCall):
        call.at(1050)
        call.provider(True, idx=0)
    words, _ = _finish_two_returns(call, "overlap", 1100, (0, call.socket.received), partial, final)
    assert words == ("" if echo else final)
    assert len(call.records("final")) == int(not echo)
    # A bare new number reaches the turn but is too short for a live cut.
    if final in ("82", "20000"):
        assert not call.audit.cuts
        assert any(e.get("reason") == "too_short" for e in call.pipeline.recorder.events)
    else:
        assert call.audit.cuts == ([] if echo else [1360 * MS])


@pytest.mark.parametrize("order", [(0, 1, 2), (2, 0, 1), (1, 2, 0)], ids=["ordered", "last-first", "middle-first"])
@pytest.mark.parametrize("evict", [False, True])
@pytest.mark.parametrize("noun", ["ordinal", "measure"])
def test_each_held_version_survives_a_merge_in_any_order(realtime, order, evict, noun):
    """Two views of the same word before and after retirement overlap.
    A fresh reading of that serial is distinct. The reference may have
    moved on by the time a delayed partial is tested for lost words.
    """
    call = realtime
    ref = call.stt._spoken_text
    first, rest, key = {
        "ordinal": ("Check shelf no.", "26 by the entrance.", "no"),
        "measure": ("Raise the dial +40", "per cent today.", "dial"),
    }[noun]
    call.at(130)
    ref.add(first, reply="check")
    earlier = ref.held_at(moment=call.loop.time())
    call.at(230)
    moment = call.loop.time()
    call.at(360)
    ref.add(rest, reply="check")
    views = earlier, ref.held_at(moment=moment), ref.held_at()
    assert views[0] != views[1] and [w[:7] for w in earlier] == [w[:7] for w in views[1]]
    if evict:
        for index in range(4):
            call.at(450 + 10 * index)
            ref.add("keep the lid closed " * 15, reply="next")
        assert key not in ref.words
    merged = ref.merged(*(views[i] for i in order))
    identities = sorted({(entry[3], entry[6]) for view in views for entry in view})
    assert [(entry[3], entry[6]) for entry in merged] == identities
    if noun == "ordinal":
        before, after = [e for e in merged if e[0] == key]
        assert before[3] == after[3] and before[6] < moment < after[6]
    else:
        # Round 28 (Claude): only "+40" reads differently with its unit. It
        # ends, and its reading follows as new words; "dial" reads as it
        # did and keeps its one version.
        (dial,) = [e for e in merged if e[0] == key]
        (ended,) = [e for e in merged if e[0] == "+40"]
        reading = [e for e in merged if e[0] in ("plus", "40", "percent")]
        assert [e[0] for e in reading] == ["plus", "40", "percent"]
        assert dial[6] < moment and ended[6] < moment < min(e[6] for e in reading)
        assert ended[3] < min(e[3] for e in reading)
    assert ref.in_order("check shelf 26" if noun == "ordinal" else "raise dial percent", merged)
    assert not ref.in_order("26 shelf" if noun == "ordinal" else "percent dial", merged)
    call.finish()


# Round 25. The browser, local speech detector, paced output, adapter
# and worker all run on the same clock as the controls above.
@pytest.mark.parametrize("channel, confirmation", [("browser", None)])
@pytest.mark.parametrize("first, rest, size, partial, final, echo", [
    ("Set the dial to plus", "forty millimetres on this box", 60,
     "plus forty millimetres", "+40 mm", True),
    ("Set the dial to +", "4.5 volts on the box", 60,
     "+4.5 V on the box", "+4.5 V on the box", True),
    ("Set the level to +2.5%", "on this large display", 59,
     "+2.5% on this large display", "+2.5 percent on this large display", True),
    ("Set the level to +2.5 %", "on this large display", 59,
     "+2.5% on this large display", "-2.5 percent on this large display", False),
    ("Try Nimbus Plus", "after the local news", 60,
     "after the local news", "after the local news", True),
    ("Dial +91", "for this phone line", 59,
     "+91 for this phone line", "+91 for this phone line", True),
    ("Dial +91", "for this phone line", 59,
     "+91 for this phone line", "+92 for this phone line", False),
    ("Use pass plus", "A12 in this window", 60,
     "plus A12 in this window", "plus A12 in this window", True),
    ("Set it to plus,", "forty volts on the dial", 60,
     "forty volts on the dial", "forty volts on the dial", True),
    ("Use A12+", "for this service plan", 59,
     "A12+ for this service plan", "A12+ for this service plan", True),
], ids=[
    "spoken", "decimal", "percent", "polarity", "service",
    "prefix", "prefix-change", "identifier", "pause", "suffix",
])
def test_signs_and_literal_prefixes_at_the_first_held_word(
    channel_call, channel, confirmation, first, rest, size, partial, final, echo,
):
    test_the_amount_at_the_window_edge_keeps_its_positive_sign(
        channel_call, channel, confirmation, 0, first, rest, size, partial, final, echo,
    )


@pytest.mark.parametrize("channel, confirmation", [("browser", None)])
@pytest.mark.parametrize("size", [59, 60])
@pytest.mark.parametrize("timing", ["one-run", "tail-expires", "sound-throughout"])
@pytest.mark.parametrize("first, middle, last, final, echo", [
    ("Choose +40", "mm,", "please check the tape", "choose +40 mm please check the tape", True),
    ("Choose +40", "mm,", "please check the tape", "choose -40 mm please check the tape", False),
    ("Choose +40", "mm,", "please check the tape", "choose +40", False),
    ("Set the dial to 40 per", "cent,", "please check the tape",
     "set the dial to 40 per cent please check the tape", True),
    ("Keep the level at +2.5", "per cent,", "please check the tape",
     "keep the level at +2.5% please check the tape", True),
    ("Enter 40 kilowatt", "hours,", "please check the tape",
     "enter 40 kilowatt hours please check the tape", True),
    ("Enter 40 kilowatt", "hours,", "please check the tape", "enter 40 kilowatt", False),
    ("Use +40", "per cent.", "Please check the tape", "use +40 per cent please check the tape", True),
    ("Use +40", "per cent.", "Please check the tape", "use +40", False),
], ids=[
    "signed", "opposite", "bare", "unit-split", "decimal", "energy",
    "power", "sentence", "sentence-bare",
])
def test_a_completion_replacing_the_last_serial_of_the_first_capture(
    channel_call, channel, confirmation, size, timing, first, middle, last, final, echo,
):
    """The middle credit completes a word in the earlier view. The
    completed word has a new serial when the later view is taken.
    """
    test_the_end_of_an_amount_or_prohibition_between_two_captures(
        channel_call, channel, confirmation, size, timing, first, middle, last, final, final, echo,
    )


@pytest.mark.parametrize("channel, confirmation", [("browser", None)])
@pytest.mark.parametrize("size", [59, 60])
@pytest.mark.parametrize("timing", ["one-run", "tail-expires"])
@pytest.mark.parametrize("final, echo", [
    ("adjust it to forty mm", True),
    ("adjust it to forty", False),
    ("adjust it to forty cm", False),
    ("adjust it to fifty mm", False),
], ids=["full", "no-unit", "other-unit", "other-value"])
def test_a_unit_can_finish_before_a_new_sentence_in_the_same_credit(
    channel_call, channel, confirmation, size, timing, final, echo,
):
    """The router sends 'mm. Next' together. The unit belongs to the
    first sentence even though 'Next' starts the second.
    """
    test_the_end_of_an_amount_or_prohibition_between_two_captures(
        channel_call, channel, confirmation, size, timing,
        "Adjust it to forty", "mm. Next", "please check the tape", final, final, echo,
    )


@pytest.mark.parametrize("split", [False, True], ids=["together", "apart"])
@pytest.mark.parametrize("label, key, heard, echo", [
    ("Press Shift", "F2", "press shift + F2 for details", True),
    ("Press Shift", "F2", "press shift plus F2 for details", True),
    ("Press Shift", "F2", "press shift + F3 for details", False),
    ("Press Shift", "F2", "press shift plus F3 for details", False),
    ("Choose pack", "A12", "choose pack + A12 for details", True),
    ("Choose pack", "A12", "choose pack plus A12 for details", True),
    ("Choose pack", "A12", "choose pack + A13 for details", False),
    ("Choose pack", "A12", "choose pack plus A13 for details", False),
    ("Set it to", "4mm", "set it to + 4mm for details", True),
    ("Set it to", "4mm", "set it to - 4mm for details", False),
], ids=[
    "key", "spoken-key", "changed-key", "changed-spoken-key",
    "pack", "spoken-pack", "changed-pack", "changed-spoken-pack", "measure", "minus",
])
def test_return_of_a_plus_beside_an_identifier_is_independent_of_the_flush(
    realtime, split, label, key, heard, echo,
):
    """Move the hint without changing the text, return or reply ID."""
    first, last = label + " +", "for details"
    if split:
        last = f"{key} {last}"
    else:
        first = f"{first} {key}"
    _flushed_sentence_return(realtime, first, last, heard, heard, 785, echo)


@pytest.mark.parametrize("location", ["sentence", "inside"])
@pytest.mark.parametrize("repeat, last, partial, final, echo", [
    ("Take twenty six trays.", "take twenty six plates", "take twenty six", "take 26 plates", True),
    ("Take twenty six trays.", "take twenty six plates", "take twenty six", "take 16 plates", False),
    ("Minus twenty six trays.", "minus twenty six plates", "negative twenty six", "-26 plates", True),
    ("Minus twenty six trays.", "minus twenty six plates", "negative twenty six", "26 plates", False),
    ("Minus twenty six trays.", "minus twenty six plates", "minus twenty six", "negative 26 plates", True),
    ("Forty in red.", "forty in blue", "forty in blue", "40 in blue", True),
    ("Zero, seven, four, two.", "zero, seven, four, two at the gate",
     "zero seven four two", "0 74 2 at the gate", True),
    ("Zero, seven, four, two.", "zero, seven, four, two at the gate",
     "zero seven four two", "07 43 at the gate", False),
    ("One hundred and six.", "one hundred and six crates", "one hundred and six", "106 crates", True),
    ("Match tag A12.", "match tag A13", "match tag A13", "match tag A13", True),
], ids=[
    "verb", "other-value", "sign", "lost-sign", "other-sign-word",
    "digits", "grouped", "grouped-change", "connector", "literal",
])
def test_the_first_word_of_a_later_piece_in_a_crowded_return(
    realtime, location, repeat, last, partial, final, echo,
):
    earlier = (repeat + " ") * 16
    prompt = last if location == "sentence" else "Now " + last
    test_three_distinct_returns_on_one_utterance(
        realtime, ("Read code.", earlier, earlier + prompt + "."),
        "read code " + partial, "read code " + final, echo,
    )


@pytest.mark.parametrize("state, expect", [
    ("known", "open box twenty six"),
    ("other-middle", "open box twenty"),
    ("unnamed", "open box twenty"),
    ("other-end", "open box twenty"),
    ("tie-same", "open box twenty six"),
    ("tie-other", "open box twenty"),
    ("past-end", "open box twenty"),
    ("at-end", "open box twenty six"),
    ("frozen", "open box twenty six"),
    ("no-owner", "open box twenty"),
])
def test_which_reply_can_finish_a_word_held_before_the_gap(realtime, state, expect):
    """A snapshot may supply evicted words, but cannot invent an owner.
    At the exact floor the earlier credit is still eligible.
    """
    call = realtime
    ref = call.stt._spoken_text
    reply = None if state == "unnamed" else "pick"
    call.at(120)
    first = call.loop.time()
    if state == "tie-other":
        ref.add("Start now.", reply="start")
    ref.add("Open box twenty", reply=reply)
    old = ref.held_at(moment=first)
    if state != "tie-same":
        call.at(200)
    ref.add("six,", reply="middle" if state == "other-middle" else reply)
    call.at(310)
    ref.add(
        _continuation_after_amount("please check the tape", 60),
        reply="end" if state == "other-end" else reply,
    )
    end = call.loop.time()
    floor = {"past-end": first + 0.001, "at-end": first}.get(state)
    kept = ref.entries_between(None)
    last = ref.held_at(ref.entries_between(floor), end)
    assert last[0][0] == "please"
    call.at(320)
    if state == "frozen":
        ref.add("later " * 250, reply="later")
        assert ref.entries_between(None, end) == ()
    if state == "no-owner":
        for i in range(64):
            call.at(330 + i)
            ref.add("later", reply="later")
    first_view = call.stt._join_continuations([(old, None, first), (last, floor, end)], kept)[0]
    call.finish()
    assert [e[0] for e in first_view if e[3] >= old[-3][3]][:4] == expect.split()


@pytest.mark.parametrize("newer", [62, 63, 64])
def test_evicting_a_credit_cannot_give_its_word_to_a_different_reply(realtime, newer):
    call = realtime
    ref = call.stt._spoken_text
    call.at(100)
    ref.add("Label.", reply="label")
    ref.add("Score.", reply="score")
    old, current = ref.as_of()
    assert ref.reply_of(old) is None and ref.reply_of(current) is None
    for i in range(newer):
        call.at(110 + i)
        ref.add("Next.", reply="next")
    assert old in ref.entries_between(None)
    call.finish()
    assert ref.reply_of(old) is None


@pytest.mark.parametrize("snapshot", [False, True])
@pytest.mark.parametrize("after_second", [False, True])
@pytest.mark.parametrize("first, middle, finish, phrase", [
    ("Apply +40", "per", "cent,", "apply +40 per cent"),
    ("Enter 40", "kilowatt", "hours,", "enter 40 kilowatt hours"),
    ("Seal hatana", "bilkul", "mana hai,", "seal hatana bilkul mana hai"),
], ids=["percent", "energy", "postposed"])
def test_a_completion_can_replace_more_than_one_recorded_word(
    realtime, snapshot, after_second, first, middle, finish, phrase,
):
    call = realtime
    ref = call.stt._spoken_text
    views = []
    last = _continuation_after_amount("please check the tape", 60)
    for i, text in enumerate((first, middle, finish, last)):
        call.at(120 + 100 * i)
        ref.add(text, reply="reading")
        now = call.loop.time()
        if i in (0, 3) or (i == 1 and after_second):
            views.append((ref.held_at(moment=now), None, now))
    kept = ref.entries_between(None) if snapshot else ()
    if snapshot:
        call.at(500)
        ref.add("later " * 250, reply="later")
        assert ref.entries_between(None, now) == ()
    words = call.stt._join_continuations(views, kept)
    got = ref.echo_match_returns(phrase, words, whole=True)
    call.finish()
    assert got is not None


# Round 26. Keep the credits, local speech and final fixed when comparing
# the two sides of the window. Neither worker needs a provider connection.
@pytest.mark.parametrize("channel, confirmation", [("browser", None)])
@pytest.mark.parametrize("size", [59, 60])
@pytest.mark.parametrize("timing", ["one-run", "tail-expires", "sound-throughout"])
@pytest.mark.parametrize("first, middle, final, echo", [
    ("+40 per", "cent,", "+40 per cent please check the tape", True),
    ("+40 per", "cent,", "+40 per cent", True),
    ("+2.5 per", "cent,", "+2.5% please check the tape", True),
    ("+25 per", "cent.", "+25 per cent please check the tape", True),
    ("+40 per", "cent,", "-40 per cent please check the tape", False),
    ("+40 per", "cent,", "+41 per cent please check the tape", False),
    ("+40 per", "cent,", "+40 per", False),
    ("-40 per", "cent,", "-40 per cent please check the tape", True),
    ("Use +40 per", "cent,", "use +40 per cent please check the tape", True),
], ids=[
    "whole", "measure", "decimal", "new-sentence", "other-sign",
    "other-value", "incomplete", "negative", "not-initial",
])
def test_the_sentence_began_on_the_first_of_two_replaced_words(
    channel_call, channel, confirmation, size, timing, first, middle, final, echo,
):
    test_the_end_of_an_amount_or_prohibition_between_two_captures(
        channel_call, channel, confirmation, size, timing,
        first, middle, "please check the tape", final, final, echo,
    )


@pytest.mark.parametrize("snapshot", [False, True])
@pytest.mark.parametrize("capture", ["first", "second", "both"])
@pytest.mark.parametrize("head, second, third, answer", [
    ("+40", "per", "cent,", "+40 per cent"),
    ("+40", "per", "cent. Next", "+40 per cent"),
    ("Enter +40", "per", "cent. Next", "enter +40 per cent"),
    ("+2", "kilowatt", "hours,", "+2 kilowatt hours"),
    ("Box no.", "26.", "Next", "box no 26"),
], ids=["initial", "two-edges", "prefixed", "kept-serial", "abbreviation"])
def test_a_second_sound_during_a_completion_cannot_lose_the_first(
    realtime, snapshot, capture, head, second, third, answer,
):
    """Hearing an extra packet before the new version should not lose
    the completed phrase. A closed span can supply the evicted versions.
    """
    call = realtime
    ref = call.stt._spoken_text
    views = []
    last = _continuation_after_amount("please check the tape", 60)
    for i, piece in enumerate((head, second, third, last)):
        call.at(100 + i * 100)
        ref.add(piece, reply="reading")
        now = call.loop.time()
        if i == 2:
            hidden_tail = ref.held_at(moment=now)[-1][3]
        if i == 3 or (i == 0 and capture != "second") or (i == 1 and capture != "first"):
            views.append((ref.held_at(moment=now), None, now))
    assert views[-1][0][0][0] == "please"
    kept = ref.entries_between(None) if snapshot else ()
    if snapshot:
        call.at(550)
        ref.add("later " * 250, reply="later")
        assert ref.entries_between(None, now) == ()
    joined = call.stt._join_continuations(views, kept)
    call.finish()
    assert ref.echo_match_returns(answer, joined, whole=True) is not None
    if "Next" in third:
        assert len(joined) == 2
        assert joined[-1] == views[-1][0]
        assert all(e[3] != hidden_tail for view in joined for e in view)


@pytest.mark.parametrize("snapshot", [False, True])
@pytest.mark.parametrize("first, middle, completes, separate", [
    ("Take five.", "Next", "Take five", True),
    ("Take +40", "mm. Next", "Take +40 mm", True),
    ("Take +40", "mm.", "Take +40 mm", True),
    ("Take +40", "mm,", "Take +40 mm", False),
    ("Choose forty", "mm. Next", "Choose forty mm", True),
    ("Read box", "No. 42. Next", "Read box No. 42", True),
    ("Box no.", "26. Next", "Box no. 26", True),
], ids=["first-edge", "finish-first", "last-opens", "pause", "unit", "internal-abbr", "revised-abbr"])
def test_only_words_up_to_the_next_sentence_finish_the_earlier_return(
    realtime, snapshot, first, middle, completes, separate,
):
    from voice_runtime.spoken_text import echo_words

    call = realtime
    ref = call.stt._spoken_text
    call.at(100)
    then = call.loop.time()
    ref.add(first, reply="read")
    old = ref.held_at(moment=then)
    call.at(200)
    ref.add(middle, reply="read")
    call.at(300)
    end = call.loop.time()
    ref.add(_continuation_after_amount("please check the tape", 60), reply="read")
    last = ref.held_at(moment=end)
    assert last[0][0] == "please"
    kept = ref.entries_between(None) if snapshot else ()
    if snapshot:
        call.at(500)
        ref.add("later " * 250, reply="elsewhere")
    result = call.stt._join_continuations([(old, None, then), (last, None, end)], kept)
    call.finish()
    assert len(result) == (2 if separate else 1)
    if separate:
        assert result[-1] == last
    assert [entry[0] for view in result for entry in view] == (
        echo_words(completes) + [entry[0] for entry in last]
    )


@pytest.mark.parametrize("early", [True, False], ids=["first-credit", "second-credit"])
@pytest.mark.parametrize("label, token, returned, echo", [
    ("Press Shift", "+ F2", "+F2", True),
    ("Press Shift", "+F2", "+ F2", True),
    ("Press Shift", "+F2", "plus F2", True),
    ("Press Shift", "+F2", "-F2", False),
    ("Press Shift", "+ F2", "-F2", False),
    ("Press Shift", "+F2", "+F3", False),
    ("Choose code", "- A12", "-A12", True),
    ("Choose code", "-A12", "+A12", False),
    ("Choose code", "(+A12)", "(-A12)", False),
    ("Choose code", "+A12-7", "-A12-7", False),
    ("Choose code", "A+12", "A-12", False),
    ("Choose code", "A12+", "A12-", False),
    ("Choose code", "A1‑2", "A1-2", True),
    ("Choose code", "A1‑2", "A1+2", False),
    ("Press Shift", "− F२", "-F2", True),
    ("Press Shift", "+ F₂", "+F2", True),
    ("Press Shift", "− F२", "+ F2", False),
    ("Choose code", "- A৭", "+ A7", False),
], ids=[
    "attach", "space", "say", "opposite", "opposite-attached", "different-key",
    "attach-minus", "opposite-minus", "parentheses", "internal-hyphen",
    "embedded", "suffix", "unicode-hyphen", "changed-hyphen",
    "devanagari", "subscript", "opposite-devanagari", "opposite-bengali",
])
def test_a_sign_on_an_alphanumeric_key_survives_spacing_both_ways(
    realtime, early, label, token, returned, echo,
):
    """The partial echoes exactly. The final can change formatting,
    or it can change the key. A different sign changes the key too.
    """
    first, last = label, "for details"
    if early:
        first = f"{first} {token}"
    else:
        last = f"{token} {last}"
    _flushed_sentence_return(
        realtime, first, last, f"{label} {token} for details",
        f"{label} {returned} for details", 785, echo,
    )


@pytest.mark.parametrize("display, heard, echo", [
    ("+91 987", "+91 987", True),
    ("+91 987", "+ 91 987", True),
    ("+ 91 987", "+91 987", True),
    ("+1 234", "+ 1 234", True),
    ("+४४ ५६", "+ 44 56", True),
    ("+91 987", "+ 91 978", False),
    ("+ 91 987", "+92 987", False),
    ("+91 987", "-91 987", False),
    ("+91 987", "91 987", False),
    ("+91 098", "+ 91 98", False),
], ids=[
    "identical", "insert-space", "remove-space", "short", "digit-script",
    "change-suffix", "change-prefix", "change-sign", "lose-sign", "lose-zero",
])
def test_spacing_on_a_phone_prefix_preserves_sign_and_all_digits(realtime, display, heard, echo):
    _flushed_sentence_return(
        realtime, "Dial", display + " for details",
        "Dial " + display + " for details", "Dial " + heard + " for details", 785, echo,
    )


@pytest.mark.parametrize("given, heard, echo", [
    ("5 × 4", "5 × 4", True),
    ("5 × 4", "5 ÷ 4", False),
    ("5 ÷ 4", "5 × 4", False),
    ("5 × 4", "5 × 6", False),
    ("＋ A12", "+ A12", True),
    ("＋ A12", "－ A12", False),
    ("2 － 4", "2 ＋ 4", False),
], ids=["product", "division", "reverse", "value", "width", "width-sign", "width-amount"])
def test_an_explicit_operator_must_survive_the_return_of_a_quantity(realtime, given, heard, echo):
    _flushed_sentence_return(
        realtime, "Use", given + " for details",
        "Use " + given + " for details", "Use " + heard + " for details", 785, echo,
    )


@pytest.mark.parametrize("cut", ["eligible", "exact", "past", "other-id", "unnamed", "expired"])
@pytest.mark.parametrize("store", ["live", "snapshot"])
def test_a_replacement_requires_the_previous_spelling_in_the_later_floor(realtime, cut, store):
    call = realtime
    ref = call.stt._spoken_text
    reply = None if cut == "unnamed" else "task"
    call.at(120)
    initial = call.loop.time()
    ref.add("Choose +40", reply=reply)
    before = ref.held_at(moment=initial)
    call.at(230)
    ref.add("mm,", reply="other" if cut == "other-id" else reply)
    call.at(340)
    now = call.loop.time()
    ref.add(_continuation_after_amount("please check the tape", 60), reply=reply)
    floor = {"exact": initial, "past": initial + 0.001}.get(cut)
    later = ref.held_at(ref.entries_between(floor), now)
    assert later[0][0] == "please"
    saved = ref.entries_between(None) if store == "snapshot" else ()
    if saved:
        call.at(420)
        ref.add("late " * 250, reply="unrelated")
    if cut == "expired":
        for i in range(64):
            call.at(500 + i)
            ref.add("word", reply="another")
    joined = call.stt._join_continuations([(before, None, initial), (later, floor, now)], saved)
    call.finish()
    if cut in ("eligible", "exact"):
        assert len(joined) == 1
        assert ref.echo_match_returns("choose +40 mm", joined, whole=True) is not None
        assert ref.echo_match_returns("choose +40", joined, whole=True) is None
    else:
        assert joined == [before, later]


@pytest.mark.parametrize("count", [2, 63, 64, 65, 128])
@pytest.mark.parametrize("mixed", [False, True])
def test_credit_time_keeps_one_owner_only_until_a_tie_is_partly_evicted(realtime, count, mixed):
    call = realtime
    ref = call.stt._spoken_text
    call.at(100)
    for i in range(count):
        ref.add("Map.", reply="first" if mixed and not i else "read")
    entries = ref.as_of()
    expected = None if mixed or count > 64 else "read"
    owners = [ref.reply_of(item) for item in entries]
    call.at(150)
    ref.add("Check.", reply="fresh")
    fresh = ref.as_of()[-1]
    call.finish()
    assert owners and all(owner == expected for owner in owners)
    assert ref.reply_of(fresh) == "fresh"
    if count >= 64:
        assert all(ref.reply_of(item) is None for item in entries)


def test_a_backward_clock_cannot_reopen_an_expired_tie(monkeypatch):
    """Synthetic only. Production uses a monotonic clock."""
    from voice_runtime import spoken_text

    clock = SimpleNamespace(t=10.0)
    monkeypatch.setattr(spoken_text, "time", SimpleNamespace(monotonic=lambda: clock.t))
    ref = SpokenTextReference()
    ref.add("Item.", reply="first")
    first = ref.as_of()[0]
    for i in range(65):
        clock.t = 1.0 + i / 100
        ref.add("Early.", reply="other")
    clock.t = 10.0
    ref.add("Again.", reply="another")
    again = ref.as_of()[-1]
    clock.t = 11.0
    ref.add("Now.", reply="new")
    assert ref.reply_of(first) is None
    assert ref.reply_of(again) is None
    assert ref.reply_of(ref.as_of()[-1]) == "new"


@pytest.mark.parametrize("script", [
    "Press Shift + F2 now",
    "Press Shift - F2 now",
    "Use key + A12-7 today",
    "Choose slot − A७ today",
    "Press Shift + F₂ now",
    "Choose A1+ instead",
    "Release Shift + Tab now",
    "Connect +91 987 today",
    "Dial + 91 987 today",
    "Set to + 40 mm",
    "Allow 60 + today",
    "Use box no. + F2 now",
    "Apply +40 per cent",
    "Enter +2 kilowatt hours",
], ids=[
    "plus", "minus", "hyphen", "script", "subscript", "suffix", "no-digit",
    "prefix", "spaced-prefix", "unit", "qualifier", "abbreviation", "percent", "energy",
])
def test_same_keys_and_exact_echo_at_every_word_split(script, monkeypatch):
    """All partitions into credits of the same reply, including one credit."""
    from voice_runtime import spoken_text

    clock = SimpleNamespace(t=1.0)
    monkeypatch.setattr(spoken_text, "time", SimpleNamespace(monotonic=lambda: clock.t))
    tokens = script.split()
    expected = spoken_text.echo_words(script)
    for ends in product([False, True], repeat=len(tokens) - 1):
        ref = SpokenTextReference()
        start = 0
        for stop, end in enumerate((*ends, True), 1):
            if end:
                clock.t += 1
                ref.add(" ".join(tokens[start:stop]), reply="same")
                start = stop
        assert ref.words == expected, ends
        assert ref.echo_match(script, whole=True) is not None, ends


@pytest.mark.parametrize("label, sign, key", [
    ("Box no.", "+", "F2"),
    ("Box no.", "-", "A12"),
    ("Box no.", "−", "A12"),
    ("Contact no.", "+", "44 20"),
    ("Box no.", "", "F2"),
    ("Use slot", "+", "A12"),
    ("Use slot", "-", "A12"),
    ("Use slot", "+", "44 20"),
], ids=[
    "plus", "minus", "unicode-minus", "prefix", "no-sign",
    "no-abbreviation", "negative-code", "ordinary-prefix",
])
def test_a_pending_sign_cannot_flip_the_reading_of_an_abbreviation(label, sign, key):
    """The owner can decide how to handle an omitted word. Moving the
    flush alone must give the same answer either way.
    """
    body = f"{sign} {key} for details".strip()
    answer = f"{label.split(' no.')[0]} {body}"
    decisions = []
    for first, second in ((label, body), (f"{label} {sign}".strip(), key + " for details")):
        ref = SpokenTextReference()
        ref.add(first, reply="box")
        ref.add(second, reply="box")
        assert ref.echo_match(f"{label} {body}", whole=True) is not None
        decisions.append(ref.echo_match(answer, whole=True) is not None)
    assert decisions[0] == decisions[1]


# Round 27. Keep the reply, physical speech and transcript fixed while
# changing only the placement of a text flush or the writing of a sign.
@pytest.mark.parametrize("store", ["live", "snapshot"])
@pytest.mark.parametrize("edge", ["initial", "after-stop", "tied", "cut", "ambiguous"])
@pytest.mark.parametrize("end", ["cent,", "cent. Beacon"])
def test_a_replaced_opening_needs_its_own_credit_in_the_later_floor(realtime, store, edge, end):
    call = realtime
    ref = call.stt._spoken_text
    call.at(100)
    if edge == "ambiguous":
        ref.add("Map.", reply="other")
    start = call.loop.time()
    ref.add("Finish earlier. +40" if edge == "after-stop" else "+40", reply="read")
    if edge != "tied":
        call.at(180)
    ref.add("per", reply="read")
    earlier = call.loop.time()
    first = ref.held_at(moment=earlier)
    call.at(220)
    ref.add(end, reply="read")
    call.at(300)
    ref.add(_continuation_after_amount("place the lid here", 60), reply="read")
    later = call.loop.time()
    floor = start + 0.001 if edge == "cut" else start
    last = ref.held_at(ref.entries_between(floor), later)
    assert [v[0] for v in first[-2:]] == ["+40", "per"]
    assert last[0][0] == "place"
    saved = ref.entries_between(None) if store == "snapshot" else ()
    if saved:
        call.at(450)
        ref.add("later " * 250, reply="other")
        assert ref.entries_between(None, later) == ()
    joined = call.stt._join_continuations([(first, None, earlier), (last, floor, later)], saved)
    call.finish()
    if edge in ("cut", "ambiguous"):
        assert joined == [first, last]
    else:
        assert len(joined) == (2 if end.endswith("Beacon") else 1)
        assert all(e[0] != "beacon" for view in joined for e in view)
        assert ref.echo_match_returns("+40 per cent", joined, whole=True) is not None
        assert ref.echo_match_returns("-40 per cent", joined, whole=True) is None
        assert ref.echo_match_returns("+40 per", joined, whole=True) is None


@pytest.mark.parametrize("count", [2, 3, 5])
@pytest.mark.parametrize("barrier", ["none", "owner", "time", "floor", "still-present"])
def test_only_the_contiguous_retired_suffix_can_supply_a_sentence_start(count, barrier):
    """Drive completion_between directly beyond today's two-token suffix."""
    from voice_runtime.spoken_text import _HARD

    ref = SpokenTextReference()
    inf = float("inf")
    for pos in range(count):
        at = 1.0 + pos / 10
        ref._credits.append((at, "other" if pos == 0 and barrier == "owner" else "read"))
        until = 2.0
        if pos == 0:
            until = {"still-present": inf, "time": 1.8}.get(barrier, until)
        ref._words.append(("unit", at, None, pos, 0 if pos else _HARD, False, at, until))
    ref._credits.extend([(2.0, "read"), (3.0, "read")])
    ref._words.extend([
        ("plus", 2.0, None, count, _HARD, False, 2.0, inf),
        ("40", 2.0, ("digits", "40"), count + 1, 0, False, 2.0, inf),
        ("next", 2.0, None, count + 2, _HARD, False, 2.0, inf),
        ("read", 3.0, None, count + 3, 0, False, 3.0, inf),
    ])
    floor = 1.05 if barrier == "floor" else 1.0
    result = ref.completion_between(floor, count - 1, count + 3, 3.5)
    assert result == (({count, count + 1}, False) if barrier == "none" else None)


@pytest.mark.parametrize("channel, confirmation", [("browser", None)])
@pytest.mark.parametrize("first, rest, heard, echo", [
    ("Set + 40 per", "cent on the dial", None, True),
    ("Set + 40 per", "cent on the dial", "Set +40% on the dial", True),
    ("Set + 40 per", "cent on the dial", "Set plus 40 per cent on the dial", True),
    ("Set + 40 per", "cent on the dial", "Set -40% on the dial", False),
    ("Set + 40 per", "cent on the dial", "Set +41% on the dial", False),
    ("Set + 40 per", "cent on the dial", "Set + 40 per", False),
    ("Set + 40", "per cent on the dial", None, True),
    ("Set +40 per", "cent on the dial", None, True),
    ("Set - 40 per", "cent on the dial", None, True),
    ("Set + 2.5 per", "cent on the dial", None, True),
    ("Set + 2,500 per", "cent on the dial", None, True),
    ("Set + 40 kilowatt", "hours on the dial", None, True),
], ids=[
    "same", "symbols", "spoken-sign", "correction", "value", "incomplete",
    "earlier", "attached", "minus", "decimal", "grouped", "energy",
])
def test_a_split_two_word_unit_can_complete_a_spaced_positive_amount(
    channel_call, channel, confirmation, first, rest, heard, echo,
):
    partial = first + " " + rest
    test_the_amount_at_the_window_edge_keeps_its_positive_sign(
        channel_call, channel, confirmation, 0, first, rest, 49 + len(rest.split()),
        partial, heard or partial, echo,
    )


@pytest.mark.parametrize("channel, confirmation", [("browser", None)])
@pytest.mark.parametrize("first, middle, rest", [
    ("Set it to +", "40 per", "cent on the dial"),
    ("Set it to + 40", "per", "cent on the dial"),
    ("Set it to +40", "per", "cent on the dial"),
    ("Set it to +", "40", "mm on the dial"),
    ("Box no. +", "40", "mm on the dial"),
    ("Box no.", "+ 40", "mm on the dial"),
    ("Box no. +", "40", "per cent on the dial"),
    ("Box no. +", "40", "for the tape"),
    ("Box no. -", "40", "mm on the dial"),
    ("Use ref. +", "40", "mm for the tag"),
], ids=[
    "carried", "spaced", "attached", "one-word", "after-stop", "with-number",
    "both-parts-later", "prefix", "minus", "another-label",
])
def test_the_next_credit_can_finish_a_measure_after_a_carried_sign(
    channel_call, channel, confirmation, first, middle, rest,
):
    same = " ".join((first, middle, rest))
    test_the_end_of_an_amount_or_prohibition_between_two_captures(
        channel_call, channel, confirmation, 56, "one-run", first, middle, rest, same, same, True,
    )


@pytest.mark.parametrize("given, heard, echo", [
    ("“+F2”", "+F2", True),
    ("“+F2”", "“-F2”", False),
    ("“-F2”", "“+F2”", False),
    ("“+F2”", "“+F2”", True),
    ("“+F2”", "“+F3”", False),
    ("‘-A12’", "minus A12", True),
    ("«+A12»", "«-A12»", False),
    ("「+A12」", "+A12", True),
    ("【+A12】", "【-A12】", False),
    ("(+A12)", "(-A12)", False),
    ("(+ A12)", "(- A12)", False),
    ("(+ A12)", "+A12", True),
    ("‘+ F2’", "‘- F2’", False),
    ("(+ 44) 123", "(- 44) 123", False),
    ("(+44) 123", "(-44) 123", False),
    ("(+ 44) 123", "+44 123", True),
], ids=[
    "unquote", "reverse", "reverse-back", "identical", "different-code",
    "single", "angle", "corner", "brackets", "plain", "separate", "rejoin",
    "quoted-separate", "prefix", "tight-prefix", "unbracket-prefix",
])
def test_surrounding_marks_cannot_erase_an_explicit_sign(realtime, given, heard, echo):
    _flushed_sentence_return(
        realtime, "Enter", given + " for details",
        "Enter " + given + " for details", "Enter " + heard + " for details", 785, echo,
    )


@pytest.mark.parametrize("wrapper", ["({})", "“{}”"], ids=["plain", "quotes"])
@pytest.mark.parametrize("code", [
    "F2", "क२", "ट२", "ব২", "ક૨", "ਸ੨", "ந௨", "న౨", "ನ೨", "വ൨", "କ୨", "ب۲",
    "Ｆ２", "F₂", "A12-7",
], ids=["en", "hi", "mr", "bn", "gu", "pa", "ta", "te", "kn", "ml", "or", "ur", "wide", "sub", "dash"])
def test_a_quoted_code_keeps_the_sign_for_every_digit_script(code, wrapper):
    from voice_runtime.spoken_text import echo_words

    for glyph, sign, opposite in (
        ("+", "+", "-"), ("＋", "+", "-"), ("-", "-", "+"),
        ("−", "-", "+"), ("－", "-", "+"), ("‑", "-", "+"),
    ):
        item = wrapper.format(glyph + code)
        other = wrapper.format(opposite + code)
        assert echo_words(item) != echo_words(other), glyph
        assert echo_words(item) == echo_words(sign + " " + code), glyph


@pytest.mark.parametrize("first, second", [
    ("Select + 40,", "+ 20 for the tag"),
    ("Select + 40, +", "20 for the tag"),
    ("Select + 40,", "+20 for the tag"),
    ("Select 40,", "+ 20 for the tag"),
    ("Set 5,", "＋ 4 units now"),
    ("Set 5,", "× 4 units now"),
    ("Set 5, ×", "4 units now"),
    ("Set 5,", "÷ 4 units now"),
    ("Set 5", "× 4 units now"),
    ("Set 5 ×", "4 units now"),
    ("Set five,", "× 4 units now"),
], ids=[
    "two-prefixes", "before-value", "attached", "one-prefix", "wide",
    "times", "after-times", "divide", "no-pause", "after", "spelled",
])
def test_a_pause_at_the_flush_does_not_change_an_explicit_operator(realtime, first, second):
    same = first + " " + second
    _flushed_sentence_return(realtime, first, second, same, same, 785, True)


@pytest.mark.parametrize("first, rest, heard, echo", [
    ("Set 4 mm", "× 5 mm now", "Set 4 mm ÷ 5 mm now", False),
    ("Set 4mm", "× 5mm now", "Set 4mm ÷ 5mm now", False),
    ("Set 4 mm", "× 5 mm now", "Set 4 mm times 5 mm now", True),
    ("Set 4 mm", "× 5 mm now", "Set 4 mm × 5 mm now", True),
    ("Set 4 mm", "× 5 mm now", "Set 4 mm × 6 mm now", False),
    ("Set 5.5 cm", "÷ 2 cm now", "Set 5.5 cm × 2 cm now", False),
    ("Set 4", "× 5 mm now", "Set 4 ÷ 5 mm now", False),
    ("Set", "4 kg × 5 now", "Set 4 kg ÷ 5 now", False),
    ("Select", "a level ≤ 5 today", "Select a level ≥ 5 today", False),
    ("Use", "5 < 4 now", "Use 5 > 4 now", False),
    ("Use", "5 ≠ 4 now", "Use 5 = 4 now", False),
], ids=[
    "dimensions", "attached-unit", "spoken-operator", "unchanged", "different-value",
    "decimal", "bare", "inside", "threshold", "reverse-order", "equality",
])
def test_a_different_operation_on_the_same_quantity_is_a_correction(
    realtime, first, rest, heard, echo,
):
    _flushed_sentence_return(realtime, first, rest, first + " " + rest, heard, 785, echo)


@pytest.mark.parametrize("given, heard, echo", [
    ("＋４０ mm", "+40 mm", True),
    ("＋４０ kg", "+40 kg", True),
    ("＋４０ per cent", "+40%", True),
    ("＋４０mm", "+40 mm", True),
    ("＋４０％", "+40%", True),
    ("＋ ４０ per cent", "+40%", True),
    ("+ 40 ％", "+40%", True),
    ("＋４０ mm", "-40 mm", False),
    ("＋４０ mm", "+41 mm", False),
    ("＋４０ mm", "+40 m", False),
    ("+ 1,250.75 mm", "+1250.75 mm", True),
    ("+ 40, then mm", "+40, then mm", True),
], ids=[
    "mm", "mass", "two-words", "tight-mm", "tight-percent", "separate", "wide-percent",
    "opposite", "value", "unit", "grouped", "later",
])
def test_compatibility_width_cannot_turn_a_measure_into_a_phone_prefix(
    realtime, given, heard, echo,
):
    _flushed_sentence_return(
        realtime, "Set", given + " today", "Set " + given + " today", "Set " + heard + " today",
        785, echo,
    )


@pytest.mark.parametrize("given, heard, echo", [
    ("+ 1-800-555-0100", "+1-800-555-0100", True),
    ("+1-800-555-0100", "+ 1-800-555-0100", True),
    ("+ 44-20-555-0111", "+44-20-555-0111", True),
    ("+ 44-20-555-0111", "+44-20-555-0112", False),
    ("+ 44-20-555-0111", "-44-20-555-0111", False),
    ("+ 44-20-555-0111", "44-20-555-0111", False),
    ("+ 44 20", "+44 20", True),
    ("+ 44 20", "44 20", False),
], ids=["attach", "separate", "another", "correction", "opposite", "unsigned", "space", "loss"])
def test_spacing_before_a_grouped_dial_string_keeps_every_inner_separator(
    realtime, given, heard, echo,
):
    _flushed_sentence_return(
        realtime, "Dial", given + " for details", "Dial " + given + " for details",
        "Dial " + heard + " for details", 785, echo,
    )


@pytest.mark.parametrize("label", ["no.", "rs.", "ext.", "dept.", "mana.", "code."])
@pytest.mark.parametrize("item", [
    "44 20", "26", "nine", "F2", "+ F2", "- 44", "+ 44", "+44", "＋４４", "+2.5",
    "+ 40 mm", "(+44)", "+ 40 per cent",
], ids=[
    "unsigned", "single", "spoken", "code", "positive-code", "negative", "separate", "attached",
    "wide", "decimal", "measure", "parentheses", "two-word-unit",
])
def test_a_sign_cannot_change_the_label_when_the_number_crosses_a_flush(
    label, item, monkeypatch,
):
    """The label and its boundary must agree. This makes no choice about
    a clipped recognition. Check what earlier audio could hear as well.
    """
    from voice_runtime import spoken_text

    clock = SimpleNamespace(t=0.0)
    monkeypatch.setattr(spoken_text, "time", SimpleNamespace(monotonic=lambda: clock.t))
    head = f"Check {label}"
    body = f"{item} here"
    script = head + " " + body
    reference = SpokenTextReference()
    reference.add(script, reply="one")
    fixed = reference.as_of()
    expected = fixed[1][5], fixed[2][4]
    for cut in range(2, len(script.split())):
        parts = script.split()
        clock.t = 1.0
        ref = SpokenTextReference()
        ref.add(" ".join(parts[:cut]), reply="one")
        past = ref.held_at(moment=1.0)
        clock.t = 2.0
        ref.add(" ".join(parts[cut:]), reply="one")
        current = ref.as_of()
        assert [(v[0], v[3:7]) for v in ref.held_at(moment=1.0)] == [(v[0], v[3:7]) for v in past]
        assert (current[1][5], current[2][4]) == expected, cut


@pytest.mark.parametrize("script", [
    "Press Shift −F२ now",
    "Enter (+A12) exactly",
    "Enter − 2FA here",
    "Use A+12 and A12+ now",
    "Type +F2-7 today",
    "Enter 2nd or 4G here",
    "Use +user2@example.invalid today",
    "See https://demo.invalid/v2+x today",
    "Call + ९१ ०८ today",
    "Dial + 44-20-555-0111 today",
    "Select + १,२३४.५ per cent",
    "Set + 2.5 per cent now",
    "Set +40 per cent now",
    "Set + 2.5 kilowatt hours",
    "Set + 40 today then mm",
    "Write + 1.5 and plus 2",
    "Use no. + 40 kg",
    "Use ref. + 5 per cent",
    "Choose 40, + 20 today",
    "Use ४ × २ today",
    "Use ４ ÷ ２ today",
    "Use 5, × 4 today",
    "Choose M × L now",
    "Apply 60 + today",
    "Set 2. Then + 4 now",
], ids=[
    "native-digit", "delimiters", "numeric-first", "inner-and-trailing", "dash", "suffix",
    "mail", "url", "prefix", "grouped-phone", "decimal-script", "percent", "tight-percent",
    "energy", "delayed-unit", "word-and-symbol", "after-no", "after-ref", "pause-prefix",
    "product", "division", "pause-product", "letters", "trailing", "stop",
])
def test_one_reply_keeps_its_operators_at_all_word_partitions(script, monkeypatch):
    test_same_keys_and_exact_echo_at_every_word_split(script, monkeypatch)


@pytest.mark.parametrize("given, heard, echo", [
    ("Dial + 91 20", "Dial +91 20", True),
    ("Read plus 40 mm", "Read +40 mm", True),
    ("Read plus 40 mm", "Read minus 40 mm", False),
    ("Use Prism Plus 91 20", "Use Prism +91 20", False),
    ("Use 60 + 40 20", "Use 60 +40 20", False),
    ("Choose 40 now mm", "Choose 40 mm now", False),
    ("Enter +1A now", "Enter -1A now", False),
    ("Enter A+12 now", "Enter A-12 now", False),
    ("Type a+9@example.invalid", "Type a-9@example.invalid", False),
    ("Read https://demo.invalid/a2+b", "Read https://demo.invalid/a2-b", False),
], ids=[
    "dial", "spoken", "reversal", "brand", "qualifier", "late-unit",
    "digit-first", "internal", "mail", "url",
])
def test_sign_cleanup_must_preserve_the_role_and_spelling_of_the_operand(given, heard, echo):
    words = given.split()
    for cut in range(1, len(words)):
        ref = SpokenTextReference()
        ref.add(" ".join(words[:cut]), reply="same")
        ref.add(" ".join(words[cut:]), reply="same")
        assert ref.echo_match(given, whole=True) is not None
        assert (ref.echo_match(heard, whole=True) is not None) is echo, cut


# Round 28. Keep the sound, timing and partial identical. In the browser
# checks the only change is how the final writes the expression. The
# explicit reversal and changed-value controls must reach the worker.
@pytest.mark.parametrize("channel, confirmation", [("browser", None)])
@pytest.mark.parametrize("given, heard, echo", [
    ("4×5", "4 × 5", True),
    ("4 ×5", "4 × 5", True),
    ("4× 5", "4 × 5", True),
    ("(4×5)", "4×5", True),
    ("4×5", "(4×5)", True),
    ("(4×5)", "4÷5", False),
    ("(4×5)", "(4×6)", False),
    ("4mm×5mm", "4 mm × 5 mm", True),
    ("4mm×5mm", "4 mm ÷ 5 mm", False),
    ("4 mm× 5 mm", "4 mm × 5 mm", True),
    ("4 mm× 5 mm", "4 mm÷ 5 mm", False),
    ("4 mm×5 mm", "4 mm × 5 mm", True),
    ("4 mm×5 mm", "4 mm÷5 mm", False),
    ("4 mm × 5 mm", "4 mm ÷ 5 mm", False),
    ("4 mm × 5 mm", "4 mm × 5 m", False),
], ids=[
    "compact", "right", "left", "brackets", "add-brackets", "reverse", "value",
    "compact-units", "compact-reverse", "unit-left", "unit-left-reverse",
    "unit-both", "unit-both-reverse", "separate", "different-unit",
])
def test_expression_groups_keep_the_operation_next_to_a_measured_operand(
    channel_call, channel, confirmation, given, heard, echo,
):
    rest = given + " for the frame"
    test_the_amount_at_the_window_edge_keeps_its_positive_sign(
        channel_call, channel, confirmation, 0, "Use the panel", rest, 49 + len(rest.split()),
        "Use the panel " + rest, "Use the panel " + heard + " for the frame", echo,
    )


@pytest.mark.parametrize("channel, confirmation", [("browser", None)])
@pytest.mark.parametrize("given, heard, echo", [
    ("(≤ 5)", "(≥ 5)", False),
    ("(≤ 5)", "≤ 5", True),
    ("(≤5)", "≤5", True),
    ("(≤5)", "(≥5)", False),
    ("“< 5”", "“> 5”", False),
    ("(＝ 5)", "(≠ 5)", False),
    ("< 5", "> 5", False),
    ("≤ 5", "≤ 6", False),
    ("≤ 5", "≤5", True),
    ("≤ -5", "≥ -5", False),
    ("≤ minus five", "≥ minus five", False),
    ("≤ negative five", "≥ negative five", False),
    ("≤ twenty-six", "≥ twenty-six", False),
    ("≤ twenty six", "≥ twenty six", False),
    ("≤ ₹ 300", "≥ ₹ 300", False),
    ("≤ ₹300", "≥ ₹300", False),
    ("≤- 5", "≤ 5", False),
    ("≤- 5", "≤ -5", True),
    ("≤ - 5", "≤ 5", False),
    ("≤ - 5", "≤ -5", True),
    ("≤-5", "≤ 5", False),
    ("≤-5", "≤ -5", True),
    ("≤ ５％", "≤ 5%", True),
    ("≤５％", "≤ 5%", True),
    ("≤５％", "≥ 5%", False),
    ("＜＋４０％", "< +40%", True),
    ("＜＋４０％", "< -40%", False),
], ids=[
    "group-reverse", "group", "tight-group", "tight-reverse", "quotes", "equal",
    "bare", "quantity", "compact", "written-sign", "spoken-sign", "synonym",
    "compound", "two-words", "currency", "attached-currency",
    "minus-on-comparison", "space-after-minus", "separate-minus", "all-spaced",
    "tight-minus", "tight-equivalent", "wide-separated", "wide-percent",
    "wide-reverse", "wide-signed", "wide-sign-change",
])
def test_the_threshold_and_the_sign_of_its_value_survive_grouping(
    channel_call, channel, confirmation, given, heard, echo,
):
    rest = given + " today"
    test_the_amount_at_the_window_edge_keeps_its_positive_sign(
        channel_call, channel, confirmation, 0, "Set the limit", rest, 49 + len(rest.split()),
        "Set the limit " + rest, "Set the limit " + heard + " today", echo,
    )


@pytest.mark.parametrize("given, heard, echo", [
    ("+ 01-000-002", "+01-000-002", True),
    ("+ 01‐000‐002", "+01-000-002", True),
    ("+ 01‑000‑002", "+01-000-002", True),
    ("+01‑000‑002", "+ 01‑000‑002", True),
    ("+ 01–000–002", "+01-000-002", True),
    ("＋ ０１－０００－００２", "+01-000-002", True),
    ("+ 01.000.002", "+01.000.002", True),
    ("+ 01‑000‑002", "+01-000-003", False),
    ("+ 01‑000‑002", "+1-000-002", False),
    ("+ 01‑000‑002", "01-000-002", False),
    ("+ 01‑000‑002", "+01.000.002", False),
    ("+(91) 000 123", "+ (91) 000 123", True),
    ("+(91) 000 123", "-(91) 000 123", False),
    ("(+91) 000 123", "(-91) 000 123", False),
    ("+(91) 000 123", "+(91) 000 124", False),
], ids=[
    "hyphen", "unicode", "nonbreaking", "detach", "en-dash", "fullwidth", "dots",
    "changed-tail", "leading-zero", "unsigned", "changed-separator",
    "outer-space", "outer-reversal", "inner-reversal", "different",
])
def test_the_written_prefix_has_the_same_role_before_and_after_dash_folding(
    realtime, given, heard, echo,
):
    _flushed_sentence_return(
        realtime, "Dial", given + " now", "Dial " + given + " now",
        "Dial " + heard + " now", 785, echo,
    )


@pytest.mark.parametrize("script", [
    "Set + 40 per cent now", "Check no. + 42 here", "Check no. − 5",
    "Check no. 26 here", "Check ref. (+ F2)", "No. 42 per cent here",
    "Use 40 kilowatt hours today", "Use 40, kilowatt hours today",
    "Use 40 per, cent today", "Use 40 per cent. M next",
    "Use 40 । mm here", "Use 40，mm here", "Set 4, × 2 here",
    "Set 4 ＭＭ × 2 here", "Dial + ０１－００１－０２",
    "Set ＋４０ per cent here", "Press “+ Ｆ２．” today",
    "Check + F2.", "Press - Tab now", "Try M × L",
    "2 . + 4 per cent", "Check no. . 26 here", "Use 40 % . M here",
    "Use 3.5×4 mm today", "Use 3,×4 mm today",
    "Use 3.×4 mm today", "Use 5․×4 per cent today",
    "Mark not \u0950 remove the cap", "Mark not \u0933 remove the cap",
], ids=[
    "measure", "label", "negative", "ordinal", "code", "after-label",
    "energy", "pause", "inside-pair", "terminal", "danda", "wide-comma",
    "pause-product", "wide-product", "phone", "fullwidth", "full-stop",
    "code-end", "no-digit", "letters", "separate-period", "two-periods",
    "percent", "decimal", "comma", "internal-stop", "compatibility-stop",
    "empty-key", "empty-letter",
])
def test_an_open_end_preserves_the_reading_and_the_edge_at_every_partition(script, monkeypatch):
    from voice_runtime import spoken_text

    clock = SimpleNamespace(t=1.0)
    monkeypatch.setattr(spoken_text, "time", SimpleNamespace(monotonic=lambda: clock.t))

    def reading(ref):
        return [(v[0], v[2], v[4], v[5]) for v in ref.as_of()]

    whole = SpokenTextReference()
    whole.add(script, reply="piece")
    tokens = script.split()
    for breaks in product([False, True], repeat=len(tokens) - 1):
        ref = SpokenTextReference()
        start = 0
        for end, cut in enumerate((*breaks, True), 1):
            if cut:
                earlier = [v[:7] for v in ref.held_at()]
                clock.t += 1
                ref.add(" ".join(tokens[start:end]), reply="piece")
                assert [v[:7] for v in ref.held_at(moment=clock.t - 0.5)] == earlier
                start = end
        serials = [v[3] for v in ref.as_of()]
        assert serials == sorted(set(serials))
        assert reading(ref) == reading(whole), breaks


@pytest.mark.parametrize("first, rest", [
    ("Use 5․×4", "mm now"),
    ("Use 5․×4 mm", "now"),
    ("Use 5,×4", "mm now"),
    ("Use 5.0×4", "mm now"),
], ids=["at-stop", "after-unit", "comma", "decimal"])
def test_a_flush_after_an_expression_does_not_lose_its_right_operand(realtime, first, rest):
    # U+2024 folds to a period inside the first token. The router actually
    # sends both operands together, unlike an ASCII sentence stop.
    sentence = first + " " + rest
    _flushed_sentence_return(realtime, first, rest, sentence, sentence, 785, True)


@pytest.mark.parametrize("gap", ["", "   ", ",", "…", ".", "!", "—", "×", "≤", "＋", ":", "per"])
@pytest.mark.parametrize("other", [False, True])
def test_a_gap_credit_only_continues_the_owning_reply(gap, other, monkeypatch):
    from voice_runtime import spoken_text

    clock = SimpleNamespace(t=1.0)
    monkeypatch.setattr(spoken_text, "time", SimpleNamespace(monotonic=lambda: clock.t))
    ref = SpokenTextReference()
    ref.add("Move to +40", reply="item")
    old = ref.held_at()
    clock.t = 2.0
    ref.add(gap, reply="else" if other else "item")
    clock.t = 3.0
    ref.add("cent here" if gap == "per" else "mm here", reply="item")
    assert [e[:7] for e in ref.held_at(moment=1.5)] == [e[:7] for e in old]
    if other:
        assert ref.words[2] == "+40"
        assert ref.as_of()[-2][4] == spoken_text._HARD
    else:
        whole = SpokenTextReference()
        whole.add("Move to +40 " + gap + (" cent here" if gap == "per" else " mm here"))
        assert [(e[0], e[2], e[4:6]) for e in ref.as_of()] == [
            (e[0], e[2], e[4:6]) for e in whole.as_of()
        ]


@pytest.mark.parametrize("count", [63, 64, 65, 96])
@pytest.mark.parametrize("separator", ["", "close", "close.", "5."])
def test_the_open_word_limit_applies_to_the_suffix_of_this_reply(count, separator):
    ref = SpokenTextReference(window_words=400)
    text = " ".join(["6,"] * (count - 3) + [separator, "+", "40", "per"])
    ref.add(text, reply="list")
    early = ref.as_of()
    ref.add("cent here", reply="list")
    if separator or count <= 64:
        whole = SpokenTextReference(window_words=400)
        whole.add(text + " cent here")
        assert ref.words == whole.words
        assert ref.words[-4:] == ["plus", "40", "percent", "here"]
    else:
        # The documented fallback reads the next credit independently.
        assert ref.as_of()[:-2] == early
        assert ref.words[-4:] == ["+40", "per", "cent", "here"]


@pytest.mark.parametrize("count", [37, 38, 39, 40, 41, 64])
def test_store_expiry_does_not_rewrite_the_remaining_copy_of_repeated_words(count):
    ref = SpokenTextReference(window_words=10)
    ref.add(" ".join(["5"] * count + ["+40", "per"]), reply="numbers")
    held = ref.entries_between(None)
    ref.add("cent today", reply="numbers")
    if count + 2 > 40:
        assert ref.words[-4:] == ["+40", "per", "cent", "today"]
        assert ref.entries_between(None)[:-2] == held[2:]
    else:
        assert ref.words[-4:] == ["plus", "40", "percent", "today"]


@pytest.mark.parametrize("evict", [False, True])
@pytest.mark.parametrize("sign", ["+40", "+"])
@pytest.mark.parametrize("first_gap", [False, True])
@pytest.mark.parametrize("end", ["cent", "cent. Next"])
def test_finishing_the_open_measure_keeps_the_earlier_noun_and_its_time(
    realtime, evict, sign, first_gap, end,
):
    """Observe the versions on both sides of a join, including after the
    adapter would have to use the closed speech's snapshot.
    """
    call = realtime
    ref = call.stt._spoken_text
    call.at(200)
    ref.add("Raise the dial " + sign, reply="meter")
    first = ref.held_at()
    call.at(250)
    ref.add("per" if sign == "+40" else "40 per", reply="meter")
    middle = call.loop.time()
    unfinished = ref.held_at()
    call.at(300)
    ref.add(end, reply="meter")
    read_at = call.loop.time()
    finished = ref.held_at()
    call.at(350)
    ref.add(_continuation_after_amount("place the lid here", 60), reply="meter")
    later = call.loop.time()
    last = ref.held_at()
    pool = ref.entries_between(None)
    if evict:
        call.at(400)
        ref.add("later " * 250, reply="other")
    saved = pool if evict else ()
    early = (first, None, first[0][1]) if first_gap else (unfinished, None, middle)
    joined = call.stt._join_continuations([early, (last, None, later)], saved)
    call.finish()
    if evict:
        assert not ref.entries_between(None, later)
    assert [e[0] for e in unfinished[-2:]] == ["+40", "per"]
    assert [e[0] for e in finished[3:6]] == ["plus", "40", "percent"]
    assert [e[0] for e in last[:2]] == ["place", "the"]
    (dial,) = [e for e in pool if e[0] == "dial"]
    assert dial == first[2] == unfinished[2] == finished[2]
    assert [e[:7] for e in ref.held_at(pool, middle)] == [e[:7] for e in unfinished]
    retired = [e for e in pool if e[0] in ("+40", "per")]
    assert len(retired) == 2 and all(e[7] == read_at for e in retired)
    assert all(e[6] == read_at and e[3] > retired[-1][3] for e in finished[3:6])
    assert [e for e in ref.merged(finished, first, unfinished) if e[0] == "dial"] == [dial]
    assert ref.replaced_between(None, dial[3], finished[3][3], saved)
    after = (first if first_gap else unfinished)[-1][3]
    assert not ref.replaced_between(None, after, last[0][3], saved)
    assert ref.completion_between(None, after, last[0][3], later, saved) == (
        {e[3] for e in finished[3:6]}, end == "cent",
    )
    assert len(joined) == (1 if end == "cent" else 2)
    assert joined[0][:6] == finished[:6]
    assert ref.echo_match_returns("raise the dial +40%", joined, whole=True) is not None
    assert ref.echo_match_returns("raise the dial -40%", joined, whole=True) is None


@pytest.mark.parametrize("evict", [False, True])
@pytest.mark.parametrize("credit", ["26", "F2", "+44", "− 5", "＋４０ ｍｍ"])
def test_old_audio_retains_the_label_reading_even_when_a_sign_starts_the_next_text(
    realtime, evict, credit,
):
    call = realtime
    ref = call.stt._spoken_text
    call.at(100)
    ref.add("See no.", reply="slot")
    moment = call.loop.time()
    early = ref.held_at()
    call.at(210)
    ref.add(credit, reply="slot")
    late = call.loop.time()
    current = ref.held_at()
    pool = ref.entries_between(None)
    if evict:
        call.at(240)
        ref.add("later " * 250, reply="other")
    call.finish()
    if evict:
        assert not ref.entries_between(None, late)
    old = ref.held_at(pool, moment)
    assert [e[:7] for e in old] == [e[:7] for e in early]
    assert old[1][5] and current[1][3] == old[1][3]
    assert ref.held_at(pool, late) == current
    labels = [e for e in ref.merged(current, old, early) if e[0] == "no"]
    if credit in ("26", "F2"):
        assert len(labels) == 2
        assert old[1][7] == current[1][6] == late
        assert not current[1][5] and current[2][4] == 0
    else:
        assert labels == [early[1]] and current[1] == early[1]
        assert current[2][4] == 2


@pytest.mark.parametrize("code", [
    "F2", "एफ२", "क३", "બ૪", "গ৫", "ਪ੬", "க௭", "గ౮", "ಕ೯", "ക൧", "କ୨", "ق۳", "Ｆ２",
], ids=["latin", "hi", "mr", "gu", "bn", "pa", "ta", "te", "kn", "ml", "or", "ur", "wide"])
def test_a_signed_code_with_unicode_opening_punctuation_keeps_its_sign(code):
    from voice_runtime import spoken_text

    for left, right in (
        ("", ""), ("(", ")"), ("（", "）"), ("「", "」"), ("“", "”"), ("‘", "’"),
        ("«", "»"), ("‹", "›"), ("【", "】"), ("〔", "〕"), ("﴾", "﴿"),
    ):
        for sign in ("+", "＋", "-", "－", "−", "‐", "‑"):
            expected = spoken_text.echo_words(("plus " if sign in ("+", "＋") else "minus ") + code)
            for gap in ("", " "):
                written = left + sign + gap + code + right
                assert spoken_text.echo_words(written) == expected, written


@pytest.mark.parametrize("given, heard, echo", [
    ("“+ F2”", "“- F2”", False),
    ("“+ F2”", "+F2", True),
    ("❝+ F2❞", "❝- F2❞", False),
    ("❝+ F2❞", "+F2", True),
    ("❝+ F2❞", "❝+ F3❞", False),
], ids=["punctuation", "unquote", "ornament", "strip-ornament", "value"])
def test_quotes_on_a_separate_sign_keep_the_code_distinct(realtime, given, heard, echo):
    _flushed_sentence_return(
        realtime, "Try", given + " now", "Try " + given + " now", "Try " + heard + " now", 785, echo,
    )


@pytest.mark.parametrize("channel, confirmation", [("browser", None)])
@pytest.mark.parametrize("formula, spoken, echo", [
    ("4×5", "4 times 5", True),
    ("(4×5)", "4 times 5", True),
    ("(4×5)", "4 times 6", False),
    ("4 mm × 5 mm", "4 millimetres times 5 millimetres", True),
    ("4 mm× 5 mm", "4 millimetres times 5 millimetres", True),
    ("4 mm× 5 mm", "4 millimetres divided 5 millimetres", False),
], ids=["compact", "brackets", "value", "units", "unit-left", "operator"])
def test_spoken_operation_needs_no_symbols_from_the_recognizer(
    channel_call, channel, confirmation, formula, spoken, echo,
):
    """Return the same words in P and F. Only the script carries symbols."""
    rest = formula + " for the frame"
    same = "Size the board " + spoken + " for the frame"
    test_the_amount_at_the_window_edge_keeps_its_positive_sign(
        channel_call, channel, confirmation, 0, "Size the board", rest,
        49 + len(rest.split()), same, same, echo,
    )


@pytest.mark.parametrize("channel, confirmation", [("browser", None)])
@pytest.mark.parametrize("given, heard, echo", [
    ("≤ ₹ 300", "≤₹ 300", True),
    ("≤₹ 300", "≤ ₹ 300", True),
    ("≤ $ 300", "≤$ 300", True),
    ("≤ minus five", "≤minus five", True),
    ("≤negative five", "≤ negative five", True),
    ("≤ ₹ 300", "≥ ₹ 300", False),
    ("≤ ₹ 300", "≤ ₹ 301", False),
    ("≤ minus five", "≥ minus five", False),
    ("≤minus five", "≥minus five", False),
    ("4 mm×- 5 mm", "4 mm÷- 5 mm", False),
    ("4 mm×-5 mm", "4 mm÷-5 mm", False),
], ids=["rupee", "rupee-back", "dollar", "minus", "negative", "reverse",
        "value", "word-reverse", "joined-reverse", "unit-sign", "unit-tight"])
def test_round29_operator_spacing(channel_call, channel, confirmation, given, heard, echo):
    test_the_threshold_and_the_sign_of_its_value_survive_grouping(
        channel_call, channel, confirmation, given, heard, echo,
    )
