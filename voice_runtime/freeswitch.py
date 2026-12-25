"""FreeSWITCH integration.

Media: FreeSWITCH dialplans attach `mod_audio_stream` to the voice worker's
`/ws/telephony/freeswitch/{session_id}` endpoint. Caller audio is raw L16 at
8 kHz; bot audio uses the module's JSON/base64 ``streamAudio`` envelope.

Control: a minimal asyncio Event Socket Layer (ESL) client for call control —
transfer, hangup, originate — used by human-handoff and call-control routes.
Requires a reachable FreeSWITCH event socket (FREESWITCH_HOST/PORT + password
reference); every operation fails loudly when unconfigured, never fakes success.

Transfer lifecycle: :class:`FreeSwitchTransferMonitor` subscribes (per
transferred call) to the events the blind-transfer flow actually produces —
``CHANNEL_BRIDGE`` / ``CHANNEL_UNBRIDGE`` / ``CHANNEL_HANGUP_COMPLETE`` plus
the two ``CUSTOM`` subclasses (``mod_audio_fork::transfer`` from the media
module, ``echosphere::transfer`` fired by ``voicebot.lua``) — and maps them
onto the call's existing event stream (SessionRecorder → ``voice_events`` /
transcript). FreeSWITCH has no ``CHANNEL_TRANSFER``/``CHANNEL_REDIRECT``
event types; a ``uuid_transfer`` keeps the caller's channel uuid, so every
event stays keyed to the uuid the webhook minted the session with.

Hangup lifecycle: :class:`FreeSwitchHangupMonitor` (one per FreeSWITCH call,
started at call start) follows the caller channel's teardown —
``CHANNEL_HANGUP`` → ``CHANNEL_HANGUP_COMPLETE`` → ``CHANNEL_DESTROY`` — so
the platform knows when AND why a call ended straight from FreeSWITCH,
independent of the media WebSocket closing. The raw ``Hangup-Cause`` (plus
the SIP hangup disposition, which says which side sent the BYE) is
normalized into the platform's disconnect vocabulary by
:func:`normalize_disconnect`. ``CHANNEL_UNBRIDGE`` is deliberately not part
of this subscription: the bot leg is a media fork, not a bridged channel, so
unbridge only occurs inside the transfer flow — where the transfer monitor
already interprets it with the context it needs.
"""

import asyncio
import logging
import re
import time
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from urllib.parse import unquote

from shared import transfer_outcomes as _outcomes
from shared.config import get_settings
from shared.providers.base import ProviderError

logger = logging.getLogger(__name__)

# The channel uuid arrives from the signed webhook (voicebot_webhook.py sends
# FreeSWITCH's own uuid) and is embedded into ESL command lines, so only a
# strict uuid shape is ever accepted — anything else disables call control
# for that call rather than risking command injection.
_CALL_UUID = re.compile(r"^[0-9a-fA-F][0-9a-fA-F-]{7,63}$")


def valid_call_uuid(value) -> bool:
    return bool(value) and isinstance(value, str) and bool(_CALL_UUID.match(value))


def esl_configured() -> bool:
    """Whether an ESL password is resolvable — the deployment's opt-in."""
    settings = get_settings()
    try:
        return bool(settings.resolve_secret(settings.freeswitch_password_reference))
    except Exception:  # noqa: BLE001 — a broken reference means "not configured"
        return False


def parse_event(body: str) -> dict[str, str]:
    """Parse a ``text/event-plain`` payload into a flat header dict.

    Header values are URL-encoded by FreeSWITCH; an optional event body
    (custom events may carry one) is preserved under ``_event_body``.
    """
    headers: dict[str, str] = {}
    lines = body.split("\n")
    body_start = len(lines)
    for index, line in enumerate(lines):
        if not line.strip():
            body_start = index + 1
            break
        if ":" in line:
            key, value = line.split(":", 1)
            headers[key.strip()] = unquote(value.strip())
    rest = "\n".join(lines[body_start:]).strip()
    if rest:
        headers["_event_body"] = rest
    return headers


