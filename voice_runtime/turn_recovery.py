"""Legacy recovery bodies for ConversationBrain._resume_missing_stt_final and _maybe_resume_interrupted_reply."""

import asyncio
import time

from shared.orchestration.deterministic_answers import (
    acknowledgement_only, attention_only, contact_check_only, yes_no_polarity,
)
from shared.orchestration.phrases import entry_question
from shared.orchestration.spoken_numbers import meaningful_language_words
from voice_runtime.stt_recovery import STTFinalMissingRevisedFrame


# Before a realtime recovery is spoken, the loop runs this many times: results
# for the same episode already received (a revision queued behind its report,
# a final queued behind its partial) reach the brain first. No time passes.
RECOVERY_SETTLE_TURNS = 20

# Queue to first audio, 7,045 replies (2026-11-20 to 2026-12-11):
# median 0.21 s on both systems; p90 0.35 s on DEMO and 0.41 s on production.
REPLY_AUDIO_DUE_S = 1.0
SHORT_FINAL_WORDS = 2


def reply_in_preparation(brain) -> bool:
    """Whether a quiet caller turn is still generating a reply, before a workflow or speech."""
    return (
        brain._open_turn.text is not None
        and brain._open_turn.workflow is None
        and brain._generation_in_flight()
        and not brain._turn_reply_queued
        and not brain._reply_audio_started
        and not brain._bot_speaking
        and brain._identifier_capture is None
    )


def adds_nothing_to_turn(turn: str | None, text: str) -> bool:
    """Whether a short final only checks contact or acknowledges the caller's existing turn."""
    if not (turn or "").strip() or any(char.isdigit() for char in text):
        return False
    if attention_only(text):
        return True
    if not acknowledgement_only(text) or yes_no_polarity(text) != "yes":
        return False
    return (
        (acknowledgement_only(turn) and yes_no_polarity(turn) == "yes")
        or (not attention_only(turn) and len(meaningful_language_words(turn)) > SHORT_FINAL_WORDS)
    )


def short_final_after_reply_queued(brain) -> str | None:
    """Handle orphan finals during preparation and before first audio (DEMO cv_fb5dd83617fe).

    Return "wait" for a listening word during generation or a short final while
    first audio is due, "held" when that audio covers the buffered final, or
    None to let the existing finalize path merge or dispatch it.
    """
    if not brain._pending_segments:
        return None
    if brain._turn_reply_queued:
        preparing = brain._generation_in_flight()
    else:
        generation = brain._generation
        preparing = generation is not None and not generation.done()
        if not preparing:
            return None
    if brain._identifier_capture is not None:
        return None
    text = " ".join(brain._pending_segments).strip()
    if len(meaningful_language_words(text)) > SHORT_FINAL_WORDS:
        return None
    if preparing and not adds_nothing_to_turn(brain._open_turn.text, text):
        return None
    started = brain._reply_audio_started_at
    if started is not None:
        newest = brain._pending_newest_final_at
        if not brain._bot_speaking or newest is None or newest > started:
            return None
        brain._held_before_reply = newest
        brain._recorder.add_event("stt_segment_held_during_bot_audio", reason="reply_pending", text=text[:200])
        return "held"
    if preparing:
        if brain._listening_word_wait != brain._pending_newest_final_at:
            brain._listening_word_wait = brain._pending_newest_final_at
            brain._recorder.add_event("listening_word_waits_for_reply", text=text[:200])
        return "wait"
    queued = brain._open_turn.completed_at
    if queued is not None and time.monotonic() - queued <= REPLY_AUDIO_DUE_S:
        return "wait"
    return None


def reply_audio_recheck_delay(brain, debounce: float) -> float:
    """Recheck at the debounce interval, capped by the first-audio window once queued."""
    queued = brain._open_turn.completed_at
    if queued is None:
        return debounce
    remaining = queued + REPLY_AUDIO_DUE_S - time.monotonic()
    return min(debounce, max(0.0, remaining))


def held_before_reply(brain) -> bool:
    return brain._held_before_reply is not None and brain._held_before_reply == brain._pending_newest_final_at


