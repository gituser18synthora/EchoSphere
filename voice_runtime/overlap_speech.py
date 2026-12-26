"""Settle acknowledgements held under bot audio using the caller's speech onset.

The last question on the recorded line, or a workflow's closing request,
defines the answer window. An acknowledgement before the ask, at its head,
or over an explanation leaves the bot talking. Inside the window it answers
the ask. A previously heard question repeated on its own admits an answer
from its first word.

An early answer inside a workflow question waits briefly for the caller to
finish. If nothing follows, the existing unheard-reply path repeats the ask
once. On a line queued in parts, a kept word also waits to see whether audio
continues. Playback time excludes provisional holds and gaps between parts.

Opening greetings, identifier capture, hearing checks, completed workflows,
and speech without a recorded line or onset keep their existing handlers.
"""
from __future__ import annotations

import re
import time

from shared.orchestration import lang as _lang
from shared.orchestration.deterministic_answers import acknowledgement_only, without_stray_fragments

ANSWER_WINDOW_MIN_S = 1.0
ANSWER_WINDOW_MAX_S = 2.0
REQUEST_LEAD_S = 0.5
REQUEST_WINDOW_MAX_S = 2.5
# The first second of an ask cannot be answered yet: a word begun there
# acknowledges what was said before it.
ASK_HEAD_S = 1.0
# Quiet longer than this ends the bot's line.
LINE_BREAK_S = 1.5
# A line spoken in parts (an answer, then the waiting question) can fall quiet
# between them: a held acknowledgement waits this long for the next part.
NEXT_PART_WAIT_S = 0.8
# A caller who acknowledged early inside a question usually answers when it
# has ended: the early word waits this long for that answer before the
# question is put again.
EARLY_WORD_WAIT_S = 1.5
EARLY_WORD = "held_answer_before_question_end"
_QUESTION_END = ("?", "？", "؟")
_MARKS = re.escape(_lang.sentence_terminators() + "".join(_QUESTION_END))
# Any mark can end a sentence before whitespace. Without a space, a full
# stop can be part of a time, decimal or address.
_SENTENCE_SPLIT = re.compile(rf"(?<=[{_MARKS}])(?:\s+|(?<!\.)(?=[^\s{_MARKS}]))")


def _sentences(text: str) -> list[str]:
    return [part for part in _SENTENCE_SPLIT.split((text or "").strip()) if part.strip()]


def _ask_index(sentences: list[str], request: bool) -> int | None:
    """Index of the sentence the line's ask begins with."""
    questions = [i for i, part in enumerate(sentences) if part.rstrip().endswith(_QUESTION_END)]
    if questions:
        return questions[-1]
    return len(sentences) - 1 if request and sentences else None


def opens_with_its_ask(text: str, *, request: bool = False) -> bool:
    """The text is its ask and nothing before it: there is no statement the
    caller could be acknowledging instead."""
    return _ask_index(_sentences(text), request) == 0


def ask_span(text: str, total_s: float, *, request: bool = False) -> tuple[float, float] | None:
    """Where the ask lies, in seconds before the end of the line:
    ``(answer window opens, ask begins)``; None when the line asks nothing.

    Sentence lengths are their share of the text. ``request`` says the line
    is a workflow step that leaves an ask open, so a closing sentence without
    a question mark is that ask."""
    sentences = _sentences(text)
    index = _ask_index(sentences, request)
    if index is None or total_s <= 0.0:
        return None
    per_char = total_s / sum(len(part) for part in sentences)
    ask = per_char * len(sentences[index])
    if not sentences[index].rstrip().endswith(_QUESTION_END):
        return min(REQUEST_WINDOW_MAX_S, ask + REQUEST_LEAD_S), ask
    tail = per_char * sum(len(part) for part in sentences[index + 1:])
    window = max(ANSWER_WINDOW_MIN_S, min(ANSWER_WINDOW_MAX_S, 0.5 * ask))
    return tail + window, tail + max(ask, window)


