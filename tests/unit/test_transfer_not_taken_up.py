"""A silent switch leaves a live FreeSWITCH call in the bot's care."""
import asyncio
import inspect
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, call

import pytest
from pipecat.frames.frames import BotStoppedSpeakingFrame, EndWorkerFrame, OutputTransportMessageUrgentFrame
from pipecat.processors.frame_processor import FrameDirection

from shared.orchestration.router import RouteDecision, RouteKind
from tests.unit.test_brain_telephony_control import _WorkflowStub, make_brain
from tests.unit.test_freeswitch_transfer import CALL_UUID
from voice_runtime import freeswitch as fs
from voice_runtime.brain import withdraw_transfer
from voice_runtime.frames import WorkflowClosingFrame, WorkflowClosingPlayedFrame
from voice_runtime.telephony import FreeSwitchAudioForkSerializer


class _ScriptedESL:
    """Advance only the monitor's clock by the requested wait or to the next event."""

    def __init__(self):
        self.now = 0.0
        self.waits = []
        self.events = []

    async def next_event(self, timeout):
        assert timeout > 0, "monitor polled without advancing the clock"
        self.waits.append(timeout)
        if self.events and self.events[0][0] <= self.now + timeout:
            self.now, event = self.events.pop(0)
            return event
        self.now += timeout
        return None


@pytest.fixture
def switch(monkeypatch):
    client = _ScriptedESL()
    monkeypatch.setattr(fs, "time", SimpleNamespace(monotonic=lambda: client.now))
    settings = fs.get_settings()
    monkeypatch.setattr(settings, "freeswitch_transfer_take_up_seconds", 0.125)
    monkeypatch.setattr(settings, "freeswitch_transfer_monitor_max_seconds", 1.0)
    monkeypatch.setattr(settings, "freeswitch_transfer_ring_seconds", 2.0)
    return client


async def test_silent_switch_withdraws_once_at_the_deadline(switch, monkeypatch):
    recorder = SimpleNamespace(end_reason=None, transferred=True, flush_event=AsyncMock())
    at_hook = []

    async def withdrawn():
        at_hook.append((recorder.transferred, recorder.flush_event.await_args))
        recorder.transferred = False
        return True

    hook = AsyncMock(side_effect=withdrawn)
    # ESL setup consumes part of the time since the request.
    async def connect():
        switch.now += 0.03125

    monkeypatch.setattr(fs, "esl_configured", lambda: True)
    monkeypatch.setattr(fs, "ESLClient", lambda: SimpleNamespace(
        connect=connect, command=AsyncMock(), next_event=switch.next_event, close=AsyncMock(),
    ))
    monitor = fs.start_transfer_monitor(
        session_id="session-withdraw", call_uuid=CALL_UUID, recorder=recorder, on_not_taken_up=hook,
    )
    await monitor.task
    assert recorder.flush_event.await_args_list == [
        call("transfer_monitor_started", call_uuid=CALL_UUID),
        call("transfer_not_taken_up", state="requested", waited_s=0.125),
    ]
    hook.assert_awaited_once_with()
    assert recorder.transferred is False
    assert switch.waits == [0.09375]
    assert switch.now == 0.125

    recorder.transferred = True
    second = fs.start_transfer_monitor(
        session_id="session-withdraw", call_uuid=CALL_UUID, recorder=recorder, on_not_taken_up=hook,
    )
    assert second is not monitor
    await second.task
    assert hook.await_count == 2
    assert at_hook == [(True, call("transfer_monitor_started", call_uuid=CALL_UUID))] * 2
    assert recorder.transferred is False
    assert recorder.flush_event.await_args_list == [
        call("transfer_monitor_started", call_uuid=CALL_UUID),
        call("transfer_not_taken_up", state="requested", waited_s=0.125),
    ] * 2