def retire_opening_greeting(brain, audio_started_at: float | None) -> None:
    """Hold opening confirmation until the caller could have heard its question.

    In one DEMO call an early yes was held until a later cut. In another, a
    yes answered an unrelated follow-up after the greeting was cut. Measure
    playback at speech onset and keep the question pending across such turns.
    """
    opening = brain._opening_greeting
    brain._opening_greeting = None
    identity = brain._identity
    if opening is not None:
        identity.opening_unheard = None
        identity.opening_reasked = False
        if (brain._policy is None and not opening["heard"] and (opening["interrupted"] or opening["failed"])
                and brain._pending_opening_question() and entry_question(opening["text"])):
            played = opening["played"]
            cut_at = brain._opening_cut_at
            if audio_started_at is not None and cut_at is not None and audio_started_at < cut_at:
                played = max(0.0, played - (cut_at - audio_started_at))
            if played < brain._greeting_question_heard_after(opening["text"], opening.get("audio_s")):
                identity.opening_unheard = opening["text"]
    if identity.opening_unheard is None:
        return

    spoken = sum(turn.role == "bot" for turn in brain._recorder.turns)
    if opening is None:
        last = brain._last_bot_reply
        if spoken == identity.opening_spoken:
            # A rewind removes the unplayed re-ask, restoring the previous bot-turn count.
            identity.opening_reasked = False
        elif (identity.opening_reasked or identity.is_identity_ask(last)
              or entry_question(last) == entry_question(identity.opening_unheard)):
            identity.opening_unheard = None
    identity.opening_spoken = spoken


async def on_missing_final(brain, frame) -> None:
    """A speech episode the recogniser gave no words for: its report, or
    later evidence about one already reported.

    A final that arrived before it and is still being settled (a re-read)
    is taken in first: words of older speech never answer — nor clear the
    recovery of — a newer episode that was lost."""
    previous = brain._settle_chain
    if previous is None or previous.done():
        await _weigh_missing_final(brain, frame)
        return
    settled = brain._settle_chain = asyncio.get_running_loop().create_future()
    brain._segments_settling += 1
    episode = brain._vad_episode         # physical speech starts seen when it arrived

    async def in_order() -> None:
        try:
            await asyncio.wait([previous])
            if not brain._closing:
                # Speech that began while it waited came after the episode
                # it reports: the report stands aside for it, as it would
                # have had it been weighed at once.
                brain._report_after_speech = brain._vad_episode != episode
                try:
                    await _weigh_missing_final(brain, frame)
                finally:
                    brain._report_after_speech = False
        finally:
            brain._segments_settling -= 1
            mark_settled(settled)
        await after_segment_settled(brain)

    task = asyncio.get_running_loop().create_task(in_order())
    brain._detached_segment_tasks.add(task)
    task.add_done_callback(brain._detached_segment_tasks.discard)


async def _weigh_missing_final(brain, frame) -> None:
    if isinstance(frame, STTFinalMissingRevisedFrame):
        await revise_missing_stt_final(brain, frame)
        return
    brain._report_last_final_seq = getattr(frame, "last_final_seq", None)
    try:
        await brain._recover_missing_stt_final(
            frame.generation, frame.during_reply, frame.heard, frame.recover_when_quiet,
        )
    finally:
        brain._report_last_final_seq = None


async def segment_ready(previous, plan):
    """The re-read of a final (``plan``, or None), once everything that
    arrived before it (``previous``) is settled: what ``_settle_transcription``
    takes as ``outcome``. The re-read itself runs meanwhile."""
    reread = None if plan is None else asyncio.ensure_future(plan)
    try:
        if previous is not None and not previous.done():
            await asyncio.wait([previous])
        return None if reread is None else await reread
    except asyncio.CancelledError:
        if reread is not None:
            reread.cancel()
        raise


def mark_settled(settled) -> None:
    """A final or report that had to wait is taken in: the next may go."""
    if settled is not None and not settled.done():
        settled.set_result(None)


def _parked(brain) -> dict:
    parked = brain._missing_stt_parked or {}
    if parked.get("generation") != brain._pending_missing_stt_generation:
        return {}
    return parked


