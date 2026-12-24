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

Ending a call on a person is far worse than answering a machine once more,
so the evidence is graded (``shared.orchestration.lang.notices``):

* wording only a machine uses ends the call on its own;
* wording a person says too ("I'll pass on your message", "your call was
  forwarded", "state your name and reason for calling", "his phone is switched
  off") is a hint. A hint alone is speech and is answered. It counts only with
  a second piece of evidence from the same call: a full notice already heard,
  another hint, or a split-off piece of a notice;
* a sentence that shows a person talking to us (asking who is calling, saying
  who they are, asking for a call back, asking not to be called) is never a
  hint, and once such a sentence has been heard no later hint counts either;
* once a person is on the call (such a sentence was heard, or the identity
  question was confirmed) even wording only a machine uses does not end the
  call the first time: it is passed on as speech, and a second ending notice
  ends the call (:func:`spared`).

A caller who REPORTS a notice ("it said the number is not available",
"voicemail pe chala gaya tha") is speaking, not a machine. Short pieces of a
notice the recognizer split off ("At the tone.", "Please stay on the line.")
count only after the same call has produced a notice.

A caller's request not to be called again is never taken for a notice unless
the sentence carries wording only a machine uses: it goes on to the caller
gate and the opt-out handling like any other speech, and an opt-out already
recorded is kept whatever is heard later.

A long sentence recognised again and again, word for word, with nothing else
said in between, is a recording whatever it says:
:class:`AutomatedLineTracker` reports it as ``repeated``. A person repeating a
request is not: anything new heard between the repeats starts the count
again, repeats far apart in time do not add up, and a sentence that shows a
person talking to us is never counted.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field

from shared.orchestration.lang.notices import (  # noqa: F401 — re-exported
    CALL_SCREENING, ENDING_KINDS, HOLD, REPEATED, UNREACHABLE, VOICEMAIL,
    classify, fragment_of, hints, person_speaking, sentence_key as _key, without_sentence_breaks,
)
from shared.orchestration.router import detect_do_not_call

# A sentence at least this long, recognised this many times word for word
# with nothing new said in between, is a recording.
REPEAT_MIN_WORDS = 8
REPEAT_MIN_TIMES = 3
_REPEAT_MEMORY = 24
#: Repeats further apart than this are not one loop.
REPEAT_MAX_GAP_S = 90.0
#: How long a hint waits for a second piece of evidence.
HINT_MEMORY_S = 45.0


@dataclass
class AutomatedLineTracker:
    """What one call has heard of automated notices."""

    #: kind -> number of full notices heard
    seen: dict[str, int] = field(default_factory=dict)
    #: when the current run of hold notices began / was last heard (monotonic)
    hold_started_at: float | None = None
    hold_last_at: float | None = None
    #: a sentence showed a person talking to us: hints no longer count
    person_heard: bool = False
    #: ... and that sentence was not one an assistant says too ("please tell
    #: me your name and reason for calling"): a person is on this call
    person_established: bool = False
    #: sentence -> (times heard in the current run, when last heard)
    _sentences: dict[tuple[str, ...], tuple[int, float]] = field(default_factory=dict)
    #: the hint waiting for a second piece of evidence: (kind, name, when)
    _hint: tuple[str, str, float] | None = None
    #: whole turns that read as an ending notice (counted apart from the
    #: segments in ``seen``: one notice is one segment and one turn)
    turn_endings: int = 0

    def observe(self, text: str, *, now: float | None = None, person: bool = False) -> str | None:
        """Judge one recognised segment (or a whole merged turn).

        Returns the kind of notice, ``"repeated"`` for a long sentence heard
        word for word for the third time in a row, or None for speech.
        ``person``: the caller of this call is known to have said it (an
        opt-out, for one); only wording no person uses still counts.
        """
        now = time.monotonic() if now is None else now
        kind = classify(text)
        if kind is None:
            if person or person_speaking(text):
                self.person_heard = True
                if person or not hints(text):
                    self.person_established = True
                self._hint = None
                self._sentences.clear()
                return None
            kind = self._corroborated(text, now)
        if kind is None:
            kind = self._repeated(text, now)
        if kind is None:
            return None
        self.note(kind, now=now)
        return kind

    def _corroborated(self, text: str, now: float) -> str | None:
        """The kind a hint or a split-off piece stands for, once the call
        holds a second piece of evidence; None while it is alone."""
        ending_heard = any(self.seen.get(k) for k in ENDING_KINDS)
        pending = self._hint if self._hint and now - self._hint[2] <= HINT_MEMORY_S else None
        found = hints(text)
        if found and not self.person_heard:
            names = {name for _, name in found}
            if len(names) >= 2 or ending_heard or (pending and pending[1] not in names):
                return found[0][0]
            self._hint = (found[0][0], found[0][1], now)
            return None
        piece = fragment_of(text)
        if piece is None:
            return None
        if self.seen.get(piece):
            return piece
        # A mailbox and a screening assistant say the same pieces.
        if piece in ENDING_KINDS and not self.person_heard and (ending_heard or pending):
            return piece
        return None

    def _repeated(self, text: str, now: float) -> str | None:
        """``"repeated"`` when ``text`` closes a loop: the same long sentence
        for the third time with only the loop's own sentences in between."""
        key = _key(text)
        if not key:
            return None
        count, last = self._sentences.get(key, (0, now))
        if count and now - last > REPEAT_MAX_GAP_S:
            count = 0
        if not count and any(times >= 2 for times, _ in self._sentences.values()):
            # Something new in the middle of a repetition: a person is
            # talking, and what they repeat is theirs to repeat.
            self._sentences.clear()
        count += 1
        self._sentences.pop(key, None)
        self._sentences[key] = (count, now)
        if len(self._sentences) > _REPEAT_MEMORY:
            del self._sentences[next(iter(self._sentences))]
        if len(key) >= REPEAT_MIN_WORDS and count >= REPEAT_MIN_TIMES:
            return REPEATED
        return None

    def note(self, kind: str, *, now: float | None = None) -> None:
        """Count a notice of ``kind`` (one judged elsewhere, as a whole turn)."""
        now = time.monotonic() if now is None else now
        self.seen[kind] = self.seen.get(kind, 0) + 1
        self._hint = None
        if kind in (HOLD, REPEATED):
            if self.hold_started_at is None:
                self.hold_started_at = now
            self.hold_last_at = now

    def ending_notices(self) -> int:
        """How many separate ending notices the call has heard."""
        return max(sum(self.seen.get(kind, 0) for kind in ENDING_KINDS), self.turn_endings)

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


def opening_rule_reads(brain, text: str) -> bool:
    """The opening's own answering-machine rule (older than this module)
    ends a call on these words when they are the first thing heard and
    reach it as a turn. A segment is read here first, with the kind of
    machine it is; a turn that reaches the old rule is left to it."""
    return (
        not brain._workflow_ever_routed and brain._active_workflow is None
        and not brain._identity.confirmed and brain._answering_machine_prompt(text)
    )


#: With a person established on the call, this many ending notices end it.
NOTICES_TO_END_A_CONVERSATION = 2


def person_on_call(brain) -> bool:
    """Whether this call has shown a person talking to us: a sentence only a
    person says to a caller was heard, or the identity question was
    confirmed. (A flow that advanced is not such a sign: a screening
    assistant's "hello" and "yes" advance a flow too, production 2026-12-23.)"""
    tracker = brain._automated_line
    identity = getattr(brain, "_identity", None)
    return bool((tracker is not None and tracker.person_established) or getattr(identity, "confirmed", False))


def spared(brain, kind: str, text: str, *, source: str) -> bool:
    """Whether an ending notice is left unanswered-as-a-machine for now.

    Before anybody has spoken, wording only a machine uses ends the call at
    once. Once a person is on the call the same words are far more likely a
    recording near the phone, a second line or a misheard sentence, and a
    wrong ending costs a conversation: the first such notice is passed on as
    speech, and the call ends when a second one follows."""
    tracker = brain._automated_line
    if tracker is None or not person_on_call(brain):
        return False
    if tracker.ending_notices() >= NOTICES_TO_END_A_CONVERSATION:
        return False
    brain._recorder.add_event(
        "automated_line_spared", notice=kind, reason="person_on_call", source=source, text=text[:120],
    )
    return True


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
        # A request not to be called again is the caller's own: it goes on
        # to the caller gate and the opt-out handling. Only wording no
        # person uses can still make the sentence a notice.
        kind = tracker.observe(text, person=not rejected and detect_do_not_call(text))
    else:
        tracker.note(kind)
    if kind is None:
        if not rejected:
            tracker.caller_spoke()
            _cancel_hold_limit(brain)
        return False
    if kind in ENDING_KINDS:
        if rejected or spared(brain, kind, text, source="segment"):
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
    state = dict(getattr(brain._recorder, "call_state", {}) or {})
    state.update({"automated_line": kind, "answering_machine_detected": kind in ENDING_KINDS})
    if not brain._dnc:
        # A request not to be called again, once recorded, stays the call's
        # outcome whatever is heard afterwards.
        disposition = DISPOSITIONS.get(kind, "voicemail")
        brain._recorder.disposition = disposition
        state["last_disposition"] = disposition
    brain._recorder.call_state = state
    brain._recorder.flush_event_soon("automated_line_detected", notice=kind, source=source)
    await brain.push_frame(InterruptionFrame())
    await brain.push_frame(EndWorkerFrame(reason="automated_line:" + kind))


def merged_turn_kind(brain, text: str) -> str | None:
    """A notice the recognizer delivered in pieces, judged as one turn.

    The pieces arrive as separate sentences ("Their phone is. Unreachable
    right now. I will pass on. What you said to her?"), so the turn is also
    read with the sentence breaks taken out. Wording a person says too counts
    here as it does for a segment: two different pieces of it in the one
    turn, or one piece after other evidence, and never in a turn that shows a
    person talking to us or asks not to be called.
    """
    tracker = brain._automated_line
    if tracker is None:
        return None
    joined = without_sentence_breaks(text)
    kind = classify(text) or classify(joined)
    if kind is not None:
        return kind
    if detect_do_not_call(text) or person_speaking(text) or tracker.person_heard:
        return None
    found = hints(joined)
    if len({name for _, name in found}) >= 2 or (
        found and any(tracker.seen.get(k) for k in ENDING_KINDS)
    ):
        return found[0][0]
    return None


def hold_in_progress(brain) -> bool:
    """A network hold notice is being waited through (nobody to prompt)."""
    tracker = brain._automated_line
    return tracker is not None and tracker.hold_started_at is not None


__all__ = [
    "AutomatedLinePolicy", "AutomatedLineTracker", "CALL_SCREENING", "DISPOSITIONS",
    "ENDING_KINDS", "HOLD", "REPEATED", "UNREACHABLE", "VOICEMAIL", "classify",
    "fragment_of", "hints", "hold_in_progress", "merged_turn_kind", "on_segment", "person_on_call",
    "person_speaking", "spared",
]
