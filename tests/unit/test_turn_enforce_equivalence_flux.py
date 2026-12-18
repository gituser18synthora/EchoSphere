"""Step 6d. Compare Flux's actual broadcasts with its shadow decisions.

The older test_deepgram_flux_stt.py isolates the adapter methods. Here a
scripted socket drives Pipecat's receive loop in the assembled voice pipeline.
Only made-up TurnInfo messages and PCM markers enter that socket.
"""

import ast
import asyncio
import inspect
import json
import time
from types import SimpleNamespace

import pytest
from pipecat.frames import frames
from pipecat.pipeline.pipeline import Pipeline
from pipecat.processors.audio.vad_processor import VADProcessor
from pipecat.services.deepgram.flux.stt_base import DeepgramFluxSTTBase
from pipecat.turns.user_start.external_user_turn_start_strategy import ExternalUserTurnStartStrategy
from pipecat.turns.user_stop.external_user_turn_stop_strategy import ExternalUserTurnStopStrategy
from pipecat.turns.user_turn_processor import UserTurnProcessor
from pipecat.turns.user_turn_strategies import ExternalUserTurnStrategies
from websockets.protocol import State

from shared.config import get_settings
from tests.golden.assembly.clock import VirtualLoop
from tests.unit import test_turn_enforce_equivalence as local
from tests.unit import test_turn_enforce_equivalence_native_vad as native
from tests.unit import test_turn_enforce_equivalence_realtime_manual as manual
from tests.unit.test_turn_decisions import Script
from tests.unit.test_turn_shadow import Wire
from voice_runtime import pipeline, turn_decisions as rules
from voice_runtime.deepgram_stt import EchoDeepgramFluxSTTService
from voice_runtime.frames import STTEagerEndOfTurnFrame, STTTurnResumedFrame
from voice_runtime.recording import SessionRecorder
from voice_runtime.turn_shadow import Observation, ShadowLedger, ShadowTurnObserver


offline = manual.offline
MS = local.MS
MODE = "deepgram_flux"
RATE = 8000
START = "StartOfTurn"
UPDATE = "Update"
EAGER = "EagerEndOfTurn"
RESUME = "TurnResumed"
END = "EndOfTurn"
BOT, QUIET, METRICS = manual.BOT, manual.QUIET, manual.METRICS
ANNOUNCE = (frames.UserStartedSpeakingFrame,) * 2
CUT = (*ANNOUNCE, METRICS, frames.InterruptionFrame, frames.InterruptionFrame)
PROPOSE = (frames.ProposedUserStoppedSpeakingFrame,) * 2  # the linked pair Flux broadcasts
COMMIT = (*PROPOSE, frames.UserStoppedSpeakingFrame)  # upstream copy from UserTurnProcessor
TERMINAL = (frames.EndWorkerFrame, frames.EndWorkerFrame, frames.EndFrame)


KNOWN_DIFFERENCES = {
    "overlap_stop": "The turn opened before playback. Shadow accepts the directed final during playback.",
    "overlap_answer": "The same ordering lets shadow accept an answer to a heard question.",
    "overlap_tv": "The same stop from a TV gives the same candidate-only cut without independent evidence.",
    "timely_echo": "A matching echo-only result at the actual cut would veto it in the comparison.",
}


def test_known_difference_names():
    assert set(KNOWN_DIFFERENCES) == {"overlap_stop", "overlap_answer", "overlap_tv", "timely_echo"}


def build(patch, *, policy="shadow", minimum=None, speculate=False):
    settings = get_settings().model_copy(update={
        "turn_policy": policy, "voice_call_recording_enabled": False,
    })
    patch.setattr(pipeline, "get_settings", lambda: settings)
    config = local._config(None if minimum is None else {
        "mode": "custom", "overrides": {"telephony": {"turn_detection": {"barge_in_min_words": minimum}}},
    })
    config.language, config.languages = "en-IN", ["en-IN"]
    if speculate:
        config.intents = [{"name": "shelf", "samples": ["cobble"], "route": ""}]
    config.stt.update(provider="deepgram", model="flux-general-multi", api_key_reference="offline")
    recorder = SessionRecorder("flux-script", config)
    output = Wire()
    worker, brain = pipeline.build_voice_pipeline(
        config=config, recorder=recorder, transport_kind="telephony",
        transport=SimpleNamespace(input=Wire, output=lambda: output),
        stt_sample_rate=RATE, tts_sample_rate=RATE,
    )
    inner, = (p for p in worker.pipeline.processors if isinstance(p, Pipeline))
    service, = (p for p in inner.processors if isinstance(p, EchoDeepgramFluxSTTService))
    turns, = (p for p in inner.processors if isinstance(p, UserTurnProcessor))
    return SimpleNamespace(
        worker=worker, brain=brain, stt=service, output=output, recorder=recorder,
        processors=inner.processors, turns=turns, admission=recorder.turn_admission,
    )