class ESLClient:
    """Minimal FreeSWITCH event-socket client (inbound mode)."""

    def __init__(self, host: str | None = None, port: int | None = None,
                 password: str | None = None, timeout: float = 5.0) -> None:
        settings = get_settings()
        self._host = host or settings.freeswitch_host
        self._port = port or settings.freeswitch_port
        self._password = password or settings.resolve_secret(
            settings.freeswitch_password_reference
        )
        self._timeout = timeout
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._lock = asyncio.Lock()

    async def _read_message(self) -> dict[str, str]:
        headers: dict[str, str] = {}
        while True:
            raw = await self._reader.readline()
            if not raw:
                # The switch closed the socket. A read at end of stream
                # returns at once and never yields to the event loop, so
                # taking it for an empty message made ``next_event`` spin:
                # the whole process froze and leaked one cancelled timer per
                # turn (production 2026-12-25: 8 gateways, 31 GB in 5 min).
                raise ProviderError(
                    "freeswitch", "upstream", "event socket closed by the switch"
                )
            line = raw.decode().rstrip("\n")
            if not line:
                break
            if ":" in line:
                key, value = line.split(":", 1)
                headers[key.strip()] = value.strip()
        length = int(headers.get("Content-Length", 0))
        if length:
            headers["_body"] = (await self._reader.readexactly(length)).decode()
        return headers

    async def connect(self) -> None:
        if not self._password:
            raise ProviderError("freeswitch", "auth", "FreeSWITCH password reference not set")
        try:
            self._reader, self._writer = await asyncio.wait_for(
                asyncio.open_connection(self._host, self._port), timeout=self._timeout
            )
            greeting = await asyncio.wait_for(self._read_message(), timeout=self._timeout)
            if greeting.get("Content-Type") != "auth/request":
                raise ProviderError("freeswitch", "upstream", "Unexpected ESL greeting")
            self._writer.write(f"auth {self._password}\n\n".encode())
            await self._writer.drain()
            reply = await asyncio.wait_for(self._read_message(), timeout=self._timeout)
            if "+OK" not in reply.get("Reply-Text", ""):
                raise ProviderError("freeswitch", "auth", "ESL authentication rejected")
        except (OSError, TimeoutError) as exc:
            raise ProviderError("freeswitch", "timeout", f"ESL connect failed: {exc}") from exc

    async def api(self, command: str) -> str:
        async with self._lock:
            if self._writer is None:
                await self.connect()
            self._writer.write(f"api {command}\n\n".encode())
            await self._writer.drain()
            reply = await asyncio.wait_for(self._read_message(), timeout=self._timeout)
            return reply.get("_body", "")

    async def command(self, command: str) -> dict[str, str]:
        """Non-api command (``event``/``filter``) — raises unless FS replies +OK.

        Only safe BEFORE events start flowing on this connection: once an
        ``event`` subscription is active, interleaved events would be read as
        the reply. Subscribe with filters first, ``event`` last.
        """
        async with self._lock:
            if self._writer is None:
                await self.connect()
            self._writer.write(f"{command}\n\n".encode())
            await self._writer.drain()
            reply = await asyncio.wait_for(self._read_message(), timeout=self._timeout)
            if "+OK" not in reply.get("Reply-Text", ""):
                raise ProviderError(
                    "freeswitch", "upstream",
                    f"command rejected: {command.split(' ', 1)[0]}",
                )
            return reply

    async def next_event(self, timeout: float) -> dict[str, str] | None:
        """Next subscribed event as a flat header dict; None on timeout."""
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            try:
                message = await asyncio.wait_for(
                    self._read_message(), timeout=remaining
                )
            except asyncio.TimeoutError:
                return None
            except (OSError, asyncio.IncompleteReadError) as exc:
                raise ProviderError(
                    "freeswitch", "upstream", f"event socket closed: {exc}"
                ) from exc
            content_type = message.get("Content-Type", "")
            if content_type == "text/event-plain":
                return parse_event(message.get("_body", ""))
            if content_type == "text/disconnect-notice":
                raise ProviderError(
                    "freeswitch", "upstream", "event socket disconnected"
                )
            # Command replies/heartbeats interleaved with events: skip.

    async def transfer(self, call_uuid: str, destination: str) -> None:
        result = await self.api(f"uuid_transfer {call_uuid} {destination}")
        if "+OK" not in result:
            raise ProviderError("freeswitch", "upstream", f"transfer failed: {result[:120]}")

    async def hangup(self, call_uuid: str, cause: str = "NORMAL_CLEARING") -> None:
        result = await self.api(f"uuid_kill {call_uuid} {cause}")
        if "+OK" not in result:
            raise ProviderError("freeswitch", "upstream", f"hangup failed: {result[:120]}")

    async def originate(
        self, command_tail: str, *, job_uuid: str, timeout: float
    ) -> tuple[bool, str] | None:
        """Run ``originate …`` as a background job and wait for its outcome.

        ``bgapi`` returns at once; FreeSWITCH reports the result in a
        BACKGROUND_JOB event tagged with the job uuid WE choose (the
        ``Job-UUID`` header on the bgapi line), so the wait is bounded by
        ``timeout`` — a ringing phone takes far longer than this socket's
        reply timeout — and never by the originate's own ring time. The
        connection is single-purpose: filter on the job, subscribe, fire,
        wait. Returns ``(answered, detail)`` where ``detail`` is the new
        channel uuid or the hangup cause, or ``None`` when no result arrived
        within ``timeout`` (the originate itself keeps running on
        FreeSWITCH until its dialTimeout). Raises ProviderError when the
        socket, the auth or the command itself fails.
        """
        if not valid_call_uuid(job_uuid):
            raise ProviderError("freeswitch", "upstream", "invalid job uuid")
        if "\n" in command_tail or "\r" in command_tail:
            raise ProviderError("freeswitch", "upstream", "command contains a line break")
        from shared.esl_originate import parse_originate_result

        await self.command(f"filter Job-UUID {job_uuid}")
        await self.command("event plain BACKGROUND_JOB")
        early: tuple[bool, str] | None = None
        async with self._lock:
            self._writer.write(
                f"bgapi {command_tail}\nJob-UUID: {job_uuid}\n\n".encode()
            )
            await self._writer.drain()
            # The command/reply normally comes first; an event that races
            # it is remembered rather than mistaken for the reply.
            while True:
                reply = await asyncio.wait_for(self._read_message(), timeout=self._timeout)
                if reply.get("Content-Type") == "command/reply":
                    break
                if reply.get("Content-Type") == "text/event-plain":
                    event = parse_event(reply.get("_body", ""))
                    if event.get("Job-UUID") == job_uuid:
                        early = parse_originate_result(event.get("_event_body", ""))
        if "+OK" not in reply.get("Reply-Text", ""):
            raise ProviderError(
                "freeswitch", "upstream",
                f"bgapi rejected: {reply.get('Reply-Text', '')[:120]}",
            )
        if early is not None:
            return early
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            event = await self.next_event(remaining)
            if event is None:
                return None
            if (
                event.get("Event-Name") == "BACKGROUND_JOB"
                and event.get("Job-UUID") == job_uuid
            ):
                return parse_originate_result(event.get("_event_body", ""))

    async def health_check(self) -> dict:
        try:
            status = await self.api("status")
            return {"ok": "UP" in status, "detail": status.splitlines()[0] if status else ""}
        except ProviderError as exc:
            return {"ok": False, "error": exc.category}

    async def close(self) -> None:
        if self._writer is not None:
            self._writer.close()
            self._writer = None
            self._reader = None


async def _write_session_event(session_id: str, recorder, kind: str, data: dict) -> None:
    """One lifecycle event onto the call's existing event stream.

    Written through the SessionRecorder while the session is live, and
    directly to the same Mongo stores after finalize — transfer and hangup
    confirmations regularly land after the bot session is gone.
    """
    try:
        if recorder is not None and recorder.end_reason is None:
            await recorder.flush_event(kind, **data)
            return
        from shared.db.mongo import Mongo

        # Finalize has begun: its transcript write sets the whole events
        # list. A push that lands before that write is overwritten by it
        # (or finds no document at all), so wait for the write first.
        await _after_transcript_write(recorder)
        now = datetime.now(timezone.utc)
        await Mongo.voice_events().insert_one({
            "session_id": session_id,
            "tenant_id": recorder.config.tenant_id if recorder else None,
            "bot_id": recorder.config.bot_id if recorder else None,
            "kind": kind,
            "at": now,
            "data": data,
        })
        await Mongo.transcripts().update_one(
            {"session_id": session_id},
            {"$push": {"events": {"kind": kind, "at": now.isoformat(), **data}}},
        )
    except Exception:  # noqa: BLE001 — recording must never kill a monitor
        logger.warning("freeswitch lifecycle event write failed (%s)", kind)


