"""Step 6e. Synthetic PCM at the segmented STT input, real worker and shadow ledger."""

import asyncio
import time
from contextlib import contextmanager
from hashlib import sha256
from types import SimpleNamespace

import pytest
from pipecat.frames import frames
from pipecat.pipeline.pipeline import Pipeline
from pipecat.processors.audio.vad_processor import VADProcessor
from pipecat.turns.user_turn_processor import UserTurnProcessor

from backend.seeds.provider_catalog_seed import PROVIDER_MODELS
from shared.config import get_settings
from shared.providers import factory
from shared.providers.base import ProviderError, STTResult
from shared.providers.stt.assemblyai import AssemblyAISTT
from shared.providers.stt.mock import MockSTT
from shared.providers.stt.whisper import WhisperSTT
from tests.golden.assembly.clock import VirtualLoop
from tests.unit import test_turn_enforce_equivalence as local
from tests.unit import test_turn_enforce_equivalence_realtime_manual as manual
from tests.unit.test_turn_decisions import Script
from tests.unit.test_turn_enforce_equivalence_flux import TERMINAL
from tests.unit.test_turn_enforce_equivalence_native_vad import UNKNOWN
from tests.unit.test_turn_enforce_equivalence_realtime_manual import (
    BOT, CUT, METRICS, PAUSE, PCM, QUIET, RATE, SPEECH, TURN_END,
)
from voice_runtime import pipeline, turn_decisions as rules
from voice_runtime.barge_in import WordConfirmedBargeInStrategy
from voice_runtime.services import EchoSTTService
from voice_runtime.smart_turn import EndpointReportingSmartTurnStrategy
from voice_runtime.turn_shadow import ShadowTurnObserver
from voice_runtime.turn_stop import FinalBoundedTurnStopStrategy
from voice_runtime.vad_confidence import ConfidenceTrackingSileroVADAnalyzer


offline = manual.offline  # autouse socket and persistence guards
MS = local.MS
MODE = "segmented"
# The factory also accepts two names outside the seeded model catalog.
PROVIDERS = {
    "mock": ("mock", MockSTT),
    "openai": ("whisper-1", WhisperSTT),
    "whisper": ("whisper-1", WhisperSTT),
    "assemblyai": ("test-batch", AssemblyAISTT),
}


# Three actual candidate-only cuts. Also keep the shared misattributions
# visible even when both readers reach the same decision.
KNOWN_DIFFERENCES = {
    "slow_during_next_speech": "A delayed stop borrows the next open VAD span.",
    "queued_behind_slow": "Two batches finish on the same newer, already closed span.",
    "outside_lookback": "The batch loses its episode and waits for the reply to finish.",
    "obsolete_cut": "Old multiword speech cuts a replacement with no overlapping VAD.",
    "obsolete_candidate": "Shadow takes an old stop as a request during new speech and playback.",
    "after_dispatch_cut": "The next reply is interrupted again by the outstanding second batch.",
    "after_dispatch_drop": "Beyond lookback the late correction is lost altogether.",
    "tv_stop": "Both readers accept the television's stop over a reply.",
    "overlap_stop": "Only shadow accepts the real caller's stop after playback starts mid-segment.",
    "overlap_tv": "Only shadow accepts the same stop from a television.",
}


def test_known_difference_names():
    assert set(KNOWN_DIFFERENCES) == {
        "slow_during_next_speech", "queued_behind_slow", "outside_lookback", "obsolete_cut",
        "obsolete_candidate", "after_dispatch_cut", "after_dispatch_drop", "tv_stop",
        "overlap_stop", "overlap_tv",
    }


def test_segmented_coverage():
    excluded = {"sarvam", "deepgram"}
    catalog = {p for p, kind, *_ in PROVIDER_MODELS if kind == "stt"} - excluded
    registered = {p for kind, p in factory._REGISTRY if kind == "stt"} - excluded
    assert catalog == {"mock", "openai"}
    assert registered == set(PROVIDERS)
    local.test_no_runtime_import_of_enforce()


def configure(patch, policy, smart=False):
    settings = get_settings().model_copy(update={
        "turn_policy": policy, "voice_call_recording_enabled": False, "smart_turn_enabled": smart,
    })
    patch.setattr(pipeline, "get_settings", lambda: settings)
    patch.setattr(factory, "_cache", {})


