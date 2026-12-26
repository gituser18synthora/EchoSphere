"""Smart filler: the word that covers the wait is timed by the turn.

Without it a bot has one shared deadline for the first gap sound
(``latency_filler_delay_ms``, 1.5 s by default) and a probability roll per
turn. Production calls of 2026-12-26 showed what that does when the decision
model answers in about 1.1 s: the word started 1.5 s after the caller stopped
and the reply arrived on top of it — 1,515 of 2,911 words were cut, half of
them within 0.16 s — while 70 % of the slow turns got no word at all.

With the bot's ``smart_filler`` on (human speech settings, off by default):

* a turn a fixed rule answers without the model gets no word
  (``smart_filler_skip_fixed``): its reply is a third of a second away;
* every other turn that waits for a reply gets one word, with no roll,
  ``smart_filler_delay_ms`` after the caller stopped — or when the turn is
  dispatched, if the end of the turn was decided later than that;
* in ``auto`` mode the word is not started once the reply's speech has been
  asked for (a reply the rules above could not foresee is then a few hundred
  ms away and would cut the word); ``fixed`` mode plays it at the delay;
* in both modes it is never started while the caller is speaking again.

Every existing protection stays: the word is planned by the same planner
(context pools, never the same word as the turn before, "never on two turns
in a row" unless the bot turns that off), never in front of an identity,
opening or exact-wording line, and caller speech or reply audio stops it like
every other waiting sound (voice_runtime.latency_filler).
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Turn:
    """What the smart filler decided for one dispatched turn."""

    on: bool = False        # the bot uses the smart filler
    withheld: bool = False  # this turn gets no word
    arm: dict = field(default_factory=dict)  # extra arguments for the filler


_OFF = Turn()


def answered_by_rule(brain, text: str) -> bool:
    """The turn resolves without a decision request (the same two checks
    that keep the speculative decision from being spent on it)."""
    return (
        brain._deterministic_fast_path(text) is not None
        or brain._deterministic_answer(text) is not None
    )


def protected_line(brain) -> bool:
    """The next line must come clean: an identity or opening question, a
    scripted collections call, an exact-wording or compliance line (the lines
    ``ConversationBrain._early_ack_allowed`` protects)."""
    return bool(
        brain._policy is not None
        or brain._identity.pending(brain._last_bot_reply)
        or brain._pending_opening_question()
        or (brain._active_workflow is not None and brain._pending_exact_ahead)
    )


def hold_word(brain, *, auto: bool) -> str | None:
    """Asked at the word's moment: why it must not start now, or None."""
    if brain._physical_speech_active:
        return "caller_speaking"
    if auto and brain._latency.tts_request_at is not None:
        return "reply_on_its_way"
    return None


def for_turn(brain, text: str, resume: bool = False) -> Turn:
    """The smart filler's decision for the turn being dispatched."""
    settings = getattr(brain._naturalness, "smart_filler", None)
    if not isinstance(settings, dict) or resume:
        return _OFF
    reason = None
    try:
        if protected_line(brain):
            reason = "protected_line"
        elif settings["skip_fixed"] and answered_by_rule(brain, text):
            reason = "fixed_reply"
    except Exception:  # noqa: BLE001 — decoration must never break a turn
        reason = "not_decidable"
    if reason:
        brain._recorder.add_event(
            "smart_filler_withheld", turn=brain._latency_filler_turn_id, reason=reason,
        )
        return Turn(on=True, withheld=True)
    auto = settings["mode"] == "auto"
    return Turn(on=True, arm={
        "ack_after_stop_ms": settings["delay_ms"],
        "hold_word": lambda: hold_word(brain, auto=auto),
    })


def word(brain, turn: Turn, plan, resume: bool = False):
    """The acknowledgement planned for the turn (``plan`` is the brain's own
    planner call), or None. With the smart filler on, a turn that gets no
    word says why on the call's record."""
    if resume or turn.withheld:
        return None
    planned = plan()
    if planned is None and turn.on:
        brain._recorder.add_event(
            "smart_filler_withheld", turn=brain._latency_filler_turn_id,
            reason=getattr(brain._naturalness, "last_early_ack_reason", "") or "not_planned",
        )
    return planned