async def _after_transcript_write(recorder) -> None:
    wait = getattr(recorder, "wait_persisted", None)
    if wait is not None:
        await wait()


# ── transfer lifecycle ────────────────────────────────────────────────────

# What became of a transfer, in the words a report needs. The switch tells
# us only how the CALLER's channel ended (the agent leg is dialled by the
# switch dialplan and is visible here only once it bridges), so "the agent
# was busy" is read from the hangup cause the switch put on that channel.
#
# Every transfer request ends on one of these words. ``pending`` is only
# ever the state of a transfer that is still being watched: once the watch
# is over, for whatever reason, a transfer with no bridge and no hangup seen
# is ``unconfirmed`` and ``outcome_reason`` says why nobody can tell.
TRANSFER_CONNECTED = _outcomes.CONNECTED
TRANSFER_AGENT_BUSY = _outcomes.AGENT_BUSY
TRANSFER_AGENT_REJECTED = _outcomes.AGENT_REJECTED
TRANSFER_NO_ANSWER = _outcomes.NO_ANSWER
TRANSFER_CALLER_HUNG_UP = _outcomes.CALLER_HUNG_UP
TRANSFER_ENDED_BEFORE_ANSWER = _outcomes.ENDED_BEFORE_ANSWER
TRANSFER_FAILED = _outcomes.FAILED
TRANSFER_UNCONFIRMED = _outcomes.UNCONFIRMED
TRANSFER_PENDING = _outcomes.PENDING

# Why an outcome is ``unconfirmed`` (or ``failed`` without a hangup cause).
REASON_RING_WINDOW = "no_bridge_in_ring_window"       # still watching, but an agent should have answered by now
REASON_MONITOR_UNAVAILABLE = "monitor_unavailable"    # the event socket could not be used at all
REASON_MONITOR_DISCONNECTED = "monitor_disconnected"  # the event socket was lost while watching
REASON_MONITOR_TIMEOUT = "monitor_timeout"            # the longest watch ended with nothing seen
REASON_MONITOR_ERROR = "monitor_error"                # the watch itself failed
REASON_NOT_TAKEN_UP = "not_taken_up"                  # the switch never acted on the request; it was withdrawn

_BUSY_CAUSES = {"USER_BUSY"}
_REJECTED_CAUSES = {"CALL_REJECTED"}
_NO_ANSWER_CAUSES = {
    "NO_ANSWER", "NO_USER_RESPONSE", "ALLOTTED_TIMEOUT", "RECOVERY_ON_TIMER_EXPIRE",
    "PROGRESS_TIMEOUT", "SUBSCRIBER_ABSENT",
}
TRANSFER_NOT_CONNECTED = _outcomes.NOT_CONNECTED


def transfer_outcome(
    state: str, hangup_cause: str | None = None, *, unconfirmed: bool = False,
    ended_by: str | None = None,
) -> str:
    """One word for how a transfer ended, from the monitor's state and the
    caller channel's hangup cause.

    ``ended_by`` is who ended the caller's channel as far as the switch
    said (``"caller"`` when the hangup came in from the caller's side). A
    call that ended before an agent answered is ``caller_hung_up`` only with
    that evidence: a normal clearing cause alone is also what a dialplan
    leaves when it gives up on the agent."""
    cause = (hangup_cause or "").upper()
    if state in ("connected", "completed"):
        return TRANSFER_CONNECTED
    if state == "abandoned":
        return TRANSFER_CALLER_HUNG_UP if ended_by == "caller" else TRANSFER_ENDED_BEFORE_ANSWER
    if state == "failed":
        if cause in _BUSY_CAUSES:
            return TRANSFER_AGENT_BUSY
        if cause in _REJECTED_CAUSES:
            return TRANSFER_AGENT_REJECTED
        if cause in _NO_ANSWER_CAUSES:
            return TRANSFER_NO_ANSWER
        return TRANSFER_FAILED
    return TRANSFER_UNCONFIRMED if unconfirmed else TRANSFER_PENDING


# Hangup causes that mean the caller (or the platform) simply ended the call
# while the agent leg was still being set up — a normal hangup, never a
# transfer failure.
_BENIGN_HANGUP_CAUSES = {
    "NORMAL_CLEARING", "ORIGINATOR_CANCEL", "BLIND_TRANSFER",
    "SYSTEM_SHUTDOWN", "MANAGER_REQUEST",
}


