"""Whether a short segment read again in the call's language says what was
heard, or something else.

The short-segment re-read (``ConversationBrain._short_mislabel_reread``)
sends the audio of a short, cross-labelled final to the batch recognizer
pinned to the call's language. When the label was wrong (Hindi speech the
streaming recognizer wrote in Gujarati or Telugu letters, an Indic word it
heard as English), the re-read gives the same sounds in the right script.
When the caller really spoke the other language, a recognizer pinned to one
language does not transcribe it: it TRANSLATES it (on DEMO, 2026-12-21, a
Telugu "speak in Telugu" came back as its Hindi translation, and a
Malayalam "hmm" as the Hindi "no"), or invents words. A translation
replaces the caller's own words and hides the language they spoke, so the
original must stand.

The test compares consonant skeletons. Every Brahmic script shares one
layout (each letter sits at the same offset of its block as its Devanagari
twin), so a letter of any of them maps to Devanagari and on to the Latin
comparison letters of ``spoken_text.transliterate``; Latin text is used as
it is. Vowels are dropped (spellings differ most there); aspirates, voicing
(Tamil writes one letter for "t" and "d") and nasals are folded. The same
sounds keep most of the skeleton; a translation, another word or added
words do not.
"""
from __future__ import annotations

import difflib
import re

import unicodedata

from shared.orchestration import lang as _lang
from shared.orchestration.lang.scripts import devanagari, word_stems
from voice_runtime.spoken_text import transliterate

_ASPIRATES = (("ph", "f"), ("sh", "s"), ("th", "t"), ("dh", "d"), ("kh", "k"),
              ("gh", "g"), ("bh", "b"), ("jh", "j"), ("ch", "k"))
_FOLD = str.maketrans({
    "c": "k", "q": "k", "x": "k", "z": "j", "w": "v", "m": "n",
    "g": "k", "j": "k", "d": "t", "b": "p",
})
_VOWELS = re.compile(r"[aeiouy]")
_REPEATS = re.compile(r"(.)\1+")
# Share of the skeleton two readings must have in common to be the same
# sounds, and the least length ratio of the two skeletons (added words).
SAME_SOUNDS = 0.75
_LENGTH_RATIO = 0.6


def skeleton(text: str) -> str:
    """The consonants of ``text`` as comparison letters."""
    words = []
    for word in transliterate(devanagari(text or "")).casefold().split():
        latin = "".join(ch for ch in word if "a" <= ch <= "z")
        for pair, single in _ASPIRATES:
            latin = latin.replace(pair, single)
        words.append(_VOWELS.sub("", latin.translate(_FOLD)))
    return _REPEATS.sub(r"\1", "".join(words))


def same_sounds(heard: str, reread: str) -> bool:
    """Whether ``reread`` says the sounds of ``heard`` (in any script)."""
    first, second = skeleton(heard), skeleton(reread)
    if not first or not second:
        return False
    if min(len(first), len(second)) / max(len(first), len(second)) < _LENGTH_RATIO:
        return False
    return difflib.SequenceMatcher(None, first, second).ratio() >= SAME_SOUNDS


def _names() -> tuple[str, ...]:
    forms = []
    for name in _lang.union("language_names"):
        forms.extend(word_stems(name.casefold()))
    return tuple(sorted(set(forms), key=len, reverse=True))


def names_a_language(text: str) -> bool:
    """Whether a word of ``text`` names a language, in any script ("Telugu",
    with an ending too): a short turn about language is the caller's own
    evidence for the language follower and is never read again."""
    names = _names()
    for raw in (text or "").casefold().split():
        word = "".join(ch for ch in raw if unicodedata.category(ch)[0] in "LM")
        if not word:
            continue
        for name in names:
            if word == name or (len(name) >= 4 and word.startswith(name)):
                return True
    return False
