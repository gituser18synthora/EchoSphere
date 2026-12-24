"""Guards on a caller turn that sit outside the conversation brain.

Each one answers a way a call went wrong with nobody deciding it should
(production calls, 2026-12-23):

- a reply taken back again and again before any of it was heard
  (``voice_runtime.reply_guard`` holds the bound; the brain-side handling of
  a straggler final at the bound is here);
- a greeting that never reached the caller, whose first words were then
  answered as if it had (:func:`opening_never_played`);
- a sentence that stopped where it was turning to its point, read as a
  refusal (:func:`wait_for_rest`, :func:`invite_to_finish`);
- the same question asked with no end (:func:`reask_allowed`);
- a machine on the caller's leg delivered as one merged turn
  (:func:`automated_turn`).

Every function takes the brain. The state they keep on it is set in
:func:`attach`; every bound has a platform setting with a value that turns
it off (``shared.config``).
"""

from __future__ import annotations

import asyncio
import time

from shared.orchestration.deterministic_answers import (
    attention_only, without_stray_fragments, yes_no_polarity,
)
from shared.orchestration.phrases import canned
from shared.orchestration.router import classify_user_signal
from shared.orchestration.unfinished import trails_off
from voice_runtime import automated_line, closing_lifecycle, language_follow
from voice_runtime.recording import TurnRecord
from voice_runtime.reply_guard import PROTECTED_RECHECK_S, ReplyGuard, ReplyGuardPolicy

# A greeting cut with at most this much audio played told the caller nothing.
OPENING_UNHEARD_MAX_PLAYED_S = 0.5


def _number(settings, name: str, default, kind=float):
    try:
        return max(kind(0), kind(getattr(settings, name, default)))
    except (TypeError, ValueError):
        return default


def attach(brain) -> None:
    """Set the guards' state on a new brain."""
    from shared.config import get_settings

    settings = get_settings()
    # Bounds on rewinding an unheard reply and on waiting for voice activity
    # that never ends (voice_runtime.reply_guard).
    brain._reply_guard = ReplyGuard(ReplyGuardPolicy.from_settings(settings))
    # Voicemail, call screening, carrier and network-hold notices heard on
    # the caller's leg (voice_runtime.automated_line).
    brain._automated_line_policy = automated_line.AutomatedLinePolicy.from_settings(settings)
    brain._automated_line = (
        automated_line.AutomatedLineTracker() if brain._automated_line_policy.enabled else None
    )
    brain._automated_hold_task = None
    # An utterance that stops where it was turning to its point ("no, but
    # I..."): one longer wait for the rest, then an invitation to finish
    # instead of a reading (shared.orchestration.unfinished).
    brain._unfinished_wait_s = _number(settings, "voice_unfinished_utterance_wait_seconds", 2.0)
    brain._unfinished_waited = False
    brain._unfinished_prompted = False
    # The same question re-asked with no progress (reask_allowed).
    brain._max_question_reasks = _number(settings, "voice_max_question_reasks", 3, int)
    brain._reask_key = ""
    brain._reask_count = 0
    brain._reask_turn = 0
    # Requests for a language the bot does not speak, asked by name
    # (language_follow.answer_unsupported_request).
    brain._unsupported_language_max_requests = _number(
        settings, "voice_unsupported_language_max_requests", 2, int,
    )
    brain._unsupported_language_requests = 0
    brain._unsupported_language_turn = None
    brain._unheard_opening_recovery = bool(
        getattr(settings, "voice_unheard_opening_recovery_enabled", True)
    )


def cleanup(brain) -> None:
    """Stop what the guards started for this call."""
    brain._reply_guard.cancel_stuck_watch()
    hold_task, brain._automated_hold_task = brain._automated_hold_task, None
    try:
        current = asyncio.current_task()
    except RuntimeError:
        current = None
    if hold_task is not None and not hold_task.done() and hold_task is not current:
        hold_task.cancel()


# ── the greeting's own playback ─────────────────────────────────────────────


def opening_played_seconds(opening: dict) -> float:
    """Seconds of the greeting's own audio that have played.

    The reply clock alone is not enough: a turn dispatched when the
    greeting's audio ended restarts that clock before the delivery fence
    arrives, and a greeting that had played in full was then recorded as cut
    at 0.0 s and spoken again.
    """
    played = float(opening.get("audio_played") or 0.0)
    since = opening.get("audio_since")
    if since is not None:
        played += max(0.0, time.monotonic() - since)
    return played