async def test_fresh_handoff_can_start_while_withdrawal_event_is_persisting(switch, monkeypatch):
    writing_withdrawal = asyncio.Event()
    finish_write = asyncio.Event()
    resume_retry = asyncio.Event()
    session_id = "session-retry-during-write"

    async def flush(kind, **data):
        if kind == "transfer_not_taken_up" and not writing_withdrawal.is_set():
            writing_withdrawal.set()
            await finish_write.wait()
        elif kind == "transfer_monitor_started" and writing_withdrawal.is_set():
            await resume_retry.wait()

    recorder = SimpleNamespace(end_reason=None, transferred=True, flush_event=flush)

    async def withdraw():
        recorder.transferred = False
        return True

    def start():
        return fs.start_transfer_monitor(
            session_id=session_id, call_uuid=CALL_UUID, recorder=recorder, on_not_taken_up=withdraw,
        )

    monkeypatch.setattr(fs, "esl_configured", lambda: True)
    monkeypatch.setattr(fs, "ESLClient", lambda: SimpleNamespace(
        connect=AsyncMock(), command=AsyncMock(), next_event=switch.next_event, close=AsyncMock(),
    ))
    first = start()
    second = None
    try:
        await asyncio.wait_for(writing_withdrawal.wait(), timeout=2)
        assert not recorder.transferred
        recorder.transferred = True
        second = start()
        assert second is not first
        finish_write.set()
        await first.task
        assert fs._active_monitors[session_id] is second
    finally:
        finish_write.set()
        resume_retry.set()
        await first.task
        if second is not None:
            await second.task


@pytest.mark.parametrize("condition", ["session_ended", "initiated", "switch_confirms", "disabled", "no_hook"])
async def test_other_transfer_paths_keep_their_monitor(condition, switch, monkeypatch):
    recorder = SimpleNamespace(end_reason=None, transferred=True)
    hook = AsyncMock()
    if condition == "disabled":
        monkeypatch.setattr(fs.get_settings(), "freeswitch_transfer_take_up_seconds", 0)
    monitor = fs.FreeSwitchTransferMonitor(
        session_id="session-preserved", call_uuid=CALL_UUID, recorder=recorder,
        on_not_taken_up=None if condition == "no_hook" else hook,
    )
    # Capture even post-finalize records in memory.
    monitor._record = AsyncMock()
    monitor._store_summary = AsyncMock()
    initiated = {"Event-Name": "CUSTOM", "Unique-ID": CALL_UUID,
                 "Event-Subclass": "mod_audio_fork::transfer"}
    expected_state = "requested"
    expected_events = []
    if condition == "session_ended":
        recorder.end_reason = "transferred"
    elif condition == "initiated":
        monitor.machine.handle(initiated)
        expected_state = "initiated"
    elif condition == "switch_confirms":
        switch.events.append((0.0625, initiated))
        expected_state = "initiated"
        expected_events.append(call("transfer_initiated", state="initiated", source=initiated["Event-Subclass"]))

    await monitor._watch(switch)
    assert recorder.transferred is True
    hook.assert_not_awaited()
    assert monitor._record.await_args_list == [*expected_events, call("transfer_monitor_timeout", state=expected_state)]
    assert switch.now == 1.0
    if condition == "no_hook":
        assert switch.waits == [1.0]


async def test_disconnected_brain_keeps_transfer_while_finalize_is_pending(switch, monkeypatch):
    settings = fs.get_settings()
    monkeypatch.setattr(settings, "freeswitch_transfer_monitor_max_seconds", 31.0)
    monkeypatch.setattr(settings, "freeswitch_transfer_ring_seconds", 0.5)
    brain = make_brain()
    recorder = SimpleNamespace(end_reason=None, transferred=True, flush_event=AsyncMock())
    serializer = FreeSwitchAudioForkSerializer()
    start_hangup = Mock()

    async def try_withdraw():
        if recorder.end_reason is not None or not withdraw_transfer(brain):
            return False
        recorder.transferred = False
        serializer.transfer_withdrawn()
        start_hangup()
        return True

    hook = AsyncMock(side_effect=try_withdraw)
    monitor = fs.FreeSwitchTransferMonitor(
        session_id="session-disconnected", call_uuid=CALL_UUID, recorder=recorder, on_not_taken_up=hook,
    )
    try:
        brain._transfer_requested = True
        frame = OutputTransportMessageUrgentFrame(message={"type": "telephony_control", "event": "transfer"})
        assert await serializer.serialize(frame) is not None
        assert brain.begin_shutdown()
        await monitor._watch(switch)
        hook.assert_awaited_once_with()
        assert recorder.end_reason is None and recorder.transferred is True
        assert brain._transfer_requested
        assert await serializer.serialize(frame) is None
        start_hangup.assert_not_called()
        assert [event.args[0] for event in recorder.flush_event.await_args_list] == [
            "transfer_unconfirmed", "transfer_monitor_timeout",
        ]
        assert switch.waits == [0.125, 30.0, 0.875]
    finally:
        await brain.cleanup()