@pytest.mark.parametrize("policy", ["legacy", "shadow", "enforce"])
async def test_flux_admission(monkeypatch, policy):
    call = build(monkeypatch, policy=policy)
    try:
        admission = call.admission
        assert admission.turn_mode == MODE and admission.policy_requested == policy
        assert type(call.stt) is EchoDeepgramFluxSTTService and call.brain._authoritative_eot
        assert call.stt._barge_in_min_words == admission.turn["barge_in_min_words"] == 2
        assert not any(isinstance(p, VADProcessor) for p in call.processors)
        assert call.processors.index(call.stt) < call.processors.index(call.turns) < call.processors.index(call.brain)
        strategies = call.turns._user_turn_controller.user_turn_strategies
        assert isinstance(strategies, ExternalUserTurnStrategies)
        assert [type(s) for s in strategies.start] == [ExternalUserTurnStartStrategy]
        assert [type(s) for s in strategies.stop] == [ExternalUserTurnStopStrategy]
        assert strategies.stop[0].wait_for_transcript
        assert (admission.policy, admission.policy_fallback_reason) == (
            ("legacy", "policy_not_available") if policy == "enforce" else (policy, None)
        )
        observers = call.worker._observer._observers
        assert sum(isinstance(o, ShadowTurnObserver) for o in observers) == int(policy == "shadow")
        assert (call.recorder.turn_shadow is not None) == (policy == "shadow")
    finally:
        await call.worker.pipeline.cleanup()


def test_runtime_reach():
    local.test_no_runtime_import_of_enforce()
    local.test_no_veto_producer()


def test_flux_broadcast_sites():
    # Pin the whole set, including the two separate interruption calls.
    # EchoSphere replaces the SDK start handler and inherits the stop proposal.
    for owner, path, expected in (
        (EchoDeepgramFluxSTTService, "voice_runtime/deepgram_stt.py", {
            (126, "process_frame", "UserStartedSpeakingFrame"),
            (206, "_handle_start_of_turn", "UserStartedSpeakingFrame"),
            (207, "_handle_start_of_turn", "broadcast_interruption"),
            (221, "_maybe_confirm_barge_in", "UserStartedSpeakingFrame"),
            (222, "_maybe_confirm_barge_in", "broadcast_interruption"),
            (262, "_handle_end_of_turn", "super()._handle_end_of_turn"),
        }),
        (DeepgramFluxSTTBase, "pipecat/services/deepgram/flux/stt_base.py", {
            (818, "_handle_start_of_turn", "ProposedUserStartedSpeakingFrame"),  # overridden
            (922, "_handle_end_of_turn", "ProposedUserStoppedSpeakingFrame"),
        }),
    ):
        assert inspect.getsourcefile(owner).endswith(path), path
        lines, first = inspect.getsourcelines(owner)
        cls = ast.parse("".join(lines)).body[0]
        sites = set()
        for method in cls.body:
            if not isinstance(method, (ast.AsyncFunctionDef, ast.FunctionDef)):
                continue
            for node in ast.walk(method):
                if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                    continue
                call = node.func.attr
                if call == "broadcast_frame":
                    call = ast.unparse(node.args[0])
                elif call in ("_handle_start_of_turn", "_handle_end_of_turn") and (
                    ast.unparse(node.func.value) == "super()"
                ):
                    call = f"super().{call}"
                elif not call.startswith("broadcast_"):
                    continue
                sites.add((first + node.lineno - 1, method.name, call))
        for line, method, call in expected:
            assert (line, method, call) in sites, f"{path}:{line} {owner.__name__}.{method} sends {call}"
        assert sites == expected, f"{path} additional broadcasts: {sites - expected}"


class FluxSocket:
    response = None

    def __init__(self):
        self.state = State.OPEN
        self.inbox = asyncio.Queue()
        self.inbox.put_nowait({"type": "Connected", "request_id": "flux-script"})
        self.sent = []

    async def __aiter__(self):
        while self.state == State.OPEN:
            yield json.dumps(await self.inbox.get())

    async def send(self, raw):
        self.sent.append(raw)

    async def close(self):
        self.state = State.CLOSED


class FluxAudit(manual.Audit):
    def __init__(self, adapter):
        super().__init__(adapter)
        self.edges = []
        self.speech = []

    async def on_push_frame(self, data):
        await super().on_push_frame(data)
        if isinstance(data.frame, (frames.TTSSpeakFrame, frames.TTSTextFrame, frames.TTSAudioRawFrame)):
            self.speech.append(data.timestamp)
        if data.source is self.adapter and type(data.frame) in (
            frames.UserStartedSpeakingFrame, frames.InterruptionFrame,
            frames.ProposedUserStoppedSpeakingFrame, frames.UserStoppedSpeakingFrame,
        ):
            self.edges.append((data.frame, data.direction.name, data.timestamp))


