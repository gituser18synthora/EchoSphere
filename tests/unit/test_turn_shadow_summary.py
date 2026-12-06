"""Call-end shadow evidence and offline reporting entry points."""

import json
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from pipecat.frames import frames
from pipecat.observers.base_observer import FramePushed
from pipecat.processors.frame_processor import FrameDirection

from tests.unit.test_turn_admission_settings import _config
from tests.unit.test_turn_decisions import BASE_CONTEXT
from voice_runtime.recording import Mongo, SessionRecorder
from voice_runtime.turn_shadow import DECISION_KINDS, ShadowLedger, ShadowSink, ShadowTurnObserver


ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def transcripts(monkeypatch):
    store = AsyncMock()
    monkeypatch.setattr(Mongo, "transcripts", lambda: store)
    monkeypatch.setattr(SessionRecorder, "_write_control_plane_row", lambda *args: None)
    monkeypatch.setattr("shared.post_call.processor.enqueue_post_call", lambda *_: False)
    return store


def payload(store):
    return store.update_one.await_args.args[1]["$set"]


async def observe(recorder, frame_sequence, context=BASE_CONTEXT):
    recorder.turn_shadow = ShadowSink()
    observer = ShadowTurnObserver(lambda _: context, ShadowLedger("segmented"), recorder.turn_shadow)
    for index, frame in enumerate(frame_sequence):
        await observer.on_push_frame(FramePushed(None, None, frame, FrameDirection.DOWNSTREAM, index * 1_000_000))
    assert recorder.turn_shadow.errors == 0


async def test_finalize_summary_json_and_privacy(transcripts):
    recorder = SessionRecorder("summary", _config())
    first, second = "private first phrase", "secret last phrase"
    joined = f"{first} {second}"
    recorder.add_event("existing")
    await observe(recorder, [
        frames.BotStartedSpeakingFrame(), frames.VADUserStartedSpeakingFrame(), frames.UserStartedSpeakingFrame(),
        frames.TranscriptionFrame(first, "caller", "1"), frames.TranscriptionFrame(second, "caller", "2"),
        frames.InterruptionFrame(), frames.VADUserStoppedSpeakingFrame(), frames.UserStoppedSpeakingFrame(),
        frames.BotStoppedSpeakingFrame(), frames.EndFrame(),
    ], replace(BASE_CONTEXT, ask_options=(joined,)))
    await recorder.finalize()
    await recorder.finalize()
    transcripts.update_one.assert_awaited_once()
    existing, event = payload(transcripts)["events"]
    assert existing["kind"] == "existing" and event["kind"] == "turn_shadow_summary"
    assert event["terminal_seen"] is True and event["open_comparisons"] == 0
    assert event["dropped"] == event["errors"] == event["decisions_dropped"] == 0
    assert event["counts"]["final"] == 2
    kinds = {d["kind"] for d in event["decisions"]}
    assert {"interrupt_decision", "end_of_thought"} <= kinds <= DECISION_KINDS
    eot, = (d for d in event["decisions"] if d["kind"] == "end_of_thought")
    assert eot["features"]["word_count"] == len(joined.split())
    serialized = json.dumps(event, allow_nan=False)
    assert all(text not in serialized for text in (first, second, joined))


async def test_finalize_truncated_observation_keeps_open_comparison(transcripts):
    recorder = SessionRecorder("truncated", _config())
    await observe(recorder, [frames.BotStartedSpeakingFrame(), frames.VADUserStartedSpeakingFrame()])
    await recorder.finalize()
    event, = payload(transcripts)["events"]
    assert event["terminal_seen"] is False and event["open_comparisons"] == 1
    assert event["decisions"] == []


async def test_finalize_keeps_newest_decisions_and_counts_all_omissions(transcripts):
    recorder = SessionRecorder("bounded", _config())
    sink = recorder.turn_shadow = ShadowSink()
    for index in range(4005):
        sink.append({"kind": "guidance_opportunity", "timestamp": index, "decision": "suppress"})
    sink.append({"kind": "final", "word_count": 3})
    await recorder.finalize()
    event, = payload(transcripts)["events"]
    assert event["dropped"] == 6 and event["decisions_dropped"] == 3505
    assert event["counts"] == {"guidance_opportunity": 4005, "final": 1}
    assert [d["timestamp"] for d in event["decisions"]] == list(range(3505, 4005))


async def test_legacy_and_failed_summary_have_identical_payload(transcripts, monkeypatch, caplog):
    legacy = SessionRecorder("same-call", _config())
    broken = SessionRecorder("same-call", legacy.config)
    broken.control_plane_id = legacy.control_plane_id
    broken.started_at = legacy.started_at
    monkeypatch.setattr(time, "time", lambda: legacy.started_at + 10)
    legacy.add_event("existing")
    broken.events = list(legacy.events)
    await legacy.finalize()
    baseline = payload(transcripts)
    assert [event["kind"] for event in baseline["events"]] == ["existing"]

    class BrokenSink(ShadowSink):
        def counts(self):
            raise RuntimeError("private exception content")

    broken.turn_shadow = BrokenSink()
    await broken.finalize()
    await broken.finalize()
    assert transcripts.update_one.await_count == 2 and payload(transcripts) == baseline
    assert [record.message for record in caplog.records if record.name == "voice_runtime.recording"] == [
        "turn shadow summary unavailable"
    ]
    assert "private exception content" not in caplog.text


def run_script(name, folder, *args):
    subprocess.run([sys.executable, str(ROOT / "scripts" / name), "--output-dir", str(folder), *args],
                   cwd=ROOT, check=True, timeout=180, capture_output=True, text=True)


@pytest.mark.timing
def test_loop_lag_script_shape(tmp_path):
    run_script("turn_shadow_loop_lag.py", tmp_path, "--seconds", "2", "--calls", "1")
    data = json.loads((tmp_path / "loop_lag.json").read_text())
    assert [run["policy"] for run in data["runs"]] == ["legacy", "shadow", "shadow", "legacy"]
    for run in data["runs"]:
        assert run["calls"] == 1 and run["seconds"] == 2
        assert set(run["lag_ms"]) == {"p50", "p95", "p99", "max"}
        assert {"samples", "cpu_seconds", "max_rss_kib", "max_queue_depth", "sink_drops", "sink_errors"} <= run.keys()
    comparison, = data["comparisons"]
    assert set(comparison["p99_spread_ms"]) == set(comparison["policies"]) == {"legacy", "shadow"}
    assert comparison["verdict"] == "inconclusive"
    assert "inconclusive" in (tmp_path / "loop_lag.md").read_text()


@pytest.mark.timing
def test_report_script_shape(tmp_path):
    run_script("turn_shadow_report.py", tmp_path, "--smoke")
    data = json.loads((tmp_path / "report.json").read_text())
    assert "No real call was observed" in data["inputs"]
    assert {"sink_drops", "sink_errors"} <= data.keys()
    for mode in data["by_mode"].values():
        assert set(mode) == {"interrupt_decision.outcome", "end_of_thought.relation", "end_of_thought.reason",
                             "recovery_decision.outcome", "guidance_opportunity.decision", "unknown_terms"}
    assert {call["timing"] for call in data["calls"]} == {"scripted_observer", "injected_ledger"}
    assert all(set(call["relative_delay_ms"]) == {"p50", "p95", "max"} for call in data["calls"])
    assert "| legacy_redelivers_candidate_prompts |" in (tmp_path / "report.md").read_text()
