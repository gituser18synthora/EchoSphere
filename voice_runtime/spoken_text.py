"""What the bot has just said, as comparable words — the reference the Sarvam
realtime STT adapter uses to recognise its own echo in a transcript.

On a phone leg the bot's reply comes back on the caller's line (no AEC on
the telephony path). The caller-audio gate removes most of it, but what
passes reaches the STT as if the caller had said it. The TTS router feeds
every text it is about to speak into one ``SpokenTextReference`` per call;
the realtime adapter asks whether a transcript of speech that overlapped the
bot's audio is the bot's own sentence.

The answer is a veto on a caller's words, so it is exact: a transcript is
echo only when EVERY word of it follows the bot's recent words in order, in
one short stretch. One word the bot did not say — a changed direction, a
digit, a "no", a "stop" after the bot's own sentence — makes it the caller's.
An exact repetition by the caller over the bot's audio cannot be told from
the return by text; it is treated as the return.

One difference is the recogniser's, not the caller's: a final writes a number
the bot spoke in words as digits ("बारह सौ चौंतीस" comes back as "1234";
seen on the live socket, 2026-12-19), while the partials before it keep the
words. ``numbers_as_spoken=True`` leaves digit-only words of the transcript
out of the comparison; the adapter asks for that only when the partial just
before the final was itself the bot's sentence word for word, so a caller's
different number, which shows in the partial, is never lost.

Echo words are compared by ``echo_words``: lower-cased, Devanagari
transliterated to Latin letters (a compact table — a comparison key, not a
romanisation), every other script kept as written, digits kept exactly,
punctuation and the danda stripped, repeated letters collapsed ("haan" ==
"han" == the key of the Devanagari spelling). ``normalize_word`` /
``normalize_words`` are the older identity keys other modules import; they
are unchanged.
"""

from __future__ import annotations

import re
import time
import unicodedata
from collections import deque

from shared.transcript_text import caller_text

#: How far apart the matched words may lie in the bot's sentence: a stretch
#: of the transcript's length plus a third (the recogniser may skip a word of
#: the return). Two and three words must be next to each other, or nearly.
ECHO_STRETCH_EXTRA = 3
#: Spoken words one written number may stand for ("बारह सौ चौंतीस").
ECHO_WORDS_PER_NUMBER = 6
#: A one-word transcript ("haan", "nahi") is too short to call echo.
ECHO_TEXT_MIN_WORDS = 2
#: Words kept: the TTS router adds a reply when it starts synthesising it,
#: well before its last sentence is played, so the window must hold a whole
#: long reply (the longest greeting in use is ~50 words).
DEFAULT_WINDOW_WORDS = 60

# Devanagari → Latin comparison keys. Inherent vowels are not inserted and
# aspiration/retroflex distinctions are flattened, which is what makes the
# key robust to Sarvam's own spelling variation.
_DEVANAGARI: dict[str, str] = {
    "अ": "a", "आ": "a", "इ": "i", "ई": "i", "उ": "u", "ऊ": "u", "ऋ": "ri",
    "ए": "e", "ऐ": "ai", "ओ": "o", "औ": "au", "ऑ": "o", "ऍ": "e",
    "ा": "a", "ि": "i", "ी": "i", "ु": "u", "ू": "u", "ृ": "ri",
    "े": "e", "ै": "ai", "ो": "o", "ौ": "au", "ॉ": "o", "ॅ": "e",
    "ं": "n", "ँ": "n", "ः": "h",
    "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "n",
    "च": "ch", "छ": "chh", "ज": "j", "झ": "jh", "ञ": "n",
    "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n",
    "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n",
    "प": "p", "फ": "ph", "ब": "b", "भ": "bh", "म": "m",
    "य": "y", "र": "r", "ल": "l", "व": "v", "श": "sh", "ष": "sh", "स": "s", "ह": "h",
    "क़": "q", "ख़": "kh", "ग़": "g", "ज़": "z", "ड़": "r", "ढ़": "rh", "फ़": "f", "य़": "y",
    "०": "0", "१": "1", "२": "2", "३": "3", "४": "4", "५": "5", "६": "6", "७": "7", "८": "8", "९": "9",
}
_DEVANAGARI_BLOCK = re.compile(r"[ऀ-ॿ]")
_NOT_KEY = re.compile(r"[^a-z0-9]+")
_REPEATS = re.compile(r"(.)\1+")


def transliterate(text: str) -> str:
    """Devanagari characters → Latin comparison letters; others unchanged.
    Marks without a key (virama, nukta, danda) are dropped."""
    out: list[str] = []
    for ch in text:
        key = _DEVANAGARI.get(ch)
        if key is not None:
            out.append(key)
        elif _DEVANAGARI_BLOCK.match(ch):
            continue
        else:
            out.append(ch)
    return "".join(out)