class TransferStateMachine:
    """Pure transfer-lifecycle tracker: FreeSWITCH events in, records out.

    States only move forward (requested → initiated → connected → terminal),
    which is what makes duplicate or replayed FreeSWITCH events idempotent:
    a transition to the current-or-earlier state is a no-op, and exact
    duplicate deliveries are additionally dropped by ``Event-Sequence``.

    The caller keeps their channel uuid across ``uuid_transfer``; the agent
    leg appears as ``Other-Leg-Unique-ID`` on the bridge event. Events for
    any other uuid are ignored — they belong to other calls.
    """

    _ORDER = {
        "requested": 0, "initiated": 1, "connected": 2,
        "completed": 3, "abandoned": 3, "failed": 3,
    }

    def __init__(self, call_uuid: str) -> None:
        self.call_uuid = (call_uuid or "").lower()
        self.state = "requested"
        self.agent_uuid: str | None = None
        self.hangup_cause: str | None = None
        #: "caller" when the switch said the hangup came in from the caller's
        #: side, "switch" when the switch sent it, None when it did not say.
        self.ended_by: str | None = None
        self._seen_sequences: set[str] = set()
        self._terminal_sequence: int | None = None

    @property
    def terminal(self) -> bool:
        return self._ORDER.get(self.state, 0) >= 3

    @property
    def settled(self) -> bool:
        """Nothing delivered later can change what happened: the caller
        reached an agent and the call is over."""
        return self.state == "completed"

    @staticmethod
    def _sequence(event: dict) -> int | None:
        try:
            return int(event.get("Event-Sequence") or "")
        except ValueError:
            return None

    def _advance(self, state: str) -> bool:
        if self.terminal or self._ORDER[state] <= self._ORDER.get(self.state, 0):
            return False
        self.state = state
        return True

    def handle(self, event: dict) -> list[dict]:
        """Fold one FreeSWITCH event in; return the records it produced.

        Each record carries ``kind`` (the voice-event name) plus its data.
        An ignored/duplicate/foreign event returns ``[]``.
        """
        sequence = event.get("Event-Sequence") or ""
        if sequence:
            if sequence in self._seen_sequences:
                return []  # exact duplicate delivery of the same event
            self._seen_sequences.add(sequence)
        name = event.get("Event-Name", "")
        uuid = (event.get("Unique-ID") or "").lower()
        other = (event.get("Other-Leg-Unique-ID") or "").lower()

        if name == "CUSTOM":
            return self._handle_custom(event, uuid)
        if name == "CHANNEL_BRIDGE":
            if self.call_uuid not in (uuid, other):
                return []
            agent = other if uuid == self.call_uuid else uuid
            if self.terminal and not self.settled:
                # The bridge, delivered after the hangup it came before (the
                # switch numbers its events): an agent did answer. Without
                # that order a bridge after the end of the call is ignored.
                at = self._sequence(event)
                if at is None or self._terminal_sequence is None or at >= self._terminal_sequence:
                    return []
                self.state = "completed"
                self.agent_uuid = agent or None
                return [{"kind": "transfer_connected", "agent_uuid": self.agent_uuid, "late": True}]
            if not self._advance("connected"):
                return []
            self.agent_uuid = agent or None
            return [{"kind": "transfer_connected", "agent_uuid": self.agent_uuid}]
        if name == "CHANNEL_UNBRIDGE":
            if self.call_uuid not in (uuid, other) or self.state != "connected":
                return []
            # Informational: the legs separated but the caller is still up
            # (agent hangup with the caller parked, or a re-route).
            return [{"kind": "transfer_unbridged"}]
        if name == "CHANNEL_HANGUP_COMPLETE":
            return self._handle_hangup(event, uuid)
        return []

    def _handle_custom(self, event: dict, uuid: str) -> list[dict]:
        subclass = event.get("Event-Subclass", "")
        if uuid != self.call_uuid:
            return []
        if subclass == "mod_audio_fork::transfer":
            # The media module accepted EchoSphere's transfer message — the
            # dialplan script is about to act on it.
            if self._advance("initiated"):
                return [{"kind": "transfer_initiated", "source": subclass}]
            return []
        if subclass == "echosphere::transfer":
            status = (event.get("Transfer-Status") or "").lower()
            destination = event.get("Transfer-Destination") or ""
            if status == "initiated":
                if self._advance("initiated"):
                    return [{
                        "kind": "transfer_initiated", "source": subclass,
                        "destination": destination,
                    }]
                return []
            if status == "failed":
                if self._advance("failed"):
                    return [{
                        "kind": "transfer_failed",
                        "destination": destination,
                        "detail": event.get("Transfer-Detail")
                        or "dialplan transfer failed",
                    }]
                return []
        return []

    def _handle_hangup(self, event: dict, uuid: str) -> list[dict]:
        cause = event.get("Hangup-Cause") or ""
        if uuid == self.call_uuid:
            if self.terminal:
                return []               # a second hangup report changes nothing
            self.hangup_cause = cause
            self._terminal_sequence = self._sequence(event)
            disposition = (event.get("variable_sip_hangup_disposition") or "").lower()
            if disposition.startswith("recv"):
                self.ended_by = "caller"
            elif disposition.startswith("send"):
                self.ended_by = "switch"
            if self.state == "connected":
                # The caller spoke to the agent; however the call ended, the
                # transfer itself succeeded — never a failure.
                if self._advance("completed"):
                    return [{"kind": "transfer_completed", "hangup_cause": cause}]
                return []
            if cause in _BENIGN_HANGUP_CAUSES:
                # Caller (or platform) hung up while the agent leg was still
                # being set up: a normal hangup during transfer, not a failure.
                if self._advance("abandoned"):
                    return [{"kind": "transfer_abandoned", "hangup_cause": cause}]
                return []
            if self._advance("failed"):
                return [{"kind": "transfer_failed", "hangup_cause": cause}]
            return []
        if uuid and uuid == self.agent_uuid and not self.terminal:
            # The agent leg ended while the caller is still up (agent hangup,
            # queue re-route). Informational — the caller leg decides the
            # terminal state.
            return [{"kind": "transfer_agent_leg_ended", "hangup_cause": cause}]
        return []


