"""Caller spelling at voice/chat entry and consent at a workflow's played fence."""

import ast
import asyncio
import inspect
from dataclasses import fields
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, call

import pytest
from pipecat.clocks.system_clock import SystemClock
from pipecat.frames import frames as sdk
from pipecat.pipeline.pipeline import Pipeline
from pipecat.processors.frame_processor import FrameProcessor, FrameProcessorSetup
from pipecat.utils.asyncio.task_manager import TaskManager

from backend.routers.workflows import _snapshot_revision
from shared.config import get_settings
from shared.models import Workflow
from shared.orchestration import workflow_engine
from shared.orchestration.decision_schema import ConversationDecision
from shared.orchestration.router import detect_do_not_call, detect_hangup
from shared.transcript_text import caller_text, normalize_config_text
from tests.closing_playback import finish_playback
from tests.unit.test_brain_collection_policy import make_brain as policy_brain, snapshot
from tests.unit.test_flow_do_not_call_closing import call_at_question
from tests.unit.test_latency_ack_pipeline import _run_worker
from tests.unit.test_opening_affirm_and_language_rescue import (
    _frame_in, _GateStub, make_brain, stub_turn_handler, transcript,
)
from tests.unit.test_release_pinning_e2e import _seed, plane
from tests.unit.test_turn_admission_settings import _config
from tests.unit.test_turn_shadow import CaptureOutput, Wire
from tests.unit.test_workflow_closing import DOWN, UP, cleanup, endings, fence, played, short_close_grace
from tests.unit.test_workflow_definitions import engine
from voice_runtime import frames as local
from voice_runtime.call_policy import CALL_COMPLETED, CollectionCallPolicy
from voice_runtime.pipeline import build_batch_transcriber, build_voice_pipeline
from voice_runtime.recording import SessionRecorder
from voice_runtime.spoken_text import SpokenTextReference, normalize_words
from voice_runtime.transcript_text import CALLER_TRANSCRIPT_FRAMES, normalize_transcript_output
from voice_runtime.turn_shadow import ShadowLedger, ShadowSink, ShadowTurnObserver

HANGUP = "मेरा फ़ोन बंद कर दीजिए"
HANGUP_NFC = "मेरा फ़ोन बंद कर दीजिए"
DNC = "प्लीज़ इस नंबर पर अगली बार कॉल ना करना"
DNC_NFC = "प्लीज़ इस नंबर पर अगली बार कॉल ना करना"


@pytest.mark.parametrize("single,pair", [
    ("\u0958", "क़"), ("\u0959", "ख़"), ("\u095a", "ग़"), ("\u095b", "ज़"),
    ("\u095c", "ड़"), ("\u095d", "ढ़"), ("\u095e", "फ़"), ("\u095f", "य़"),
    ("\u09dc", "ড়"),
])
def test_canonically_equivalent_letters(single, pair):
    assert len(single) == 1 and len(pair) == 2
    assert caller_text(single) == pair
    assert caller_text(pair) is pair


@pytest.mark.parametrize("value", [None, "", "Copper archive.", HANGUP_NFC, "Crème"])
def test_already_canonical_returns_original(value):
    assert caller_text(value) is value


@pytest.mark.parametrize("source,expected", [
    ("\u0bc6\u0bbe", "\u0bca"),     # Tamil two-part vowel sign
    ("e\u0301", "\u00e9"),           # Latin accent composes
    ("\u0958\u00e9", "\u0915\u093c\u00e9"),
    ("\uff14\ufb01", "\uff14\ufb01"),  # full-width four and fi ligature
    ("\uff14\u0958\ufb01", "\uff14\u0915\u093c\ufb01"),
])
def test_caller_text_uses_canonical_composition(source, expected):
    assert caller_text(source) == expected