class BotLine:
    """What the bot is saying until it falls quiet: its texts, since when it
    is audible, and for how long its playback was held back.

    The brain reports three moments: the bot's audio starts, it stops, and a
    provisional hold of the playback begins or ends."""

    def __init__(self) -> None:
        self._texts_from = 0.0              # wall clock: bot texts recorded from here on are the line's
        self._started_at: float | None = None
        self._stopped_at: float | None = None
        self._stopped_wall = 0.0
        self._turn = -1
        self._holds: list[tuple[float, float | None]] = []
        self._next_part_facts: dict | None = None
        self._answers_from: float | None = None    # an early word waits: speech from here on answers
        self.grace = 0.0

    def texts(self, recorder) -> list[str]:
        found = []
        for turn in reversed(getattr(recorder, "turns", None) or ()):
            if getattr(turn, "role", None) != "bot":
                continue
            if getattr(turn, "timestamp", 0.0) < self._texts_from:
                break
            if (turn.text or "").strip():
                found.append(turn.text.strip())
        return found[::-1]

    async def audible(self, brain) -> None:
        now = time.monotonic()
        quiet_for = now - self._stopped_at if self._stopped_at is not None else 0.0
        if self._started_at is None or quiet_for > LINE_BREAK_S or brain._turn_counter != self._turn:
            # A new line. Texts recorded before the bot last fell quiet were
            # the previous line's; one recorded since then is this line's.
            self._texts_from = self._stopped_wall
            self._started_at = now
            self._turn = brain._turn_counter
            self._holds.clear()
        else:
            if self._stopped_at is not None:
                # The silence between two audible parts delivered no words.
                self._holds.append((self._stopped_at, now))
            if (self._next_part_facts is not None and brain._pending_segments and brain._finalize_pending()
                    and _acknowledgement(brain, " ".join(brain._pending_segments))):
                await brain._cancel_finalize()
                if (brain._unheard_reply or {}).get("reason") == EARLY_WORD:
                    brain._unheard_reply = None
                _drop(brain, "acknowledgement_before_ask", next_part=True, **self._next_part_facts)
        self._stopped_at = None
        self._next_part_facts = None
        self._answers_from = None
        self.grace = 0.0

    def quiet(self) -> None:
        self.hold(False)
        self._stopped_at, self._stopped_wall = time.monotonic(), time.time()
        self.grace, self._answers_from = 0.0, None

    def hold(self, active: bool) -> None:
        if self._stopped_at is not None or self._started_at is None:
            return
        now = time.monotonic()
        if active and (not self._holds or self._holds[-1][1] is not None):
            self._holds.append((now, None))
        elif not active and self._holds and self._holds[-1][1] is None:
            self._holds[-1] = (self._holds[-1][0], now)

    def played(self, since: float) -> float:
        """Playback seconds from ``since`` to now."""
        now = self._stopped_at if self._stopped_at is not None else time.monotonic()
        held = sum(
            max(0.0, min(now, end if end is not None else now) - max(since, start))
            for start, end in self._holds
        )
        return max(0.0, now - since - held)


def _acknowledgement(brain, held: str) -> bool:
    """The held text is acknowledgements and nothing else: no digits, none of
    the ask's own options."""
    # Stray-fragment cleanup can also strip a short number from the text.
    return (
        not any(char.isdigit() for char in held)
        and acknowledgement_only(without_stray_fragments(held))
        and brain._bare_yes_no_turn(held, "affirm")
    )


def _asked_before(brain) -> bool:
    """The reply repeats a workflow ask the caller has heard in full before."""
    from voice_runtime import quiet_answer

    if quiet_answer.second_answer_awaited(brain):
        return True                        # the caller is answering a second time
    if brain._reply_heard:
        return brain._reply_reasked        # read before this reply's own heard mark
    return bool(brain._reply_nodes) and all(node in brain._heard_nodes for node in brain._reply_nodes)


