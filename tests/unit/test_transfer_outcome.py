"""What became of a transfer is recorded in words a report can use, and is
not lost when the bot session ends before the switch reports it.

All events are scripted; no switch, no call."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tests.unit.test_freeswitch_transfer import (
    AGENT_UUID, CALL_UUID, _bridge, _hangup, _lua_transfer,
)
from tests.unit.test_transfer_not_taken_up import _ScriptedESL
from voice_runtime import freeswitch as fs
from voice_runtime.freeswitch import TransferStateMachine, transfer_outcome
from voice_runtime.recording import SessionRecorder


@pytest.mark.parametrize("state,cause,unconfirmed,outcome", [
    ("connected", None, False, "connected"),
    ("completed", "NORMAL_CLEARING", False, "connected"),
    ("completed", "USER_BUSY", False, "connected"),       # after a bridge, never a failure
    ("abandoned", "NORMAL_CLEARING", False, "caller_hung_up"),
    ("abandoned", "ORIGINATOR_CANCEL", False, "caller_hung_up"),
    ("failed", "USER_BUSY", False, "agent_busy"),
    ("failed", "user_busy", False, "agent_busy"),
    ("failed", "CALL_REJECTED", False, "agent_busy"),
    ("failed", "NO_ANSWER", False, "no_answer"),
    ("failed", "NO_USER_RESPONSE", False, "no_answer"),
    ("failed", "ALLOTTED_TIMEOUT", False, "no_answer"),
    ("failed", "NORMAL_TEMPORARY_FAILURE", False, "failed"),
    ("failed", "UNALLOCATED_NUMBER", False, "failed"),
    ("failed", None, False, "failed"),
    ("requested", None, False, "pending"),
    ("initiated", None, False, "pending"),
    ("initiated", None, True, "unconfirmed"),
    ("requested", None, True, "unconfirmed"),
])
def test_outcome_words(state, cause, unconfirmed, outcome):
    assert transfer_outcome(state, cause, unconfirmed=unconfirmed) == outcome


def _outcome_after(*events):
    machine = TransferStateMachine(CALL_UUID)
    for event in events:
        machine.handle(event)
    return machine.state, transfer_outcome(machine.state, machine.hangup_cause)


def test_agent_busy():
    assert _outcome_after(_lua_transfer("initiated"), _hangup("USER_BUSY")) == ("failed", "agent_busy")


def test_agent_unavailable():
    assert _outcome_after(_lua_transfer("initiated"), _hangup("NO_ANSWER")) == ("failed", "no_answer")


def test_successful_bridge_then_any_ending():
    assert _outcome_after(_lua_transfer("initiated"), _bridge()) == ("connected", "connected")
    assert _outcome_after(
        _lua_transfer("initiated"), _bridge(), _hangup("NORMAL_CLEARING"),
    ) == ("completed", "connected")


def test_caller_hangup_during_transfer_is_not_a_failed_transfer():
    assert _outcome_after(_lua_transfer("initiated"), _hangup("NORMAL_CLEARING")) == (
        "abandoned", "caller_hung_up",
    )


def test_duplicate_and_late_events_do_not_change_the_outcome():
    machine = TransferStateMachine(CALL_UUID)
    busy = _hangup("USER_BUSY", seq="7")
    assert machine.handle(busy) and machine.handle(busy) == []
    assert machine.handle(_bridge(seq="8")) == []
    assert transfer_outcome(machine.state, machine.hangup_cause) == "agent_busy"


# ── the monitor keeps the transcript's transfer field up to date ────────────


class _Recorder:
    """The recorder surface the monitor uses, before and after finalize."""

    def __init__(self):
        self.end_reason = None
        self.transferred = True
        self.transfer = None
        self.events = []
        self.config = SimpleNamespace(tenant_id="tn_test", bot_id="bot_test")
        self.persisted = asyncio.Event()

    async def flush_event(self, kind, **data):
        self.events.append((kind, data))

    def flush_event_soon(self, kind, **data):
        self.events.append((kind, data))

    async def wait_persisted(self, timeout=20.0):
        if self.end_reason is not None:
            await self.persisted.wait()


class _Collection:
    def __init__(self, log, name):
        self._log, self._name = log, name

    async def update_one(self, query, update, **kwargs):
        self._log.append((self._name, "update_one", update))

    async def insert_one(self, document):
        self._log.append((self._name, "insert_one", document))


@pytest.fixture
def switch(monkeypatch):
    client = _ScriptedESL()
    monkeypatch.setattr(fs, "time", SimpleNamespace(monotonic=lambda: client.now))
    settings = fs.get_settings()
    monkeypatch.setattr(settings, "freeswitch_transfer_take_up_seconds", 0)
    monkeypatch.setattr(settings, "freeswitch_transfer_monitor_max_seconds", 300.0)
    monkeypatch.setattr(settings, "freeswitch_transfer_ring_seconds", 120.0)
    monkeypatch.setattr(fs, "esl_configured", lambda: True)
    monkeypatch.setattr(fs, "ESLClient", lambda: SimpleNamespace(
        connect=AsyncMock(), command=AsyncMock(), next_event=client.next_event, close=AsyncMock(),
    ))
    client.writes = []
    from shared.db import mongo

    monkeypatch.setattr(mongo.Mongo, "transcripts", staticmethod(lambda: _Collection(client.writes, "transcripts")))
    monkeypatch.setattr(mongo.Mongo, "voice_events", staticmethod(lambda: _Collection(client.writes, "voice_events")))
    return client


async def _run(switch, recorder, session):
    monitor = fs.start_transfer_monitor(session_id=session, call_uuid=CALL_UUID, recorder=recorder)
    await monitor.task
    return monitor


async def test_busy_agent_is_recorded_with_its_outcome(switch):
    recorder = _Recorder()
    switch.events = [(0.01, _lua_transfer("initiated")), (45.0, _hangup("USER_BUSY"))]
    monitor = await _run(switch, recorder, "s-busy")
    assert monitor.outcome == "agent_busy"
    assert recorder.transfer["state"] == "failed" and recorder.transfer["outcome"] == "agent_busy"
    assert recorder.transfer["hangup_cause"] == "USER_BUSY"
    failed = [data for kind, data in recorder.events if kind == "transfer_failed"]
    assert failed == [{"state": "failed", "hangup_cause": "USER_BUSY", "outcome": "agent_busy"}]
    # The session was live: everything went through the recorder.
    assert switch.writes == []


async def test_transfer_in_progress_is_on_the_recorder_from_the_start(switch):
    recorder = _Recorder()
    switch.events = [(0.01, _lua_transfer("initiated")), (5.0, _bridge()), (60.0, _hangup("NORMAL_CLEARING"))]
    seen = []
    original = recorder.flush_event

    async def flush(kind, **data):
        seen.append((kind, dict(recorder.transfer or {})))
        await original(kind, **data)

    recorder.flush_event = flush
    await _run(switch, recorder, "s-bridge")
    by_kind = dict(seen)
    assert by_kind["transfer_initiated"]["outcome"] == "pending"
    assert recorder.transfer["outcome"] == "connected" and recorder.transfer["state"] == "completed"
    assert recorder.transfer["agent_uuid"] == AGENT_UUID


async def test_ring_window_without_bridge_or_hangup_is_stored_as_unconfirmed(switch, monkeypatch):
    monkeypatch.setattr(fs.get_settings(), "freeswitch_transfer_monitor_max_seconds", 200.0)
    recorder = _Recorder()
    switch.events = [(0.01, _lua_transfer("initiated"))]
    monitor = await _run(switch, recorder, "s-timeout")
    kinds = [kind for kind, _ in recorder.events]
    assert "transfer_unconfirmed" in kinds and "transfer_monitor_timeout" in kinds
    assert monitor.outcome == "unconfirmed"
    assert recorder.transfer["outcome"] == "unconfirmed" and recorder.transfer["state"] == "initiated"


async def test_outcome_after_the_session_ended_waits_for_the_transcript_write(switch):
    """The media socket closes right after the transfer message, so the bot
    session is usually finalizing when the switch reports the outcome. The
    late write must land after finalize's own write, not under it."""
    recorder = _Recorder()
    recorder.end_reason = "transferred"            # finalize has begun, not yet written
    switch.events = [(0.01, _lua_transfer("initiated")), (45.0, _hangup("USER_BUSY"))]
    monitor = fs.start_transfer_monitor(session_id="s-late", call_uuid=CALL_UUID, recorder=recorder)
    for _ in range(20):
        await asyncio.sleep(0)
    assert switch.writes == [] and not monitor.task.done()
    recorder.persisted.set()                        # the transcript document exists now
    await monitor.task
    pushed = [update["$push"]["events"]["kind"] for name, op, update in switch.writes
              if name == "transcripts" and "$push" in update]
    assert pushed == ["transfer_monitor_started", "transfer_initiated", "transfer_failed"]
    summaries = [update["$set"]["transfer"] for name, op, update in switch.writes
                 if name == "transcripts" and "$set" in update]
    assert summaries[-1]["outcome"] == "agent_busy" and summaries[-1]["hangup_cause"] == "USER_BUSY"


async def test_finalize_writes_the_transfer_summary_and_releases_late_writers(monkeypatch):
    writes = []
    from shared.db import mongo

    monkeypatch.setattr(mongo.Mongo, "transcripts", staticmethod(lambda: _Collection(writes, "transcripts")))
    recorder = SessionRecorder.__new__(SessionRecorder)
    recorder.end_reason = "transferred"
    recorder._persisted = asyncio.Event()
    recorder.session_id = "s-final"
    waiter = asyncio.ensure_future(recorder.wait_persisted(timeout=5))
    await asyncio.sleep(0)
    assert not waiter.done()
    recorder._persisted.set()
    await waiter
    # Before finalize begins nobody waits.
    recorder.end_reason = None
    recorder._persisted = asyncio.Event()
    await asyncio.wait_for(recorder.wait_persisted(), 1)