def test_config_text_shares_unchanged_subtrees_and_leaves_source_intact():
    marker = object()
    clean = {"choices": ["ready", 0, False, None, marker]}
    assert normalize_config_text(clean) is clean
    original = {"\u0958": [clean, {"alias": "e\u0301"}]}
    result = normalize_config_text(original)
    assert result == {"\u0915\u093c": [clean, {"alias": "\u00e9"}]}
    assert result["\u0915\u093c"][0] is clean
    assert original == {"\u0958": [clean, {"alias": "e\u0301"}]}
    assert normalize_config_text(result) is result


def store_choice(plane, label, *, previous_label=None):
    _, wf_id = _seed(plane)
    with plane() as session:
        workflow = session.get(Workflow, wf_id)
        for version, word in enumerate([previous_label, label], start=1):
            if word is None:
                continue
            workflow.version = version
            workflow.nodes = [
                {"id": "start", "kind": "start"},
                {"id": "choice", "kind": "intent", "config": {"prompt": "Which material?"}},
                {"id": "selected", "kind": "ask", "config": {
                    "question": "Which shelf?", "variable": "shelf",
                    "entity": {"dataType": "text", "synonyms": {"sample": [word]}},
                }},
                {"id": "other", "kind": "end", "config": {"text": "Another material."}},
            ]
            workflow.edges = [
                {"id": "entry", "from": "start", "to": "choice"},
                {"id": "match", "from": "choice", "to": "selected", "label": word},
                {"id": "fallback", "from": "choice", "to": "other", "label": "else"},
            ]
            if version == 1:
                _snapshot_revision(session, workflow, SimpleNamespace(id="usr_test"))
        session.commit()
    return wf_id


@pytest.mark.parametrize("pinned,expected", [(False, "काग़ज़"), (True, "फ़ाइल")])
def test_loader_caches_canonical_edges_and_synonyms(plane, monkeypatch, pinned, expected):
    wf_id = store_choice(plane, "काग़ज़", previous_label="फ़ाइल")
    pins = {wf_id: 1} if pinned else None
    args = ("tn_p", "bot_p", "pin flow", pins)
    loaded = workflow_engine.load_workflow_definition(*args)
    assert loaded["version"] == (1 if pinned else 2)
    assert loaded["edges"][1]["label"] == expected
    assert loaded["nodes"][2]["config"]["entity"]["synonyms"]["sample"] == [expected]
    monkeypatch.setattr("shared.db.mysql.get_sessionmaker", Mock(side_effect=AssertionError("cache miss")))
    assert workflow_engine.load_workflow_definition(*args) is loaded


@pytest.mark.parametrize("stored", ["काग़ज़", "काग़ज़"], ids=["stored-single", "stored-pair"])
@pytest.mark.parametrize("heard", ["काग़ज़", "काग़ज़"], ids=["heard-single", "heard-pair"])
async def test_configured_edge_matches_either_caller_spelling(engine, plane, stored, heard):
    store_choice(plane, stored)
    turn = dict(tenant_id="tn_p", bot_id="bot_p", session_id="fixture-paper", workflow_name="pin flow")
    opening = await engine.handle_turn_detailed(**turn, user_text="")
    assert opening["trace"] == ["start", "choice"]
    answer = await engine.handle_turn_detailed(**turn, user_text=caller_text(heard))
    assert answer["trace"] == ["choice", "selected"]
    assert answer["reply"] == "Which shelf?"


@pytest.mark.parametrize("detector,single,pair", [
    (detect_hangup, HANGUP, HANGUP_NFC), (detect_do_not_call, DNC, DNC_NFC),
])
def test_control_detection_at_the_canonical_boundary(detector, single, pair):
    assert not detector(single)
    assert caller_text(single) == pair
    assert detector(caller_text(single)) and detector(caller_text(pair))


def test_echo_reference_and_heard_words_share_keys_in_both_directions():
    single, pair = "काग़ज़ फ़ाइल मिली", "काग़ज़ फ़ाइल मिली"
    assert normalize_words(single) == normalize_words(pair)
    assert len(normalize_words(pair)) == 3
    for spoken, heard in ((pair, single), (single, pair)):
        reference = SpokenTextReference()
        reference.add(spoken)
        assert reference.is_echo(heard)


