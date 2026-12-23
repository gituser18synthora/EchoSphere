"""Bounds that keep a caller from waiting on a reply that never comes.

A reply that has produced no audio yet is rewound when the caller is heard
again ("late transcript merge"): they were finishing their thought, and the
completed utterance runs once. That is right once or twice. It has no end
when the line never goes quiet: a caller who says "hello? hello?" because
the bot is silent, a television or other people near the handset, a carrier
announcement on a loop. Every new sound rewinds the reply being prepared for
the previous one, and the bot says nothing at all (production 2026-12-23:
calls of 16 to 19 seconds with two or three rewinds and no bot audio; one
call held open 13 minutes by 70 rewinds of a network hold announcement, each
of which had spent a decision request).

Two bounds, both platform settings:

``late_merge_max_rewinds``
    Consecutive rewinds allowed with no reply audio in between. Once reached,
    the reply being prepared is protected until its first audio: sound alone
    no longer rewinds it, and a contact check ("hello?") heard meanwhile is
    answered by that reply, not by a new one. The caller can still interrupt
    it once it is audible, like any other reply. Audio resets the count.
    0 keeps the unbounded behaviour.

``stuck_speech_dispatch_seconds``
    The longest a recognised utterance waits for the line's voice activity to
    end. Voice activity that never stops for this long is not one person's
    sentence (people pause); the words already recognised are answered.
    0 disables the bound.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass

# After the cap, a substantive late final may still rewind the reply this
# many more times (its words are new information); beyond that the reply is
# spoken first and the words run as the next turn.
_CONTENT_REWIND_ALLOWANCE = 2
# How often a deferred final looks again for the protected reply's audio.
PROTECTED_RECHECK_S = 0.25
# The longest a deferred final waits for a protected reply.
_PROTECTED_WAIT_MAX_S = 8.0


@dataclass(frozen=True)
class ReplyGuardPolicy:
    late_merge_max_rewinds: int = 2
    stuck_speech_dispatch_seconds: float = 6.0

    @classmethod
    def from_settings(cls, settings) -> "ReplyGuardPolicy":
        def _num(name, default):
            try:
                return max(0.0, float(getattr(settings, name, default)))
            except (TypeError, ValueError):
                return float(default)

        return cls(
            late_merge_max_rewinds=int(_num("voice_late_merge_max_rewinds", 2)),
            stuck_speech_dispatch_seconds=_num("voice_stuck_speech_dispatch_seconds", 6.0),
        )


class ReplyGuard:
    """Per-call state of the two bounds."""

    def __init__(self, policy: ReplyGuardPolicy | None = None) -> None:
        self.policy = policy or ReplyGuardPolicy()
        self.rewinds = 0
        self._reported = False
        self._deferred_since: float | None = None
        self._stuck_task: asyncio.Task | None = None

    # ── rewind cap ────────────────────────────────────────────────────────

    @property
    def cap_reached(self) -> bool:
        limit = self.policy.late_merge_max_rewinds
        return limit > 0 and self.rewinds >= limit

    @property
    def content_cap_reached(self) -> bool:
        limit = self.policy.late_merge_max_rewinds
        return limit > 0 and self.rewinds >= limit + _CONTENT_REWIND_ALLOWANCE

    def note_rewind(self) -> None:
        self.rewinds += 1

    def reply_audible(self) -> None:
        """Reply audio reached the caller: the streak is over."""
        self.rewinds = 0
        self._reported = False
        self._deferred_since = None

    def report_once(self, recorder, path: str) -> None:
        if self._reported:
            return
        self._reported = True
        recorder.add_event("late_merge_bound_reached", path=path, rewinds=self.rewinds)

    def holds(self, recorder, path: str) -> bool:
        """True when the reply may no longer be taken back on sound alone:
        it was rewound often enough with nothing said in between."""
        if not self.cap_reached:
            return False
        self.report_once(recorder, path)
        return True

    def defer_allowed(self) -> bool:
        """Whether a final may go on waiting for the protected reply."""
        now = time.monotonic()
        if self._deferred_since is None:
            self._deferred_since = now
        return now - self._deferred_since <= _PROTECTED_WAIT_MAX_S

    def defer_done(self) -> None:
        self._deferred_since = None

    # ── stuck voice activity ──────────────────────────────────────────────

    def cancel_stuck_watch(self) -> None:
        task, self._stuck_task = self._stuck_task, None
        if task is not None and not task.done() and task is not asyncio.current_task():
            task.cancel()

    def watch_stuck_speech(self, brain) -> None:
        """Watch the speech episode that just began (one watcher per call)."""
        self.cancel_stuck_watch()
        limit = self.policy.stuck_speech_dispatch_seconds
        if limit <= 0:
            return
        self._stuck_task = brain.create_task(self._watch(brain, brain._vad_episode, limit))

    async def _watch(self, brain, episode: int, limit: float) -> None:
        waited = 0.0
        step = limit
        while True:
            await asyncio.sleep(step)
            waited += step
            step = 1.0
            if (
                brain._closing or brain._vad_episode != episode
                or not brain._physical_speech_active
            ):
                return
            if (
                not brain._pending_segments or brain._bot_speaking
                or brain._generation_in_flight() or brain._identifier_capture is not None
                or brain._segments_settling
            ):
                # Nothing recognised is waiting, or a reply is already on its
                # way: keep watching the same episode.
                continue
            self._stuck_task = None
            brain._recorder.add_event(
                "stuck_speech_dispatch", waited_s=round(waited, 1),
                segments=len(brain._pending_segments),
            )
            brain._latency.mark_endpoint_by("stuck_speech")
            await brain._consume_pending_turn()
            return


def reply_protected(brain) -> bool:
    """Whether sound alone must not rewind the reply now being prepared."""
    guard = getattr(brain, "_reply_guard", None)
    if guard is None or not guard.cap_reached:
        return False
    if brain._closing or brain._bot_speaking or brain._reply_audio_started:
        return False
    return brain._generation_in_flight() or (
        brain._turn_reply_queued and brain._unheard_reply_merge_window_open()
    )


__all__ = ["PROTECTED_RECHECK_S", "ReplyGuard", "ReplyGuardPolicy", "reply_protected"]