def park_missing_stt_final(brain, generation, during_reply, under_audio, recover_when_quiet, waits=True) -> None:
    """Keep a lost episode's recovery for the next quiet moment, with what
    it was reported with. ``under_audio``: the bot was audible at the
    report, so it waits (or was let go) for what was heard.

    ``waits`` False: the report asked for nothing yet (nothing was heard
    that is owed). A realtime report is still kept, dormant, until it is
    superseded (fresh speech, the caller's words, shutdown) or replaced by
    a newer report: later evidence may still make it owed
    (``revise_missing_stt_final``). A legacy report is not kept.

    A realtime report (``recover_when_quiet``) also names the reply that was
    already being produced when the episode began (dispatched before it):
    that reply finishing is not a replacement response, so the recovery
    waits for it and is tried again when it ends."""
    suspended = bool(recover_when_quiet and (brain._physical_speech_active or brain._report_after_speech))
    if waits and not suspended:
        brain._pending_missing_stt_generation = generation
    elif not recover_when_quiet:
        return
    wait_for = None
    if (recover_when_quiet and brain._generation_in_flight()
            and brain._vad_episode > brain._open_turn.vad_episode):
        wait_for = brain._generation
        wait_for.add_done_callback(lambda task: _waited_reply_done(brain, task))
    brain._missing_stt_parked = {
        "generation": generation, "during_reply": during_reply,
        "under_audio": under_audio, "wait_for": wait_for, "dormant": not waits,
        "realtime": bool(recover_when_quiet), "saves": brain._reply_saves,
        # Words already in hand at the report arrived before it: older
        # speech. They are answered first, by the reply their dispatch
        # starts (``older_reply``, see reply_started): that reply is not one
        # in this episode's place. Let go unanswered, they excuse nothing.
        "older_text": bool(recover_when_quiet and brain._pending_segments), "older_reply": None,
        "last_final_seq": brain._report_last_final_seq,
        # Reported while new speech was going on: it stands aside for that
        # speech, which supersedes it if it has sound (the adapter gives it
        # back when it had none).
        "suspended": suspended,
    }


def _replaced_by_reply(brain, parked) -> bool:
    """A reply was saved since the report, by anything but the reply the
    episode was reported under or the answer to older words in hand at the
    report: the caller got an answer in its place."""
    saver = brain._reply_saved_by
    excused = saver is parked.get("wait_for") or (saver is not None and saver is parked.get("older_reply"))
    return (
        bool(parked.get("realtime")) and brain._reply_saves != parked.get("saves", brain._reply_saves)
        and not excused
    )


def _schedule_settled(brain, parked) -> None:
    task = parked.get("settle")
    if task is None or task.done():
        parked["settle"] = brain.create_task(_settled(brain, parked["generation"]))


async def _settled(brain, generation) -> None:
    """The recovery once results already received were taken in."""
    for _ in range(RECOVERY_SETTLE_TURNS):
        await asyncio.sleep(0)
    parked = _parked(brain)
    if parked.get("generation") != generation:
        brain._arm_silence_timer()
        return
    parked["settled"] = True
    try:
        asked = await brain._resume_missing_stt_final()
    finally:
        parked["settled"] = False
    if not asked:
        brain._arm_silence_timer()


def note_appending(brain, frame) -> None:
    """What the adapter said about the final whose words are being taken in
    (read once, by older_words_keep_report)."""
    brain._appending_generation = getattr(frame, "speech_generation", None)
    brain._appending_final_seq = getattr(frame, "final_seq", None)
    brain._appending_leaves_owed = bool(getattr(frame, "leaves_owed", False))


def older_words_keep_report(brain) -> bool:
    """Words being taken in do not answer a parked realtime report when the
    adapter says they are earlier words: a final it had already passed on
    when it reported, a final of older speech, or part of the reported
    speech that leaves a gap unheard. They are answered first and the loss
    stays owed, waiting for their answer as for older words in hand at the
    report."""
    parked = brain._missing_stt_parked
    generation, seq, owed = brain._appending_generation, brain._appending_final_seq, brain._appending_leaves_owed
    brain._appending_generation, brain._appending_final_seq, brain._appending_leaves_owed = None, None, False
    if parked is None or not parked.get("realtime"):
        return False
    reported, last = parked.get("generation"), parked.get("last_final_seq")
    earlier = (
        (seq is not None and last is not None and seq <= last)
        or (generation is not None and reported is not None and generation < reported)
        or (generation is not None and generation == reported and owed)
    )
    if not earlier:
        return False
    parked["older_text"] = True
    return True


def reply_started(brain) -> None:
    """A caller turn's reply began: the dispatch of the words in hand. If
    they are the older words of a report (``older_text``), this reply is
    their answer (``older_reply``): the recovery waits for it, as for the
    reply it was reported under, and is tried again when it ends."""
    parked = brain._missing_stt_parked or {}       # waiting, dormant or set aside alike
    if parked.get("older_text") and parked.get("older_reply") is None and brain._generation is not None:
        parked["older_reply"] = task = brain._generation
        task.add_done_callback(lambda done: _waited_reply_done(brain, done))