def test_frame_inventory_covers_caller_text_read_by_the_voice_runtime():
    root = Path(local.__file__).parent
    # Include the SDK frames used by the runtime, including names accessed via a module.
    used = set()
    for path in root.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom) and node.module == "pipecat.frames.frames":
                used.update(alias.name for alias in node.names)
            elif isinstance(node, ast.Attribute):
                used.add(node.attr)
    sdk_types = [getattr(sdk, name, None) for name in used]
    local_types = [cls for _, cls in inspect.getmembers(local, inspect.isclass)
                   if cls.__module__ == local.__name__]
    # These text-bearing frames carry the bot reply or its playout receipt.
    bot_text = {sdk.TextFrame, sdk.AggregatedTextFrame, sdk.LLMTextFrame, local.TranscriptPlayoutFrame}
    caller_frames = {cls for cls in [*sdk_types, *local_types]
                     if inspect.isclass(cls) and issubclass(cls, sdk.Frame) and cls not in bot_text
                     and any(field.name == "text" for field in fields(cls))}
    assert caller_frames == set(CALLER_TRANSCRIPT_FRAMES)


async def test_output_wrapper_preserves_frame_identity_metadata_order_and_direction():
    service = FrameProcessor()
    original_push = AsyncMock()
    service.push_frame = original_push
    normalize_transcript_output(service)
    script = [
        (sdk.InterimTranscriptionFrame(HANGUP, "x", "first"), DOWN, HANGUP_NFC),
        (sdk.TextFrame(HANGUP), DOWN, HANGUP),
        (local.STTEagerEndOfTurnFrame(text=DNC, language="hi"), UP, DNC_NFC),
        (local.STTTurnResumedFrame(), UP, None),
        (sdk.TranscriptionFrame(DNC, "y", "last", finalized=True, result={"n": 2}), DOWN, DNC_NFC),
        (local.TranscriptPlayoutFrame(text=DNC), UP, DNC),
    ]
    for frame, direction, expected in script:
        before = vars(frame).copy()
        await service.push_frame(frame, direction)
        if expected is not None:
            before["text"] = expected
        assert vars(frame) == before
    assert [(id(sent.args[0]), sent.args[1]) for sent in original_push.await_args_list] == [
        (id(frame), direction) for frame, direction, _ in script
    ]


def assembly(monkeypatch, *, provider="mock", realtime=False, channel="browser"):
    settings = get_settings()
    monkeypatch.setattr(settings, "sarvam_realtime_stt", realtime)
    monkeypatch.setattr(settings, "voice_call_recording_enabled", False)
    monkeypatch.setenv("TEST_STT_REF", "offline-test-key")
    config = _config()
    config.stt.update(provider=provider, model="flux-general-en" if provider == "deepgram" else "saaras:v4")
    recorder = SessionRecorder("canonical-spelling-test", config)
    source, output = Wire(), CaptureOutput()
    worker, brain = build_voice_pipeline(
        config=config, transport=SimpleNamespace(input=lambda: source, output=lambda: output),
        recorder=recorder, transport_kind=channel,
    )
    return worker, brain, recorder