def opening_audio_started(opening: dict) -> None:
    if opening.get("audio_since") is None:
        opening["audio_since"] = time.monotonic()


def opening_audio_stopped(opening: dict | None) -> None:
    if opening and opening.get("audio_since") is not None:
        opening["audio_played"] = opening_played_seconds(opening)
        opening["audio_since"] = None


def opening_never_played(brain, text: str) -> bool:
    """The caller's first words, when the greeting never reached them.

    A caller already speaking when the call connects (to someone next to
    them, or a "hello?" into the handset) cuts the greeting before its first
    audio. Whatever the recognizer makes of those words, they were not said
    to a bot the caller has not heard yet: answering them, or asking the
    greeting's question with no introduction, tells the caller nothing about
    who is calling (96 calls that day). The greeting is spoken once more, in
    full.

    Words that carry the caller's own request (a refusal, wrong number,
    busy / call later, wait, an agent, a complaint, a question) are answered
    as said. A greeting that had begun to play is left to the pickup rules.
    """
    opening = brain._opening_greeting
    if (
        not brain._unheard_opening_recovery
        or not opening or opening["heard"] or opening["recovered"]
        or not (opening["interrupted"] or opening["failed"])
        or float(opening["played"] or 0.0) > OPENING_UNHEARD_MAX_PLAYED_S
    ):
        return False
    if yes_no_polarity(without_stray_fragments(text)) is not None:
        return True
    return classify_user_signal(text) in (None, "affirm", "clarify")


# ── a final that arrives while the reply is still being prepared ────────────


async def straggler_at_bound(brain) -> bool:
    """True when the straggler final must not take the reply back.

    The reply has been taken back often enough with nothing said in between
    (reply_guard). A contact check is answered by the reply itself; other
    words wait for it once the allowance for new information is used up too.
    """
    guard = brain._reply_guard
    if not guard.cap_reached:
        return False
    straggler = " ".join(brain._pending_segments).strip()
    if attention_only(straggler):
        guard.report_once(brain._recorder, "contact_check")
        brain._recorder.add_event(
            "contact_check_answered_by_pending_reply", text=straggler[:120],
        )
        brain._pending_segments.clear()
        brain._last_buffered_final = None
        brain._pending_language = None
        brain._pending_level_samples.clear()
        brain._pending_turn_audio.clear()
        brain._transcript_timing.take_start()
        return True
    if guard.content_cap_reached and guard.defer_allowed():
        guard.report_once(brain._recorder, "straggler_final")
        await brain._schedule_finalize(PROTECTED_RECHECK_S, ignore_open_turn=True)
        return True
    return False


async def wait_for_rest(brain, waiting: str) -> bool:
    """True when the turn waits once more for the rest of its sentence.

    The sentence was turning to its point when the line went quiet: one
    longer wait for the rest of it, before the half that was heard is read
    as an answer.
    """
    if (
        brain._unfinished_wait_s > 0 and not brain._unfinished_waited
        and brain._identifier_capture is None and trails_off(waiting)
    ):
        brain._unfinished_waited = True
        brain._recorder.add_event(
            "unfinished_utterance_wait", text=waiting[:120], wait_s=brain._unfinished_wait_s,
        )
        await brain._schedule_finalize(brain._unfinished_wait_s, ignore_open_turn=True)
        return True
    brain._unfinished_waited = False
    return False


# ── turns answered with a fixed line and nothing else ───────────────────────


def open_fixed_turn(brain, text: str, audio_started_at: float | None, route: str) -> TurnRecord:
    """Record a caller turn that no model and no flow step will read."""
    from voice_runtime.brain import _HISTORY_MAX_TURNS

    brain._turn_counter += 1
    brain._latency.turn_id = brain._turn_counter
    brain._turn_reply_queued = False
    brain._turn_speech_plan = None
    brain._naturalness.set_turn_criticality(True, route)
    brain._discard_decision_prefetch(route)
    brain._discard_extraction_ahead()
    record = TurnRecord(role="user", text=text, audio_started_at=audio_started_at, route=route)
    brain._recorder.add_turn(record)
    brain._open_turn.text, brain._open_turn.record = text, record
    brain._history.append({"role": "user", "content": text})
    del brain._history[:-_HISTORY_MAX_TURNS]
    return record