async def after_held_words_dropped(brain) -> None:
    """Held words were let go unanswered (filler, a stale short word): a
    recovery that waited for their answer is weighed now, not after the
    silence ladder."""
    if brain._pending_missing_stt_generation is not None and not brain._pending_segments:
        await brain._resume_missing_stt_final()


def _waited_reply_done(brain, task) -> None:
    """The reply a recovery waited for was produced: try it again now (it
    still waits while audio plays, and the bot falling quiet tries again)."""
    parked = _parked(brain)
    if brain._closing or (parked.get("wait_for") is not task and parked.get("older_reply") is not task):
        return
    brain.create_task(brain._resume_missing_stt_final())


async def after_segment_settled(brain) -> None:
    """A final that waited for a re-read was settled: a recovery that waited
    for it is weighed now (its words, if they were these, already cleared it)."""
    if not brain._segments_settling and brain._pending_missing_stt_generation is not None:
        await brain._resume_missing_stt_final()


def suspend_missing_stt_final(brain, logical: bool = False) -> None:
    """Fresh speech began: a waiting (or dormant) recovery stands aside. The
    caller's words, a report of that speech's own or a newer reply drop it;
    only the adapter's word that the start had no sound at all
    (``restore``) lets it stand again. A legacy record is never restored.

    ``logical``: a turn start the strategies confirmed. A realtime recovery
    does not stand aside for it: physical speech already set it aside, and a
    start confirmed by the reported speech's own late final is not new
    speech — that final settles the recovery (accepted words clear it, a
    rejection leaves it owed)."""
    parked = brain._missing_stt_parked
    if logical and parked is not None and parked.get("realtime"):
        return
    brain._pending_missing_stt_generation = None
    if brain._missing_stt_parked is not None:
        brain._missing_stt_parked["suspended"] = True


async def revise_missing_stt_final(brain, frame) -> None:
    """Later evidence about an episode already reported, weighed both ways
    while its recovery is still possible.

    It is owed when the reply was cut, or words that are not a contact
    check were heard in it and no result reached all of it, or it is quiet
    speech (neither during the reply nor reported under its audio). A
    waiting recovery that is no longer owed goes dormant; a dormant one that
    is owed now waits again — the same report, no second report and no
    second charge on the budget. Fresh speech, the caller's words and
    shutdown drop the record (``ConversationBrain`` clears it with the
    waiting generation)."""
    parked = brain._missing_stt_parked
    if not parked or parked["generation"] != frame.generation:
        return
    if parked.get("suspended"):
        if not getattr(frame, "restore", False) or brain._report_after_speech:
            # Fresh speech came since: not this episode's evidence any more.
            # A no-sound restore that waited while newer speech began says
            # nothing about that speech.
            return
        parked["suspended"] = False
        parked["dormant"] = True
    cut = bool(brain._interrupted_reply or brain._caller_cut_reply)
    words = bool(frame.heard.strip()) and not contact_check_only(frame.heard)
    owed = cut or (not frame.answered and (words or not (parked["during_reply"] or parked["under_audio"])))
    waiting = brain._pending_missing_stt_generation == frame.generation
    if _replaced_by_reply(brain, parked):
        # Another reply was given since: it answered the caller in the
        # episode's place.
        brain._pending_missing_stt_generation = brain._missing_stt_parked = None
        return
    if waiting and not owed:
        brain._pending_missing_stt_generation = None
        parked["dormant"] = True
        brain._recorder.add_event(
            "stt_final_missing_ignored", generation=frame.generation,
            reason="answered_after_report" if frame.answered else "heard_withdrawn",
        )
    elif not waiting and parked.get("dormant") and owed and not brain._closing:
        parked["dormant"] = False
        brain._pending_missing_stt_generation = frame.generation
        brain._recorder.add_event("stt_final_missing_rearmed", generation=frame.generation)
        await brain._resume_missing_stt_final()


