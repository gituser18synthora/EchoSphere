"""Word-confirmed barge-in — the user-turn start policy for noisy callers.

With the stock ``VADUserTurnStartStrategy``, ANY audio that survives the
caller audio gate and reads as speech to Silero starts a user turn, and a turn
started while the bot is speaking is an interruption: the reply's audio is
cancelled mid-word. That is the right behaviour for a genuine barge-in, but
background conversation is real speech too — an energy gate cannot separate a
colleague talking near the caller's microphone from the caller, so every blip
of ambient chatter chopped the bot off (observed in browser testing as
"choppy, breaking audio": 2–4 ``barge_in`` cancellations per short call, the
greeting cut twice within 3 seconds).

This strategy makes the *transcript* the arbiter while the bot is speaking,
with a sustained-speech fallback for providers that cannot produce one
mid-utterance:

- bot quiet → VAD starts the turn immediately except while a caller's reply
  is still in preparation, when a short speech start waits for confirmation;
- bot speaking → VAD activity is noted but does NOT start a turn; the turn
  (and the interruption it implies) fires when EITHER
  (a) the STT transcribes at least ``min_words`` words — ambient noise rarely
  survives STT as multiple confident words, while a real "एक मिनट रुकिए"
  does; OR
  (b) VAD speech has been SUSTAINED for ``vad_fallback_secs`` — the
  transcript arbiter assumes interim transcripts exist, but Sarvam's
  streaming STT only produces a final when its socket is flushed at VAD
  stop, so a caller who keeps talking would otherwise never be able to
  interrupt at all. Post-gate noise (already 200 ms sustained and above the
  echo margin) very rarely also sustains Silero speech for a full second.
- bot stops speaking while gated VAD speech is live → the turn opens
  immediately: the word gate's rationale (protecting audible speech from
  being chopped) no longer applies, and without this the caller's opening
  words waited on the transcript for nothing.

A recognized contact check, go-ahead, pure hum or recording notice suppresses
word confirmation and the duration fallback for that speech episode until
substantive text arrives. Before STT identifies speech, the bounded VAD fallback still
allows callers using providers without interims to interrupt. A final below
``min_words`` can also confirm with caller VAD evidence when the brain
identifies a reply to an already-heard question or a request for attention;
acquiring the floor is separate from accepting a business answer.
With the transcript-only floor, only a directed stop or wait can use the
short-final exception, and only with the brain's attention context.

Hybrid / provisional mode (``provisional_duck=True``): the arbiters above
decide too late to be gentle and too early to be sure. In provisional mode a
VAD start while the bot speaks marks a PROVISIONAL interruption and asks the
playback duck (voice_runtime.playback_duck) to pause the reply at once; the
interruption is COMMITTED when speech sustains for ``commit_secs`` or a final
carries ``min_words`` words, and otherwise, when the VAD stops first, the
reply RESUMES where it paused and no turn is opened (the transcript, if any,
is judged by the brain's own rules). 2026-09-18 benchmark over 472 episodes:
every genuine substantive barge-in still commits; blips and backchannels
become a short pause instead of a cancelled reply.

Background-speech guard (optional ``speech_classifier``): another person
talking near the handset is real, multi-word, sustained speech — both
arbiters above confirm it (2026-09-18: a second speaker at −40…−50 dBFS
interrupted the bot through the sustained-VAD fallback on every trial). When
the pipeline supplies a caller-level classifier (voice_runtime.caller_level),
each confirmation first asks whether the LIVE gated speech sits far below the
caller's own established level; if so the interruption is withheld (recorded
through ``on_suppressed``) and the bot keeps talking. Genuine caller-level
speech — and any speech before a baseline exists — confirms exactly as
before. In shadow mode (``enforce_background=False``) the verdict is only
recorded.
"""

import inspect
import logging
import time

from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    Frame,
    InterimTranscriptionFrame,
    TranscriptionFrame,
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.turns.types import ProcessFrameResult
from pipecat.turns.user_start.base_user_turn_start_strategy import (
    BaseUserTurnStartStrategy,
)

from shared.orchestration.deterministic_answers import (
    acknowledgement_only, attention_only, directed_stop_only,
)
from shared.orchestration.router import is_bare_hmm
from voice_runtime.announcements import meaningful_speech_words, strip_recording_announcement

