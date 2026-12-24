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
    # Who ended a call that never reached an agent is not in the cause.
    ("abandoned", "NORMAL_CLEARING", False, "ended_before_answer"),
    ("abandoned", "ORIGINATOR_CANCEL", False, "ended_before_answer"),
    ("failed", "USER_BUSY", False, "agent_busy"),
    ("failed", "user_busy", False, "agent_busy"),
    ("failed", "CALL_REJECTED", False, "agent_rejected"),   # refused, not busy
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


def _ended(*events):
    machine = TransferStateMachine(CALL_UUID)
    for event in events:
        machine.handle(event)
    return machine.state, transfer_outcome(machine.state, machine.hangup_cause, ended_by=machine.ended_by)


def test_a_call_that_ended_before_an_agent_answered_is_not_a_failed_transfer():
    assert _ended(_lua_transfer("initiated"), _hangup("NORMAL_CLEARING")) == (
        "abandoned", "ended_before_answer",
    )


def test_the_caller_is_said_to_have_hung_up_only_when_the_switch_says_so():
    said = {"variable_sip_hangup_disposition": "recv_bye"}
    assert _ended(_lua_transfer("initiated"), _hangup("NORMAL_CLEARING", **said)) == (
        "abandoned", "caller_hung_up",
    )
    # The switch itself cleared the call (a dialplan giving up on the agent
    # leaves the same cause): not the caller.
    sent = {"variable_sip_hangup_disposition": "send_bye"}
    assert _ended(_lua_transfer("initiated"), _hangup("NORMAL_CLEARING", **sent)) == (
        "abandoned", "ended_before_answer",
    )


def test_busy_and_rejected_are_different_outcomes():
    assert _ended(_lua_transfer("initiated"), _hangup("USER_BUSY")) == ("failed", "agent_busy")
    assert _ended(_lua_transfer("initiated"), _hangup("CALL_REJECTED")) == ("failed", "agent_rejected")


def test_a_bridge_delivered_after_the_hangup_it_came_before_still_counts():
    machine = TransferStateMachine(CALL_UUID)
    machine.handle(_lua_transfer("initiated", seq="5"))
    assert machine.handle(_hangup("NORMAL_CLEARING", seq="9"))
    late = machine.handle(_bridge(seq="7"))                    # numbered before the hangup
    assert [record["kind"] for record in late] == ["transfer_connected"] and late[0]["late"] is True
    assert machine.state == "completed" and machine.settled
    assert transfer_outcome(machine.state, machine.hangup_cause) == "connected"
    # Nothing after that changes it: a second hangup report, a replayed bridge.
    assert machine.handle(_hangup("USER_BUSY", seq="11")) == []
    assert machine.handle(_bridge(seq="7")) == [] and machine.handle(_bridge(seq="6")) == []
    assert transfer_outcome(machine.state, machine.hangup_cause) == "connected"


def test_a_bridge_with_no_order_to_go_by_does_not_undo_an_ending():
    machine = TransferStateMachine(CALL_UUID)
    machine.handle(_hangup("USER_BUSY"))
    assert machine.handle(_bridge()) == []
    assert transfer_outcome(machine.state, machine.hangup_cause) == "agent_busy"


def test_a_successful_transfer_is_never_downgraded():
    machine = TransferStateMachine(CALL_UUID)
    machine.handle(_bridge(seq="3"))
    for cause in ("USER_BUSY", "CALL_REJECTED", "NO_ANSWER", "NORMAL_TEMPORARY_FAILURE"):
        machine.handle(_hangup(cause))
        assert transfer_outcome(machine.state, machine.hangup_cause) == "connected"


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


# ── every watch ends with an outcome ────────────────────────────────────────


async def test_a_watch_that_cannot_start_leaves_the_transfer_unconfirmed(switch, monkeypatch):
    client = SimpleNamespace(
        connect=AsyncMock(side_effect=fs.ProviderError("esl", "upstream", "unavailable")), close=AsyncMock(),
    )
    monkeypatch.setattr(fs, "ESLClient", lambda: client)
    recorder = _Recorder()
    await _run(switch, recorder, "s-unavailable")
    assert [kind for kind, _ in recorder.events] == ["transfer_monitor_unavailable"]
    assert recorder.transfer["outcome"] == "unconfirmed"
    assert recorder.transfer["outcome_reason"] == "monitor_unavailable"
    assert recorder.transfer["monitor_ended"] == "monitor_unavailable" and recorder.transfer["watching"] is False


