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
words. With ``numbers_as_spoken=True`` a written number of the transcript
may stand for the run of number words at that place in the bot's sentence —
only when the digits are that number (``spoken_number_readings``). A changed
value, an extra number, a sign or a decimal point is a word the bot did not
say. The adapter asks for this only when the partial of the same utterance
was the bot's sentence word for word.

Echo words are compared by ``echo_words``: lower-cased, Devanagari
transliterated to Latin letters (a compact table — a comparison key, not a
romanisation), every other script kept as written, digits kept exactly (a
leading minus and a decimal point are part of a number: "-17" is not "17",
"3.5" is not "35"), other punctuation and the danda stripped, repeated
letters collapsed ("haan" ==
"han" == the key of the Devanagari spelling). ``normalize_word`` /
``normalize_words`` are the older identity keys other modules import; they
are unchanged.
"""

from __future__ import annotations

import re
import time
import unicodedata
from collections import deque

from shared.orchestration.spoken_numbers import spoken_number_part, spoken_number_readings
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
_WRITTEN_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
_WHOLE_NUMBER = re.compile(r"\d+")
_MINUS = "-\u2212"


def _kept(ch: str) -> bool:
    return unicodedata.category(ch)[0] in "LMN"


def echo_word(word: str) -> str:
    """The echo comparison key of one word ("" when it has no letter or digit).

    Unlike ``normalize_word`` it keeps every script and every digit: a word
    in a script without a table must still count as a word the bot did not
    say, and "335" is not "35". A written number keeps its minus sign and
    its decimal point; grouping commas are not part of its value.
    """
    folded = transliterate(unicodedata.normalize("NFKC", word).casefold())
    first = next((i for i, ch in enumerate(folded) if _kept(ch)), None)
    if first is None:
        return ""
    last = max(i for i, ch in enumerate(folded) if _kept(ch))
    body = folded[first:last + 1]
    if _WRITTEN_NUMBER.fullmatch(body):
        sign = "-" if first and folded[first - 1] in _MINUS else ""
        return sign + body.replace(",", "")
    return _LETTER_REPEATS.sub(r"\1", "".join(ch for ch in body if _kept(ch)))


def echo_words(text: str) -> list[str]:
    """Echo comparison keys of the words of ``text`` (empty keys dropped)."""
    return [key for key in (echo_word(w) for w in caller_text(text or "").split()) if key]


def _entries(text: str, at: float) -> list[tuple[str, float, tuple[str, str] | None]]:
    """``(key, recorded at, part of a spoken number or None)`` per word."""
    out = []
    for raw in caller_text(text or "").split():
        key = echo_word(raw)
        if key:
            out.append((key, at, spoken_number_part(raw)))
    return out


class SpokenTextReference:
    """The most recent words the bot was given to speak, for echo matching."""

    def __init__(self, window_words: int = DEFAULT_WINDOW_WORDS) -> None:
        self._words: deque[tuple[str, float, tuple[str, str] | None]] = deque(
            maxlen=max(1, int(window_words)),
        )
        self._added = 0

    def add(self, text: str) -> None:
        """Record the words of a text the TTS is about to speak."""
        for entry in _entries(text, time.monotonic()):
            self._words.append(entry)
            self._added += 1

    @property
    def words(self) -> list[str]:
        return [entry[0] for entry in self._words]

    @property
    def added(self) -> int:
        """Words recorded over the call (evidence for the call review)."""
        return self._added

    def entries_between(self, start: float | None, end: float | None = None) -> tuple:
        """The kept words recorded from ``start`` to ``end`` (monotonic
        seconds; None leaves that side open), each with the time it was
        recorded. The adapter takes this when local speech that overlapped a
        reply ends, so a later reply can neither add evidence against that
        speech nor push it out, and can still leave out words recorded after
        the audio a transcript covers was captured."""
        return tuple(
            entry for entry in self._words
            if (start is None or entry[1] >= start) and (end is None or entry[1] <= end)
        )

    def words_between(self, start: float | None, end: float | None = None) -> tuple[str, ...]:
        """The keys of ``entries_between``."""
        return tuple(entry[0] for entry in self.entries_between(start, end))

    def overlap(self, text: str) -> float:
        """Share of ``text``'s words that are among the recently spoken words."""
        words = echo_words(text)
        if not words or not self._words:
            return 0.0
        spoken = set(self.words)
        return sum(1 for w in words if w in spoken) / len(words)

    def is_echo(self, text: str, words=None, *, numbers_as_spoken: bool = False) -> bool:
        """Whether ``text`` is the bot's own words and nothing else.

        ``words`` is the reference to judge against: entries of
        ``entries_between``, or plain keys (default: everything kept). Every
        word of the transcript must be found, in order, inside one stretch of
        the reference no longer than the transcript plus a third. Fewer than
        two words of the bot's are never called echo.

        ``numbers_as_spoken``: a written whole number of the transcript may
        also stand for the run of number words at that place in the
        reference, when the digits are that number (see the module docstring
        for when that is safe to ask).
        """
        heard = echo_words(text)
        if not heard:
            return False
        reference = [
            (item, None) if isinstance(item, str) else (item[0], item[2])
            for item in (self._words if words is None else words)
        ]
        spare = len(heard) // ECHO_STRETCH_EXTRA
        count, size = len(heard), len(reference)
        failed: set[tuple[int, int, int]] = set()

        def runs(word: str, at: int):
            """Lengths of the reference runs at ``at`` that ``word`` writes."""
            if not numbers_as_spoken or not _WHOLE_NUMBER.fullmatch(word):
                return
            parts = []
            for length in range(1, ECHO_WORDS_PER_NUMBER + 1):
                if at + length > size or reference[at + length - 1][1] is None:
                    return
                parts.append(reference[at + length - 1][1])
                if word in spoken_number_readings(parts):
                    yield length

        def follows(i: int, at: int, left: int, start: int) -> bool:
            if i == count:
                # Words of the bot's the transcript stands for.
                return (at - start) - (spare - left) >= ECHO_TEXT_MIN_WORDS
            if at >= size or (i, at, left) in failed:
                return False
            word = heard[i]
            if reference[at][0] == word and follows(i + 1, at + 1, left, start):
                return True
            for length in runs(word, at):
                if follows(i + 1, at + length, left, start):
                    return True
            if i and left and follows(i, at + 1, left - 1, start):
                return True
            failed.add((i, at, left))
            return False

        for start in range(size):
            failed.clear()
            if follows(0, start, spare, start):
                return True
        return False

    def clear(self) -> None:
        self._words.clear()


__all__ = [
    "DEFAULT_WINDOW_WORDS", "ECHO_STRETCH_EXTRA", "ECHO_TEXT_MIN_WORDS",
    "ECHO_WORDS_PER_NUMBER", "SpokenTextReference", "echo_word", "echo_words", "normalize_word", "normalize_words", "transliterate",
]