logger = logging.getLogger(__name__)

# A suppressed sustained-speech confirmation is re-evaluated at this cadence
# while the same VAD episode continues (the caller may start talking OVER the
# background, raising the live level), bounding the evidence events per second.
_SUPPRESSION_RECHECK_S = 0.5
# Phone restarts, 2026-11-01 to 2026-12-11. Count (% of speech under 0.6 s):
# First final        none     background    one word    two words    3+ words
# DEMO            336 (50%)    37 (46%)    746 (48%)   322 (48%)   1322 (8%)
# Production       48 (57%)    17 (31%)    105 (60%)    58 (41%)    233 (4%)
_QUIET_START_S = 0.6
_QUIET_START_SHORT_WORDS = 2
_QUIET_START_FINAL_WAIT_S = 1.5
# Interim-transcript confirmation (realtime STT partials while the bot speaks):
# the VAD must have shown the caller speaking for at least this long, and the
# interim's leading words must be unchanged since the previous interim of the
# same speech episode (stable over this many consecutive updates).
_INTERIM_VAD_MIN_S = 0.3
_INTERIM_STABLE_UPDATES = 2
_INTERIM_HISTORY = 8
# Endpointed STT can deliver its final after VAD has stopped. Only a recent
# gated caller episode may qualify the context-aware short-final exception;
# an orphan/echo final must not acquire the floor by containing "yes".
_SHORT_FINAL_VAD_LOOKBACK_S = 2.0


def _non_substantive_transcript(text: str) -> bool:
    """Positive evidence of a hum, notice or punctuation, not missing STT.

    Once the provider has identified a pure hum, the duration fallback must
    not turn that same hum into an interruption on the next audio frame.
    A later content-bearing partial/final restores the ordinary fallback.
    """
    remainder, notice = strip_recording_announcement(text)
    return bool(
        (notice and not remainder)
        or (remainder.strip() and (
            is_bare_hmm(remainder) or not meaningful_speech_words(remainder)
        ))
    )


async def _call_hook(hook, *args) -> None:
    """Invoke a sync or async evidence/control hook; never let it break a turn."""
    if hook is None:
        return
    try:
        result = hook(*args)
        if inspect.isawaitable(result):
            await result
    except Exception:  # noqa: BLE001 — hooks are side channels
        logger.debug("barge-in hook failed", exc_info=True)


def _preparing_reply(predicate) -> bool:
    try:
        return predicate is not None and bool(predicate())
    except Exception:
        logger.debug("reply preparation state unavailable", exc_info=True)
        return False