@pytest.mark.parametrize("channel", ["browser", "telephony"])
@pytest.mark.parametrize("provider,realtime,service", [
    ("sarvam", False, "EndpointedSarvamSTTService"), ("sarvam", True, "RealtimeSarvamSTTService"),
    ("deepgram", False, "EchoDeepgramFluxSTTService"), ("openai", False, "EchoSTTService"),
    ("whisper", False, "EchoSTTService"), ("assemblyai", False, "EchoSTTService"),
    ("mock", False, "EchoSTTService"),
])
async def test_only_stt_output_is_wrapped_in_original_pipeline(monkeypatch, channel, provider, realtime, service):
    worker, _, _ = assembly(monkeypatch, provider=provider, realtime=realtime, channel=channel)
    try:
        pipeline, = (proc for proc in worker.pipeline.processors if isinstance(proc, Pipeline))
        vad = [] if provider == "deepgram" else ["VADProcessor", "VADLatencyProbe", "VADConfidenceProbe"]
        # Telephony compares caller audio with the bot's own (on by default
        # since 2026-12-24); this test output has no write-path hook for it.
        echo = ["EchoReferenceTap"] if channel == "telephony" else []
        assert [type(p).__name__ for p in pipeline.processors] == [
            "PipelineSource", "Wire", "CallerAudioGate", *vad, service, "UserTurnProcessor",
            "ConversationBrain", "EchoTTSService", "LatencyFillerProcessor", "CaptureOutput",
            "ClosingPlaybackObserver", *echo, "PipelineSink",
        ]
        stt = next(proc for proc in pipeline.processors if type(proc).__name__ == service)
        assert stt.push_frame.__wrapped__ == type(stt).push_frame.__get__(stt)
    finally:
        await worker.pipeline.cleanup()


@pytest.mark.parametrize("provider,realtime", [
    ("sarvam", False), ("sarvam", True), ("deepgram", False), ("mock", False),
])
async def test_service_first_push_and_downstream_receive_canonical_text(monkeypatch, provider, realtime):
    worker, _, _ = assembly(monkeypatch, provider=provider, realtime=realtime)
    pipeline, = (proc for proc in worker.pipeline.processors if isinstance(proc, Pipeline))
    stt = next(p for p in pipeline.processors if type(p).__name__.endswith("STTService"))
    if realtime:
        stt._open_span(0.0)
    sink = ShadowSink()
    context = Mock(return_value=None)
    shadow = ShadowTurnObserver(context, ShadowLedger("segmented"), sink)
    deliveries = []
    observe = shadow.on_push_frame

    async def first_push(data):
        deliveries.append(("observer", data.source, data.frame.id, data.frame.text, data.first_push))
        await observe(data)

    next_proc = stt.next
    enqueue = next_proc.queue_frame

    async def receive(frame, direction):
        deliveries.append(("next", next_proc, frame.id, frame.text, direction))
        await enqueue(frame, direction)

    monkeypatch.setattr(shadow, "on_push_frame", first_push)
    monkeypatch.setattr(next_proc, "queue_frame", receive)
    try:
        # Install the SDK observer on the real adapter without opening a provider socket.
        await FrameProcessor.setup(stt, FrameProcessorSetup(
            clock=SystemClock(), task_manager=TaskManager(), pipeline_worker=worker, observer=shadow,
        ))
        frames = [sdk.InterimTranscriptionFrame(HANGUP, "x", "1"), sdk.TranscriptionFrame(HANGUP, "x", "2")]
        if provider == "deepgram":
            frames.append(local.STTEagerEndOfTurnFrame(text=HANGUP, language="hi"))
        for frame in frames:
            await stt.push_frame(frame)
            assert deliveries[-2:] == [
                ("observer", stt, frame.id, HANGUP_NFC, True),
                ("next", next_proc, frame.id, HANGUP_NFC, DOWN),
            ]
        assert sink.errors == 0
        assert context.call_args_list == [call(HANGUP_NFC)] * 2
        hashes = [r["text_hash"] for r in sink.records if r["kind"] in ("interim", "final")]
        assert hashes == [sha256(HANGUP_NFC.encode()).hexdigest()[:12]] * 2
    finally:
        await worker.pipeline.cleanup()


