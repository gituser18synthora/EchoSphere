"""How a transfer to a person ended, in the words reports use.

The voice runtime writes a ``transfer`` field on the call's transcript
(``voice_runtime.freeswitch``). Everything that shows a transfer to a user —
the conversation API, the transcript document, analytics — reads it through
:func:`transfer_view`, so "a transfer was asked for" and "an agent answered"
are never the same number by accident.
"""

from __future__ import annotations

from datetime import datetime, timezone

CONNECTED = "connected"                      # an agent answered and was bridged
AGENT_BUSY = "agent_busy"                    # the agent number was busy
AGENT_REJECTED = "agent_rejected"            # the agent side refused the call
NO_ANSWER = "no_answer"                      # the agent number rang out
CALLER_HUNG_UP = "caller_hung_up"            # the caller's side ended it before an agent answered
ENDED_BEFORE_ANSWER = "ended_before_answer"  # it ended before an agent answered; by whom is not known
FAILED = "failed"                            # the switch could not place or complete it
UNCONFIRMED = "unconfirmed"                  # no bridge and no hangup was seen
PENDING = "pending"                          # requested and still being watched
#: A transfer of a call recorded before outcomes were kept, or on a
#: telephony side that reports none.
NOT_RECORDED = "not_recorded"

#: Outcomes that say the caller did not reach an agent.
NOT_CONNECTED = frozenset({
    AGENT_BUSY, AGENT_REJECTED, NO_ANSWER, CALLER_HUNG_UP, ENDED_BEFORE_ANSWER, FAILED,
})

LABELS = {
    CONNECTED: "Agent connected",
    AGENT_BUSY: "Agent busy",
    AGENT_REJECTED: "Agent declined the call",
    NO_ANSWER: "Agent did not answer",
    CALLER_HUNG_UP: "Caller hung up before an agent answered",
    ENDED_BEFORE_ANSWER: "Call ended before an agent answered",
    FAILED: "Transfer failed",
    UNCONFIRMED: "Outcome not confirmed",
    PENDING: "In progress",
    NOT_RECORDED: "Outcome not recorded",
}

REASON_LABELS = {
    "no_bridge_in_ring_window": "No agent answer was seen within the ring time",
    "monitor_unavailable": "The telephony event feed was not available for this call",
    "monitor_disconnected": "The telephony event feed was lost during the transfer",
    "monitor_timeout": "Nothing was reported before monitoring ended",
    "monitor_error": "Monitoring of the transfer failed",
    "not_taken_up": "The telephony side did not act on the request; the bot continued the call",
}

# A transfer still marked as being watched this long after its last update
# was left behind by a process that stopped: nothing more will be learned.
STALE_AFTER_SECONDS = 4 * 3600.0


def _instant(value) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    return None


def handoff_stands(events) -> bool:
    """Whether a hand-over the bot decided was still standing when the call
    ended. One that was taken back before it left (the caller refused over
    the announcement, the turn was rewound, the call ended first) is not a
    transfer and not an escalation."""
    standing = False
    for event in events or ():
        kind = event.get("kind") if isinstance(event, dict) else None
        if kind == "handoff":
            standing = True
        elif kind in ("transfer_withdrawn", "transfer_not_sent"):
            standing = False
    return standing


def transfer_view(doc: dict | None, *, now: datetime | None = None) -> dict | None:
    """The transfer of one call for display, or None when none was asked for.

    ``doc`` is the call's transcript document. A call that ended as
    transferred (or carries a handoff event on a telephony side without
    outcomes) but has no ``transfer`` field is shown as requested, with the
    outcome not recorded: it is not counted as connected."""
    if not doc:
        return None
    stored = doc.get("transfer") if isinstance(doc.get("transfer"), dict) else None
    if stored is None:
        events = doc.get("events") or ()
        requested = doc.get("end_reason") == "transferred" or any(
            isinstance(event, dict) and event.get("kind") == "transfer_requested" for event in events
        ) or (doc.get("channel") == "vaani" and handoff_stands(events))
        if not requested:
            return None
        outcome, reason = NOT_RECORDED, None
        stored = {}
    else:
        outcome = str(stored.get("outcome") or NOT_RECORDED)
        reason = stored.get("outcome_reason") or None
        updated = _instant(stored.get("updated_at"))
        if outcome == PENDING and updated is not None:
            current = now or datetime.now(timezone.utc)
            if (current - updated).total_seconds() > STALE_AFTER_SECONDS:
                # Never shown as "in progress" for ever.
                outcome, reason = UNCONFIRMED, reason or "monitor_error"
    updated = _instant(stored.get("updated_at"))
    return {
        "requested": True,
        "outcome": outcome,
        "label": LABELS.get(outcome, outcome.replace("_", " ").capitalize()),
        "connected": True if outcome == CONNECTED else (False if outcome in NOT_CONNECTED else None),
        "reason": reason,
        "reasonLabel": REASON_LABELS.get(reason) if reason else None,
        "hangupCause": stored.get("hangup_cause") or None,
        "endedBy": stored.get("ended_by") or None,
        "inProgress": outcome == PENDING,
        "updatedAt": updated.isoformat().replace("+00:00", "Z") if updated else None,
    }
