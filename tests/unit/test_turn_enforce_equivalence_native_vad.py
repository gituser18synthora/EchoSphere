"""Step 6c. The call builder cannot select native Sarvam VAD.

test_sarvam_native_vad_admission.py owns the Step 1b fallback event and
processor assertions. Here the reach matrix uses that real builder. The
socket tests below it construct just the native service, never a native call.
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
from pipecat.turns.user_turn_strategies import ExternalUserTurnStrategies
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
SITE = 'voice_runtime/pipeline.py:1123 in build_voice_pipeline sets realtime_endpointing_effective = "manual"'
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
START = (frames.ProposedUserStartedSpeakingFrame,) * 2
STOP = (frames.ProposedUserStoppedSpeakingFrame,) * 2
UNKNOWN = ("ask_kind", "presented_readback", "short_word_class", "veto_evidence")


REPAIR_WITNESSES = {
    "quiet_cadence": "Forward quiet samples on the same clock as nonzero PCM so provider time includes pauses.",
    "playback_audio": "Feed native VAD during playback and its tail without waiting for local VAD.",
    "caller_onset": "Preserve the first sample of overlap instead of truncating and bursting a guarded prefix.",
    "provider_boundaries": "Consume one proposal per provider edge as evidence and never interrupt on it alone.",
    "local_dependency": "Use provider speech for partials, finals and the mid-utterance flag independently of Silero.",
    "echo_or_repeat": "Keep a genuine caller repeat during overlap without treating a word match as proof of echo.",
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
async def test_native_unreachable(monkeypatch, model, transport, smart, policy):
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
            assert service.endpointing != "vad" and admission.turn_mode != MODE, (SITE, requested)
            assert admission.turn_mode == manual.MODE, SITE
            assert admission.process["realtime_endpointing_effective"] == service.endpointing, SITE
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
        # Explicit counterexample input only. The native SDK emits proposals,
        # never these local frames.
        cls = manual.SPEECH if speaking else manual.PAUSE
        self.run(self.stt.queue_frame(cls(timestamp=self.loop.wall())))

    def provider(self, speaking):
        event = "vad.speech_start" if speaking else "vad.speech_end"
        self.socket.inbox.put_nowait({"event": event})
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
                assert isinstance(metadata.user_turn_strategies, ExternalUserTurnStrategies)
                assert metadata.user_turn_strategies.enable_interruptions
            adapter.audit.output.clear()
            yield adapter
            assert not adapter.stt._pending_finals
            adapter.finish()
            assert not adapter.audit.cuts and not adapter.audit.stops
            assert not adapter.records("legacy_accept") and not adapter.records("end_of_thought")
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
    assert sent_at == [150, 300]
    assert native.socket.chunks == [b"".join(blocks[:5]), quiet * 5]
    assert native.stt._audio_position_bytes == 3200
    assert native.stt._guard_stats["silence_skipped_ms"] == 100
    # Silent input triggers a keepalive only after eight seconds since
    # the last send. It never advances the SDK audio position.
    for at, pings in ((8299, 0), (8301, 1), (16300, 1), (16302, 2)):
        native.at(at)
        native.audio(bytes(320))
        assert native.socket.events == ["audio_input"] * 2 + ["ping"] * pings
    assert native.stt._audio_position_bytes == 3200
    assert native.output == [manual.PCM] * 24
    assert not native.provider_edges


def test_playback_audio(native):
    # The same 50 ms units flow in quiet playback gaps, but a reply and
    # its echo tail defer the next two units until fresh nonzero audio.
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
    assert native.socket.events == ["audio_input"] * 4
    assert native.socket.chunks == [before, during, tail, after]
    assert native.output == [manual.PCM, manual.BOT, manual.PCM, manual.QUIET, manual.PCM, manual.PCM]
    assert not native.records("interrupt_decision")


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
        native.audio(block)
        if not local_start or i < 7:
            assert not native.socket.sent
    assert native.stt._provider_speech_active
    assert native.stt._vad_open is local_start
    assert b"".join(native.socket.chunks) == (b"".join(blocks) if local_start else b"")
    assert native.stt._pre_vad_ring == (b"" if local_start else b"".join(blocks[5:]))
    native.at(610)
    native.provider(False)
    if local_start:
        native.vad(False)
    native.at(650)
    native.bot(False)
    assert native.socket.events == ["audio_input"] * (10 if local_start else 0)
    native.at(1260)
    fresh = bytes([26]) * 1600
    native.audio(fresh)
    assert native.socket.events == ["audio_input"] * (11 if local_start else 9)
    retained = blocks if local_start else blocks[5:]
    assert b"".join(native.socket.chunks) == b"".join(retained) + fresh
    assert not native.stt._pre_vad_ring
    assert native.provider_edges == [("speech_open", 1, 180 * MS), ("speech_close", 1, 610 * MS)]


def test_provider_boundaries(native):
    native.at(120)
    native.audio(bytes([1]) * 1600)
    native.at(150)
    native.bot()
    # No optional metadata or text. Duplicate edges must not make new spans.
    native.at(190)
    native.provider(True)
    native.at(215)
    native.provider(True)
    assert native.stt._provider_speech_active and not native.stt._vad_open
    native.at(300)
    native.provider(False)
    native.at(330)
    native.provider(False)
    assert not native.stt._provider_speech_active and not native.stt._pending_finals
    native.at(390)
    native.bot(False)
    assert native.output == [manual.PCM, manual.BOT, *START, *STOP, manual.QUIET]
    assert native.socket.events == ["audio_input"]  # no client endpoint commands
    assert [e["kind"] for e in native.pipeline.recorder.events] == ["stt_realtime_session"]
    assert native.provider_edges == [("speech_open", 1, 190 * MS), ("speech_close", 1, 300 * MS)]
    for i, kind in ((2, "speech_open"), (4, "speech_close")):
        first, sibling = native.audit.output[i:i + 2]
        assert first.broadcast_sibling_id == sibling.id and sibling.broadcast_sibling_id == first.id
        record, = native.records(kind)
        assert record["frame_id"] in (first.id, sibling.id)
    decision, = native.records("interrupt_decision")
    assert (decision["episode_source"], decision["episode"], decision["timestamp"]) == ("provider", 1, 390 * MS)
    assert (decision["candidate"], decision["outcome"], decision["unknown"]) == ("none", "agree_continue", UNKNOWN)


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
        native.provider(False)
    native.at(450)
    assert not native.stt._pending_finals
    native.receive("stop")
    if final_first:
        native.at(500)
        native.provider(False)
    if local_span == "open":
        native.at(565)
        native.vad(False)
    native.at(600)
    native.bot(False)

    # A provider end never creates a pending final. Even the mid-utterance
    # flag on a surviving final follows local VAD, including after that end.
    expected = [manual.PCM, manual.BOT]
    if local_span != "none":
        expected.append(manual.SPEECH)
    expected.extend(START)
    if local_span != "none":
        expected.append(("partial", "stop"))
    if local_span == "closed":
        expected.append(manual.PAUSE)
    if not final_first:
        expected.extend(STOP)
    if local_span == "open":
        expected.append(manual.final("stop", mid=True))
    if final_first:
        expected.extend(STOP)
    if local_span == "open":
        expected.append(manual.PAUSE)
    assert native.output == [*expected, manual.QUIET]
    assert native.socket.events == ["audio_input"]
    assert native.provider_edges == [
        ("speech_open", 1, 200 * MS), ("speech_close", 1, (500 if final_first else 370) * MS),
    ]
    assert native.stt._guard_stats["partials_dropped"] == int(local_span == "none")
    assert native.stt._guard_stats["finals_dropped"] == int(local_span != "open")
    assert len(native.records("interim")) == int(local_span != "none")
    if local_span == "open":
        assert not native.drops
        row, = native.records("final")
        assert (row["episode_source"], row["episode"], row["timestamp"]) == ("provider", 1, 450 * MS)
        frame, = (f for f in native.audit.output if type(f) is frames.TranscriptionFrame)
        assert frame.result["speech_end_audio_position_s"] == (None if final_first else 0.05)
    else:
        assert native.drops == [("no_vad_speech", True, False)]
        assert not native.records("final")
    if local_span == "none":
        decision, = native.records("interrupt_decision")
        assert (decision["episode_source"], decision["episode"]) == ("provider", 1)
        assert (decision["candidate"], decision["outcome"], decision["unknown"]) == ("none", "agree_continue", UNKNOWN)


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
    native.receive(manual.BOT_WORDS)
    native.at(340)
    native.provider(False)
    if local_start:
        native.at(355)
        native.vad(False)
    native.at(400)
    native.bot(False)
    assert b"".join(native.socket.chunks) == (audio if local_start else b"")
    assert native.output == [
        manual.BOT, *([manual.SPEECH] if local_start else []), manual.PCM,
        *START, *STOP, *([manual.PAUSE] if local_start else []), manual.QUIET,
    ]
    assert native.drops == [(reason, True, local_start)]
    assert not native.records("final")


@pytest.mark.parametrize("local_on_second", [False, True], ids=["provider_only", "local_control"])
def test_owed_across_utterances(native, local_on_second):
    native.at(150)
    native.audio(bytes([1]) * 1600)
    native.at(170)
    native.provider(True)
    native.at(250)
    native.provider(False)
    assert not native.stt._pending_finals
    if local_on_second:
        native.at(300)
        native.vad(True)
    native.at(320)
    native.audio(bytes([2]) * 1600)
    native.at(330)
    native.provider(True)
    native.at(350)
    native.receive("amber tray")  # delayed answer to provider end 1
    native.at(460)
    native.provider(False)
    assert not native.stt._pending_finals
    native.at(480)
    native.receive("copper box")
    assert native.provider_edges == [
        ("speech_open", 1, 170 * MS), ("speech_close", 1, 250 * MS),
        ("speech_open", 2, 330 * MS), ("speech_close", 2, 460 * MS),
    ]
    first = [manual.PCM, *START, *STOP]
    if local_on_second:
        native.at(510)
        native.vad(False)
        assert native.output == [
            *first, manual.SPEECH, manual.PCM, *START, manual.final("amber tray", mid=True),
            *STOP, manual.final("copper box", mid=True), manual.PAUSE,
        ]
        assert not native.drops
        assert [(r["episode_source"], r["episode"]) for r in native.records("final")] == [("provider", 2)] * 2
    else:
        assert native.output == [*first, manual.PCM, *START, *STOP]
        assert native.drops == [("no_vad_speech", True, False)] * 2
        assert not native.records("final")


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
    assert not native.stt._pending_finals
    native.at(320)
    old = native.reconnect()
    assert native.stt._request_id == "socket-2" and native.stt._vad_open is local_open
    assert native.stt._speech_end_audio_position_s == 0.05
    assert not native.stt._pending_finals
    native.at(400)
    native.audio(bytes([2]) * 1600)
    native.at(420)
    native.provider(True)
    assert native.stt._speech_end_audio_position_s is None
    native.at(470)
    # Deliberately dispatch the old bound callback after the swap. The SDK
    # normally awaits each handler serially. This is a fencing test only.
    native.run(old.callback(old.message("amber tray")))
    native.at(510)
    native.provider(False)
    native.at(550)
    native.receive("copper box")
    assert old.events == native.socket.events == ["audio_input"]
    assert native.provider_edges == [
        ("speech_open", 1, 150 * MS), ("speech_close", 1, 280 * MS),
        ("speech_open", 2, 420 * MS), ("speech_close", 2, 510 * MS),
    ]
    if local_open:
        native.at(600)
        native.vad(False)
        assert native.output == [
            manual.PCM, *START, manual.SPEECH, *STOP, manual.PCM, *START,
            manual.final("amber tray", mid=True, request="socket-1"), *STOP,
            manual.final("copper box", mid=True, request="socket-2"), manual.PAUSE,
        ]
        assert not native.drops
        assert [(r["episode_source"], r["episode"]) for r in native.records("final")] == [("provider", 2)] * 2
    else:
        assert native.output == [manual.PCM, *START, *STOP, manual.PCM, *START, *STOP]
        assert native.drops == [("no_vad_speech", True, False)] * 2
        assert not native.records("final")


def test_reconnect_state(native):
    # Leave distinct bytes in the SDK's partial chunk, the echo ring and
    # the adapter's queue for audio received while disconnected.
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
    assert service._provider_speech_active and service._speech_end_audio_position_s is None
    assert service._audio_position_bytes == 1600 and service._audio_buffer == before[1600:]
    assert service._pre_vad_ring == guarded and service._held_audio == disconnected

    native.at(380)
    old = native.reconnect()
    assert [r["request_id"] for r in native.events("stt_realtime_session")] == ["socket-1", "socket-2"]
    assert service._request_id == "socket-2" and not service._provider_speech_active
    assert service._audio_position_bytes == 0 and service._speech_end_audio_position_s == 0.05
    assert not service._pre_vad_ring and not service._pending_finals
    assert service._audio_buffer == before[1600:] and service._held_audio == disconnected
    assert service._bot_speaking and service._guard_stats["partials_dropped"] == 1
    assert service._spoken_text.is_echo(manual.BOT_WORDS)
    # Reconnect itself finishes an open provider span without a server stop.
    assert native.provider_edges == [("speech_open", 1, 150 * MS), ("speech_close", 1, 380 * MS)]
    assert old.chunks == [before[:1600]] and native.socket.events == []
    native.at(400)
    native.bot(False)
    native.at(1020)
    native.audio(fresh)
    assert native.socket.chunks == [before[1600:] + disconnected + fresh]
    assert service._audio_position_bytes == 1600 and not service._audio_buffer and not service._held_audio
    buffered, = native.events("stt_audio_buffered_before_connect")
    assert (buffered["buffered_ms"], buffered["dropped_ms"]) == (20, 0)
    assert native.output == [
        manual.PCM, *START, manual.BOT, manual.PCM, manual.PCM, *STOP, manual.QUIET, manual.PCM,
    ]


# Rule S in isolation. These are hypothetical observations, not frames the
# native service succeeded in supplying. Script drives the real pure ledger.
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


@pytest.mark.parametrize("provider,local_vad", [(True, False), (True, True), (False, False)])
def test_hypothetical_answer_join(provider, local_vad):
    script = Script(MODE)
    script.push("generation_open", 50 * MS)
    if provider:
        script.push("provider_start", 100 * MS)
    if local_vad:
        script.push("vad_start", 200 * MS)
    if provider:
        script.push("provider_stop", 300 * MS)
    # The physical provider end wins even over an open local span.
    final = script.words("final", 450 * MS, "yes", "answer", ask_kind="yes_no")
    decision, = script.end(500 * MS)
    for record in (final, decision):
        assert (record["episode_source"], record["episode"]) == (
            ("provider", 1) if provider else ("unknown", "unknown")
        )
    assert ("episode" in decision["unknown"]) == (not provider)
    assert decision["candidate"] == ("accept" if provider else "none")
    assert decision["outcome"] == ("v2_only_accept" if provider else "agree_continue")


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
    # Only a controller could supply the logical edges. If it did, the
    # physical endpoint would still require an actual provider stop.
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
    if not provider_end:
        unknown.update(timing)
    assert end["unknown"] == tuple(sorted(unknown))
    assert tuple(end[k] for k in timing) == ((200, 200, "same") if provider_end else ("unknown",) * 3)