class FreeSwitchTransferMonitor:
    """Tracks one transferred call over a dedicated ESL connection.

    Started when EchoSphere puts the transfer message on the media socket.
    Writes lifecycle records through the call's SessionRecorder while the
    session is live, and directly to the same Mongo stores after finalize —
    transfer connect/complete usually lands after the bot session is gone.
    """

    # Everything the blind-transfer flow can produce, and nothing more.
    EVENTS = ("CHANNEL_BRIDGE CHANNEL_UNBRIDGE CHANNEL_HANGUP_COMPLETE "
              "CUSTOM mod_audio_fork::transfer echosphere::transfer")

    def __init__(
        self, *, session_id: str, call_uuid: str, recorder,
        on_not_taken_up: Callable[[], Awaitable[bool]] | None = None,
    ) -> None:
        settings = get_settings()
        self.session_id = session_id
        self.machine = TransferStateMachine(call_uuid)
        self._recorder = recorder
        self._on_not_taken_up = on_not_taken_up
        self._requested_at = time.monotonic()
        self._take_up_seconds = settings.freeswitch_transfer_take_up_seconds
        self._ring_seconds = float(settings.freeswitch_transfer_ring_seconds)
        self._max_seconds = float(settings.freeswitch_transfer_monitor_max_seconds)
        self._unconfirmed = False
        #: Why the outcome cannot be told, once that is so (REASON_*).
        self._reason: str | None = None
        #: The watch is over (for REASON_* in ``_reason``, or with an outcome).
        self._ended = False
        self.task: asyncio.Task | None = None

    async def _end_without_outcome(self, reason: str) -> None:
        """The watch is over. A transfer that reached an agent, or whose
        ending was seen, keeps that outcome; any other is unconfirmed from
        now on, with the reason nobody can tell."""
        self._ended = True
        if not self.machine.terminal and self.machine.state != "connected":
            self._unconfirmed = True
            self._reason = reason
        await self._store_summary(monitor_ended=reason)

    async def run(self) -> None:
        client = ESLClient()
        try:
            # On the recorder before anything can fail: a transfer that was
            # requested is never without a record.
            await self._store_summary()
            try:
                await client.connect()
                # Filters first (nothing can match yet), subscription last —
                # replies stay unambiguous. Both filters are needed: the
                # caller keeps their uuid; bridge/hangup events for the agent
                # leg reference it as the other leg.
                await client.command(f"filter Unique-ID {self.machine.call_uuid}")
                await client.command(
                    f"filter Other-Leg-Unique-ID {self.machine.call_uuid}"
                )
                await client.command(f"event plain {self.EVENTS}")
            except ProviderError as exc:
                logger.warning(
                    "transfer monitor unavailable for %s: %s", self.session_id, exc
                )
                await self._record("transfer_monitor_unavailable", reason=str(exc))
                await self._end_without_outcome(REASON_MONITOR_UNAVAILABLE)
                return
            await self._record(
                "transfer_monitor_started", call_uuid=self.machine.call_uuid
            )
            await self._watch(client)
        except Exception:  # noqa: BLE001 — the monitor must never crash the worker
            logger.exception("transfer monitor crashed for %s", self.session_id)
            await self._end_without_outcome(REASON_MONITOR_ERROR)
        finally:
            await client.close()

    async def _watch(self, client: ESLClient) -> None:
        started = time.monotonic()
        ring_expired_noted = False
        on_not_taken_up = self._on_not_taken_up
        while not self.machine.terminal:
            now = time.monotonic()
            elapsed = now - started
            if elapsed >= self._max_seconds:
                await self._record(
                    "transfer_monitor_timeout", state=self.machine.state
                )
                await self._end_without_outcome(REASON_MONITOR_TIMEOUT)
                return
            timeout = min(30.0, self._max_seconds - elapsed)
            recorder = self._recorder
            if (on_not_taken_up is not None and self._take_up_seconds > 0
                    and self.machine.state == "requested" and recorder is not None and recorder.end_reason is None):
                waited = now - self._requested_at
                if waited >= self._take_up_seconds:
                    if await on_not_taken_up():
                        # The host can send another transfer while this event is being persisted.
                        self._release_session()
                        await self._record("transfer_not_taken_up", state=self.machine.state,
                                           waited_s=round(waited, 3))
                        await self._end_without_outcome(REASON_NOT_TAKEN_UP)
                        return
                    on_not_taken_up = None
                    continue
                timeout = min(timeout, self._take_up_seconds - waited)
            try:
                event = await client.next_event(timeout=timeout)
            except ProviderError as exc:
                await self._record(
                    "transfer_monitor_disconnected",
                    state=self.machine.state, detail=str(exc),
                )
                await self._end_without_outcome(REASON_MONITOR_DISCONNECTED)
                return
            if (
                not ring_expired_noted
                and self.machine.state in ("requested", "initiated")
                and time.monotonic() - started >= self._ring_seconds
            ):
                # No agent bridge and no hangup yet: flag it (queue hold can
                # legitimately take longer, so keep watching).
                ring_expired_noted = True
                self._unconfirmed = True
                self._reason = REASON_RING_WINDOW
                await self._record(
                    "transfer_unconfirmed",
                    state=self.machine.state,
                    waited_s=round(time.monotonic() - started),
                )
                await self._store_summary()
            if event is None:
                continue
            await self._fold(event)
        self._ended = True
        await self._store_summary()
        if not self.machine.settled:
            await self._late_bridge(client)

    async def _fold(self, event: dict) -> None:
        records = self.machine.handle(event)
        for record in records:
            data = dict(record)
            kind = data.pop("kind")
            if self.machine.terminal and kind in (
                "transfer_completed", "transfer_abandoned", "transfer_failed",
            ):
                data["outcome"] = self.outcome
            await self._record(kind, state=self.machine.state, **data)
        if records:
            await self._store_summary()

    async def _late_bridge(self, client: ESLClient) -> None:
        """The call ended with no bridge seen. Events are not always handed
        over in the order they happened: a bridge the switch numbered before
        the hangup, arriving just after it, still means an agent answered."""
        deadline = time.monotonic() + _LATE_EVENT_SECONDS
        while not self.machine.settled:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            try:
                event = await client.next_event(timeout=remaining)
            except ProviderError:
                return
            if event is not None:
                await self._fold(event)

    def _release_session(self) -> None:
        if _active_monitors.get(self.session_id) is self:
            del _active_monitors[self.session_id]

    async def _record(self, kind: str, **data) -> None:
        """One transfer event onto the call's existing event stream."""
        await _write_session_event(self.session_id, self._recorder, kind, data)

    @property
    def outcome(self) -> str:
        return transfer_outcome(
            self.machine.state, self.machine.hangup_cause, unconfirmed=self._unconfirmed,
            ended_by=self.machine.ended_by,
        )

    async def _store_summary(self, *, monitor_ended: str | None = None) -> None:
        """Current transfer state as a queryable field on the transcript."""
        outcome = self.outcome
        summary = transfer_summary(
            state=self.machine.state, outcome=outcome,
            reason=self._reason if outcome in (TRANSFER_UNCONFIRMED, TRANSFER_PENDING) else None,
            call_uuid=self.machine.call_uuid, agent_uuid=self.machine.agent_uuid,
            hangup_cause=self.machine.hangup_cause, ended_by=self.machine.ended_by,
            watching=not self._ended, monitor_ended=monitor_ended,
        )
        recorder = self._recorder
        try:
            if recorder is not None:
                # Kept on the recorder too: finalize writes it with the
                # transcript, so a summary stored before the transcript
                # document exists is not lost.
                recorder.transfer = summary
                if recorder.end_reason is None:
                    return
                await _after_transcript_write(recorder)
            from shared.db.mongo import Mongo

            await Mongo.transcripts().update_one(
                {"session_id": self.session_id},
                {"$set": {"transfer": summary}},
            )
        except Exception:  # noqa: BLE001
            logger.warning("transfer summary write failed for %s", self.session_id)


