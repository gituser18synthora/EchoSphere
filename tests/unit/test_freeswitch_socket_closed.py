"""The switch closes the event socket while a call is being watched.

Production 2026-12-25 10:41: FreeSWITCH dropped every connection at once and
all eight gateway processes froze. ``StreamReader.readline`` returns ``b""``
immediately at end of stream; read as an empty message it was skipped and
read again, without ever yielding to the event loop.
"""

import asyncio

import pytest

import voice_runtime.freeswitch as fs
from shared.providers.base import ProviderError

CALL_UUID = "11111111-2222-3333-4444-555555555555"


class _ClosedReader:
    """End of stream. Fails the test instead of hanging it when read in a loop."""

    def __init__(self, first: bytes = b""):
        self._first = first
        self.reads = 0

    async def readline(self) -> bytes:
        self.reads += 1
        assert self.reads < 50, "the closed socket is read in a loop"
        line, self._first = self._first, b""
        return line


def _client(reader) -> fs.ESLClient:
    client = fs.ESLClient(host="127.0.0.1", port=1, password="x", timeout=0.5)
    client._reader = reader
    return client


@pytest.mark.parametrize("first", [b"", b"Content-Type: text/event-plain\n", b"Content-"])
def test_closed_socket_ends_the_wait_for_an_event(first):
    reader = _ClosedReader(first)
    with pytest.raises(ProviderError) as error:
        asyncio.run(_client(reader).next_event(timeout=5.0))
    assert error.value.category == "upstream"
    assert reader.reads <= 2


def _switch_that_goes_away(replies: int):
    async def serve(reader, writer):
        writer.write(b"Content-Type: auth/request\n\n")
        for _ in range(replies):
            while (await reader.readline()) not in (b"\n", b""):
                pass
            writer.write(b"Content-Type: command/reply\nReply-Text: +OK accepted\n\n")
            await writer.drain()
        writer.close()
    return serve


async def _run_monitor(monkeypatch, monitor, replies: int) -> list[tuple[str, dict]]:
    server = await asyncio.start_server(_switch_that_goes_away(replies), "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    real = fs.ESLClient
    seen: list[tuple[str, dict]] = []

    async def record(kind, **data):
        seen.append((kind, data))

    # A regression must fail here, not hang the run: count the reads.
    original = real._read_message
    reads = 0

    async def counted(self):
        nonlocal reads
        reads += 1
        assert reads < 50, "the closed socket is read in a loop"
        return await original(self)

    monkeypatch.setattr(real, "_read_message", counted)
    monkeypatch.setattr(fs, "ESLClient", lambda: real(host="127.0.0.1", port=port, password="x"))
    monitor._record = record
    async with server:
        await asyncio.wait_for(monitor.run(), timeout=5.0)
    return seen


def test_hangup_monitor_ends_when_the_switch_goes_away(monkeypatch):
    monitor = fs.FreeSwitchHangupMonitor(session_id="vs_t", call_uuid=CALL_UUID, recorder=None)
    seen = asyncio.run(_run_monitor(monkeypatch, monitor, replies=3))
    assert [kind for kind, _ in seen] == ["hangup_monitor_started", "hangup_monitor_disconnected"]


def test_transfer_monitor_ends_when_the_switch_goes_away(monkeypatch):
    monitor = fs.FreeSwitchTransferMonitor(session_id="vs_t", call_uuid=CALL_UUID, recorder=None)

    async def no_summary(**_):
        return None

    monitor._store_summary = no_summary
    seen = asyncio.run(_run_monitor(monkeypatch, monitor, replies=4))
    kinds = [kind for kind, _ in seen]
    assert kinds[:2] == ["transfer_monitor_started", "transfer_monitor_disconnected"]
    assert monitor.outcome == fs.TRANSFER_UNCONFIRMED


def test_socket_closed_before_the_login_is_an_unavailable_monitor(monkeypatch):
    monitor = fs.FreeSwitchHangupMonitor(session_id="vs_t", call_uuid=CALL_UUID, recorder=None)
    seen = asyncio.run(_run_monitor(monkeypatch, monitor, replies=0))
    assert [kind for kind, _ in seen] == ["hangup_monitor_unavailable"]