async def notify_transcript(brain, text: str) -> None:
    from voice_runtime.brain import turn_time_iso

    await brain._notify_client({
        "type": "transcript", "text": text, "at": turn_time_iso(time.time()),
    })


def fixed_turn_done(brain) -> None:
    if brain._turn_reply_queued and not brain._reply_audio_started:
        brain._open_turn.completed_at = time.monotonic()


async def invite_to_finish(brain, text: str, audio_started_at: float | None) -> None:
    """The caller stopped mid-sentence and did not go on: ask them to.

    The half sentence is neither a refusal nor an answer, so nothing is
    decided on it: no model request, no flow step, the pending question
    stays pending. Once in a row; a second unfinished turn is read as it
    stands.
    """
    brain._unfinished_prompted = True
    open_fixed_turn(brain, text, audio_started_at, "unfinished_utterance")
    await notify_transcript(brain, text)
    brain._recorder.add_event("unfinished_utterance_prompted", text=text[:120])
    brain._begin_reply_tracking()
    await brain._ensure_session_setup()
    await brain._say(canned("invite_speak", brain._conversation_language))
    fixed_turn_done(brain)


async def early_turn(brain, text: str, audio_started_at: float | None) -> bool:
    """True when the turn was answered here, before routing: a first hello
    over the greeting, a machine's notice, an unfinished sentence, or a
    language the bot does not speak asked for by name."""
    if brain._pickup_hello_pending(text):
        await brain._answer_pickup_hello(text, audio_started_at)
        return True
    if await automated_turn(brain, text, audio_started_at):
        return True
    if closing_lifecycle.has_close(brain):
        return False
    if brain._unfinished_wait_s > 0 and trails_off(text):
        if not brain._unfinished_prompted:
            await invite_to_finish(brain, text, audio_started_at)
            return True
    else:
        brain._unfinished_prompted = False
    mention = language_follow.language_mentions(text)
    if mention is None or language_follow.step_offers_language_name(brain, text):
        return False
    if mention.requested:
        if brain._match_supported(mention.requested) is None:
            await language_follow.answer_unsupported_request(brain, text, mention.requested, audio_started_at)
            return True
        return False
    # Languages turned down and none asked for: never a request.
    return await language_follow.answer_declined_language(brain, text, mention, audio_started_at)


async def automated_turn(brain, text: str, audio_started_at: float | None) -> bool:
    """True when the whole turn is a machine's notice the recognizer
    delivered in pieces: judged as the one turn it is, at any point of the
    call."""
    if automated_line.opening_rule_reads(brain, text):
        # The opening's own answering-machine rule reads this turn (same
        # ending, recorded as before).
        return False
    notice = automated_line.merged_turn_kind(brain, text)
    if notice in automated_line.ENDING_KINDS:
        brain._automated_line.turn_endings += 1
        if automated_line.spared(brain, notice, text, source="turn"):
            return False        # a person is on this call: answered as speech
        await automated_line.close(brain, notice, text, audio_started_at, source="turn")
        return True
    if notice is not None and await automated_line.on_segment(brain, text, kind=notice):
        brain._open_turn.text = brain._open_turn.record = None
        return True
    return False


# ── the same question, again and again ──────────────────────────────────────


async def reask_allowed(brain, question: str, path: str) -> bool:
    """Whether the same question may be asked once more.

    A reply the flow cannot place leaves the step where it was and the
    question is asked again. Nothing ended that: a call-screening assistant
    was asked the same question seven times. The question may be re-asked
    ``voice_max_question_reasks`` times; after that the call is closed
    politely, never handed to a person on no answer. A different question
    starts a new count, and so does the same question met again later in the
    call: only re-asks on turns that follow one another count (one turn
    between them, such as an invitation to finish a sentence, does not break
    the run).
    """
    key = " ".join((question or "").split()).casefold()
    if key != brain._reask_key or brain._turn_counter - brain._reask_turn > 2:
        brain._reask_key, brain._reask_count = key, 0
    brain._reask_turn = brain._turn_counter
    brain._reask_count += 1
    if brain._max_question_reasks <= 0 or brain._reask_count <= brain._max_question_reasks:
        return True
    brain._recorder.flush_event_soon(
        "no_progress_bound_reached", path=path, reasks=brain._reask_count - 1,
    )
    await closing_lifecycle.begin(brain, "no_response", reason="no_progress")
    return False
