"""Offline dispatch, cancellation and reconciliation through the real executor."""

import asyncio
import hashlib
import json
from unittest.mock import AsyncMock, Mock

import pytest

from shared import safe_http
from shared.orchestration.operation_reservations import InMemoryReservationStore, reservation_key
from shared.orchestration.tool_executor import ToolExecutor, get_tool_executor
from tests.unit.test_tool_executor import CONNECTION, _patch_connection


CALL = {
    "tenant_id": "t", "session_id": "s", "bot_id": "b", "tool": "update",
    "args": {"loan_account": "LN123456"}, "intent": "already_paid",
}
SUCCESS = {"status_code": 200, "body": {"data": {"status": "completed"}}}, None
KEY = reservation_key("t", "s", CONNECTION["id"], None, CALL["args"])


@pytest.fixture(autouse=True)
def connection(monkeypatch):
    connection = {**CONNECTION, "is_state_changing": True, "retries": 2, "secret_ref": None}
    _patch_connection(monkeypatch, connection)
    # Opt-in tests must never enter either Redis method.
    for name in ("_idempotency_get", "_idempotency_put"):
        monkeypatch.setattr(ToolExecutor, name, AsyncMock(side_effect=AssertionError(name)))
    return connection


async def test_legacy_concurrent_dispatches_both_send(monkeypatch):
    executor = ToolExecutor()
    records = {}
    monkeypatch.setattr(executor, "_idempotency_get", AsyncMock(side_effect=records.get))
    monkeypatch.setattr(executor, "_idempotency_put", AsyncMock(side_effect=records.__setitem__))
    both_sending = asyncio.Event()
    sends = 0

    async def request(conn, args, context):
        nonlocal sends
        sends += 1
        if sends == 2:
            both_sending.set()
        await both_sending.wait()
        return SUCCESS

    monkeypatch.setattr(executor, "_request", request)
    async with asyncio.timeout(5):
        results = await asyncio.gather(executor.execute(**CALL), executor.execute(**CALL))
    assert [r.status for r in results] == ["ok", "ok"]
    assert sends == 2
    assert len(records) == 1


async def test_two_dispatches_one_send_then_duplicate(monkeypatch):
    store = InMemoryReservationStore()
    first_executor, second_executor = ToolExecutor(store), ToolExecutor(store)
    sending, finish = asyncio.Event(), asyncio.Event()

    async def request(conn, args, context, *, single_attempt=False):
        assert single_attempt
        sending.set()
        await finish.wait()
        return SUCCESS

    send = AsyncMock(side_effect=request)
    monkeypatch.setattr(first_executor, "_request", send)
    monkeypatch.setattr(second_executor, "_request", send)
    async with asyncio.timeout(5):
        first = asyncio.create_task(first_executor.execute(**CALL))
        try:
            await sending.wait()
            pending = await second_executor.execute(**CALL)
        finally:
            finish.set()
            success = await first
    assert success.ok and success.status == "ok"
    assert not pending.ok and pending.status == "pending"
    assert pending.trace["reservation_state"] == "sent"
    replay = await second_executor.execute(**CALL)
    assert replay.ok and replay.status == "duplicate"
    assert replay.data == success.data and replay.mapped == success.mapped == {"payment_status": "completed"}
    assert replay.trace == {"request": {"args": success.trace["request"]["args"]}, "idempotent_replay": True}
    send.assert_awaited_once()


async def test_lost_completion_returns_result_and_blocks_resend(monkeypatch, caplog):
    store = InMemoryReservationStore()
    executor = ToolExecutor(store)
    send = AsyncMock(return_value=SUCCESS)
    monkeypatch.setattr(executor, "_request", send)
    monkeypatch.setattr(store, "complete", AsyncMock(side_effect=RuntimeError))
    result = await executor.execute(**CALL)
    assert result.ok and result.mapped == {"payment_status": "completed"}
    pending = await executor.execute(**CALL)
    assert pending.status == "pending" and pending.trace["reservation_state"] == "sent"
    assert "Could not complete sent tool reservation" in caplog.text
    send.assert_awaited_once()


@pytest.mark.parametrize("status", [0, 502, 504])
async def test_ambiguous_http_response_is_one_attempt(monkeypatch, status):
    fetch = Mock(return_value=safe_http.JsonResponse(status, False, 0, error="no reliable answer"))
    monkeypatch.setattr(safe_http, "fetch_json", fetch)
    executor = ToolExecutor(InMemoryReservationStore())
    result = await executor.execute(**CALL)
    assert not result.ok and result.status == "error" and result.error == "no reliable answer"
    pending = await executor.execute(**CALL)
    assert pending.status == "pending" and pending.trace["reservation_state"] == "unknown"
    fetch.assert_called_once()