@pytest.mark.parametrize("closing, requested", [(False, False), (True, True), (True, False)])
def test_withdrawal_ignores_closed_calls_and_absent_requests(closing, requested):
    brain = SimpleNamespace(_closing=closing, _transfer_requested=requested, _arm_silence_timer=Mock())
    assert withdraw_transfer(brain) is False
    assert brain._transfer_requested is requested
    brain._arm_silence_timer.assert_not_called()


@pytest.mark.parametrize("next_action", ["workflow_end", "second_handoff"])
async def test_brain_resumes_after_withdrawal(next_action):
    workflow = _WorkflowStub({
        "reply": "All done.", "done": True, "status": "done", "source": "definition",
        "workflowId": "test", "trace": ["end"], "slots": {}, "handoffQueue": None,
    })
    brain = make_brain(workflow_engine=workflow)
    brain.create_task = asyncio.create_task
    handoff = RouteDecision(kind=RouteKind.HANDOFF, reason="agent_request")
    try:
        await brain._handle_handoff(handoff)
        await brain.process_frame(BotStoppedSpeakingFrame(), FrameDirection.UPSTREAM)
        assert brain._transfer_requested
        before_withdrawal = list(brain._pushed)
        assert withdraw_transfer(brain) is True
        assert not brain._transfer_requested
        timer = brain._silence_task
        assert timer is not None and not timer.done()
        assert withdraw_transfer(brain) is False
        assert brain._silence_task is timer
        assert brain._pushed == before_withdrawal

        if next_action == "workflow_end":
            await brain._handle_workflow(RouteDecision(kind=RouteKind.WORKFLOW, action="example"), "yes", 0.0)
            fence = next(frame for frame in brain._pushed if isinstance(frame, WorkflowClosingFrame))
            await brain.process_frame(WorkflowClosingPlayedFrame(token=fence.token), FrameDirection.UPSTREAM)
            await brain._workflow_close_task
            endings = [f.reason for f in brain._pushed if isinstance(f, EndWorkerFrame)]
            assert endings == ["workflow_completed"]
            assert all(kind != "close_skipped_transfer_pending" for kind, _ in brain._recorder.events)
        else:
            await brain._handle_handoff(handoff)
            await brain.process_frame(BotStoppedSpeakingFrame(), FrameDirection.UPSTREAM)
            assert brain._transfer_requested
            assert [n["event"] for n in brain._notified if n.get("type") == "telephony_control"] == [
                "transfer", "transfer",
            ]
    finally:
        await brain.cleanup()


async def test_same_serializer_sends_each_fresh_handoff_once():
    brain = make_brain()
    brain.create_task = asyncio.create_task
    serializer = FreeSwitchAudioForkSerializer()
    hook = AsyncMock()
    serializer.on_telephony_control = hook
    handoff = RouteDecision(kind=RouteKind.HANDOFF, reason="agent_request")
    try:
        for attempt in (1, 2):
            if attempt == 2:
                assert withdraw_transfer(brain)
                serializer.transfer_withdrawn()
            await brain._handle_handoff(handoff)
            await brain.process_frame(BotStoppedSpeakingFrame(), FrameDirection.UPSTREAM)
            controls = [n for n in brain._notified if n.get("type") == "telephony_control"]
            assert len(controls) == attempt
            frame = OutputTransportMessageUrgentFrame(message=controls[-1])
            wire = await serializer.serialize(frame)
            assert wire is not None
            assert json.loads(wire) == {"type": "transfer", "data": {"reason": "agent_request"}}
            assert await serializer.serialize(frame) is None
            assert hook.await_args_list == [call(control) for control in controls]
    finally:
        await brain.cleanup()


def test_call_host_wires_withdrawal_to_the_call_hangup_handler():
    from voice_runtime import app

    source = inspect.getsource(app._run_call)
    assert "on_not_taken_up=_on_transfer_not_taken_up" in source
    hook = source.split("async def _on_transfer_not_taken_up()", 1)[1].split("async def ", 1)[0]
    guard = "if recorder.end_reason is not None or not withdraw_transfer(brain):"
    clear = hook.index("recorder.transferred = False")
    rearm = hook.index("serializer.transfer_withdrawn()")
    assert hook.index(guard) < hook.index("return False") < clear < rearm
    assert "await " not in hook[hook.index(guard):clear]
    assert rearm < hook.index("start_hangup_monitor(") < hook.index("return True")
    for arg in ("session_id=session_id", "call_uuid=call_uuid", "recorder=recorder", "on_hangup=_end_call_on_hangup"):
        assert arg in hook