def transfer_summary(
    *, state: str, outcome: str, reason: str | None = None, call_uuid: str | None = None,
    agent_uuid: str | None = None, hangup_cause: str | None = None, ended_by: str | None = None,
    watching: bool = False, monitor_ended: str | None = None,
) -> dict:
    """The ``transfer`` field of a transcript: what was asked for and what
    is known of how it ended."""
    summary = {
        "state": state,
        "outcome": outcome,
        "outcome_reason": reason,
        "call_uuid": call_uuid,
        "agent_uuid": agent_uuid,
        "hangup_cause": hangup_cause,
        "ended_by": ended_by,
        # False once nothing more will be learned about this transfer.
        "watching": watching,
        "updated_at": datetime.now(timezone.utc),
    }
    if monitor_ended:
        summary["monitor_ended"] = monitor_ended
    return summary


# How long after the end of a call a bridge delivered late is still read.
_LATE_EVENT_SECONDS = 1.0

_active_monitors: dict[str, FreeSwitchTransferMonitor] = {}


def _unwatched_transfer(recorder, call_uuid: str | None, detail: str) -> None:
    """A transfer was requested and cannot be watched at all: recorded as
    unconfirmed, with the reason, instead of not at all."""
    recorder.flush_event_soon("transfer_monitor_unavailable", reason=detail)
    try:
        recorder.transfer = transfer_summary(
            state="requested", outcome=TRANSFER_UNCONFIRMED, reason=REASON_MONITOR_UNAVAILABLE,
            call_uuid=call_uuid if valid_call_uuid(call_uuid) else None,
            monitor_ended=REASON_MONITOR_UNAVAILABLE,
        )
    except Exception:  # noqa: BLE001 — recording must never stop a transfer
        logger.warning("transfer summary could not be kept on the recorder")


def start_transfer_monitor(
    *, session_id: str, call_uuid: str | None, recorder,
    on_not_taken_up: Callable[[], Awaitable[bool]] | None = None,
) -> FreeSwitchTransferMonitor | None:
    """Start (once per session) the ESL transfer monitor. Fail-open:
    a missing uuid or unconfigured event socket records why and returns None —
    the transfer itself still proceeds through the media module."""
    existing = _active_monitors.get(session_id)
    if existing is not None:
        return existing  # duplicate transfer controls never fork a second monitor
    if not valid_call_uuid(call_uuid):
        logger.warning(
            "transfer monitor skipped for %s: no usable FreeSWITCH call uuid",
            session_id,
        )
        _unwatched_transfer(recorder, call_uuid, "missing or invalid call uuid")
        return None
    if not esl_configured():
        _unwatched_transfer(recorder, call_uuid, "event socket not configured")
        return None
    monitor = FreeSwitchTransferMonitor(
        session_id=session_id, call_uuid=call_uuid, recorder=recorder,
        on_not_taken_up=on_not_taken_up,
    )
    _active_monitors[session_id] = monitor
    monitor.task = asyncio.create_task(monitor.run())
    monitor.task.add_done_callback(lambda _task: monitor._release_session())
    return monitor


# ── hangup lifecycle ──────────────────────────────────────────────────────

# uuid_transfer/pickup teardown causes: the leg ended because the call moved,
# not because anyone failed or hung up.
_TRANSFER_HANGUP_CAUSES = {"BLIND_TRANSFER", "ATTENDED_TRANSFER", "PICKED_OFF"}
# The media path died or never matched, with signaling still up.
_MEDIA_FAILURE_CAUSES = {
    "MEDIA_TIMEOUT", "INCOMPATIBLE_DESTINATION",
    "BEARERCAPABILITY_NOTIMPL", "BEARERCAPABILITY_NOTAVAIL",
}
# Orderly clearing — which SIDE cleared is decided by the SIP disposition.
_NORMAL_HANGUP_CAUSES = {"NORMAL_CLEARING", "ORIGINATOR_CANCEL"}
# Platform/operator call control (uuid_kill with an admin cause, shutdown).
_APP_HANGUP_CAUSES = {"MANAGER_REQUEST", "SYSTEM_SHUTDOWN"}


def normalize_disconnect(
    cause: str | None,
    *,
    sip_disposition: str | None = "",
    transferred: bool = False,
    bot_ended: bool = False,
) -> str:
    """Map a FreeSWITCH hangup onto the platform's disconnect vocabulary.

    Returns ``caller_hangup`` / ``app_hangup`` / ``provider_failure`` /
    ``media_failure`` / ``transferred`` / ``unknown``. ``sip_disposition``
    is FreeSWITCH's ``sip_hangup_disposition`` variable (``recv_bye`` = the
    far end hung up, ``send_bye`` = this side did); ``bot_ended`` is the
    fallback signal when SIP did not say (the session had already finalized,
    so the platform's own ``uuid_kill`` is what cleared the channel).
    """
    cause = (cause or "").strip().upper()
    disposition = (sip_disposition or "").strip().lower()
    if transferred or cause in _TRANSFER_HANGUP_CAUSES:
        return "transferred"
    if cause in _MEDIA_FAILURE_CAUSES:
        return "media_failure"
    if cause in _APP_HANGUP_CAUSES:
        return "app_hangup"
    if cause in _NORMAL_HANGUP_CAUSES:
        if disposition.startswith("recv"):
            return "caller_hangup"
        if disposition.startswith("send"):
            return "app_hangup"
        return "app_hangup" if bot_ended else "caller_hangup"
    if not cause:
        return "unknown"
    # Everything else in the Q.850 space is a teardown nobody chose: SIP/
    # provider/FreeSWITCH failures (congestion, timer expiry, rejects, …).
    # NORMAL_TEMPORARY_FAILURE lands here on purpose — it is exactly what
    # voicebot.lua sends when the webhook/media/transfer path broke.
    return "provider_failure"


