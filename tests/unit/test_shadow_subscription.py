"""Frame delivery contracts for the shadow worker's Pipecat subscription."""

import asyncio
from importlib.metadata import version
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from pipecat.frames import frames
from pipecat.observers.base_observer import BaseObserver, FrameProcessed, FramePushed
from pipecat.pipeline.worker import PipelineWorker
from pipecat.pipeline.worker_observer import WorkerObserver
from pipecat.processors.frame_processor import FrameDirection
from pipecat.utils.asyncio.task_manager import TaskManager

from shared.config import get_settings
from tests.unit.test_turn_shadow import _replay, build, topology
from voice_runtime import pipeline, turn_shadow
from voice_runtime.turn_shadow import (
    ShadowLedger, ShadowPipelineWorker, ShadowSink, ShadowTurnObserver, SubscribingWorkerObserver,
)


class RecordingObserver(BaseObserver):
    def __init__(self, *, observe_every_push):
        super().__init__(observe_every_push=observe_every_push)
        self.events = []

    async def on_push_frame(self, data):
        self.events.append(("push", data.frame, data.direction, data.timestamp, data.first_push))

    async def on_process_frame(self, data):
        self.events.append(("process", data.frame, data.direction, data.timestamp))

    async def on_pipeline_started(self):
        self.events.append(("started",))


async def deliver_script(dispatcher, watched, unwatched, subclass):
    down, up = FrameDirection.DOWNSTREAM, FrameDirection.UPSTREAM
    await dispatcher.setup(TaskManager())
    try:
        await dispatcher.on_push_frame(FramePushed(None, None, watched, down, 1))
        await dispatcher.on_process_frame(FrameProcessed(None, watched, down, 2))
        await dispatcher.on_push_frame(FramePushed(None, None, watched, up, 3))
        await dispatcher.on_push_frame(FramePushed(None, None, unwatched, down, 4))
        await dispatcher.on_process_frame(FrameProcessed(None, unwatched, down, 5))
        await dispatcher.on_pipeline_started()
        await dispatcher.on_push_frame(FramePushed(None, None, subclass, up, 6))
        await asyncio.gather(*(proxy.queue.join() for proxy in dispatcher._proxies.values()))
    finally:
        await dispatcher.cleanup()


class DerivedStop(frames.VADUserStoppedSpeakingFrame):
    pass


async def test_non_subscribers_match_stock_delivery_and_order():
    observers = [RecordingObserver(observe_every_push=every) for every in (True, False)]
    script = (frames.VADUserStartedSpeakingFrame(), frames.Frame(), DerivedStop())
    await deliver_script(WorkerObserver(observers=observers), *script)
    expected = [observer.events.copy() for observer in observers]
    for observer in observers:
        observer.events.clear()
    await deliver_script(SubscribingWorkerObserver(observers=observers), *script)
    assert [observer.events for observer in observers] == expected
    assert [e[0] for e in expected[0]] == ["push", "process", "push", "push", "process", "started", "push"]
    assert expected[1] == [event for event in expected[0] if event[0] != "push" or event[-1]]


async def test_shadow_subscriber_receives_only_first_watched_pushes(monkeypatch):
    sink = ShadowSink()
    observer = ShadowTurnObserver(lambda _: None, ShadowLedger("segmented"), sink)
    pushes = AsyncMock(wraps=observer.on_push_frame)
    processed = AsyncMock(wraps=observer.on_process_frame)
    monkeypatch.setattr(observer, "on_push_frame", pushes)
    monkeypatch.setattr(observer, "on_process_frame", processed)
    watched, unwatched, subclass = frames.VADUserStartedSpeakingFrame(), frames.Frame(), DerivedStop()
    assert [observer.wants_frame(frame) for frame in (watched, unwatched, subclass)] == [True, False, True]

    await deliver_script(SubscribingWorkerObserver(observers=[observer]), watched, unwatched, subclass)
    assert [(c.args[0].frame, c.args[0].first_push) for c in pushes.await_args_list] == [
        (watched, True), (subclass, True),
    ]
    processed.assert_not_awaited()
    assert [r["kind"] for r in sink.records] == ["speech_open", "speech_close"]