@pytest.mark.parametrize("status", [400, 404, 409, 422, 429])
async def test_definite_failure_allows_new_owner_to_send(monkeypatch, status):
    store = InMemoryReservationStore()
    executor = ToolExecutor(store)
    reserve = AsyncMock(wraps=store.reserve)
    monkeypatch.setattr(store, "reserve", reserve)
    send = AsyncMock(side_effect=[({"status_code": status, "body": {}}, None), SUCCESS])
    monkeypatch.setattr(executor, "_request", send)
    failed = await executor.execute(**CALL)
    assert not failed.ok and failed.status == "error" and failed.error == f"HTTP {status}"
    assert store._records[KEY].state == "failed"
    assert (await executor.execute(**CALL)).ok
    owners = [call.args[1] for call in reserve.await_args_list]
    assert len(set(owners)) == send.await_count == 2


@pytest.mark.parametrize(("status", "overrides"), [
    (500, {}),
    (503, {}),
    (200, {"response_schema": {"required": ["receipt"]}}),
    (200, {"success_condition": "status==201"}),
])
async def test_possible_action_stays_unknown(monkeypatch, connection, status, overrides):
    connection.update(overrides)
    store = InMemoryReservationStore()
    executor = ToolExecutor(store)
    send = AsyncMock(return_value=({"status_code": status, "body": {}}, None))
    monkeypatch.setattr(executor, "_request", send)
    result = await executor.execute(**CALL)
    assert not result.ok and result.status == "error"
    assert store._records[KEY].state == "unknown"
    pending = await executor.execute(**CALL)
    assert pending.status == "pending" and pending.trace["reservation_state"] == "unknown"
    send.assert_awaited_once()


@pytest.mark.parametrize("status", [409, 502])
async def test_configured_success_replays_the_result(monkeypatch, connection, status):
    connection["success_condition"] = f"status=={status}"
    executor = ToolExecutor(InMemoryReservationStore())
    send = AsyncMock(return_value=({"status_code": status, "body": {"receipt": "done"}}, None))
    monkeypatch.setattr(executor, "_request", send)
    result = await executor.execute(**CALL)
    assert result.ok
    replay = await executor.execute(**CALL)
    assert replay.ok and replay.status == "duplicate" and replay.data == result.data
    send.assert_awaited_once()


@pytest.mark.parametrize("in_flight", [False, True])
async def test_cancel_before_mark_or_during_send(monkeypatch, in_flight):
    store = InMemoryReservationStore()
    executor = ToolExecutor(store)
    entered = asyncio.Event()

    async def block(*args, **kwargs):
        entered.set()
        await asyncio.Future()

    send = AsyncMock(side_effect=block if in_flight else None, return_value=SUCCESS)
    monkeypatch.setattr(executor, "_request", send)
    mark_sent = store.mark_sent
    if not in_flight:
        monkeypatch.setattr(store, "mark_sent", block)
    async with asyncio.timeout(5):
        task = asyncio.create_task(executor.execute(**CALL))
        try:
            await entered.wait()
            before_cancel = await executor.execute(**CALL)
            assert before_cancel.status == "pending"
            assert before_cancel.trace["reservation_state"] == ("sent" if in_flight else "reserved")
        finally:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
    if in_flight:
        after_cancel = await executor.execute(**CALL)
        assert after_cancel.status == "pending" and after_cancel.trace["reservation_state"] == "sent"
    else:
        assert KEY not in store._records
        send.assert_not_awaited()
        monkeypatch.setattr(store, "mark_sent", mark_sent)
        assert (await executor.execute(**CALL)).ok
    send.assert_awaited_once()


async def test_reserve_error_defers_even_if_the_write_already_happened(monkeypatch, caplog):
    store = InMemoryReservationStore()
    reserve = store.reserve

    async def lose_ack(key, owner):
        await reserve(key, owner)
        raise RuntimeError

    monkeypatch.setattr(store, "reserve", lose_ack)
    executor = ToolExecutor(store)
    send = AsyncMock(return_value=SUCCESS)
    monkeypatch.setattr(executor, "_request", send)
    result = await executor.execute(**CALL)
    assert (result.ok, result.status, result.error) == (False, "deferred", "This action could not be reserved.")
    assert caplog.messages == ["Could not reserve tool action"]
    assert KEY not in store._records
    send.assert_not_awaited()


@pytest.mark.parametrize("failure", ["before_mark", "lost_mark_ack", "during_request"])
async def test_exceptions_respect_the_send_boundary(monkeypatch, failure, caplog):
    store = InMemoryReservationStore()
    executor = ToolExecutor(store)
    mark_sent = store.mark_sent

    async def mark(key, owner):
        if failure == "before_mark":
            raise RuntimeError("mark failed")
        await mark_sent(key, owner)
        if failure == "lost_mark_ack":
            raise RuntimeError("ack lost")

    monkeypatch.setattr(store, "mark_sent", mark)
    send = AsyncMock(side_effect=RuntimeError("send interrupted"))
    monkeypatch.setattr(executor, "_request", send)
    if failure == "during_request":
        with pytest.raises(RuntimeError, match="send interrupted"):
            await executor.execute(**CALL)
    else:
        result = await executor.execute(**CALL)
        assert (result.ok, result.status, result.error) == (False, "deferred", "This action could not be reserved.")
        assert caplog.messages == ["Could not reserve tool action"]
        send.assert_not_awaited()
    if failure == "before_mark":
        assert KEY not in store._records
    else:
        pending = await executor.execute(**CALL)
        assert pending.status == "pending" and pending.trace["reservation_state"] == "sent"
    assert send.await_count == int(failure == "during_request")


