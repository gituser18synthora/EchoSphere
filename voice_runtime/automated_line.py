"""Automated speech on the caller's leg: voicemail, call screening, carrier
announcements and network hold notices.

The speech recognizer hears a machine exactly like a person. Without this
filter a voicemail greeting, a call-screening assistant ("if you record your
name and reason for calling, I'll see if this person is available"), a carrier
notice ("the person you are trying to reach is not available") or the network's
hold notice ("the person you are speaking with has put your call on hold,
please stay on the line") becomes a caller turn: the flow advances on it, an
agent transfer can be started for it, and a hold notice on a loop keeps the
call open for as long as it plays (production 2026-12-23: one call of 13 min
37 s; another asked the same question seven times of a screening assistant
and then transferred it to a clinic).

Four kinds:

``voicemail``       a mailbox is recording, or the call was forwarded to one
``call_screening``  an assistant is taking a message for the person called
``unreachable``     a carrier or assistant says the person cannot be reached
``hold``            the network says the person put the call on hold

The first three end the call: nobody is there to talk to. ``hold`` is a real
person who stepped away: the bot stays quiet and waits, for a bounded time
(``automated_hold_max_seconds``).

The matcher is narrow on purpose. Each kind needs the wording of the notice
itself; a person saying "please hold on", "stay on the line", "I am not
available now" or "leave me a message on WhatsApp" matches nothing here and is
handled as speech (the hold and callback handling already exists). A caller
who REPORTS a notice ("it said the number is not available", "voicemail pe
chala gaya tha") is speaking, not a machine. Short pieces of a notice the
recognizer split off ("At the tone.", "Please stay on the line.") count only
after the same call has produced a full notice.

A sentence of several words recognised again and again, word for word, is a
recording whatever it says: :class:`AutomatedLineTracker` reports it as
``repeated``.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field

from shared.orchestration.lang.notices import (  # noqa: F401 — re-exported
    CALL_SCREENING, ENDING_KINDS, HOLD, REPEATED, UNREACHABLE, VOICEMAIL,
    classify, fragment_of, sentence_key as _key, without_sentence_breaks,
)

# A sentence at least this long, recognised this many times word for word,
# is a recording.
REPEAT_MIN_WORDS = 8
REPEAT_MIN_TIMES = 3
_REPEAT_MEMORY = 24


@dataclass
class AutomatedLineTracker:
    """What one call has heard of automated notices."""

    #: kind -> number of full notices heard
    seen: dict[str, int] = field(default_factory=dict)
    #: when the current run of hold notices began / was last heard (monotonic)
    hold_started_at: float | None = None
    hold_last_at: float | None = None
    _sentences: dict[tuple[str, ...], int] = field(default_factory=dict)

    def observe(self, text: str, *, now: float | None = None) -> str | None:
        """Judge one recognised segment (or a whole merged turn).

        Returns the kind of notice, ``"repeated"`` for a long sentence heard
        word for word for the third time, or None for speech.
        """
        now = time.monotonic() if now is None else now
        kind = classify(text)
        if kind is None:
            piece = fragment_of(text)
            if piece is not None and (
                self.seen.get(piece)
                # A mailbox and a screening assistant say the same pieces.
                or (piece in ENDING_KINDS and any(self.seen.get(k) for k in ENDING_KINDS))
            ):
                kind = piece
        if kind is None:
            key = _key(text)
            if len(key) >= REPEAT_MIN_WORDS:
                count = self._sentences.get(key, 0) + 1
                self._sentences[key] = count
                if len(self._sentences) > _REPEAT_MEMORY:
                    del self._sentences[next(iter(self._sentences))]
                if count >= REPEAT_MIN_TIMES:
                    kind = REPEATED
            if kind is None:
                return None
        self.note(kind, now=now)
        return kind

    def note(self, kind: str, *, now: float | None = None) -> None:
        """Count a notice of ``kind`` (one judged elsewhere, as a whole turn)."""
        now = time.monotonic() if now is None else now
        self.seen[kind] = self.seen.get(kind, 0) + 1
        if kind in (HOLD, REPEATED):
            if self.hold_started_at is None:
                self.hold_started_at = now
            self.hold_last_at = now

    def caller_spoke(self) -> None:
        """A person was heard: the run of hold notices is over."""
        self.hold_started_at = None
        self.hold_last_at = None

    def hold_seconds(self, *, now: float | None = None) -> float:
        if self.hold_started_at is None:
            return 0.0
        now = time.monotonic() if now is None else now
        return max(0.0, now - self.hold_started_at)


#: Disposition recorded for a call ended on each kind.
DISPOSITIONS = {
    VOICEMAIL: "voicemail",
    CALL_SCREENING: "call_screening",
    UNREACHABLE: "unreachable",
    HOLD: "on_hold",
    REPEATED: "on_hold",
}


@dataclass(frozen=True)
class AutomatedLinePolicy:
    enabled: bool = True
    #: Longest run of hold notices (no person heard) the call waits through.
    hold_max_seconds: float = 120.0

    @classmethod
    def from_settings(cls, settings) -> "AutomatedLinePolicy":
        try:
            limit = max(10.0, float(getattr(settings, "automated_hold_max_seconds", 120.0)))
        except (TypeError, ValueError):
            limit = 120.0
        return cls(
            enabled=bool(getattr(settings, "automated_line_detection_enabled", True)),
            hold_max_seconds=limit,
        )


# ── the brain's side ────────────────────────────────────────────────────────


def _cancel_hold_limit(brain) -> None:
    task, brain._automated_hold_task = brain._automated_hold_task, None
    if task is not None and not task.done():
        task.cancel()


async def _hold_limit(brain, wait: float) -> None:
    await asyncio.sleep(wait)
    brain._automated_hold_task = None
    tracker = brain._automated_line
    if brain._closing or tracker is None or tracker.hold_started_at is None:
        return
    brain._recorder.add_event(
        "automated_hold_timeout", hold_s=round(tracker.hold_seconds(), 1),
        notices=tracker.seen.get(HOLD, 0) + tracker.seen.get(REPEATED, 0),
    )
    await close(brain, HOLD, "", None, source="hold_limit")


async def on_segment(brain, text: str, *, rejected: bool = False, kind: str | None = None) -> bool:
    """Take one recognised segment. True when it was an automated notice and
    is dealt with: it must not be buffered, answered or counted as the caller.

    ``rejected`` segments (another script, noise) are only looked at for a
    hold notice; they never count as a person speaking.
    """
    tracker = brain._automated_line
    if tracker is None or brain._closing:
        return False
    if kind is None:
        kind = tracker.observe(text)
    else:
        tracker.note(kind)
    if kind is None:
        if not rejected:
            tracker.caller_spoke()
            _cancel_hold_limit(brain)
        return False
    if kind in ENDING_KINDS:
        if rejected:
            return False
        await close(brain, kind, text, None, source="segment")
        return True
    # A hold notice (or a recording on a loop): the person stepped away.
    # Nothing is said and nothing is answered; the wait is bounded.
    brain._recorder.add_event(
        "network_hold_announcement", notice=kind,
        notices=tracker.seen.get(HOLD, 0) + tracker.seen.get(REPEATED, 0),
        hold_s=round(tracker.hold_seconds(), 1), text=text[:120],
    )
    brain._disarm_silence_timer()
    if brain._automated_hold_task is None:
        remaining = brain._automated_line_policy.hold_max_seconds - tracker.hold_seconds()
        brain._automated_hold_task = brain.create_task(_hold_limit(brain, max(0.0, remaining)))
    return True


async def close(brain, kind: str, text: str, audio_started_at: float | None, *, source: str) -> None:
    """End a call that reached a machine, or a hold that outlasted its limit.
    Nothing is said: nobody is listening, and a mailbox would record it."""
    from pipecat.frames.frames import EndWorkerFrame, InterruptionFrame

    from voice_runtime.recording import TurnRecord

    if brain._closing:
        return
    brain._closing = True
    brain._disarm_silence_timer()
    brain._reply_guard.cancel_stuck_watch()
    brain._discard_decision_prefetch("automated_line")
    await brain._cancel_latency_filler("automated_line")
    if not brain._transfer_requested:
        await brain._cancel_generation("automated_line")
    brain._pending_segments.clear()
    if text:
        brain._recorder.add_turn(TurnRecord(
            role="user", text=text, audio_started_at=audio_started_at, route="automated_line",
        ))
    disposition = DISPOSITIONS.get(kind, "voicemail")
    brain._recorder.disposition = disposition
    brain._recorder.call_state = {
        **(getattr(brain._recorder, "call_state", {}) or {}),
        "last_disposition": disposition, "automated_line": kind,
        "answering_machine_detected": kind in ENDING_KINDS,
    }
    brain._recorder.flush_event_soon("automated_line_detected", notice=kind, source=source)
    await brain.push_frame(InterruptionFrame())
    await brain.push_frame(EndWorkerFrame(reason="automated_line:" + kind))


def merged_turn_kind(brain, text: str) -> str | None:
    """A notice the recognizer delivered in pieces, judged as one turn.

    The pieces arrive as separate sentences ("Their phone is. Unreachable
    right now. I will pass on. What you said to her?"), so the turn is also
    read with the sentence breaks taken out.
    """
    if brain._automated_line is None:
        return None
    return classify(text) or classify(without_sentence_breaks(text))


def hold_in_progress(brain) -> bool:
    """A network hold notice is being waited through (nobody to prompt)."""
    tracker = brain._automated_line
    return tracker is not None and tracker.hold_started_at is not None


__all__ = [
    "AutomatedLinePolicy", "AutomatedLineTracker", "CALL_SCREENING", "DISPOSITIONS",
    "ENDING_KINDS", "HOLD", "REPEATED", "UNREACHABLE", "VOICEMAIL", "classify",
    "fragment_of", "hold_in_progress", "merged_turn_kind", "on_segment",
]