def build(patch, provider="mock", policy="shadow", vad=True, smart=False):
    configure(patch, policy, smart)
    config = local._config()
    config.language, config.languages = "en-IN", ["en-IN"]
    model, _ = PROVIDERS[provider]
    config.stt.update(provider=provider, model=model, api_key_reference="offline")
    worker, brain, recorder, output = local.clips.build_segmented(config, use_vad=vad)
    inner, = (p for p in worker.pipeline.processors if isinstance(p, Pipeline))
    stt, = (p for p in inner.processors if isinstance(p, EchoSTTService))
    turns, = (p for p in inner.processors if isinstance(p, UserTurnProcessor))
    return SimpleNamespace(
        worker=worker, brain=brain, recorder=recorder, output=output, admission=recorder.turn_admission,
        stt=stt, turns=turns, processors=inner.processors,
    )


@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize("policy", ["shadow", "enforce"])
@pytest.mark.parametrize("vad,smart", [
    pytest.param(True, False, id="local_vad"),
    pytest.param(True, True, id="local_vad_smart"),
    pytest.param(False, False, id="no_vad"),
])
async def test_segmented_admission(monkeypatch, provider, policy, vad, smart):
    call = build(monkeypatch, provider, policy, vad, smart)
    try:
        admission = call.admission
        assert admission.turn_mode == (MODE if vad else "unknown")
        assert admission.policy_requested == policy
        shadow = policy == "shadow"
        assert admission.policy == ("shadow" if shadow else "legacy")
        assert admission.policy_fallback_reason == (None if shadow else "policy_not_available")
        assert (call.recorder.turn_shadow is not None) is shadow
        assert sum(isinstance(o, ShadowTurnObserver) for o in call.worker._observer._observers) == int(shadow)
        assert type(call.stt) is EchoSTTService
        assert type(call.stt._provider) is PROVIDERS[provider][1]
        assert type(call.turns) is UserTurnProcessor
        strategies = call.turns._user_turn_controller.user_turn_strategies
        assert [type(s) for s in strategies.start] == [WordConfirmedBargeInStrategy]
        extra = [EndpointReportingSmartTurnStrategy] if smart else []
        assert [type(s) for s in strategies.stop] == [*extra, FinalBoundedTurnStopStrategy]
        assert strategies.stop[-1].wait_for_transcript is False
        procs = call.processors
        assert procs.index(call.stt) < procs.index(call.turns) < procs.index(call.brain)
        detectors = [p for p in procs if isinstance(p, VADProcessor)]
        assert len(detectors) == int(vad)
        if vad:
            detector, = detectors
            assert type(detector) is VADProcessor
            assert type(detector._vad_controller._vad_analyzer) is ConfidenceTrackingSileroVADAnalyzer
            assert procs.index(detector) < procs.index(call.stt)
    finally:
        await call.worker.pipeline.cleanup()
        if isinstance(call.stt._provider, WhisperSTT):
            await call.stt._provider._client.close()
        elif isinstance(call.stt._provider, AssemblyAISTT):
            await call.stt._provider._client.aclose()