class WordConfirmedBargeInStrategy(BaseUserTurnStartStrategy):
    """VAD-started turns while the bot is quiet; word- or duration-confirmed
    while it speaks.

    Args:
        min_words: Transcribed words required for a turn start (= interruption)
            while the bot is speaking. A FINAL transcript confirms on its own.
            An INTERIM (partial) transcript confirms only when its leading
            words are stable across two consecutive updates AND the VAD shows
            sustained caller speech right now (``_INTERIM_VAD_MIN_S``): on the
            Sarvam realtime socket the partial of an always-open utterance
            accumulates the bot's own PSTN echo word by word and, counted
            alone, cut every long reply 2–6 s in (live, 2026-10-22).
        vad_fallback_secs: Sustained gated VAD speech that confirms a barge-in
            without any transcript. 0 disables the fallback (transcript-only
            confirmation, the pre-2026-08-11 behaviour). Used when
            ``provisional_duck`` is off.
        provisional_duck: Hybrid mode — pause the reply at VAD start, commit
            after ``commit_secs`` of sustained speech or ``min_words`` words,
            otherwise resume (see module docstring).
        commit_secs: Sustained gated speech that commits a provisional
            interruption in hybrid mode.
        on_provisional: Control hook ``(active: bool)`` (sync or async) —
            the playback duck's ``set_provisional``.
        speech_classifier: Optional zero-argument callable returning a
            ``LevelVerdict`` (or None when the live segment is too short to
            judge) for the caller audio gate's live segment. A
            ``background_suspect`` verdict withholds the interruption.
        enforce_background: When False the classifier's verdict is recorded
            via ``on_suppressed`` but the interruption proceeds (shadow mode).
        on_confirmed: Evidence hook ``(reason, sustained_seconds)``.
        reply_in_preparation: Optional synchronous ``() -> bool`` that asks whether
            a quiet speech start should wait for evidence before opening a turn.
        on_quiet_start: Evidence hook ``(outcome, reason, held_seconds)`` called
            when a held speech start is confirmed, not confirmed, or released.
        reply_protected: Optional synchronous ``() -> bool``: the reply in
            preparation must reach the caller before sound alone may take it
            back again (the rewind bound of ``voice_runtime.reply_guard``).
        on_contact_check: Zero-argument evidence hook for each contact check or
            go-ahead held on an interim or final while the bot is speaking.
        on_provisional_change: Evidence hook ``(state, sustained_seconds)``
            with state ``"provisional"`` or ``"resumed"``.
        on_suppressed: Evidence hook ``(arbiter, sustained_seconds, verdict,
            enforced)`` called when a confirmation was (or in shadow mode,
            would have been) withheld as background speech.
        short_final_context: Optional synchronous ``(text) -> str | None``
            callback. "answer" or "attention" permits a final below the word
            threshold when the brain knows its question context and a recent
            gated VAD episode exists. Interims never use this exception.
    """

    def __init__(
        self, *, min_words: int = 2, vad_fallback_secs: float = 1.0,
        provisional_duck: bool = False, commit_secs: float = 1.0,
        on_provisional=None, on_provisional_change=None,
        on_confirmed=None, speech_classifier=None, enforce_background: bool = True,
        on_suppressed=None, require_transcript: bool = False,
        meaningful_words: int = 2, start_protection: bool = False,
        caller_reference_ready=None, short_final_context=None, on_contact_check=None,
        reply_in_preparation=None, on_quiet_start=None, on_unheard_transcript=None,
        reply_protected=None, **kwargs
    ):
        self._require_transcript = bool(require_transcript)
        self._meaningful_words = max(1, int(meaningful_words))
        self._start_protection = bool(start_protection)
        self._reference_ready = caller_reference_ready
        self._short_final_context = short_final_context
        super().__init__(**kwargs)
        self._min_words = max(1, int(min_words))
        self._vad_fallback_secs = max(0.0, float(vad_fallback_secs))
        self._provisional_duck = bool(provisional_duck)
        self._commit_secs = max(0.1, float(commit_secs))
        self._on_provisional = on_provisional
        self._on_provisional_change = on_provisional_change
        self._bot_speaking = False
        self._reply_in_preparation = reply_in_preparation
        # ``() -> bool``: the reply being prepared has been taken back often
        # enough with nothing said in between (voice_runtime.reply_guard).
        # A quiet speech start then never opens a turn on sound or words
        # alone; it is released when that reply becomes audible, and from
        # there the caller interrupts it like any other reply.
        self._reply_protected = reply_protected
        self._quiet_protected = False
        self._on_quiet_start = on_quiet_start
        self._quiet_started_at: float | None = None
        self._quiet_stopped_at: float | None = None
        self._quiet_background = False
        self._user_turn_open = False
        self._vad_speech_since: float | None = None
        self._last_vad_stopped_at: float | None = None
        self._non_substantive = False
        self._provisional = False
        # Evidence hook: the gateway log used to be the only place the
        # confirmation reason existed, so a call's barge-ins could not be
        # classified from its own event stream (2026-09-17 live audit had to
        # join journalctl lines to Mongo by wall-clock). The pipeline wires
        # this to the session recorder.
        self._on_confirmed = on_confirmed
        self._on_contact_check = on_contact_check
        self._speech_classifier = speech_classifier
        self._enforce_background = bool(enforce_background)
        self._on_suppressed = on_suppressed
        self._on_unheard_transcript = on_unheard_transcript
        self._last_suppressed_at: float | None = None
        # The last time local voice activity began or ended, in the whole call
        # (see _unheard): None until the call's first one.
        self._local_speech_at: float | None = None
        self._local_speech_open = False
        # Leading words of the interim transcripts seen in the current VAD
        # speech episode, newest last (see _interim_confirms).
        self._interim_words: list[tuple[str, ...]] = []

    @property
    def provisional(self) -> bool:
        """Whether a provisional (paused, uncommitted) interruption is live."""
        return self._provisional

    @property
    def _sustain_window(self) -> float:
        return self._commit_secs if self._provisional_duck else self._vad_fallback_secs

    async def handle_user_turn_started(self):
        """Per-turn reset (pipecat >= 1.6 hook; ``reset`` is deprecated).
        ``_bot_speaking`` deliberately survives: it mirrors frame-derived
        transport state, not per-turn state — a barge-in turn starts
        precisely while the bot is still speaking."""
        self._user_turn_open = True
        self._quiet_started_at = self._quiet_stopped_at = None
        self._quiet_background = False
        self._quiet_protected = False
        self._vad_speech_since = None
        self._last_vad_stopped_at = None
        self._non_substantive = False
        self._last_suppressed_at = None
        self._provisional = False
        self._interim_words = []
        await super().handle_user_turn_started()

    async def handle_user_turn_stopped(self):
        self._user_turn_open = False
        await super().handle_user_turn_stopped()

    def _interim_confirms(self, text: str) -> str | None:
        """Why an interim transcript confirms the interruption, or None.

        Interims are cumulative and arrive for whatever audio the gate let
        through, including the bot's own echo on a phone leg; a word count
        alone is therefore no evidence of a caller. Two things together are:
        the caller audio gate + VAD currently report sustained speech
        (``_INTERIM_VAD_MIN_S``), and the interim's first ``min_words`` words
        did not change since the previous interim of this speech episode.
        """
        words = tuple(meaningful_speech_words(text or ""))
        threshold = self._meaningful_words if self._require_transcript else self._min_words
        if len(words) < threshold:
            self._interim_words.append(words)
            return None
        head = words[:threshold]
        previous = self._interim_words[-1][:threshold] if self._interim_words else None
        self._interim_words.append(words)
        del self._interim_words[:-_INTERIM_HISTORY]
        sustained = self._sustained()
        if sustained is None or sustained < _INTERIM_VAD_MIN_S:
            return None
        if previous != head:
            return None
        return (
            f"interim transcript ({len(words)} words >= {threshold}, "
            f"stable over {_INTERIM_STABLE_UPDATES} updates, VAD {sustained:.1f}s)"
        )

    def _sustained(self) -> float | None:
        if self._vad_speech_since is None:
            return None
        return time.monotonic() - self._vad_speech_since

    def _short_final_reason(self, text: str) -> str | None:
        # Only a directed stop can pass below the transcript-only floor. It needs
        # recent caller VAD, brain attention context and the usual caller-level,
        # start-protection and background checks before confirmation.
        if self._short_final_context is None or (self._require_transcript and not directed_stop_only(text)):
            return None
        recent_vad = self._vad_speech_since is not None or (
            self._last_vad_stopped_at is not None
            and time.monotonic() - self._last_vad_stopped_at <= _SHORT_FINAL_VAD_LOOKBACK_S
        )
        if not recent_vad:
            return None
        try:
            context = self._short_final_context(text)
        except Exception:  # noqa: BLE001 — a failed hint cannot cancel audio
            logger.debug("barge-in short-final context unavailable", exc_info=True)
            return None
        if context == "attention" or (context == "answer" and not self._require_transcript):
            return f"contextual short final ({context})"
        return None

    async def _begin_provisional(self) -> None:
        if self._provisional:
            return
        self._provisional = True
        logger.info("barge-in provisional: pausing reply")
        await _call_hook(self._on_provisional_change, "provisional", self._sustained())
        await _call_hook(self._on_provisional, True)

    async def _end_provisional(self, resumed: bool, sustained: float | None = None) -> None:
        """Leave the provisional state. ``resumed`` means the reply continues
        (no commit); on a commit the interruption frames clear the duck."""
        if not self._provisional:
            return
        self._provisional = False
        if resumed:
            logger.info("barge-in provisional ended without commit: resuming reply")
            await _call_hook(self._on_provisional_change, "resumed", sustained)
            await _call_hook(self._on_provisional, False)

    def _background_suspect(self, arbiter: str, *, startup_hold: bool = True) -> bool:
        """Whether the live gated speech reads as background and, when
        enforcing, must NOT confirm this interruption."""
        if startup_hold and self._startup_hold():
            return True
        if self._speech_classifier is None:
            return False
        try:
            verdict = self._speech_classifier()
        except Exception:  # noqa: BLE001 — evidence must never block a turn
            logger.debug("barge-in speech classifier failed", exc_info=True)
            return False
        if verdict is None or not getattr(verdict, "suspect", False):
            return False
        self._last_suppressed_at = time.monotonic()
        logger.info(
            "barge-in %s as background speech (%s, delta %s dB)",
            "suppressed" if self._enforce_background else "flagged",
            arbiter, getattr(verdict, "delta_db", None),
        )
        if self._on_suppressed is not None:
            try:
                self._on_suppressed(
                    arbiter, self._sustained(), verdict, self._enforce_background
                )
            except Exception:  # noqa: BLE001 — evidence must never block a turn
                logger.debug("barge-in suppression hook failed", exc_info=True)
        return self._enforce_background

    def _unheard(self, words: int = 0) -> bool:
        """Whether words arrived for which nobody was heard speaking.

        Recognized words stop the bot because the caller is speaking over it.
        Words with no local voice activity now or in the last
        ``_SHORT_FINAL_VAD_LOOKBACK_S`` are not that: the recognizer made them
        out of sound the line's own voice detection did not take for speech
        (measured on 2026-12-17: of 40 finals in which a second reading found
        no words, 19 had no voice activity in the two seconds before them; of
        173 finals with words, 2). They stay what they are for the turn that
        follows; they do not cut the reply. A call in which no voice activity
        was ever reported has no such evidence to ask for.
        """
        at = self._local_speech_at
        if at is None or self._local_speech_open:
            return False
        since = time.monotonic() - at
        if since <= _SHORT_FINAL_VAD_LOOKBACK_S:
            return False
        logger.info("barge-in transcript without local speech (%.1fs since voice activity)", since)
        if self._on_unheard_transcript is not None:
            try:
                self._on_unheard_transcript(words, since)
            except Exception:  # noqa: BLE001 — evidence must never block a turn
                logger.debug("barge-in unheard-transcript hook failed", exc_info=True)
        return True

    def _startup_hold(self) -> bool:
        if not self._start_protection:
            return False
        try:
            return self._reference_ready is None or not self._reference_ready()
        except Exception:
            return True  # Opted-in conservative startup; do not guess a speaker.

    async def _confirm(self, why: str) -> ProcessFrameResult:
        sustained = self._sustained()
        self._vad_speech_since = None
        self._last_vad_stopped_at = None
        self._non_substantive = False
        self._last_suppressed_at = None
        was_provisional = self._provisional
        await self._end_provisional(resumed=False)
        logger.info("barge-in confirmed (%s)", why)
        if self._on_confirmed is not None:
            try:
                self._on_confirmed(why, sustained)
            except Exception:  # noqa: BLE001 — evidence must never block a turn
                logger.debug("barge-in confirmation hook failed", exc_info=True)
        if was_provisional:
            logger.debug("barge-in committed after provisional pause")
        await self.trigger_user_turn_started()
        return ProcessFrameResult.STOP

    async def _quiet_start(self, frame: Frame) -> ProcessFrameResult | None:
        """Keep a brief VAD episode from discarding an in-flight, unheard reply."""
        started = self._quiet_started_at
        if isinstance(frame, VADUserStartedSpeakingFrame):
            protected = _preparing_reply(self._reply_protected)
            if started is None and (
                self._bot_speaking
                or self._user_turn_open
                or not (protected or _preparing_reply(self._reply_in_preparation))
            ):
                return None
            self._quiet_started_at = time.monotonic()
            self._quiet_stopped_at = None
            self._quiet_background = False
            self._quiet_protected = protected
            self._last_suppressed_at = None
            return ProcessFrameResult.CONTINUE
        if started is None:
            return None

        now = time.monotonic()
        stopped = self._quiet_stopped_at
        protected = self._quiet_protected and _preparing_reply(self._reply_protected)
        if isinstance(frame, BotStartedSpeakingFrame):
            # A protected reply is given its own interruption window: only
            # speech sustained over its audio cuts it, not the sound that
            # was already there before it began.
            self._vad_speech_since = (
                None if stopped is not None else now if self._quiet_protected else started
            )
            outcome, reason = "released", "bot_started_speaking"
        elif isinstance(frame, VADUserStoppedSpeakingFrame):
            self._quiet_stopped_at = now
            return ProcessFrameResult.CONTINUE
        elif isinstance(frame, TranscriptionFrame):
            words = len(meaningful_speech_words(frame.text or ""))
            if protected and stopped is None:
                return ProcessFrameResult.CONTINUE
            if words > _QUIET_START_SHORT_WORDS and not self._quiet_background and not protected:
                outcome, reason = "confirmed", f"transcript ({words} words)"
            elif stopped is not None:
                outcome = "not_confirmed"
                reason = (
                    "background" if self._quiet_background
                    else "reply_protected" if protected and words > _QUIET_START_SHORT_WORDS
                    else "short_final"
                )
            else:
                return ProcessFrameResult.CONTINUE
        elif stopped is not None:
            if now - stopped <= _QUIET_START_FINAL_WAIT_S:
                return ProcessFrameResult.CONTINUE
            outcome, reason = "not_confirmed", "no_final"
        else:
            if protected:
                return ProcessFrameResult.CONTINUE
            if now - started >= _QUIET_START_S:
                reason = "sustained speech"
            elif not _preparing_reply(self._reply_in_preparation):
                reason = "preparation moved on"
            else:
                return ProcessFrameResult.CONTINUE
            if self._last_suppressed_at is not None and (
                now - self._last_suppressed_at < _SUPPRESSION_RECHECK_S
            ):
                return ProcessFrameResult.CONTINUE
            if self._background_suspect("reply_in_preparation", startup_hold=False):
                self._quiet_background = True
                return ProcessFrameResult.CONTINUE
            outcome = "confirmed"

        self._quiet_started_at = self._quiet_stopped_at = None
        self._quiet_background = False
        self._quiet_protected = False
        await _call_hook(self._on_quiet_start, outcome, reason, now - started)
        if outcome == "confirmed":
            await self.trigger_user_turn_started()
            return ProcessFrameResult.STOP
        if outcome == "released":
            return None  # Also let the normal bot playback tracking see the frame.
        return ProcessFrameResult.CONTINUE

    async def process_frame(self, frame: Frame) -> ProcessFrameResult:
        """Start the user turn per the policy above.

        Args:
            frame: The frame to be analyzed.

        Returns:
            STOP when the user turn started, CONTINUE otherwise.
        """
        if isinstance(frame, (VADUserStartedSpeakingFrame, VADUserStoppedSpeakingFrame)):
            self._local_speech_at = time.monotonic()
            self._local_speech_open = isinstance(frame, VADUserStartedSpeakingFrame)
        result = await self._quiet_start(frame)
        if result is not None:
            return result
        if isinstance(frame, BotStartedSpeakingFrame):
            self._bot_speaking = True
            self._last_vad_stopped_at = None
            self._non_substantive = False
        elif isinstance(frame, BotStoppedSpeakingFrame):
            self._bot_speaking = False
            self._last_vad_stopped_at = None
            self._non_substantive = False
            self._interim_words = []
            if self._vad_speech_since is not None:
                # The caller began speaking over the bot's final syllables and
                # the gate held the turn; with the bot now quiet there is
                # nothing left to protect — open the turn immediately instead
                # of waiting for a transcript. (Whether the speech was the
                # caller's is the brain's transcript-time decision: a
                # background segment is held there, never answered.)
                return await self._confirm("bot stopped during gated speech")
            await self._end_provisional(resumed=True, sustained=None)
        elif isinstance(frame, VADUserStartedSpeakingFrame):
            if not self._bot_speaking:
                await self.trigger_user_turn_started()
                return ProcessFrameResult.STOP
            if self._vad_speech_since is None:
                self._vad_speech_since = time.monotonic()
                self._last_vad_stopped_at = None
                self._non_substantive = False
                self._last_suppressed_at = None
                self._interim_words = []     # stability is judged per speech episode
            if self._provisional_duck and not self._require_transcript and not self._startup_hold() and not self._background_suspect_live_for_pause():
                await self._begin_provisional()
        elif isinstance(frame, VADUserStoppedSpeakingFrame):
            # The speech was not sustained through the fallback window; a new
            # VAD start begins a fresh window. In hybrid mode the paused
            # reply resumes.
            sustained = self._sustained()
            self._last_vad_stopped_at = (
                time.monotonic() if self._vad_speech_since is not None else None
            )
            self._vad_speech_since = None
            self._last_suppressed_at = None
            self._interim_words = []
            await self._end_provisional(resumed=True, sustained=sustained)
        elif (
            self._bot_speaking
            and isinstance(frame, (InterimTranscriptionFrame, TranscriptionFrame))
            and attention_only(frame.text or "")
            and not _non_substantive_transcript(frame.text or "")
        ):
            self._non_substantive = True
            self._interim_words = []
            await _call_hook(self._on_contact_check)
            return ProcessFrameResult.CONTINUE
        elif (
            self._bot_speaking
            and isinstance(frame, (InterimTranscriptionFrame, TranscriptionFrame))
            and acknowledgement_only(frame.text or "")
            and not _non_substantive_transcript(frame.text or "")
        ):
            # "haan", "theek hai", "achha achha", "okay okay": while the bot
            # talks these are as often "I am listening" as an answer. Neither
            # their word count nor the time they took to say stops the bot;
            # only the brain's view that they answer the ask being presented.
            if isinstance(frame, TranscriptionFrame):
                why = self._short_final_reason(frame.text or "")
                if why is not None and not self._background_suspect("short_transcript"):
                    return await self._confirm(why)
            self._non_substantive = True
            self._interim_words = []
            return ProcessFrameResult.CONTINUE
        elif isinstance(frame, InterimTranscriptionFrame):
            if self._bot_speaking:
                if _non_substantive_transcript(frame.text or ""):
                    self._non_substantive = True
                    self._interim_words = []
                    return ProcessFrameResult.CONTINUE
                if meaningful_speech_words(frame.text or ""):
                    self._non_substantive = False
                why = self._interim_confirms(frame.text or "")
                if why is not None:
                    if self._unheard() or self._background_suspect("transcript"):
                        return ProcessFrameResult.CONTINUE
                    return await self._confirm(why)
        elif isinstance(frame, TranscriptionFrame):
            if self._bot_speaking:
                if _non_substantive_transcript(frame.text or ""):
                    self._non_substantive = True
                    return ProcessFrameResult.CONTINUE
                if meaningful_speech_words(frame.text or ""):
                    self._non_substantive = False
                # A telephony recording notice is not the caller interrupting:
                # only the words left after stripping it count toward the gate.
                words = len(meaningful_speech_words(frame.text or ""))
                threshold = self._meaningful_words if self._require_transcript else self._min_words
                if words >= threshold:
                    if self._unheard(words) or self._background_suspect("transcript"):
                        return ProcessFrameResult.CONTINUE
                    return await self._confirm(
                        f"transcript ({words} words >= {threshold})"
                    )
                if words:
                    why = self._short_final_reason(frame.text or "")
                    if why is not None and not self._background_suspect("short_transcript"):
                        return await self._confirm(why)

        window = self._sustain_window
        if (
            self._bot_speaking
            and not self._require_transcript
            and not self._non_substantive
            and window > 0
            and self._vad_speech_since is not None
            and time.monotonic() - self._vad_speech_since >= window
        ):
            # Checked on every frame (audio arrives every ~20 ms), so the
            # fallback fires within a frame of its deadline without a timer
            # task to manage.
            if self._last_suppressed_at is not None and (
                time.monotonic() - self._last_suppressed_at < _SUPPRESSION_RECHECK_S
            ):
                # Already judged background for this episode; re-evaluate at
                # a bounded cadence in case the caller starts talking over it.
                return ProcessFrameResult.CONTINUE
            if self._background_suspect("sustained_vad"):
                return ProcessFrameResult.CONTINUE
            return await self._confirm(
                f"sustained VAD speech >= {window:.1f}s"
            )

        return ProcessFrameResult.CONTINUE

    def _background_suspect_live_for_pause(self) -> bool:
        """Whether to withhold even the provisional pause: only when the
        guard is ENFORCED and the live segment already reads as background.
        (At VAD start the live segment is usually too short to judge, so
        this rarely fires; it exists so an enforcing tenant's background
        speech does not pause the bot either.)"""
        if not self._enforce_background or self._speech_classifier is None:
            return False
        try:
            verdict = self._speech_classifier()
        except Exception:  # noqa: BLE001
            return False
        return bool(verdict is not None and getattr(verdict, "suspect", False))
