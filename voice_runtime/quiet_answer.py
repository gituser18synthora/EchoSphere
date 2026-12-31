"""A short yes far quieter than the caller's voice, right after the question.

The background guard holds such a word: it may be the room. Until now the
question was then asked again in full, and the answer had to be given a
second time. On the PRODUCTION calls of 2026-12-25 fourteen callers heard
that repeat after a quiet yes: one was transferred. Four hung up within
five seconds, four said yes again over the repeated question and lost that
answer as well.

A flow whose handover asks for consent has a better next step: its one
short confirming question. So in such a flow a held yes goes to the flow,
marked as quiet, when everything else about it fits an answer:

    * the question was heard to its end and the bot is silent;
    * the word arrived within a few seconds of the question;
    * nothing else is waiting, and the guard has held nothing else that is
      still unexplained (no sign of a second voice on the line).

The guard is not weakened by this. The quiet word transfers nobody: the
consent rule answers it with the confirming question (reason
``quiet_voice``), and only the answer to THAT question decides. The word
does not train the caller's level either. A quiet no, a hello, a quiet word
under the bot's line and every flow without the consent rule keep the
repeat they had.

The answer to the confirming question is the caller answering a second
time: the same quiet yes is then accepted as the repeated answer it is, and
a yes spoken over that short question counts from its first word.
"""

from __future__ import annotations

import logging
import time

from voice_runtime import consent_evidence

logger = logging.getLogger(__name__)

# The word arrived this soon after the bot fell quiet: before the bot would
# speak again of its own accord.
ANSWER_WITHIN_S = 6.0
# The quiet word marks the turn that carries it for this long.
_MARK_S = 10.0
# The answer to the confirming question is awaited this long.
SECOND_ANSWER_WITHIN_S = 20.0


def _confirm_hub(brain) -> bool:
    node = getattr(brain._pending_hub_edges, "node", None)
    return bool(node) and str(node) in vars(brain).get("_consent_confirm", ())


def to_the_flow(brain, text: str, *, during_bot: bool, why: str = "quiet") -> bool:
    """The guard is about to hold ``text`` as background. True when it goes
    to the flow instead, marked as a quiet answer."""
    try:
        if not vars(brain).get("_consent_gate") or during_bot or brain._bot_speaking:
            return False
        question = brain._quiet_answer_question()
        node = getattr(brain._pending_hub_edges, "node", None)
        stopped = getattr(brain._bot_line, "_stopped_at", None)
        asked = brain._quiet_reask
        if (
            not question or not node or _confirm_hub(brain)
            or brain._short_answer_kind(text) != "yes"
            or not consent_evidence._heard(brain, str(node))
            or stopped is None or not 0.0 <= time.monotonic() - stopped <= ANSWER_WITHIN_S
            or brain._generation_in_flight() or brain._pending_segments
            or brain._suspect_segments or brain._quiet_suspect_holds
            or (asked is not None and asked["question"] == question)      # once per question
        ):
            return False
        now = time.monotonic()
        vars(brain)["_quiet_yes"] = {"text": text.strip(), "at": now}
        # The question is not also asked again because of this word.
        brain._quiet_reask = {"question": question, "kind": "yes", "at": now}
        brain._recorder.add_event("quiet_answer_to_confirm", text=text[:80], node=str(node), why=why)
        return True
    except Exception:  # noqa: BLE001 - when in doubt the guard holds the word
        logger.exception("quiet answer not read")
        return False


def marks(brain, text: str) -> bool:
    """This turn is that quiet word and nothing else."""
    noted = vars(brain).get("_quiet_yes")
    return bool(
        noted and noted["text"] == (text or "").strip() and time.monotonic() - noted["at"] <= _MARK_S
    )


def second_answer_awaited(brain) -> bool:
    """The confirming question that follows a quiet yes is waiting."""
    noted = vars(brain).get("_quiet_yes")
    return bool(
        noted and time.monotonic() - noted["at"] <= SECOND_ANSWER_WITHIN_S and _confirm_hub(brain)
    )


def repeated(brain, text: str) -> bool:
    """The same quiet yes again, now in answer to the confirming question."""
    return second_answer_awaited(brain) and brain._short_answer_kind(text) == "yes"


def late_word_to_the_flow(brain, text: str) -> bool:
    """A transcript with no speech episode is about to be dropped as old
    speech delivered late. It is not old when the caller-audio gate has been
    open all along: the line is noisy, the voice detector heard no speech,
    and the recognizer still made out a word. PRODUCTION 2026-12-25
    (cv ...aaa360e83863): three such words were dropped in one call, among
    them the "जी।" that answered the question; the caller was asked "can you
    hear me?" eleven times.

    Such a word is as uncertain as a quiet one and takes the same step, on
    the same terms: a plain yes to a question that was heard gets the short
    confirming question."""
    span = getattr(brain._audio_gate, "speech_span", None)
    span = span() if callable(span) else None
    if not (isinstance(span, tuple) and len(span) == 2 and span[1] is None):
        return False                              # the gate is shut: the audio is old
    return to_the_flow(brain, text, during_bot=False, why="no_speech_episode")



# ── the question asked again that nobody heard ──────────────────────────────
# A held quiet word is answered with the pending question (the brain's
# ``_reask_after_quiet_answer``). That line is written to the transcript when
# it is queued for synthesis. PRODUCTION 2026-12-31 (cv ...040c214f1414): the
# caller spoke up 30 ms after it was queued, the synthesis was cancelled and
# no audio of it was ever sent, yet the transcript showed the address
# question twice, 1.3 s apart, and the reviewer read it as the bot repeating
# itself. A line of this kind that the caller cut before its first audio is
# taken out again: of the transcript and of what the model reads as said.


def asked_again(brain, record) -> None:
    """The question was queued again for a quiet word; ``record`` is its
    transcript line."""
    asked = brain._quiet_reask
    if asked is not None and record is not None:
        asked["record"], asked["cut"] = record, False


def audible(brain) -> None:
    """Bot audio reached the caller: a question asked again was said."""
    asked = brain._quiet_reask
    if asked is not None:
        asked.pop("record", None)


def caller_spoke(brain) -> None:
    """The caller started to speak; a question asked again that is still
    waiting for its first audio is being cancelled by that."""
    asked = brain._quiet_reask
    if asked is not None and asked.get("record") is not None:
        asked["cut"] = True


def drop_unheard(brain) -> bool:
    """Before the next line is recorded: take out the question asked again
    that the caller cut before any audio of it. True when a line was removed."""
    asked = brain._quiet_reask
    record = asked.pop("record", None) if asked is not None else None
    if record is None or not asked.pop("cut", False):
        return False
    try:
        turns = brain._recorder.turns
        index = next((i for i in range(len(turns) - 1, -1, -1) if turns[i] is record), None)
        if index is None:
            return False
        del turns[index]
        history = brain._history
        for position in range(len(history) - 1, -1, -1):
            entry = history[position]
            if entry.get("role") == "assistant" and entry.get("content") == record.text:
                del history[position]
                break
        if brain._last_bot_reply == record.text:
            brain._last_bot_reply = next(
                (turn.text for turn in reversed(turns[:index]) if getattr(turn, "role", None) == "bot"),
                brain._last_bot_reply,
            )
        brain._recorder.add_event("quiet_reask_unheard_dropped", chars=len(record.text or ""))
        return True
    except Exception:  # noqa: BLE001 - the transcript keeps the line
        logger.exception("unheard repeated question not removed")
        return False
