"""When the words of a transcript were spoken.

A reply is read against the bot's line by the moment its words began, not by
the moment their transcript arrived. That moment is the start of the speech
episode the voice detector reported, as long as the episode is the
transcript's own.

It is not always. A short "haan" can reach the recognizer without the voice
detector opening an episode for it. The newest episode on record is then an
older one: the caller's "hello" from ten seconds earlier, said under the
bot's line. Read by that start, a yes given after the question had ended
counted as spoken before the question began, and the question was asked
again (PRODUCTION 2026-12-25/26, 17 calls).

An episode is the transcript's own while it is still open, or when it closed
moments ago and no transcript has used it since. Otherwise the caller-audio
gate places the words: they lie at the end of the newest audio it let
through, for as long as that many words take to say. A transcript that the
provider delivers long after its audio is therefore still an old one: the
gate heard nothing new.

Pure: every time is passed in.
"""

from __future__ import annotations

# A transcript follows the end of its speech episode within this time.
OWN_EPISODE_LAG_S = 2.0
# Speech that began longer ago than this is not what a transcript reports.
MAX_SPEECH_AGE_S = 15.0
# How long words take to say: a base and a share per word.
_BASE_S = 0.5
_PER_WORD_S = 0.4


def words_span(words: int) -> float:
    return _BASE_S + _PER_WORD_S * max(1, int(words or 0))


def own_episode(*, now: float, started: float | None, stopped: float | None, used: bool) -> bool:
    """The newest speech episode is the one this transcript reports."""
    if started is None:
        return False
    if stopped is None or stopped < started:
        return True                                   # the caller is still speaking
    return not used and now - stopped <= OWN_EPISODE_LAG_S


def spoken_at(
    *, now: float, started: float | None, stopped: float | None, used: bool, words: int,
    gate_span: tuple[float, float | None] | None,
) -> tuple[float, str]:
    """``(when the words began, the evidence)`` for a transcript that arrived
    at ``now``.

    ``started`` / ``stopped``: the newest speech episode of the voice
    detector. ``used``: a transcript has already been read by that episode
    after it closed. ``gate_span``: ``(opened, closed)`` of the newest caller
    audio the gate let through, ``closed`` None while it is open; None when
    the line has no gate.

    Evidence: ``episode`` (the episode's start), ``gate`` (placed by the
    gate's audio), ``arrival`` (nothing recent on record: the arrival time),
    ``stale_episode`` (no gate to place it by: the old reading stands).
    """
    if started is None:
        return now, "arrival"
    if own_episode(now=now, started=started, stopped=stopped, used=used):
        return (started, "episode") if now - started <= MAX_SPEECH_AGE_S else (now, "arrival")
    if gate_span is None:
        return (started, "stale_episode") if now - started <= MAX_SPEECH_AGE_S else (now, "arrival")
    opened, closed = gate_span
    end = now if closed is None else min(closed, now)
    begun = min(now, max(opened, end - words_span(words)))
    return (begun, "gate") if now - begun <= MAX_SPEECH_AGE_S else (now, "arrival")