def _drop(brain, reason: str, **facts) -> None:
    held = " ".join(brain._pending_segments).strip()
    brain._recorder.add_event(
        "stale_held_short_dropped", words=len(held.split()), reason=reason, text=held[:120], **facts,
    )
    brain._latency.count("stale_held_short_dropped")
    brain._pending_segments.clear()
    brain._last_buffered_final = None
    brain._pending_level_samples.clear()
    brain._pending_turn_audio.clear()
    brain._pending_language = None
    brain._arm_silence_timer()


def caller_went_on(brain) -> None:
    """More of the caller's words are in the buffer. Begun inside the answer
    window or after the line, they answer the finished question: the early
    acknowledgement before them no longer asks for the question again."""
    record, line = brain._unheard_reply, brain._bot_line
    spoke = brain._pending_newest_spoken_at
    if (
        record is not None and record.get("reason") == EARLY_WORD
        and line._answers_from is not None and spoke is not None and spoke >= line._answers_from
    ):
        brain._unheard_reply = None
        line._answers_from = None
        brain._recorder.add_event("stale_held_short_recovered", action="answered_after_question")


def settle_held_acknowledgement(brain) -> str | None:
    """The bot fell quiet with a held acknowledgement in the buffer.

    ``"dropped"`` when it was a listening signal, ``"kept"`` when it stays in
    the buffer (the answer, or the cue to ask again), ``None`` when the held
    text is not an acknowledgement, or the line is not on record, and the
    older rules decide."""
    line: BotLine = brain._bot_line
    held = " ".join(brain._pending_segments).strip()
    spoke = brain._pending_newest_spoken_at
    if (
        not held or spoke is None or line._started_at is None
        or brain._closing or brain._completed_workflow or brain._identifier_capture is not None
        or brain._opening_greeting is not None
    ):
        return None
    texts = line.texts(brain._recorder)
    duration = line.played(line._started_at)
    if (
        not texts or duration <= 0 or not _acknowledgement(brain, held)
        or (brain._hearing_probe_pending is not None and brain._presence_check_only(held))
    ):
        return None
    text = " ".join(texts)
    pending = brain._pending_ask()
    workflow_ask = bool(brain._active_workflow) and bool(pending.question)
    request = workflow_ask and bool(brain._reply_nodes)
    span = ask_span(text, duration, request=request)
    before_end = line.played(spoke)
    facts = {
        "age_ms": round(before_end * 1000.0, 1),
        "max_age_ms": round(span[0] * 1000.0, 1) if span else 0.0,
        "ask_ms": round(span[1] * 1000.0, 1) if span else 0.0, "pending_kind": pending.kind,
    }
    answers = span is not None and (
        before_end <= span[0]
        or (before_end <= span[1] and opens_with_its_ask(text, request=request) and _asked_before(brain))
    )
    early = span is not None and not answers and before_end <= span[1] - ASK_HEAD_S
    if early and request:
        # Said inside the question, before its second half: it may answer a
        # question the caller saw coming. Not accepted on that: the caller
        # has a moment to answer the finished question, then the ask is put
        # again (the unheard-reply repeat owns it).
        brain._note_unheard_reply(brain._reply_nodes, 0.0, EARLY_WORD, pending.question)
        line._answers_from = time.monotonic() - span[0]
        brain._recorder.add_event(
            "stale_held_short_recovered", action="repeat_pending_question", text=held[:120], **facts,
        )
    if answers or (early and (request or not workflow_ask)):
        if len(texts) > 1:
            line._next_part_facts = facts
            line.grace = NEXT_PART_WAIT_S
        if early and request:
            line.grace = EARLY_WORD_WAIT_S
        return "kept"
    reason = "acknowledgement_before_ask"
    if span is None:
        reason = "acknowledgement_without_ask"
    elif early:
        reason = "acknowledgement_early_in_ask"
    _drop(brain, reason, **facts)
    return "dropped"