async def test_operation_and_argument_identity(monkeypatch):
    executor = ToolExecutor(InMemoryReservationStore())
    send = AsyncMock(return_value=SUCCESS)
    monkeypatch.setattr(executor, "_request", send)
    for changes, expected in [
        ({"operation_id": "one"}, "ok"),
        ({"operation_id": "two"}, "ok"),
        ({"operation_id": "one", "args": {"loan_account": "different"}}, "duplicate"),
        ({"operation_id": "one", "session_id": "other"}, "ok"),
        ({"operation_id": "one", "tenant_id": "other"}, "ok"),
        ({}, "ok"),
        ({"args": {"loan_account": "different"}}, "ok"),
        ({}, "duplicate"),
    ]:
        assert (await executor.execute(**(CALL | changes))).status == expected
    assert send.await_count == 6
    digest = hashlib.sha256(json.dumps(CALL["args"], sort_keys=True, default=str).encode()).hexdigest()[:24]
    assert KEY == f"toolop:t:s:api_1:{digest}"
    assert reservation_key("t", "s", "c", "one", {}) == "toolop:t:s:c:one"
    assert reservation_key("a:b", "c", "d", "e", {}) != reservation_key("a", "b:c", "d", "e", {})


@pytest.mark.parametrize(("case", "status"), [
    ("read_only", "ok"), ("mock", "ok"), ("intent", "denied"), ("verification", "denied"),
    ("guardrail", "denied"), ("arguments", "invalid_args"), ("no_session", "ok"),
])
async def test_ineligible_paths_skip_reservation(monkeypatch, connection, case, status):
    store = InMemoryReservationStore()
    reserve = AsyncMock(wraps=store.reserve)
    monkeypatch.setattr(store, "reserve", reserve)
    executor = ToolExecutor(store)
    fetch = Mock(return_value=safe_http.JsonResponse(200, True, 0, body={}))
    monkeypatch.setattr(safe_http, "fetch_json", fetch)
    call = CALL.copy()
    if case == "read_only":
        connection["is_state_changing"] = False
    elif case == "mock":
        call["mock_results"] = {"update": {}}
    elif case == "intent":
        call["intent"] = "other"
    elif case == "verification":
        connection["require_confirmation"] = True
    elif case == "guardrail":
        guardrails = Mock()
        guardrails.check_tool_call.return_value.allowed = False
        guardrails.check_tool_call.return_value.reason = "blocked"
        call["guardrails"] = guardrails
    elif case == "arguments":
        call["args"] = {}
    elif case == "no_session":
        call["session_id"] = ""
        fetch.side_effect = [
            safe_http.JsonResponse(502, False, 0), safe_http.JsonResponse(504, False, 0),
            safe_http.JsonResponse(200, True, 0, body={}),
        ]
    assert (await executor.execute(**call)).status == status
    assert fetch.call_count == {"read_only": 1, "no_session": 3}.get(case, 0)
    reserve.assert_not_awaited()
    assert store._records == {}


@pytest.mark.parametrize("outcome", ["succeeded", "failed"])
async def test_reconcile_lost_response(monkeypatch, outcome):
    store = InMemoryReservationStore()
    executor = ToolExecutor(store)
    send = AsyncMock(side_effect=[(None, None), SUCCESS])
    monkeypatch.setattr(executor, "_request", send)
    assert (await executor.execute(**CALL)).status == "error"
    assert store._records[KEY].state == "unknown"
    payload = {"ok": True, "data": {"recovered": True}, "mapped": {"result": 7}}
    await store.reconcile(KEY, outcome, payload if outcome == "succeeded" else None)
    result = await executor.execute(**CALL)
    if outcome == "succeeded":
        assert result.status == "duplicate" and result.data == payload["data"] and result.mapped == payload["mapped"]
        send.assert_awaited_once()
    else:
        assert result.ok and result.status == "ok" and send.await_count == 2


async def test_stale_owner_cannot_change_a_later_dispatch():
    store = InMemoryReservationStore()
    await store.reserve(KEY, "first")
    await store.mark_sent(KEY, "first")
    await store.reconcile(KEY, "failed")
    _, acquired = await store.reserve(KEY, "second")
    assert acquired
    await store.release(KEY, "first")
    with pytest.raises(ValueError):
        await store.mark_sent(KEY, "first")
    await store.mark_sent(KEY, "second")
    with pytest.raises(ValueError):
        await store.complete(KEY, "first", "succeeded", {})
    await store.release(KEY, "second")
    assert store._records[KEY].state == "sent"


def test_default_executor_is_not_opted_in():
    assert get_tool_executor().reservations is None