async def resume_missing_stt_final(brain) -> bool:
    if brain._pending_missing_stt_generation is None:
        return False
    parked = _parked(brain)
    producing = brain._generation_in_flight()
    # Older words in hand at the report are answered first: while they wait
    # for their dispatch they stand in front of the recovery instead of
    # replacing it; let go unanswered, they excuse nothing any more.
    older_first = bool(parked.get("older_text")) and parked.get("older_reply") is None
    if older_first and not brain._pending_segments:
        parked["older_text"] = older_first = False
    # A reply generation that began after the episode replaces it; the one
    # the episode was reported under (``park_missing_stt_final``) and the
    # answer to the older words do not.
    replaced = (
        producing and not older_first
        and brain._generation is not parked.get("wait_for") and brain._generation is not parked.get("older_reply")
    ) or _replaced_by_reply(brain, parked)
    if brain._closing or (brain._pending_segments and not older_first) or replaced:
        brain._pending_missing_stt_generation = brain._missing_stt_parked = None
        return False
    if older_first:
        return False
    if brain._physical_speech_active:
        # Speech is going on: the recovery stands aside for it. Only a start
        # that turns out to have no sound at all gives it back.
        suspend_missing_stt_final(brain)
        return False
    if producing or brain._bot_speaking or brain._turn_active or brain._segments_settling:
        return False
    if parked.get("realtime") and not parked.get("settled"):
        # Results for this very episode may already be on their way (a
        # revision behind the report, a final behind a partial): they are
        # taken in first, then everything above is weighed again.
        _schedule_settled(brain, parked)
        return True
    generation = brain._pending_missing_stt_generation
    brain._pending_missing_stt_generation = brain._missing_stt_parked = None
    if brain._hold_active():
        # The caller asked for time and is doing something else (talking
        # to someone, turning pages). Speech that produced no transcript
        # is not a failed answer: asking the waiting question again two
        # seconds after "I am on the line" (DEMO cv_9b2f1839a044) is the
        # opposite of waiting.
        brain._recorder.add_event(
            "stt_final_missing_ignored", generation=generation,
            reason="hold_active",
        )
        brain._arm_silence_timer()
        return False
    if brain._stt_repeat_prompts >= 2:
        return False
    brain._cancel_workflow_close("stt_final_missing")
    brain._stt_repeat_prompts += 1
    brain._disarm_silence_timer()
    if brain._interrupted_reply:
        # The lost speech's audio cut a reply the caller never heard out
        # (DEMO cv_c337303f00bb: the docket confirmation was cut after
        # 1.15 s and replaced by a generic clarification; the caller then
        # asked whether the ticket had been raised). Nothing was
        # understood, so the cut reply is what the caller still needs.
        brain._recorder.flush_event_soon(
            "stt_repeat_requested", attempt=brain._stt_repeat_prompts,
            action="resume_interrupted_reply",
        )
        await brain._maybe_resume_interrupted_reply()
        return True
    brain._recorder.flush_event_soon(
        "stt_repeat_requested", attempt=brain._stt_repeat_prompts,
        action="reask_pending_question" if brain._missing_stt_pending_question()
        else "ask_repeat",
    )
    await brain._say(brain._missing_stt_repeat_prompt())
    return True


async def maybe_resume_interrupted_reply(brain) -> None:
    reply = brain._interrupted_reply
    if not reply:
        return
    if (
        brain._closing
        or brain._bot_speaking
        or brain._turn_active
        or brain._pending_segments
        or brain._generation_in_flight()
    ):
        return
    brain._interrupted_reply = None
    brain._recorder.add_event(
        "bot_reply_resumed_after_announcement", chars=len(reply)
    )
    # The browser client drops all audio after an `interruption` event
    # until the next reply announces itself (bot_text or
    # bot_speaking_started, src/services/voiceClient.ts). A re-spoken
    # reply is delivery-only (no bot_text: it is already in the
    # transcript), so it must lift that gate itself or the caller hears
    # nothing (2026-09-24 runtime test: the whole resumed greeting was
    # discarded client-side).
    await brain._notify_client({"type": "event", "name": "bot_speaking_started"})
    # Delivery-only: the reply is already in history and the transcript.
    await brain._speak_transient(reply)
    if brain._completed_workflow is not None and reply == brain._workflow_farewell_text:
        await brain._close_workflow_completed(brain._completed_workflow)


def carry_unheard_reply(brain) -> None:
    """Keep the previous reply pending when an unfinished caller turn is rewound.

    Each dispatch increments the turn counter. In DEMO call cv_947b100b3d52,
    three rewinds put the wait beyond the guard's next-turn check, so a later
    yes advanced the workflow after only 1.28 seconds of its question.
    """
    record = brain._unheard_reply
    if record is not None and record["turn"] == brain._turn_counter - 1:
        record["turn"] = brain._turn_counter