def samples(level, ms):
    """Make distinctive signed PCM16 markers, never recordings."""
    return level.to_bytes(2, "little", signed=True) * (RATE * ms // 1000)


PAD = samples(0, 500)
HEAD = samples(61, 80)
BODY = samples(-121, 160)


class ScriptedTranscriber:
    name = "scripted"

    def __init__(self):
        self.origin = time.monotonic_ns()
        self.quality = {}
        self.script = []
        self.requests = []
        self.started = []
        self.returned = []

    async def transcribe(self, audio, *, sample_rate, language):
        self.requests.append((audio, sample_rate, language))
        self.started.append(time.monotonic_ns() - self.origin)
        delay_ms, answer = self.script.pop(0)
        await asyncio.sleep(delay_ms / 1000)
        self.returned.append(time.monotonic_ns() - self.origin)
        if isinstance(answer, Exception):
            raise answer
        return STTResult(text=answer, language="en-IN", **self.quality)


class SegmentAudit(manual.Audit):
    def __init__(self, adapter, brain):
        super().__init__(adapter)
        self.brain = brain
        self.finals = []
        self.to_brain = []

    async def on_push_frame(self, data):
        await super().on_push_frame(data)
        if isinstance(data.frame, frames.TranscriptionFrame):
            if data.source is self.adapter:
                self.finals.append((data.timestamp, data.frame.text))
            if data.destination is self.brain:
                self.to_brain.append((data.timestamp, data.frame.text))


class SegmentedCall(manual.ManualCall):
    """Reuse the worker inputs, local VAD edges and virtual clock from 6b."""

    async def start(self):
        self.pipeline = build(self.patch)
        self.brain = self.pipeline.brain
        self.stt = self.pipeline.stt
        self.transcriber = ScriptedTranscriber()
        self.stt._provider = self.transcriber
        assert self.pipeline.admission.policy == "shadow" and self.pipeline.admission.turn_mode == MODE
        self.audit = SegmentAudit(self.stt, self.brain)
        self.sink = self.pipeline.recorder.turn_shadow
        self.running = await local.clips.start_worker(
            self.loop, self.pipeline.worker, self.brain, self.audit, "segmented", reset_ids=False,
        )

    def segment(self, start, delay, result, *, pcm=BODY):
        self.transcriber.script.append((delay, result))
        self.at(start)
        self.vad(True)
        self.audio(pcm)
        self.at(start + 200)
        self.vad(False)

    def finish(self):
        assert not self.running.done()
        self.run(self.pipeline.worker.queue_frame(frames.EndWorkerFrame(reason="complete")))
        self.loop.drain()
        assert self.running.done()
        self.running.result()
        assert self.sink.terminal_seen
        assert self.sink.errors == self.sink.dropped == self.sink.open_comparisons == 0
        assert not self.transcriber.script

    def expect(self, sequence, *, batches, finals, decisions, cuts=(), stops=(), difference=None):
        """All adapter pushes, both delivery points, physical requests and logical decisions."""
        self.finish()
        provider = self.transcriber
        assert provider.started == [start * MS for start, _, _ in batches]
        assert provider.returned == [end * MS for _, end, _ in batches]
        assert provider.requests == [(pcm + PAD, RATE, "en-IN") for _, _, pcm in batches]
        usage = self.pipeline.recorder.usage
        assert usage["stt_requests"] == len(batches)
        assert usage["stt_seconds"] == pytest.approx(sum(len(pcm + PAD) for _, _, pcm in batches) / (2 * RATE))

        # Text in a sequence means exactly one finalized transcription.
        def signature(frame):
            if isinstance(frame, frames.TranscriptionFrame):
                assert frame.finalized and frame.user_id == "caller" and frame.language == "en-IN"
                return frame.text
            if isinstance(frame, frames.ErrorFrame):
                return (type(frame), frame.error)
            return type(frame)

        assert [signature(f) for f in self.audit.output] == [*sequence, *TERMINAL]
        assert {e.error for e in self.audit.errors} == {s[1] for s in sequence if isinstance(s, tuple)}
        texts = [s for s in sequence if isinstance(s, str)]
        expected = [(at * MS, text) for (at, *_), text in zip(finals, texts, strict=True)]
        assert self.audit.finals == self.audit.to_brain == expected
        assert not self.records("interim")
        for f, row, (ms, episode, word_class, audible) in zip(
            (f for f in self.audit.output if isinstance(f, frames.TranscriptionFrame)),
            self.records("final"), finals, strict=True,
        ):
            pcm = provider.requests[provider.returned.index(ms * MS)][0]
            assert f.result == {
                "provider": "scripted", "language": "en-IN", "confidence": None,
                "language_probability": None, "no_speech_prob": None,
                "audio_seconds": len(pcm) / (2 * RATE), **provider.quality,
            }
            assert (row["timestamp"], row["episode"], row["short_word_class"], row["bot_audible"]) == (
                ms * MS, episode, word_class, audible,
            )
            assert row["episode_source"] == ("unknown" if episode == "unknown" else "vad")
            assert row["word_count"] == len(f.text.split())
            assert row["text_hash"] == sha256(f.text.encode()).hexdigest()[:12]

        assert self.audit.cuts == [t * MS for t in cuts] == [r["timestamp"] for r in self.records("legacy_accept")]
        ends = self.records("end_of_thought")
        assert self.audit.stops == [t * MS for t in stops] == [r["timestamp"] for r in ends]
        for end in ends:
            assert end["turn_mode"] == MODE and end["extra_ms"] == 0
            assert end["candidate_total_ms"] <= end["legacy_silence_ms"]
        rows = self.records("interrupt_decision")
        for row, (generation, episode, live, candidate, outcome) in zip(rows, decisions, strict=True):
            assert row["turn_mode"] == MODE
            assert (row["generation"], row["episode"], row["outcome"]) == (generation, episode, outcome)
            assert row["episode_source"] == ("unknown" if episode == "unknown" else "vad")
            assert (row["legacy"], row["legacy_at_ns"]) == (
                ("accept", live * MS) if live is not None else ("none", None)
            )
            assert (row["candidate"], row["candidate_at_ns"]) == (
                ("accept", candidate * MS) if candidate is not None else ("none", None)
            )
            assert row["veto"] == "none" and row["veto_at_ns"] is None
            assert "veto_evidence" in row["unknown"]
            assert ("episode" in row["unknown"]) == (episode == "unknown")
        if difference is not None:
            assert difference in KNOWN_DIFFERENCES
        changed = [r["outcome"] for r in rows if r["outcome"] not in local.AGREEMENTS]
        if difference in {"obsolete_candidate", "overlap_stop", "overlap_tv"}:
            assert changed == ["v2_only_accept"]
        else:
            assert changed == []


@contextmanager
def virtual(monkeypatch):
    loop = VirtualLoop()
    with monkeypatch.context() as patch:
        patch.setattr(time, "monotonic", loop.time)
        patch.setattr(time, "monotonic_ns", lambda: round(loop.time() * 1e9))
        patch.setattr(time, "time", loop.wall)
        patch.setattr(time, "perf_counter", loop.time)
        try:
            yield loop, patch
        finally:
            try:
                loop.finish()
            finally:
                loop.close()


@contextmanager
def segmented(monkeypatch):
    with virtual(monkeypatch) as (loop, patch):
        script = SegmentedCall(loop, patch)
        start = loop.create_task(script.start())
        loop.drain()
        script.at(100)
        start.result()
        assert [type(f) for f in script.audit.output] == [
            frames.StartFrame, frames.STTMetadataFrame, frames.STTMetadataFrame,
            frames.SpeechControlParamsFrame, METRICS,
        ]
        script.audit.output.clear()
        yield script
        assert script.running.done(), "each scenario must check the terminal ledger"


@pytest.fixture
def call(monkeypatch):
    with segmented(monkeypatch) as script:
        yield script


def test_segmented_player_control(monkeypatch):
    # Step 5d supplies transcript frames directly. Only use it as an assembly
    # control. All the service scenarios below must obtain their finals from PCM.
    with virtual(monkeypatch) as (loop, patch):
        configure(patch, "shadow")
        task = loop.create_task(local.clips.play_segmented(loop))
        loop.drain()
        loop.advance(4000)
        loop.drain()
        run = task.result()
        assert run.audit.errors == run.sink.errors == run.sink.dropped == run.sink.open_comparisons == 0
        assert run.sink.terminal_seen
        decision, = (r for r in run.sink.records if r["kind"] == "interrupt_decision")
        assert run.audit.accepts == [(decision["generation"], decision["legacy_at_ns"])] == [(2, 2060 * MS)]
        assert (decision["turn_mode"], decision["episode_source"], decision["episode"]) == (MODE, "vad", 2)
        assert (decision["outcome"], decision["candidate"]) == ("legacy_accept_no_veto", "none")


SEGMENT = (SPEECH, PCM, PAUSE)
NO_WORDS = (1, 1, None, None, "agree_continue")


def test_head_before_vad_survives_the_rolling_buffer(call):
    words = "rotate the copper wheel"
    call.transcriber.quality.update(confidence=0.91, language_probability=0.87, no_speech_prob=0.03)
    call.bot()
    call.at(1100)
    call.audio(samples(21, 80) + samples(5, 920))
    call.at(1180)
    call.audio(HEAD)  # first word, before local VAD fires
    call.segment(1200, 100, words)
    payload = samples(5, 920) + HEAD + BODY
    # Inspect the actual request before the double can give us any text.
    assert call.transcriber.requests == [(payload + PAD, RATE, "en-IN")]
    assert not call.audit.finals and not call.audit.cuts
    call.at(1510)
    call.bot(False)
    call.at(2700)
    assert call.brain._last_dispatched_turn[0] == words
    call.expect(
        [BOT, PCM, PCM, *SEGMENT, words, *CUT, QUIET, TURN_END],
        batches=[(1400, 1500, payload)], finals=[(1500, 1, None, True)], cuts=[1500], stops=[2500],
        decisions=[(1, 1, 1500, None, "legacy_accept_no_veto")],
    )


def test_first_word_and_full_correction_reach_the_brain(call):
    correction = "no, the other one"
    call.bot()
    call.at(180)
    call.audio(HEAD)
    call.segment(200, 100, correction)
    call.at(510)
    call.bot(False)
    call.at(1700)
    assert call.brain._last_dispatched_turn[0] == correction
    assert len(call.events("orchestration_turn")) == 1
    call.expect(
        [BOT, PCM, *SEGMENT, correction, *CUT, QUIET, TURN_END],
        batches=[(400, 500, HEAD + BODY)], finals=[(500, 1, None, True)], cuts=[500], stops=[1500],
        decisions=[(1, 1, 500, None, "legacy_accept_no_veto")],
    )


@pytest.mark.parametrize("delay", [1199, 1200, 1201, 1500, 1999, 2000])
def test_slow_final_on_original_episode(call, delay):
    # No interim on this path. Even a 2 s batch starts its own candidate clock.
    call.bot()
    call.segment(200, delay, "stop")
    at = 400 + delay
    call.at(at - 1)
    assert not call.audit.finals and not call.audit.cuts
    call.at(at + 10)
    call.bot(False)
    call.at(at + 1200)
    assert call.brain._last_dispatched_turn[0] == "stop"
    call.expect(
        [BOT, *SEGMENT, "stop", *CUT, QUIET, TURN_END],
        batches=[(400, at, BODY)], finals=[(at, 1, "stop", True)], cuts=[at], stops=[at + 1000],
        decisions=[(1, 1, at, at, "agree_accept")],
    )


@pytest.mark.parametrize("words,short", [("stop", "stop"), ("move the tiny crate", None)])
def test_batch_outside_lookback_waits_for_playback_end(call, words, short):
    call.bot()
    call.segment(200, 2001, words)
    call.at(2410)
    assert call.brain._last_dispatched_turn is None
    assert len(call.events("stt_segment_held_during_bot_audio")) == 1
    assert len(call.events("barge_in_transcript_unheard")) == int(short is None)
    call.bot(False)
    call.at(3600)
    assert call.brain._last_dispatched_turn[0] == words
    call.expect(
        [BOT, *SEGMENT, words, QUIET],
        batches=[(400, 2401, BODY)], finals=[(2401, "unknown", short, True)],
        decisions=[NO_WORDS, (1, "unknown", None, None, "agree_continue")],
        difference="outside_lookback",
    )
    first, unjoined = call.records("interrupt_decision")
    assert first["timestamp"] == 2400 * MS + 1
    assert first["unknown"] == UNKNOWN
    assert unjoined["unknown"] == ("episode", "presented_readback", "veto_evidence")


def test_slow_result_during_new_speech(call):
    second = "bring the tiny wheel"
    call.bot()
    call.segment(200, 1000, "stop")
    call.at(1300)
    call.vad(True)
    call.audio(HEAD)
    call.at(1410)
    assert call.transcriber.started == [400 * MS]
    assert call.audit.finals == [(1400 * MS, "stop")]
    call.bot(False)
    call.transcriber.script.append((100, second))
    call.at(1500)
    call.vad(False)
    call.at(2800)
    assert len(call.events("stt_mid_utterance_segment_buffered")) == 1
    assert call.brain._last_dispatched_turn[0] == f"stop {second}"
    call.expect(
        [BOT, *SEGMENT, SPEECH, PCM, "stop", *CUT, QUIET, PAUSE, second, TURN_END],
        batches=[(400, 1400, BODY), (1500, 1600, HEAD)],
        finals=[(1400, 2, "stop", True), (1600, 2, None, False)],
        cuts=[1400], stops=[2500], decisions=[NO_WORDS, (1, 2, 1400, 1400, "agree_accept")],
        difference="slow_during_next_speech",
    )


def test_next_batch_waits_behind_slow_result(call):
    # By 1100 both VAD stops have arrived. A second job that would take
    # only 100 ms cannot run ahead of the first on this service.
    second = "roll the tall barrel"
    call.bot()
    call.segment(200, 1000, "stop")
    call.segment(900, 100, second, pcm=HEAD)
    call.at(1399)
    assert call.transcriber.started == [400 * MS]
    assert not call.transcriber.returned and not call.audit.finals
    call.at(1410)
    call.bot(False)
    call.at(2800)
    assert call.brain._last_dispatched_turn[0] == f"stop {second}"
    call.expect(
        [BOT, *SEGMENT, *SEGMENT, "stop", *CUT, QUIET, second, TURN_END],
        batches=[(400, 1400, BODY), (1400, 1500, HEAD)],
        finals=[(1400, 2, "stop", True), (1500, 2, None, False)],
        cuts=[1400], stops=[2500], decisions=[NO_WORDS, (1, 2, 1400, 1400, "agree_accept")],
        difference="queued_behind_slow",
    )


@pytest.mark.parametrize("answer,error", [
    pytest.param("", None, id="empty"),
    pytest.param(ProviderError("scripted", "timeout", "batch timed out"), "stt_failure:timeout", id="provider"),
    pytest.param(RuntimeError("synthetic failure"), "stt_failure:unexpected", id="exception"),
])
def test_missing_result_leaves_no_final_and_next_batch_still_works(call, answer, error):
    call.bot()
    call.segment(200, 100, answer)
    call.at(510)
    assert not call.audit.finals and not call.audit.cuts
    call.segment(710, 100, "stop", pcm=HEAD)
    call.at(1020)
    call.bot(False)
    call.at(2400)
    assert call.brain._last_dispatched_turn[0] == "stop"
    assert len(call.events("orchestration_turn")) == 1
    failures = [(frames.ErrorFrame, error)] if error else []
    call.expect(
        [BOT, *SEGMENT, *failures, *SEGMENT, "stop", *CUT, QUIET, TURN_END],
        batches=[(400, 500, BODY), (910, 1010, HEAD)], finals=[(1010, 2, "stop", True)],
        cuts=[1010], stops=[2010], decisions=[NO_WORDS, (1, 2, 1010, 1010, "agree_accept")],
    )
    missing, recovered = call.records("interrupt_decision")
    assert missing["unknown"] == UNKNOWN
    assert recovered["unknown"] == ("presented_readback", "veto_evidence")


@pytest.mark.parametrize("short", [True, False], ids=["protected_stop", "obsolete_cut"])
def test_result_from_a_replaced_generation(call, short):
    # The short-word clock resets at the bot edges. The longer transcript's
    # local-speech clock still reaches back into the previous generation.
    words = "stop" if short else "move the tiny crate"
    call.bot()
    call.segment(200, 800, words)
    call.at(600)
    call.bot(False)
    call.at(850)
    call.bot()
    call.at(1210)
    call.bot(False)
    call.at(2700)
    assert call.brain._last_dispatched_turn[0] == words
    assert [(r["generation"], r["timestamp"]) for r in call.records("generation_open")] == [
        (1, 100 * MS), (2, 850 * MS),
    ]
    tail = [QUIET] if short else [*CUT, QUIET, TURN_END]
    call.expect(
        [BOT, *SEGMENT, QUIET, BOT, words, *tail],
        batches=[(400, 1200, BODY)], finals=[(1200, 1, "stop" if short else None, True)],
        cuts=[] if short else [1200], stops=[] if short else [2200],
        decisions=[NO_WORDS, (2, "unknown", None, None, "agree_continue") if short else
                   (2, "unknown", 1200, None, "legacy_accept_no_veto")],
        difference=None if short else "obsolete_cut",
    )
    # The raw final still knows the previous VAD number. The comparison
    # for generation two cannot claim any overlapping speech.
    assert call.records("interrupt_decision")[1]["episode_source"] == "unknown"


def test_obsolete_stop_borrows_new_speech_and_a_new_reply(call):
    call.bot()
    call.segment(200, 800, "stop")
    call.at(560)
    call.bot(False)
    call.at(1000)
    call.vad(True)
    call.audio(HEAD)
    call.at(1100)
    call.bot()
    call.at(1220)
    call.transcriber.script.append((100, ""))
    call.vad(False)
    call.bot(False)
    call.at(2600)
    assert call.records("legacy_accept")[0]["generation"] == "unknown"
    call.expect(
        [BOT, *SEGMENT, QUIET, SPEECH, *CUT, PCM, BOT, "stop", PAUSE, QUIET, TURN_END],
        batches=[(400, 1200, BODY), (1220, 1320, HEAD)], finals=[(1200, 2, "stop", True)],
        cuts=[1000], stops=[2220], decisions=[NO_WORDS, (2, 2, None, 1200, "v2_only_accept")],
        difference="obsolete_candidate",
    )


@pytest.mark.parametrize("delay,behaviour", [
    pytest.param(1450, "after_dispatch_cut", id="cuts_new_reply"),
    pytest.param(2000, "after_dispatch_cut", id="cuts_at_vad_lookback_edge"),
    pytest.param(2001, None, id="held_beyond_vad_lookback"),
    pytest.param(2500, None, id="held_at_late_window_edge"),
    pytest.param(2501, "after_dispatch_drop", id="dropped_beyond_late_window"),
])
def test_result_after_the_next_dispatch(call, delay, behaviour):
    # Dispatch a real first turn. During its reply, the next utterance
    # spans two segments. The first batch returns inside the second span,
    # so that turn dispatches with only its first half.
    first, next_turn, correction = "choose the blue barrel", "move the small trolley", "save the orange crate"
    call.segment(200, 100, first, pcm=HEAD + BODY)
    call.at(1850)
    assert call.brain._last_dispatched_turn[0] == first
    assert call.pipeline.output.speech.get_nowait()
    call.bot()
    call.segment(2200, 600, next_turn)
    call.segment(2900, delay, correction, pcm=HEAD)
    call.bot(False)
    call.at(4350)
    assert call.transcriber.started == [400 * MS, 2400 * MS, 3100 * MS]
    assert call.transcriber.returned == [500 * MS, 3000 * MS]
    assert len(call.events("orchestration_turn")) == 2
    assert call.brain._last_dispatched_turn == (next_turn, call.loop.origin + 4.1)
    assert call.pipeline.output.speech.get_nowait()
    call.bot()

    at = 3100 + delay
    call.at(at + 10)
    call.bot(False)
    call.at(7000)
    cut = behaviour == "after_dispatch_cut"
    dropped = behaviour == "after_dispatch_drop"
    assert len(call.events("barge_in_transcript_unheard")) == int(not cut)
    assert [e["delay_ms"] for e in call.events("stt_final_late")] == ([1501] if dropped else [])
    assert len(call.events("stt_segment_held_during_bot_audio")) == int(behaviour is None)
    assert len(call.events("orchestration_turn")) == (2 if dropped else 3)
    assert call.brain._last_dispatched_turn[0] == (next_turn if dropped else correction)
    tail = [*CUT, QUIET, TURN_END] if cut else [QUIET]
    call.expect(
        [SPEECH, *CUT, PCM, PAUSE, first, TURN_END, BOT, *SEGMENT,
         SPEECH, PCM, next_turn, *CUT, PAUSE, QUIET, TURN_END, BOT, correction, *tail],
        batches=[(400, 500, HEAD + BODY), (2400, 3000, BODY), (3100, at, HEAD)],
        finals=[(500, 1, None, None), (3000, 3, None, True), (at, 3 if cut else "unknown", None, True)],
        cuts=[200, 3000, at] if cut else [200, 3000],
        stops=[1400, 4100, at + 1000] if cut else [1400, 4100],
        decisions=[
            (1, 2, None, None, "agree_continue"),
            (1, 3, 3000, None, "legacy_accept_no_veto"),
            (2, "unknown", at if cut else None, None, "legacy_accept_no_veto" if cut else "agree_continue"),
        ],
        difference=behaviour,
    )


@pytest.mark.parametrize("already_speaking", [True, False], ids=["during_playback", "playback_starts_mid_segment"])
def test_quiet_caller_and_television_are_observationally_identical(monkeypatch, already_speaking):
    # Ground truth belongs only to the test. Neither the provider nor the
    # pipeline gets a speaker label, likelihood, or independent veto.
    traces = {}
    for source in ("quiet_caller", "television"):
        with segmented(monkeypatch) as c:
            quiet = samples(12, 80) + samples(-12, 80)
            if already_speaking:
                c.bot()
            c.at(200)
            c.vad(True)
            c.audio(quiet)
            if not already_speaking:
                c.at(310)
                c.bot()
            c.transcriber.script.append((100, "stop"))
            c.at(400)
            c.vad(False)
            c.at(510)
            c.bot(False)
            c.at(1750)
            assert c.brain._last_dispatched_turn[0] == "stop"
            if already_speaking:
                sequence = [BOT, *SEGMENT, "stop", *CUT, QUIET, TURN_END]
                decision = (1, 1, 500, 500, "agree_accept")
                difference = "tv_stop" if source == "television" else None
            else:
                # The upstream copy of the quiet start precedes any audible
                # generation. Only the candidate asks to cut *during* it.
                sequence = [SPEECH, *CUT, PCM, BOT, PAUSE, "stop", QUIET, TURN_END]
                decision = (1, 1, None, 500, "v2_only_accept")
                difference = "overlap_tv" if source == "television" else "overlap_stop"
            c.expect(
                sequence, batches=[(400, 500, quiet)], finals=[(500, 1, "stop", True)],
                cuts=[500 if already_speaking else 200], stops=[1500 if already_speaking else 1400],
                decisions=[decision], difference=difference,
            )
            # SDK frame ids are process-wide. Keep all other evidence,
            # including push and receipt times, context and decision fields.
            traces[source] = (
                c.transcriber.requests, c.audit.finals, c.audit.cuts,
                [{k: v for k, v in row.items() if k not in {"frame_id", "broadcast_sibling_id"}}
                 for row in c.sink.records],
            )
    assert traces["quiet_caller"] == traces["television"]


# The service only produces finals. Exercise the partial-anchored candidate
# window and alternate evidence sources on the pure ledger, never by
# inserting extra observations into the running worker.
@pytest.mark.parametrize("delta", [-1, 0, 1], ids=["before", "at", "after"])
def test_segmented_candidate_window(delta):
    assert rules.candidate_cap_ms(MODE) == 1200
    s = Script(MODE)
    s.push("generation_open", 50 * MS)
    s.push("vad_start", 100 * MS)
    s.words("interim", 150 * MS, "hello", "contact")
    s.words("interim", 200 * MS, "stop", "stop")
    s.words("interim", 660 * MS, "stop", "stop")
    s.push("vad_stop", 800 * MS)
    at = 1400 * MS + delta
    final = s.words("final", at, "stop", "stop")
    assert (final["episode_source"], final["episode"], final["bot_audible"]) == ("vad", 1, True)
    decision, = s.end(1600 * MS)
    assert decision["turn_mode"] == MODE and decision["legacy"] == "none"
    assert decision["unknown"] == ("presented_readback", "veto_evidence")
    assert (decision["candidate"], decision["candidate_at_ns"], decision["outcome"]) == (
        ("accept", at, "v2_only_accept") if delta <= 0 else ("expired", None, "agree_continue")
    )


@pytest.mark.parametrize("delta", [-1, 0, 1], ids=["before", "at", "after"])
def test_local_span_wins_even_with_an_open_logical_and_provider_span(delta):
    s = Script(MODE)
    s.push("generation_open", 50 * MS)
    s.push("vad_start", 100 * MS)
    s.push("vad_stop", 300 * MS)
    s.push("user_turn_start", 450 * MS)
    s.push("provider_start", 600 * MS)
    at = 2300 * MS + delta
    final = s.words("final", at, "yes", "answer", ask_kind="yes_no")
    rows = s.end(2500 * MS)
    if delta <= 0:
        decision, = rows
        assert (decision["candidate"], decision["candidate_at_ns"], decision["outcome"]) == (
            "accept", at, "v2_only_accept",
        )
        expected = ("vad", 1)
    else:
        original, decision = rows
        assert (original["episode_source"], original["timestamp"], original["unknown"]) == ("vad", at, UNKNOWN)
        assert (decision["candidate"], decision["outcome"]) == ("none", "agree_continue")
        assert decision["unknown"] == ("episode", "presented_readback", "veto_evidence")
        expected = ("unknown", "unknown")
    for row in final, decision:
        assert (row["episode_source"], row["episode"]) == expected


@pytest.mark.parametrize("source", ["user_turn", "provider", None])
def test_before_any_vad_span_or_without_evidence(source):
    s = Script(MODE)
    s.push("generation_open", 50 * MS)
    if source:
        s.push(f"{source}_start", 100 * MS)
    final = s.words("final", 200 * MS, "stop", "stop")
    decision, = s.end(300 * MS)
    for row in final, decision:
        assert (row["episode_source"], row["episode"]) == (
            (source, 1) if source else ("unknown", "unknown")
        )
    assert decision["candidate"] == ("accept" if source else "none")
    assert decision["outcome"] == ("v2_only_accept" if source else "agree_continue")
    assert ("episode" in decision["unknown"]) == (source is None)


def test_speech_alone_does_not_imply_words_a_question_or_a_veto():
    s = Script(MODE)
    s.push("generation_open", 50 * MS)
    s.push("vad_start", 100 * MS)
    s.push("vad_stop", 300 * MS)
    row, = s.end(1600 * MS)
    assert (row["episode_source"], row["episode"], row["ask_kind"]) == ("vad", 1, "unknown")
    assert row["unknown"] == ("ask_kind", "presented_readback", "short_word_class", "veto_evidence")
    assert row["candidate_at_ns"] is row["legacy_at_ns"] is row["veto_at_ns"] is None
    assert (row["candidate"], row["legacy"], row["outcome"]) == ("none", "none", "agree_continue")