@pytest.fixture
def settings(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "voice_call_recording_enabled", False)
    return settings


async def test_assembly_uses_subscriptions_only_for_shadow(settings, monkeypatch):
    monkeypatch.setattr(settings, "turn_policy", "legacy")
    legacy, _, _, _ = build()
    try:
        assert type(legacy) is PipelineWorker
        assert type(legacy._observer) is WorkerObserver
        legacy_topology = topology(legacy)
    finally:
        await legacy.pipeline.cleanup()

    monkeypatch.setattr(settings, "turn_policy", "shadow")
    shadow, _, _, _ = build()
    try:
        assert type(shadow) is ShadowPipelineWorker
        assert type(shadow._observer) is SubscribingWorkerObserver
        processors, observers = legacy_topology
        assert topology(shadow) == (processors, [observers[0], ShadowTurnObserver, *observers[1:]])
    finally:
        await shadow.pipeline.cleanup()


def without_receipt(records):
    return [{k: v for k, v in record.items() if k != "receipt_ns"} for record in records]


def comparable_sink(sink):
    summary = sink.summary()
    summary["decisions"] = without_receipt(summary["decisions"])
    return without_receipt(sink.records), summary


@pytest.mark.parametrize(("words", "missing_final"), [
    ("Please stop right there", False), ("stop", False), ("Please stop right there", True),
])
def test_replay_preserves_shadow_records_and_legacy_output(settings, monkeypatch, record_property, words, missing_final):
    legacy_frames, legacy_events, _ = _replay("legacy", settings, words, missing_final=missing_final)
    processed = []
    pushes = []
    original_push = ShadowTurnObserver.on_push_frame

    async def on_process(self, data):
        processed.append(data.frame.id)

    async def on_push(self, data):
        pushes.append((data.frame.id, type(data.frame), data.first_push))
        await original_push(self, data)

    monkeypatch.setattr(ShadowTurnObserver, "on_process_frame", on_process)
    monkeypatch.setattr(ShadowTurnObserver, "on_push_frame", on_push)
    with monkeypatch.context() as stock:
        stock.setattr(pipeline, "ShadowPipelineWorker", PipelineWorker)
        stock_frames, stock_events, stock_sink = _replay("shadow", settings, words, missing_final=missing_final)
    expected_pushes = [p for p in pushes if p[2] and any(base in turn_shadow._TYPES for base in p[1].__mro__)]
    assert processed and 0 < len(expected_pushes) < len(pushes)
    record_property("stock_deliveries", len(processed) + len(pushes))
    pushes.clear()
    processed.clear()

    sub_frames, sub_events, sub_sink = _replay("shadow", settings, words, missing_final=missing_final)
    assert sub_frames == stock_frames == legacy_frames
    assert sub_events == stock_events == legacy_events
    assert sub_sink.errors == stock_sink.errors == 0
    assert comparable_sink(sub_sink) == comparable_sink(stock_sink)
    assert processed == []
    assert pushes == expected_pushes
    record_property("subscribed_deliveries", len(pushes))


async def test_private_sdk_contract_and_reviewed_version(settings, monkeypatch):
    requires = (Path(__file__).resolve().parents[2] / "requirements.txt").read_text().splitlines()
    pin, = [line.removeprefix("pipecat-ai==") for line in requires if line.startswith("pipecat-ai==")]
    assert version("pipecat-ai") == pin == "1.13.0"
    monkeypatch.setattr(settings, "turn_policy", "legacy")
    worker, _, _, _ = build()
    try:
        observer = worker._observer
        assert type(observer) is WorkerObserver
        assert observer._observers and observer._proxies is None
        assert len(observer._frames_pushed) == 0
    finally:
        await worker.pipeline.cleanup()