class HangupStateMachine:
    """Pure hangup-lifecycle tracker: FreeSWITCH events in, records out.

    FreeSWITCH tears a channel down as ``CHANNEL_HANGUP`` (hangup started,
    cause decided) → ``CHANNEL_HANGUP_COMPLETE`` (final variables) →
    ``CHANNEL_DESTROY`` (channel object gone). States only move forward, so
    a replayed or duplicated delivery of an already-seen stage is a no-op —
    that is what makes downstream finalization single-shot; exact duplicate
    deliveries are additionally dropped by ``Event-Sequence``. Any of the
    three events is accepted as the first sign of the hangup, so a monitor
    that missed an earlier stage still terminates correctly. Events for any
    other uuid belong to other calls and are ignored.
    """

    _ORDER = {"up": 0, "hung_up": 1, "hangup_complete": 2, "destroyed": 3}
    _EVENT_STATES = {
        "CHANNEL_HANGUP": ("hung_up", "channel_hangup"),
        "CHANNEL_HANGUP_COMPLETE": ("hangup_complete", "channel_hangup_complete"),
        "CHANNEL_DESTROY": ("destroyed", "channel_destroyed"),
    }

    def __init__(self, call_uuid: str) -> None:
        self.call_uuid = (call_uuid or "").lower()
        self.state = "up"
        # First-seen values win: CHANNEL_HANGUP carries the authoritative
        # cause; later stages only fill gaps, never rewrite the verdict.
        self.cause: str | None = None
        self.sip_disposition: str | None = None
        self.other_leg_uuid: str | None = None
        self._seen_sequences: set[str] = set()

    @property
    def ended(self) -> bool:
        """A real hangup has been seen for the caller's channel."""
        return self.state != "up"

    @property
    def destroyed(self) -> bool:
        return self.state == "destroyed"

    def handle(self, event: dict) -> list[dict]:
        """Fold one FreeSWITCH event in; return the records it produced."""
        sequence = event.get("Event-Sequence") or ""
        if sequence:
            if sequence in self._seen_sequences:
                return []  # exact duplicate delivery of the same event
            self._seen_sequences.add(sequence)
        mapping = self._EVENT_STATES.get(event.get("Event-Name", ""))
        if mapping is None:
            return []
        uuid = (event.get("Unique-ID") or "").lower()
        if uuid != self.call_uuid:
            return []
        target, kind = mapping
        if self._ORDER[target] <= self._ORDER[self.state]:
            return []  # replayed/out-of-order delivery of a seen stage
        self.state = target
        cause = (
            event.get("Hangup-Cause")
            or event.get("variable_hangup_cause")
            or ""
        ).upper()
        disposition = (event.get("variable_sip_hangup_disposition") or "").lower()
        other_leg = (
            event.get("Other-Leg-Unique-ID")
            or event.get("variable_bridge_uuid")
            or event.get("variable_last_bridge_to")
            or ""
        ).lower()
        if cause and not self.cause:
            self.cause = cause
        if disposition and not self.sip_disposition:
            self.sip_disposition = disposition
        if other_leg and not self.other_leg_uuid:
            self.other_leg_uuid = other_leg
        record = {"kind": kind, "cause": cause or self.cause or ""}
        if disposition:
            record["sip_disposition"] = disposition
        if other_leg:
            record["other_leg_uuid"] = other_leg
        if event.get("Event-Date-Timestamp"):
            record["fs_timestamp_us"] = event["Event-Date-Timestamp"]
        return [record]


class FreeSwitchHangupMonitor:
    """Tracks one call's channel teardown over a dedicated ESL connection.

    Started at call start for every FreeSWITCH call. On the first real
    hangup event it records the raw cause plus the normalized disconnect
    reason (once — duplicates cannot re-trigger it), and invokes the
    ``on_hangup`` hook so the session host can stop STT/LLM/TTS and queued
    audio immediately instead of waiting for the media socket to die. Stands
    down as soon as the call transfers: the transfer monitor owns that
    lifecycle, and an expected original-leg hangup during a transfer must
    never read as a call failure.
    """

    EVENTS = "CHANNEL_HANGUP CHANNEL_HANGUP_COMPLETE CHANNEL_DESTROY"
    # After the final hangup is recorded, how long to keep the connection
    # open for the complete/destroy confirmations before closing quietly.
    FINAL_EVENTS_GRACE_S = 15.0
    # After the SESSION finalized with no hangup seen (bot-ended call), how
    # long to keep waiting for the uuid_kill teardown events.
    POST_SESSION_LINGER_S = 60.0

    def __init__(
        self, *, session_id: str, call_uuid: str, recorder, on_hangup=None
    ) -> None:
        settings = get_settings()
        self.session_id = session_id
        self.machine = HangupStateMachine(call_uuid)
        self._recorder = recorder
        self._on_hangup = on_hangup
        self._max_seconds = float(settings.freeswitch_hangup_monitor_max_seconds)
        self._final_signaled = False
        self.task: asyncio.Task | None = None

    async def run(self) -> None:
        client = ESLClient()
        try:
            try:
                await client.connect()
                # Only the caller's leg: it keeps its uuid for the whole
                # call (uuid_transfer included). Agent-leg hangups are the
                # transfer monitor's business.
                await client.command(f"filter Unique-ID {self.machine.call_uuid}")
                await client.command(f"event plain {self.EVENTS}")
            except ProviderError as exc:
                logger.warning(
                    "hangup monitor unavailable for %s: %s", self.session_id, exc
                )
                await self._record("hangup_monitor_unavailable", reason=str(exc))
                return
            await self._record(
                "hangup_monitor_started", call_uuid=self.machine.call_uuid
            )
            await self._watch(client)
        except Exception:  # noqa: BLE001 — the monitor must never crash the worker
            logger.exception("hangup monitor crashed for %s", self.session_id)
        finally:
            await client.close()

    async def _watch(self, client: ESLClient) -> None:
        started = time.monotonic()
        ended_at: float | None = None
        finalized_at: float | None = None
        while True:
            now = time.monotonic()
            if self.machine.destroyed:
                return
            if ended_at is not None and now - ended_at >= self.FINAL_EVENTS_GRACE_S:
                return  # hangup recorded; complete/destroy never showed up
            if now - started >= self._max_seconds:
                await self._record("hangup_monitor_timeout", state=self.machine.state)
                return
            recorder = self._recorder
            if not self.machine.ended and recorder is not None:
                if recorder.transferred:
                    # The caller now belongs to the transfer lifecycle; its
                    # monitor interprets every later hangup with the context
                    # this one lacks (bridge state, agent leg).
                    await self._record(
                        "hangup_monitor_stood_down", reason="transferred"
                    )
                    return
                if recorder.end_reason is not None:
                    if finalized_at is None:
                        finalized_at = now
                    elif now - finalized_at >= self.POST_SESSION_LINGER_S:
                        # Bot-ended session but FreeSWITCH never reported the
                        # channel down (already gone before we subscribed, or
                        # uuid_kill unavailable). Nothing left to learn.
                        await self._record(
                            "hangup_monitor_timeout", state=self.machine.state
                        )
                        return
            timeout = min(5.0, self._max_seconds - (now - started))
            if ended_at is not None:
                timeout = min(timeout, self.FINAL_EVENTS_GRACE_S - (now - ended_at))
            if finalized_at is not None and not self.machine.ended:
                timeout = min(
                    timeout, self.POST_SESSION_LINGER_S - (now - finalized_at)
                )
            try:
                event = await client.next_event(timeout=max(0.05, timeout))
            except ProviderError as exc:
                await self._record(
                    "hangup_monitor_disconnected",
                    state=self.machine.state, detail=str(exc),
                )
                return
            if event is None:
                continue
            was_ended = self.machine.ended
            records = self.machine.handle(event)
            for record in records:
                data = dict(record)
                kind = data.pop("kind")
                await self._record(kind, **data)
            if records and not was_ended and self.machine.ended:
                ended_at = time.monotonic()
                await self._finalize_hangup()

    async def _finalize_hangup(self) -> None:
        """The one-shot verdict for this call's disconnect.

        Guarded so replayed FreeSWITCH deliveries can never re-run it: the
        end-call hook, the recorder's hangup record and the transcript
        summary all happen at most once per call.
        """
        if self._final_signaled:
            return
        self._final_signaled = True
        machine = self.machine
        recorder = self._recorder
        transferred = bool(getattr(recorder, "transferred", False))
        bot_ended = recorder is not None and recorder.end_reason is not None
        reason = normalize_disconnect(
            machine.cause,
            sip_disposition=machine.sip_disposition,
            transferred=transferred,
            bot_ended=bot_ended,
        )
        info = {
            "cause": machine.cause or "",
            "reason": reason,
            "sip_disposition": machine.sip_disposition or "",
            "call_uuid": machine.call_uuid,
            "other_leg_uuid": machine.other_leg_uuid,
            "transfer_related": transferred,
            "at": datetime.now(timezone.utc).isoformat(),
        }
        logger.info(
            "freeswitch hangup: session=%s uuid=%s cause=%s sip_disposition=%s "
            "normalized=%s transfer_related=%s other_leg=%s",
            self.session_id, machine.call_uuid, machine.cause or "",
            machine.sip_disposition or "", reason, transferred,
            machine.other_leg_uuid or "",
        )
        if recorder is not None:
            recorder.set_hangup(info)
        # End the pipeline BEFORE the bookkeeping writes: no STT/LLM/TTS or
        # queued audio may outlive a dead channel. Not on transfers — there
        # the fork stop already tears the media path down, and this hangup
        # is the transfer ending, not the bot call failing.
        if self._on_hangup is not None and not transferred:
            try:
                await self._on_hangup(info)
            except Exception:  # noqa: BLE001 — teardown hook must not kill the monitor
                logger.exception("hangup end-call hook failed for %s", self.session_id)
        await self._record("freeswitch_hangup", **info)
        await self._store_hangup_summary(info)

    async def _record(self, kind: str, **data) -> None:
        """One hangup event onto the call's existing event stream."""
        await _write_session_event(self.session_id, self._recorder, kind, data)

    async def _store_hangup_summary(self, info: dict) -> None:
        """The disconnect verdict as a queryable field on the transcript.

        No upsert: pre-finalize the document may not exist yet, and then the
        recorder's own finalize persists the same info from ``recorder.hangup``.
        """
        try:
            from shared.db.mongo import Mongo

            await Mongo.transcripts().update_one(
                {"session_id": self.session_id},
                {"$set": {"hangup": info}},
            )
        except Exception:  # noqa: BLE001
            logger.warning("hangup summary write failed for %s", self.session_id)