@pytest.mark.parametrize("call_uuid,configured,detail", [
    (None, True, "missing or invalid call uuid"),
    ("not-a-uuid", True, "missing or invalid call uuid"),
    (CALL_UUID, False, "event socket not configured"),
])
async def test_a_transfer_that_cannot_be_watched_is_still_recorded(switch, monkeypatch, call_uuid, configured, detail):
    monkeypatch.setattr(fs, "esl_configured", lambda: configured)
    recorder = _Recorder()
    assert fs.start_transfer_monitor(session_id="s-none", call_uuid=call_uuid, recorder=recorder) is None
    assert recorder.events == [("transfer_monitor_unavailable", {"reason": detail})]
    assert recorder.transfer["outcome"] == "unconfirmed" and recorder.transfer["state"] == "requested"
    assert recorder.transfer["outcome_reason"] == "monitor_unavailable"


async def test_a_lost_event_socket_leaves_the_transfer_unconfirmed(switch):
    switch.next_event = AsyncMock(side_effect=fs.ProviderError("esl", "upstream", "disconnected"))
    recorder = _Recorder()
    monitor = await _run(switch, recorder, "s-lost")
    assert "transfer_monitor_disconnected" in [kind for kind, _ in recorder.events]
    assert monitor.outcome == "unconfirmed"
    assert recorder.transfer["outcome_reason"] == "monitor_disconnected" and recorder.transfer["watching"] is False


async def test_a_lost_event_socket_after_the_bridge_keeps_the_success(switch):
    calls = iter([_lua_transfer("initiated"), _bridge()])

    async def next_event(timeout):
        try:
            return next(calls)
        except StopIteration:
            raise fs.ProviderError("esl", "upstream", "disconnected") from None

    switch.next_event = next_event
    recorder = _Recorder()
    monitor = await _run(switch, recorder, "s-lost-after-bridge")
    assert monitor.outcome == "connected"
    assert recorder.transfer["outcome"] == "connected" and recorder.transfer["outcome_reason"] is None
    assert recorder.transfer["monitor_ended"] == "monitor_disconnected"


async def test_the_longest_watch_ending_first_leaves_the_transfer_unconfirmed(switch, monkeypatch):
    monkeypatch.setattr(fs.get_settings(), "freeswitch_transfer_monitor_max_seconds", 10)
    recorder = _Recorder()
    monitor = await _run(switch, recorder, "s-short-watch")
    kinds = [kind for kind, _ in recorder.events]
    assert "transfer_monitor_timeout" in kinds and "transfer_unconfirmed" not in kinds
    assert monitor.outcome == "unconfirmed" and recorder.transfer["outcome_reason"] == "monitor_timeout"


async def test_a_watch_that_fails_leaves_the_transfer_unconfirmed(switch, monkeypatch):
    switch.next_event = AsyncMock(side_effect=RuntimeError("boom"))
    recorder = _Recorder()
    monitor = await _run(switch, recorder, "s-error")
    assert monitor.outcome == "unconfirmed" and recorder.transfer["outcome_reason"] == "monitor_error"


async def test_while_it_is_watched_a_transfer_is_pending_and_says_so(switch):
    recorder = _Recorder()
    seen = []
    original = recorder.flush_event

    async def flush(kind, **data):
        seen.append((kind, dict(recorder.transfer or {})))
        await original(kind, **data)

    recorder.flush_event = flush
    switch.events = [(0.01, _lua_transfer("initiated")), (30.0, _hangup("CALL_REJECTED"))]
    await _run(switch, recorder, "s-watching")
    started = dict(seen)["transfer_monitor_started"]
    assert started["outcome"] == "pending" and started["watching"] is True
    assert recorder.transfer["outcome"] == "agent_rejected" and recorder.transfer["watching"] is False
    assert recorder.transfer["hangup_cause"] == "CALL_REJECTED"


async def test_a_bridge_handed_over_just_after_the_hangup_is_read(switch):
    recorder = _Recorder()
    switch.events = [
        (0.01, _lua_transfer("initiated", seq="1")),
        (20.0, _hangup("NORMAL_CLEARING", seq="9")),
        (20.2, _bridge(seq="7")),
    ]
    monitor = await _run(switch, recorder, "s-late-bridge")
    assert monitor.outcome == "connected" and recorder.transfer["agent_uuid"] == AGENT_UUID
    kinds = [kind for kind, _ in recorder.events]
    assert kinds.index("transfer_abandoned") < kinds.index("transfer_connected")