def normalize_word(word: str) -> str:
    """The comparison key of one word ("" when nothing is left)."""
    key = transliterate(word.lower())
    key = _NOT_KEY.sub("", key)
    return _REPEATS.sub(r"\1", key)


def normalize_words(text: str) -> list[str]:
    """Comparison keys of the words of ``text`` (empty keys dropped)."""
    return [key for key in (normalize_word(w) for w in caller_text(text or "").split()) if key]


_LETTER_REPEATS = re.compile(r"([^\W\d_])\1+")


def echo_word(word: str) -> str:
    """The echo comparison key of one word ("" when it has no letter or digit).

    Unlike ``normalize_word`` it keeps every script and every digit: a word
    in a script without a table must still count as a word the bot did not
    say, and "335" is not "35".
    """
    folded = transliterate(unicodedata.normalize("NFKC", word).casefold())
    kept = "".join(ch for ch in folded if unicodedata.category(ch)[0] in "LMN")
    return _LETTER_REPEATS.sub(r"\1", kept)


def echo_words(text: str) -> list[str]:
    """Echo comparison keys of the words of ``text`` (empty keys dropped)."""
    return [key for key in (echo_word(w) for w in caller_text(text or "").split()) if key]


class SpokenTextReference:
    """The most recent words the bot was given to speak, for echo matching."""

    def __init__(self, window_words: int = DEFAULT_WINDOW_WORDS) -> None:
        self._words: deque[tuple[str, float]] = deque(maxlen=max(1, int(window_words)))
        self._added = 0

    def add(self, text: str) -> None:
        """Record the words of a text the TTS is about to speak."""
        now = time.monotonic()
        for key in echo_words(text):
            self._words.append((key, now))
            self._added += 1

    @property
    def words(self) -> list[str]:
        return [key for key, _ in self._words]

    @property
    def added(self) -> int:
        """Words recorded over the call (evidence for the call review)."""
        return self._added

    def words_between(self, start: float | None, end: float | None = None) -> tuple[str, ...]:
        """The kept words recorded from ``start`` to ``end`` (monotonic
        seconds; None leaves that side open). The adapter takes this when
        local speech that overlapped a reply ends, so a later reply can
        neither add evidence against that speech nor push it out."""
        return tuple(
            key for key, at in self._words
            if (start is None or at >= start) and (end is None or at <= end)
        )

    def overlap(self, text: str) -> float:
        """Share of ``text``'s words that are among the recently spoken words."""
        words = echo_words(text)
        if not words or not self._words:
            return 0.0
        spoken = set(self.words)
        return sum(1 for w in words if w in spoken) / len(words)

    def is_echo(
        self, text: str, words: tuple[str, ...] | list[str] | None = None,
        *, numbers_as_spoken: bool = False,
    ) -> bool:
        """Whether ``text`` is the bot's own words and nothing else.

        ``words`` is the reference to judge against (default: everything
        kept). Every word of the transcript must be found, in order, inside
        one stretch of the reference no longer than the transcript plus a
        third. A one-word transcript is never called echo.

        ``numbers_as_spoken``: digit-only words of the transcript are the
        recogniser's writing of numbers the bot spoke in words and are left
        out (see the module docstring for when that is safe to ask).
        """
        heard = echo_words(text)
        spoken = list(self.words if words is None else words)
        if len(heard) < ECHO_TEXT_MIN_WORDS and not (numbers_as_spoken and heard):
            return False
        written = 0
        if numbers_as_spoken:
            written = sum(1 for word in heard if word.isdigit())
            if not written:
                return False             # nothing the plain comparison did not see
            heard = [word for word in heard if not word.isdigit()]
            if not heard:
                return bool(spoken)      # only numbers: the partial decided
        count = len(heard)
        if len(spoken) < count:
            return False
        reach = count + count // ECHO_STRETCH_EXTRA + written * ECHO_WORDS_PER_NUMBER
        first = heard[0]
        for start, word in enumerate(spoken):
            if word != first or len(spoken) - start < count:
                continue
            at = 0
            for other in spoken[start:start + reach]:
                if other == heard[at]:
                    at += 1
                    if at == count:
                        return True
        return False

    def clear(self) -> None:
        self._words.clear()


__all__ = [
    "DEFAULT_WINDOW_WORDS", "ECHO_STRETCH_EXTRA", "ECHO_TEXT_MIN_WORDS",
    "SpokenTextReference", "echo_word", "echo_words", "normalize_word", "normalize_words", "transliterate",
]
