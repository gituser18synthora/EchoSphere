"""An utterance the caller had not finished when the line went quiet.

"नहीं बट। मुझे।" is not a refusal: the caller said "no, but I..." and paused.
Read as it stands, the decision model hears the "no" and the flow says its
goodbye while the caller is still forming the sentence (production
2026-12-23: a caller who went on to explain was closed out twice).

``unsure_only`` (below) is the sibling case: "I don't know" is a statement,
never a value. ``trails_off`` recognises the first shape, in every packed language: the utterance
ends on a word that turns the sentence toward what comes next ("but",
"lekin", "magar", "बट", "ஆனால்" ...), or on such a word followed only by the
words a clause opens with ("I", "my", "mujhe", "मैं" ...). What follows the
turn word decides it: "nahi lekin baad mein" has said something after it
(call later) and is complete; "नहीं चाहिए मुझे" has no turn word and is a
complete refusal.
"""

from __future__ import annotations

import re

from shared.orchestration import lang as _lang
from shared.orchestration.lang.scripts import (
    AMBIGUOUS_CONTRAST_WORDS, PLAIN_YES_WORDS, spoken_words,
)

_MAX_WORDS = 14
_MAX_OPENING_TAIL = 2


def _collect(attr: str) -> frozenset[str]:
    words: set[str] = set()
    for pack in _lang.packs():
        words.update(word.casefold() for word in getattr(pack, attr))
    return frozenset(words)


_CONTRAST = _collect("contrast_words")
_OPENING = _collect("clause_opening_words")
_YES_NO = _collect("negation_words") | PLAIN_YES_WORDS
_AMBIGUOUS = AMBIGUOUS_CONTRAST_WORDS
_words = spoken_words


def trails_off(text: str) -> bool:
    """Whether ``text`` stops where a sentence was turning to its point."""
    words = _words(text)
    if not words or len(words) > _MAX_WORDS:
        return False
    turn = None
    for index in range(len(words) - 1, -1, -1):
        if words[index] in _CONTRAST:
            turn = index
            break
    if turn is None:
        return False
    tail = words[turn + 1:]
    if len(tail) > _MAX_OPENING_TAIL or any(word not in _OPENING for word in tail):
        return False
    if words[turn] in _AMBIGUOUS:
        return turn == 1 and not tail and len(words) == 2 and words[0] in _YES_NO
    return True


# ── "I don't know" ──────────────────────────────────────────────────────────

_UNSURE = re.compile(
    "(?:" + "|".join(
        fragment for pack in _lang.packs() for fragment in pack.unsure_phrases
    ) + ")",
    re.IGNORECASE,
)
_UNSURE_MAX_WORDS = 9


def unsure_only(text: str) -> bool:
    """Whether ``text`` only says the caller does not know ("hmm, I really
    don't know", "पता नहीं"): a statement, but never a value to record."""
    words = _words(text)
    if not words or len(words) > _UNSURE_MAX_WORDS:
        return False
    return bool(_UNSURE.search(" ".join(words)))


__all__ = ["trails_off", "unsure_only"]