async def test_realtime_echo_is_dropped_inside_wrapped_adapter(monkeypatch):
    worker, _, recorder = assembly(monkeypatch, provider="sarvam", realtime=True)
    pipeline, = (proc for proc in worker.pipeline.processors if isinstance(proc, Pipeline))
    stt = next(p for p in pipeline.processors if type(p).__name__ == "RealtimeSarvamSTTService")
    try:
        stt._spoken_text.add(HANGUP_NFC)
        stt._bot_speaking = True
        stt._open_span(0.0)
        downstream = AsyncMock()
        monkeypatch.setattr(stt.next, "queue_frame", downstream)
        await stt.push_frame(sdk.TranscriptionFrame(HANGUP, "x", "1"))
        drops = [e for e in recorder.events if e["kind"] == "stt_realtime_transcript_dropped"]
        assert [(e["reason"], e["text"]) for e in drops] == [("echo_text", HANGUP_NFC)]
        downstream.assert_not_awaited()
    finally:
        await worker.pipeline.cleanup()


async def test_batch_result_is_canonical(monkeypatch):
    provider = AsyncMock()
    provider.transcribe.return_value = SimpleNamespace(text=HANGUP)
    monkeypatch.setattr("voice_runtime.pipeline.get_stt_provider", lambda _: provider)
    transcribe = build_batch_transcriber(_config())
    assert await transcribe(bytes(320), 16000, "hi-IN") == HANGUP_NFC
    provider.transcribe.assert_awaited_once()


@pytest.mark.parametrize("words", [HANGUP, HANGUP_NFC], ids=["single", "pair"])
async def test_unsupported_language_batch_reread_begins_hangup(monkeypatch, words):
    provider = AsyncMock()
    provider.transcribe.return_value = SimpleNamespace(text=words)
    monkeypatch.setattr("voice_runtime.pipeline.get_stt_provider", lambda _: provider)
    gate = _GateStub()
    brain = make_brain(gate=gate, batch_transcriber=build_batch_transcriber(_config()))
    gate.retained = (bytes(32000), 16000)
    handled = stub_turn_handler(brain)
    try:
        await _frame_in(brain, transcript("કાગળનું નમૂનું", language="gu-IN",
                                          language_code="gu-IN", language_probability=0.36))
        provider.transcribe.assert_awaited_once()
        assert handled == []
        assert [e["close"] for k, e in brain._recorder.events if k == "closing_started"] == ["hangup"]
    finally:
        brain.begin_shutdown()


@pytest.mark.parametrize("eager", [False, True], ids=["final", "eager"])
async def test_hangup_passes_through_assembled_pipeline(monkeypatch, eager):
    worker, brain, recorder = assembly(monkeypatch)
    # The recorder's in-memory behavior is real; persistence requires external services.
    monkeypatch.setattr(recorder, "_persist_event", AsyncMock())
    seen = asyncio.Event()
    record = recorder.add_event

    def observe(kind, **data):
        record(kind, **data)
        if kind == "closing_started":
            seen.set()

    monkeypatch.setattr(recorder, "add_event", observe)
    prefetch = Mock(side_effect=lambda **kw: seen.set())
    if eager:
        monkeypatch.setattr(brain, "_start_decision_prefetch", prefetch)
    decision = AsyncMock()
    monkeypatch.setattr(brain, "_take_decision", decision)
    frame = (local.STTEagerEndOfTurnFrame(text=HANGUP, language="hi") if eager
             else sdk.TranscriptionFrame(HANGUP, "caller", "test", finalized=True))
    running = asyncio.create_task(_run_worker(worker))
    try:
        async with asyncio.timeout(5):
            await worker.queue_frame(frame)
            await seen.wait()
            if eager:
                prefetch.assert_called_once_with(text_override=HANGUP_NFC)
                assert not any(e["kind"] == "closing_started" for e in recorder.events)
            else:
                assert [e["close"] for e in recorder.events if e["kind"] == "closing_started"] == ["hangup"]
                assert frame.text == HANGUP_NFC
            decision.assert_not_awaited()
    finally:
        await worker.cancel()
        await asyncio.wait_for(running, timeout=5)