_active_hangup_monitors: dict[str, FreeSwitchHangupMonitor] = {}


def start_hangup_monitor(
    *, session_id: str, call_uuid: str | None, recorder, on_hangup=None
) -> FreeSwitchHangupMonitor | None:
    """Start (once per session) the ESL hangup monitor. Fail-open: a missing
    uuid or unconfigured event socket records why and returns None — the call
    still ends through the media-socket disconnect path, just without the
    FreeSWITCH-side cause."""
    existing = _active_hangup_monitors.get(session_id)
    if existing is not None:
        return existing  # one channel, one hangup lifecycle
    if not valid_call_uuid(call_uuid):
        logger.warning(
            "hangup monitor skipped for %s: no usable FreeSWITCH call uuid",
            session_id,
        )
        recorder.flush_event_soon(
            "hangup_monitor_unavailable", reason="missing or invalid call uuid"
        )
        return None
    if not esl_configured():
        recorder.flush_event_soon(
            "hangup_monitor_unavailable", reason="event socket not configured"
        )
        return None
    monitor = FreeSwitchHangupMonitor(
        session_id=session_id, call_uuid=call_uuid,
        recorder=recorder, on_hangup=on_hangup,
    )
    _active_hangup_monitors[session_id] = monitor
    monitor.task = asyncio.create_task(monitor.run())
    monitor.task.add_done_callback(
        lambda _task: _active_hangup_monitors.pop(session_id, None)
    )
    return monitor


# ── bot-initiated call end ────────────────────────────────────────────────

_background_hangups: set[asyncio.Task] = set()


def hangup_channel_soon(call_uuid: str | None, *, session_id: str = "") -> None:
    """Best-effort ``uuid_kill`` when the BOT ended the call.

    The dialplan script cannot see the media WebSocket close, so without this
    the PSTN leg keeps playing silence until the caller gives up. Never blocks
    teardown; a channel that is already gone (caller hung up first) is the
    normal case and stays silent. No-op when ESL is not configured — the
    Lua-side ``mod_audio_fork::disconnect`` handling is the fallback there.
    """
    if not valid_call_uuid(call_uuid) or not esl_configured():
        return

    async def _kill() -> None:
        client = ESLClient()
        try:
            result = await client.api(f"uuid_kill {call_uuid} NORMAL_CLEARING")
            if "+OK" not in result and "No such channel" not in result:
                logger.info(
                    "freeswitch hangup for %s returned: %s",
                    session_id, result[:120],
                )
        except ProviderError as exc:
            logger.debug("freeswitch hangup skipped for %s: %s", session_id, exc)
        finally:
            await client.close()

    task = asyncio.create_task(_kill())
    _background_hangups.add(task)
    task.add_done_callback(_background_hangups.discard)