class FluxCall(manual.ManualCall):
    """Reuse the 6b virtual clock, input, frame audit, observer and worker teardown."""

    async def start(self, minimum=None, *, speculate=False):
        self.pipeline = build(self.patch, minimum=minimum, speculate=speculate)
        self.brain = self.pipeline.brain
        self.stt = self.pipeline.stt
        assert self.stt._barge_in_min_words == (2 if minimum is None else minimum)
        assert self.pipeline.admission.policy == "shadow" and self.pipeline.admission.turn_mode == MODE
        self.sink = self.pipeline.recorder.turn_shadow
        self.audit = FluxAudit(self.stt)
        self.patch.setattr(self.stt, "_websocket_connect", self.connect)
        self.running = await local.clips.start_worker(
            self.loop, self.pipeline.worker, self.brain, self.audit, "flux", reset_ids=False,
        )

    async def connect(self, uri, **kwargs):
        assert not self.sockets
        self.sockets.append(FluxSocket())
        return self.socket

    def event(self, ms, event, text="", *, index=1, **fields):
        self.at(ms)
        self.socket.inbox.put_nowait({
            "type": "TurnInfo", "event": event, "request_id": "flux-script",
            "turn_index": index, "sequence_id": ms, "transcript": text,
            "languages": ["en"], **fields,
        })
        self.loop.drain()

    def question(self, *, heard):
        self.brain._last_bot_reply = "Is the blue tray ready?"
        self.brain._reply_heard = heard
        assert self.brain._pending_ask().kind == "yes_no"

    def listen(self):
        """Copy observations without changing the decisions of the attached observer."""
        observer, = (o for o in self.pipeline.worker._observer._observers if isinstance(o, ShadowTurnObserver))
        ledger = observer._ledger
        observe = ledger.observe
        observations = []

        def copy(obs, events=()):
            observations.append((obs, tuple(events)))
            return observe(obs, events)

        self.patch.setattr(ledger, "observe", copy)
        return observations

    def expect(self, sequence, *, starts=(), cuts=(), stops=(), decisions=(), difference=None):
        """Check the two directions at the service and their single logical effect."""
        assert not self.running.done()
        self.finish()
        assert [signature(f) for f in self.audit.output] == [*sequence, *TERMINAL]
        for cls, when in (
            (frames.UserStartedSpeakingFrame, starts),
            (frames.InterruptionFrame, cuts),
            (frames.ProposedUserStoppedSpeakingFrame, [r["timestamp"] // MS for r in self.records("final")]),
        ):
            edges = [(f, direction, ts) for f, direction, ts in self.audit.edges if type(f) is cls]
            assert len(edges) == 2 * len(when)
            for i, ms in enumerate(when):
                (down, d1, t1), (up, d2, t2) = edges[2 * i:2 * i + 2]
                assert (d1, d2, t1, t2) == ("DOWNSTREAM", "UPSTREAM", ms * MS, ms * MS)
                assert (down.broadcast_sibling_id, up.broadcast_sibling_id) == (up.id, down.id)
        assert self.audit.cuts == [ms * MS for ms in cuts for _ in range(2)]
        assert self.audit.stops == [ms * MS for ms in stops]
        assert [d for f, d, _ in self.audit.edges if type(f) is frames.UserStoppedSpeakingFrame] == [
            "UPSTREAM" for _ in stops
        ]
        assert [r["timestamp"] for r in self.records("legacy_accept")] == [ms * MS for ms in cuts]
        # No script here sends a subsequent Start after a committed stop.
        # A second Start during the same open span is a duplicate to shadow.
        assert [(r["source"], r["span"], r["timestamp"]) for r in self.records("speech_open")] == [
            ("user_turn", 1, ms * MS) for ms in starts[:1]
        ]
        assert [(r["source"], r["timestamp"]) for r in self.records("speech_close")] == [
            ("user_turn", ms * MS) for ms in stops
        ]
        endpoints = self.records("end_of_thought")
        assert [r["timestamp"] for r in endpoints] == self.audit.stops
        for kind, event in (("interim", UPDATE), ("final", END)):
            assert [r["word_count"] for r in self.records(kind)] == [
                len(item[1].split()) for item in sequence if isinstance(item, tuple) and item[0] == event
            ]
        for r in endpoints:
            assert r["turn_mode"] == MODE and r["extra_ms"] == 0
            assert (r["legacy_silence_ms"], r["candidate_total_ms"], r["relation"]) == ("unknown",) * 3
            assert r["unknown"] == ("cadence_ms", "candidate_total_ms", "legacy_silence_ms", "relation")

        rows = self.records("interrupt_decision")
        assert len(rows) == len(decisions)
        for row, (episode, outcome, candidate, live, proposed) in zip(rows, decisions):
            assert row["turn_mode"] == MODE and row["generation"] == 1
            assert (row["episode_source"], row["episode"]) == (
                "unknown" if episode == "unknown" else "user_turn", episode,
            )
            assert (row["outcome"], row["candidate"]) == (outcome, candidate)
            assert row["legacy"] == ("none" if live is None else "accept")
            assert row["legacy_at_ns"] == (None if live is None else live * MS)
            assert row["candidate_at_ns"] == (None if proposed is None else proposed * MS)
            assert row["veto"] == "none" and row["veto_at_ns"] is None
            unknown = {"presented_readback", "veto_evidence"}
            if live is not None:
                unknown.add("legacy_reason")
            if episode == "unknown":
                unknown.add("episode")
            assert row["unknown"] == tuple(sorted(unknown))
        check_difference(rows, difference)


def signature(frame):
    if isinstance(frame, (frames.TranscriptionFrame, frames.InterimTranscriptionFrame)):
        event = END if isinstance(frame, frames.TranscriptionFrame) else UPDATE
        assert frame.result["event"] == event and frame.text == frame.result["transcript"]
        if event == END:
            assert frame.finalized
        return event, frame.text
    if isinstance(frame, STTEagerEndOfTurnFrame):
        return EAGER, frame.text
    return type(frame)


def check_difference(rows, name):
    # Compare decisions after fallback. "legacy_accept_no_veto" honours
    # the live cut even though the short-word rule didn't ask for one.
    changed = [r["outcome"] for r in rows if r["outcome"] not in local.AGREEMENTS | {"late_veto_ignored"}]
    if name is None:
        assert changed == []
    else:
        assert name in KNOWN_DIFFERENCES
        assert changed == ["legacy_accept_vetoed" if name == "timely_echo" else "v2_only_accept"]


@pytest.fixture
def call(monkeypatch, request):
    loop = VirtualLoop()
    with monkeypatch.context() as patch:
        patch.setattr(time, "monotonic", loop.time)
        patch.setattr(time, "monotonic_ns", lambda: round(loop.time() * 1e9))
        patch.setattr(time, "time", loop.wall)
        patch.setattr(time, "perf_counter", loop.time)
        script = FluxCall(loop, patch)
        try:
            start = loop.create_task(script.start(**getattr(request, "param", {})))
            loop.drain()
            script.at(100)
            start.result()
            assert len(script.sockets) == 1 and script.socket.state == State.OPEN
            assert [type(f) for f in script.audit.output] == [
                frames.StartFrame, frames.STTMetadataFrame, frames.STTMetadataFrame, METRICS,
            ]
            script.audit.output.clear()
            yield script
            assert script.running.done(), "check the service sequence and ledger via expect()"
        finally:
            try:
                loop.finish()
            finally:
                loop.close()


HELD = ("unknown", "agree_continue", "none", None, None)
CONTINUE = (1, "agree_continue", "none", None, None)


def test_single_directed_final(call):
    call.bot()
    call.event(150, START)
    assert call.stt._turn_start_held and not call.records("speech_open")
    call.event(350, END, "rukiye")
    assert not call.stt._turn_start_held and not call.stt._turn_start_announced
    assert len(call.events("stt_segment_held_during_bot_audio")) == 1
    assert not call.events("orchestration_turn") and not call.pipeline.recorder.turns
    call.at(490)
    call.bot(False)
    call.at(1000)
    call.expect([BOT, METRICS, (END, "rukiye"), *PROPOSE, QUIET], decisions=[HELD])
    assert not call.records("speech_open")
    final, = call.records("final")
    assert (final["timestamp"], final["short_word_class"], final["episode_source"]) == (350 * MS, "stop", "unknown")
    assert len(call.events("orchestration_turn")) == 1
    assert [t.text for t in call.pipeline.recorder.turns if t.role == "user"] == ["rukiye"]


def replay(observations, base_ms, *, evidence_at=None, source="user_turn"):
    """Re-score the actual pushes. Only the extra pure veto observation is synthetic."""
    ledger = ShadowLedger(MODE, base_pause_ms=base_ms)
    inserted = False
    for obs, events in observations:
        if evidence_at is not None and not inserted and (
            obs.timestamp > evidence_at or
            (obs.timestamp == evidence_at and obs.kind in ("legacy_accept", "final"))
        ):
            # On a tie the result is available after the linked start and
            # before the live cut. It must never create an episode of its own.
            ledger.observe(Observation(
                "veto_result", evidence_at, evidence_at, "DOWNSTREAM", -1,
                veto=rules.VetoResult(source, 1, 1, "echo_only"),
            ))
            inserted = True
        ledger.observe(obs, events)
    assert inserted == (evidence_at is not None)
    assert ledger.terminal_seen and ledger.open_comparisons == 0
    result, = (row for row in ledger.drain_decisions() if row["kind"] == "interrupt_decision")
    return result


@pytest.mark.parametrize("lag", [0, 1], ids=["available_at_cut", "after_cut"])
@pytest.mark.parametrize("call", [{}, {"minimum": 1}], ids=["default", "one_word"], indirect=True)
def test_directed_final_and_echo_evidence(call, lag):
    observations = call.listen()
    call.bot()
    call.event(150, START)
    call.event(350, END, "rukiye")
    call.at(490)
    call.bot(False)
    call.at(1000)
    held = call.stt._barge_in_min_words == 2
    if held:
        call.expect([BOT, METRICS, (END, "rukiye"), *PROPOSE, QUIET], decisions=[HELD])
    else:
        call.expect(
            [BOT, *CUT, (END, "rukiye"), *COMMIT, QUIET], starts=[350], cuts=[350], stops=[350],
            decisions=[(1, "agree_accept", "accept", 350, 350)],
        )
    live, = call.records("interrupt_decision")
    base_ms = call.pipeline.admission.turn["user_speech_timeout"] * 1000
    assert replay(observations, base_ms) == live
    # No adapter event supplies a VetoResult. Try both an unmatched
    # provider result and a scope-matched one in the passive ledger only.
    at = (350 + lag) * MS
    assert replay(observations, base_ms, evidence_at=at, source="provider") == live
    paired = replay(observations, base_ms, evidence_at=at)
    if held:
        assert paired == live  # no observed user turn to attach evidence to
    else:
        assert (paired["veto"], paired["veto_at_ns"], paired["legacy_at_ns"]) == ("echo_only", at, 350 * MS)
        assert "veto_evidence" not in paired["unknown"]
        assert (paired["candidate"], paired["candidate_at_ns"], paired["outcome"]) == (
            ("accept", 350 * MS, "late_veto_ignored") if lag
            else ("vetoed", None, "legacy_accept_vetoed")
        )
        check_difference([paired], None if lag else "timely_echo")


def test_default_open_turn_stop_with_prior_echo(call):
    # The default word gate has a span if playback starts after the
    # announced turn. No Update or additional word is needed in this order.
    observations = call.listen()
    call.event(150, START)
    call.at(200)
    call.bot()
    call.event(350, END, "rukiye")
    call.at(490)
    call.bot(False)
    call.at(1000)
    call.expect(
        [*CUT, BOT, (END, "rukiye"), *COMMIT, QUIET], starts=[150], cuts=[150], stops=[350],
        decisions=[(1, "v2_only_accept", "accept", None, 350)], difference="overlap_stop",
    )
    raw, = call.records("interrupt_decision")
    base_ms = call.pipeline.admission.turn["user_speech_timeout"] * 1000
    assert replay(observations, base_ms) == raw
    paired = replay(observations, base_ms, evidence_at=349 * MS)
    assert (paired["veto"], paired["veto_at_ns"]) == ("echo_only", 349 * MS)
    assert (paired["candidate"], paired["outcome"]) == ("vetoed", "agree_continue")
    assert paired["legacy_at_ns"] is paired["candidate_at_ns"] is None
    check_difference([paired], None)


@pytest.mark.parametrize("call", [{"minimum": 1}], indirect=True)
def test_echo_after_live_update_but_before_final(call):
    observations = call.listen()
    call.bot()
    call.event(150, START)
    call.event(220, UPDATE, "stop")
    call.event(350, END, "stop")
    call.at(490)
    call.bot(False)
    call.at(1000)
    call.expect(
        [BOT, *CUT, (UPDATE, "stop"), (END, "stop"), *COMMIT, QUIET],
        starts=[220], cuts=[220], stops=[350], decisions=[(1, "agree_accept", "accept", 220, 350)],
    )
    base_ms = call.pipeline.admission.turn["user_speech_timeout"] * 1000
    raw, = call.records("interrupt_decision")
    assert replay(observations, base_ms) == raw
    paired = replay(observations, base_ms, evidence_at=221 * MS)
    assert (paired["legacy_at_ns"], paired["veto_at_ns"]) == (220 * MS, 221 * MS)
    # The result can veto the later candidate but cannot undo the earlier cut.
    assert (paired["candidate"], paired["candidate_at_ns"], paired["outcome"]) == (
        "vetoed", None, "late_veto_ignored",
    )
    check_difference([paired], None)


# The source (TV vs caller) is a fixture label. Both send exactly the same
# bytes for a stop. No frame or turn context is told which actor said it.
WORDS = [
    pytest.param("hmm", None, None, None, id="hum"),
    pytest.param("yes", None, None, None, id="backchannel"),
    pytest.param("yes", True, "answer", "overlap_answer", id="heard_answer"),
    pytest.param("yes", False, None, None, id="answer_before_hearing"),
    pytest.param("hello", True, "contact", None, id="contact_check"),
    pytest.param("stop", None, "stop", "overlap_stop", id="directed_stop"),
    pytest.param("stop", None, "stop", "overlap_tv", id="tv_alone"),
    pytest.param("drizzle", None, None, None, id="tv_ordinary_word"),
]


@pytest.mark.parametrize("word,heard,word_class,difference", WORDS)
@pytest.mark.parametrize("order,call", [
    ("bot_first", {}), ("caller_first", {}), ("quiet", {}), ("one_word", {"minimum": 1}),
], indirect=["call"])
def test_one_word_update_and_end(call, order, word, heard, word_class, difference):
    if order in ("bot_first", "one_word"):
        call.bot()
    call.event(150, START)
    if order == "caller_first":
        call.at(200)
        call.bot()
    if heard is not None:
        call.question(heard=heard)
    call.event(220, UPDATE, word)
    call.event(350, END, word)
    midway = [(UPDATE, word), (END, word)]
    if order != "quiet":
        assert len(call.events("stt_segment_held_during_bot_audio")) == 1
        call.at(490)
        call.bot(False)
    call.at(1000)
    if order == "bot_first":
        call.expect([BOT, (UPDATE, word), METRICS, (END, word), *PROPOSE, QUIET], decisions=[HELD])
    elif order == "caller_first":
        # A cut before the generation starts cannot interrupt that generation.
        decision = (1, "v2_only_accept", "accept", None, 350) if difference else CONTINUE
        call.expect(
            [*CUT, BOT, *midway, *COMMIT, QUIET], starts=[150], cuts=[150], stops=[350],
            decisions=[decision], difference=difference,
        )
    elif order == "one_word":
        # At the lower setting the Update itself triggers a cut. The
        # candidate cannot retract an ordinary legacy accept without a veto.
        decision = ((1, "agree_accept", "accept", 220, 350) if difference else
                    (1, "legacy_accept_no_veto", "none", 220, None))
        call.expect([BOT, *CUT, *midway, *COMMIT, QUIET], starts=[220], cuts=[220], stops=[350],
                    decisions=[decision])
    else:
        call.expect([*CUT, *midway, *COMMIT], starts=[150], cuts=[150], stops=[350])
        if word_class == "stop":
            word_class = None  # never an interrupt while quiet
        if heard is False:
            word_class = "answer"  # the question is no longer playing
    if order in ("quiet", "caller_first"):
        cut, = call.records("legacy_accept")
        assert cut["generation"] == "unknown"
    for kind, at in (("interim", 220), ("final", 350)):
        row, = call.records(kind)
        assert (row["timestamp"], row["short_word_class"]) == (at * MS, word_class)
        assert row["context"].ask_kind == ("yes_no" if heard is not None else "none")
        assert row["bot_audible"] is (None if order == "quiet" else True)
        assert row["episode_source"] == ("unknown" if order == "bot_first" else "user_turn")
    if word == "hmm" and order == "quiet":
        # The held-filler check only runs on playback completion. A hum
        # while listening reaches routing with this prompt-only bot.
        assert not call.events("filler_only_dropped")
        assert [r["reason"] for r in call.events("route_decision")] == ["too_short"]
        assert len(call.events("orchestration_turn")) == 1
    elif word == "hmm":
        assert len(call.events("filler_only_dropped")) == 1
        assert not call.events("orchestration_turn")
    else:
        assert len(call.events("orchestration_turn")) == 1


@pytest.mark.parametrize("text", ["stop", "amber tray"], ids=["held", "already_announced"])
@pytest.mark.parametrize("revision", [220, 275], ids=["replay", "same_words_new_revision"])
def test_duplicate_revision(call, text, revision):
    call.bot()
    call.event(150, START)
    call.event(220, UPDATE, text)
    call.event(275, UPDATE, text, sequence_id=revision)
    assert not call.records("final") and not call.pipeline.recorder.turns
    call.event(350, END, text)
    call.event(390, END, text, sequence_id=350)
    call.at(490)
    call.bot(False)
    call.at(1000)
    updates = [(UPDATE, text)] * 2
    repeat = [(END, text), *PROPOSE]
    if text == "stop":
        call.expect([BOT, *updates, METRICS, *repeat, *repeat, QUIET], decisions=[HELD])
    else:
        call.expect(
            [BOT, *CUT, *updates, (END, text), *COMMIT, *repeat, QUIET],
            starts=[220], cuts=[220], stops=[350], decisions=[(1, "legacy_accept_no_veto", "none", 220, None)],
        )
    assert [r["timestamp"] for r in call.records("interim")] == [220 * MS, 275 * MS]
    assert [r["timestamp"] for r in call.records("final")] == [350 * MS, 390 * MS]
    assert len(call.events("stt_duplicate_final_dropped")) == len(call.events("orchestration_turn")) == 1
    assert [t.text for t in call.pipeline.recorder.turns if t.role == "user"] == [text]


@pytest.mark.parametrize("metadata,backdate_ms", [
    pytest.param({}, 0, id="absent_words"),
    pytest.param({"words": [{"word": "amber"}, {"word": "box"}]}, 0, id="missing_times"),
    pytest.param({"words": [{"word": "amber"}, {"word": "box", "end": 0.12}]}, 80, id="clock_control"),
])
def test_word_times_and_ledger_endpoint(call, metadata, backdate_ms):
    call.bot()
    call.event(150, START)
    pcm = b"\x02\x00" * (RATE // 5)
    call.at(300)
    call.audio(pcm)
    assert call.socket.sent == [pcm]
    call.event(350, END, "amber box", **metadata)
    assert call.stt._latency.speech_stopped_at == pytest.approx(
        call.loop.time() - backdate_ms / 1000, abs=1e-9, rel=0,
    )
    call.at(490)
    call.bot(False)
    call.at(1000)
    call.expect(
        [BOT, manual.PCM, *CUT, (END, "amber box"), *COMMIT, QUIET], starts=[350], cuts=[350], stops=[350],
        decisions=[(1, "legacy_accept_no_veto", "none", 350, None)],
    )
    # Even real offsets on the synthetic word clock are not a physical
    # speech-stop observation for the shadow ledger.
    end, = call.records("end_of_thought")
    assert end["word_count"] == 2


@pytest.mark.parametrize("update", [False, True], ids=["empty_start", "one_pending_word"])
def test_bot_finishes_with_start_pending(call, update):
    call.bot()
    call.event(150, START)
    if update:
        call.event(200, UPDATE, "stop")
    assert call.stt._turn_start_held and not call.stt._turn_start_announced
    call.at(250)
    call.bot(False)
    assert call.stt._turn_start_announced and not call.audit.cuts
    call.event(350, END, "stop")
    call.at(1000)
    partial = [(UPDATE, "stop")] if update else []
    call.expect(
        [BOT, *partial, *ANNOUNCE, QUIET, METRICS, (END, "stop"), *COMMIT],
        starts=[250], cuts=[], stops=[350], decisions=[HELD] if update else [],
    )
    # The first push of BotStoppedSpeaking precedes the upstream copy
    # reaching Flux. Shadow closes playback before the held start opens.
    assert [r["kind"] for r in call.sink.records if r.get("timestamp") == 250 * MS
            and r["kind"] in ("generation_close", "speech_open")] == ["generation_close", "speech_open"]
    final, = call.records("final")
    assert (final["bot_audible"], final["episode_source"], final["episode"]) == (False, "user_turn", 1)
    assert len(call.events("orchestration_turn")) == 1


@pytest.mark.parametrize("source", [START, UPDATE, EAGER, END])
def test_first_two_words_release_once_at_their_source(call, source):
    text = "amber tray"
    call.bot()
    call.event(150, START, text if source == START else "")
    prediction = []
    if source == UPDATE:
        call.event(220, UPDATE, text)
        prediction = [(UPDATE, text)]
    elif source == EAGER:
        call.event(220, EAGER, text)
        call.event(275, RESUME)
        prediction = [(EAGER, text), STTTurnResumedFrame]
    assert not call.records("final") and not call.pipeline.recorder.turns
    call.event(350, END, text)
    call.at(490)
    call.bot(False)
    call.at(1000)
    at = {START: 150, UPDATE: 220, EAGER: 220, END: 350}[source]
    call.expect(
        [BOT, *CUT, *prediction, (END, text), *COMMIT, QUIET], starts=[at], cuts=[at], stops=[350],
        decisions=[(1, "legacy_accept_no_veto", "none", at, None)],
    )
    assert len(call.events("orchestration_turn")) == 1


PREDICTION = "maple drawer"
REVISED = "alpine parcel"


def predict_while_quiet(call):
    # Hold just the model response. The real eager handler, prefetch task,
    # interrupt handlers, final dispatch and text match all still run.
    engine = call.brain._goal_engine
    assert engine.enabled
    release = asyncio.Event()
    calls = []

    async def decide(text, history, *, state):
        calls.append(text)
        if len(calls) == 1:
            await release.wait()
        return None  # scripted no-verdict, ordinary deterministic fallback

    call.patch.setattr(engine, "decide", decide)
    call.event(150, START)
    call.event(200, EAGER, PREDICTION)
    assert call.stt._latency.eager_eot_at == call.loop.time()
    text, pending = call.brain._decision_prefetch
    assert text == PREDICTION and calls == [PREDICTION] and not pending.done()
    assert not call.audit.speech and not call.pipeline.recorder.turns and not call.records("final")
    return calls, pending, release


@pytest.mark.parametrize("call", [{"speculate": True}], indirect=True)
def test_resumed_prediction(call):
    calls, pending, _ = predict_while_quiet(call)
    call.event(240, RESUME)
    assert pending.cancelled() and call.brain._decision_prefetch is None
    assert [e["reason"] for e in call.events("decision_prefetch_discarded")] == ["turn_resumed"]
    assert not call.audit.speech and not call.records("final")
    call.event(275, UPDATE, REVISED)
    call.event(350, END, REVISED)
    call.at(1000)
    call.expect(
        [*CUT, (EAGER, PREDICTION), STTTurnResumedFrame, (UPDATE, REVISED), (END, REVISED), *COMMIT],
        starts=[150], cuts=[150], stops=[350],
    )
    assert calls == [PREDICTION, REVISED]
    assert [t.text for t in call.pipeline.recorder.turns if t.role == "user"] == [REVISED]
    assert len(call.events("orchestration_turn")) == 1


@pytest.mark.parametrize("call", [{"speculate": True}], indirect=True)
@pytest.mark.parametrize("answer", [REVISED, PREDICTION], ids=["new_words", "same_words"])
def test_new_turn_before_prediction_resolves(call, answer):
    calls, pending, release = predict_while_quiet(call)
    # A different turn_index arrives without TurnResumed or EndOfTurn
    # for turn 1. A second actual start leaves the old prediction in place.
    call.event(240, START, index=2)
    assert call.stt._latency.eager_eot_at is None
    assert call.brain._decision_prefetch == (PREDICTION, pending) and not pending.done()
    assert not call.events("decision_prefetch_discarded")
    assert not call.audit.speech and not call.pipeline.recorder.turns and not call.records("final")
    call.event(350, END, answer, index=2)
    call.at(550)
    if answer == PREDICTION:
        # Exact text consumes the outstanding task even across turn indices.
        assert calls == [PREDICTION] and not pending.done()
        assert not call.events("orchestration_turn")
        release.set()
        call.loop.drain()
        assert pending.done() and not pending.cancelled()
    else:
        assert pending.cancelled()
        assert calls == [PREDICTION, REVISED]
    call.at(1000)
    call.expect(
        [*CUT, (EAGER, PREDICTION), *CUT, (END, answer), *COMMIT],
        starts=[150, 240], cuts=[150, 240], stops=[350],
    )
    assert [r["generation"] for r in call.records("legacy_accept")] == ["unknown", "unknown"]
    final, = (f for f in call.audit.output if type(f) is frames.TranscriptionFrame)
    assert final.result["turn_index"] == 2
    assert [t.text for t in call.pipeline.recorder.turns if t.role == "user"] == [answer]
    assert len(call.events("orchestration_turn")) == 1


@pytest.mark.parametrize("call", [{"speculate": True}], indirect=True)
def test_resumed_eager_during_playback(call):
    # A two-word prediction alone can meet the adapter's word count.
    # Withdrawal cannot undo that cut, even if the final is just a hum.
    call.bot()
    call.event(150, START)
    call.event(220, EAGER, PREDICTION)
    assert call.brain._decision_prefetch is None and not call.records("final")
    assert call.audit.cuts == [220 * MS] * 2
    call.event(280, RESUME)
    assert not call.events("decision_prefetch_discarded")
    call.event(350, END, "hmm")
    call.at(490)
    call.bot(False)
    call.at(1000)
    call.expect(
        [BOT, *CUT, (EAGER, PREDICTION), STTTurnResumedFrame, (END, "hmm"), *COMMIT, QUIET],
        starts=[220], cuts=[220], stops=[350], decisions=[(1, "legacy_accept_no_veto", "none", 220, None)],
    )
    assert len(call.events("filler_only_dropped")) == 1
    assert not call.events("orchestration_turn")


# Frame-free controls. These observations deliberately separate a logical
# start from a live acceptance, which Flux's immediate broadcasts cannot do.
@pytest.mark.parametrize("delta", [-1, 0, 1], ids=["just_before", "at", "just_after"])
@pytest.mark.parametrize("live", [False, True], ids=["short_rule", "live_already_cut"])
def test_flux_cap(delta, live):
    assert rules.candidate_cap_ms(MODE) == 400
    script = Script(MODE)
    script.push("generation_open", 50 * MS)
    script.push("user_turn_start", 100 * MS)
    script.words("interim", 150 * MS, "hello", "contact")
    script.words("interim", 200 * MS, "stop", "stop")
    if live:
        script.push("legacy_accept", 200 * MS)
    script.words("interim", 480 * MS, "stop", "stop")
    # Neither the contact nor the repeated revision moves the first stop's deadline.
    at = 600 * MS + delta
    final = script.words("final", at, "stop", "stop")
    assert (final["episode_source"], final["episode"], final["bot_audible"]) == ("user_turn", 1, True)
    decision, = script.end(700 * MS)
    assert decision["turn_mode"] == MODE
    assert decision["legacy_at_ns"] == (200 * MS if live else None)
    assert (decision["candidate"], decision["candidate_at_ns"]) == (
        ("accept", at) if delta <= 0 else ("expired", None)
    )
    if live:
        assert decision["outcome"] == ("agree_accept" if delta <= 0 else "legacy_accept_no_veto")
    else:
        assert decision["outcome"] == ("v2_only_accept" if delta <= 0 else "agree_continue")


@pytest.mark.parametrize("sources,expected", [
    (("user_turn",), "user_turn"),
    (("user_turn", "provider", "vad"), "user_turn"),
    (("provider",), "provider"),  # fallback before any logical span
    ((), "unknown"),
])
def test_flux_span_and_unknowns(sources, expected):
    script = Script(MODE)
    for i, source in enumerate(sources, 1):
        script.push(f"{source}_start", i * 50 * MS)
    script.push("generation_open", 200 * MS)
    final = script.words("final", 250 * MS, "stop", "stop")
    row, = script.end(350 * MS)
    for record in (final, row):
        assert (record["episode_source"], record["episode"]) == (expected, 1 if sources else "unknown")
    assert row["unknown"] == (
        ("presented_readback", "veto_evidence") if sources else ("episode", "presented_readback", "veto_evidence")
    )
    assert (row["candidate"], row["outcome"]) == (
        ("accept", "v2_only_accept") if sources else ("none", "agree_continue")
    )


def test_logical_start_without_transcript():
    script = Script(MODE)
    script.push("generation_open", 50 * MS)
    script.push("user_turn_start", 100 * MS)
    row, = script.end(300 * MS)
    assert row["episode_source"] == "user_turn" and row["unknown"] == native.UNKNOWN
    assert row["candidate_at_ns"] is None and row["outcome"] == "agree_continue"