@pytest.mark.parametrize("channel", ["studio", "whatsapp"])
async def test_typed_message_is_canonical_at_the_first_language_read(monkeypatch, channel):
    from backend.routers import testing
    from backend.whatsapp import chat

    class ReachedDetector(Exception):
        pass

    detector = Mock(side_effect=ReachedDetector)
    monkeypatch.setattr(testing, "detect_chat_language", detector)
    bot = SimpleNamespace(languages=[SimpleNamespace(language_code="hi-IN")])
    with pytest.raises(ReachedDetector):
        if channel == "studio":
            await testing.run_chat_turn(None, bot, testing.ChatTestRequest(message=DNC, language="hi-IN"))
        else:
            await chat._bot_turn(None, bot, SimpleNamespace(), SimpleNamespace(text=DNC),
                                 {"session_id": "fixture-session", "language": "hi-IN"})
    assert detector.call_args == call(DNC_NFC, "hi-IN", ["hi-IN"])


@pytest.mark.parametrize("followup", [False, True])
async def test_declared_workflow_dnc_survives_its_played_fence(followup):
    brain, flow, llm = await call_at_question(declares=True)
    llm.reply = "The removal request has been noted. Goodbye."
    brain._take_decision = AsyncMock(return_value=ConversationDecision(
        next_action="answer", signal="question", confidence=1))
    try:
        await brain._handle_turn("Please remove my number.")
        assert flow.calls[-1]["call_control"] == "do_not_call"
        first = fence(brain).token
        if followup:
            await brain.process_frame(sdk.BotStartedSpeakingFrame(), UP)
            await brain.process_frame(sdk.UserStartedSpeakingFrame(), DOWN)
            await brain.process_frame(sdk.InterruptionFrame(), DOWN)
            await brain.process_frame(sdk.BotStoppedSpeakingFrame(), UP)
            await brain.process_frame(sdk.UserStoppedSpeakingFrame(), DOWN)
            await brain._handle_turn("What happened to my request?")
            assert fence(brain).token != first
            assert llm.systems and any(isinstance(f, sdk.TextFrame) and f.text == llm.reply for f in brain._pushed)
            await played(brain, first)
            assert brain._workflow_close_task is None
        await finish_playback(brain)
        assert brain._recorder.disposition == "do_not_call"
        assert brain._recorder.call_state["last_disposition"] == "do_not_call"
        assert [e for k, e in brain._recorder.events if k == "call_completed_by_workflow"] == [
            {"workflow": flow.calls[-1]["workflow_name"], "disposition": "do_not_call"}]
        assert [f.reason for f in endings(brain)] == ["workflow_completed"]
    finally:
        await cleanup(brain)


async def test_flow_dnc_with_collection_policy_marks_closed_and_keeps_consent():
    brain, flow, _ = await call_at_question(declares=True)
    policy = CollectionCallPolicy(context=snapshot(), verified=True)
    brain._policy = policy
    try:
        await brain._handle_turn("Please remove my number.")
        assert flow.calls[-1]["call_control"] == "do_not_call"
        assert policy.disposition() != "do_not_call"
        assert policy.conversation_state() != CALL_COMPLETED
        await finish_playback(brain)
        assert policy.conversation_state() == CALL_COMPLETED
        assert brain._recorder.disposition == "do_not_call"
        assert brain._recorder.call_state["last_disposition"] == "do_not_call"
        assert [e for k, e in brain._recorder.events if k == "call_completed_by_workflow"] == [
            {"workflow": flow.calls[-1]["workflow_name"], "disposition": "do_not_call"}]
    finally:
        await cleanup(brain)


async def test_ordinary_flow_close_keeps_its_policy_disposition():
    brain = policy_brain(context=snapshot())
    brain._policy.wrong_party = True
    expected = brain._policy.disposition()
    assert expected and expected != "do_not_call"
    try:
        await brain._close_workflow_completed("sample_archive")
        await finish_playback(brain)
        assert brain._recorder.disposition == expected
        assert [e for k, e in brain._recorder.events if k == "call_completed_by_workflow"] == [
            {"workflow": "sample_archive", "disposition": expected}]
    finally:
        await cleanup(brain)
