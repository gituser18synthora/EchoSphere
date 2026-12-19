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
words. A written number of a transcript may therefore stand for a number the
bot spoke, under three conditions that all hold or the word is the caller's:

- it stands for the WHOLE run of number words at that place in the bot's
  sentence (with its sign word), never a part of it: "forty seven" is 47,
  not 40 and not 7. A run stays inside its clause: the next sentence, or
  the words after a comma, never make it a longer number;
- the digits are that number and the run has one reading
  (``spoken_number_readings``): written digits of the bot's text are literal,
  zeros included;
- the latest partial of the same utterance was the bot's sentence over that
  very run, with the value it has now (``echo_match`` returns the runs a
  transcript vouches for; the adapter passes them back as
  ``numbers_as_spoken``).

The tolerant part of the rule (one word in three of the bot's sentence may
be missing from its return: recognisers drop words of a distorted return)
never passes over a word that carries the meaning: a word of a number, its
sign, a repetition word ("double"), or a negation ("do not stop" is not
"do stop"). Negation and sign words come from the language packs
(``negation_words``, ``negative_number_words``), repetition words from the
number vocabulary. A negation fused into a verb (as in Dravidian languages)
is not protected: leaving that whole word out drops the verb with it, so
the return does not say the opposite. Two number words with the same
comparison key but different values ("teen" three, "ten") are different
words.

Echo words are compared by ``echo_words``: lower-cased, Devanagari
transliterated to Latin letters (a compact table — a comparison key, not a
romanisation), every other script kept as written, decimal digits of every
script as 0-9, other punctuation and the danda stripped, repeated letters
collapsed ("haan" == "han" == the key of the Devanagari spelling). A word
with a digit in it keeps everything that may change its value: a sign, a
decimal point, a slash, a hyphen, a unit, every letter as written ("-17",
".5", "3.5kg", "1/7", "4-7", "22mm" are not "17", "5", "35kg", "17", "47",
"22m"); only grouping commas and the punctuation around it go. ``normalize_word`` / ``normalize_words`` are the
older identity keys other modules import; they are unchanged.
"""

from __future__ import annotations

import re
import time
import unicodedata
from collections import deque

from shared.orchestration import lang as _lang
from shared.orchestration.spoken_numbers import spoken_number_part, spoken_number_readings
from shared.transcript_text import caller_text

#: How far apart the matched words may lie in the bot's sentence: a stretch
#: of the transcript's length plus a third (the recogniser may drop a word of
#: the return). Two and three words must be next to each other. A word that
#: carries the meaning — of a number, a sign, a negation — is never the one
#: passed over.
ECHO_STRETCH_EXTRA = 3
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
_GROUPING = re.compile(r"(?<=\d),(?=\d)")
_WRITTEN = re.compile(r"-?\d+")
_LEADING = "\"'`([{<,;:!?*_~ \t"
_TRAILING = "\"'`)]}>.,;:!?*_~ \t"
_LONE_SIGNS = {"-": "-", "\u2212": "-", "\u2013": "-", "+": "+"}
_CONNECTOR = "and"


def _kept(ch: str) -> bool:
    return unicodedata.category(ch)[0] in "LMN"


def _ascii_digits(text: str) -> str:
    return "".join(
        ch if ch.isascii() or unicodedata.decimal(ch, None) is None else str(unicodedata.decimal(ch))
        for ch in text
    )


def _strip_edges(text: str) -> str:
    """Without the punctuation around a word with a digit in it: the listed
    ASCII marks, and every other script's punctuation (quotes, the danda)."""
    def edge(ch: str, marks: str) -> bool:
        return ch in marks or (not ch.isascii() and unicodedata.category(ch)[0] in "PZ")

    start, end = 0, len(text)
    while start < end and edge(text[start], _LEADING):
        start += 1
    while end > start and edge(text[end - 1], _TRAILING):
        end -= 1
    return text[start:end]


def echo_word(word: str) -> str:
    """The echo comparison key of one word ("" when it has no letter or digit).

    Unlike ``normalize_word`` it keeps every script and every digit: a word
    in a script without a table must still count as a word the bot did not
    say, and "335" is not "35". A word with a digit in it keeps its sign,
    decimal point and every other inner character; grouping commas are not
    part of its value.
    """
    folded = _ascii_digits(transliterate(unicodedata.normalize("NFKC", word).casefold()))
    if any(ch.isdigit() for ch in folded):
        body = _strip_edges(folded.replace("\u2212", "-"))
        while body[:1] in ".-+" and not body[1:2].isdigit() and body[1:2] != ".":
            body = body[1:]
        if body.startswith(".") and not body[1:2].isdigit():
            body = body.lstrip(".")
        # Letters inside stay as written: "22mm" is not "22m", "AA12" is not "A12".
        return _GROUPING.sub("", body.rstrip("-+"))
    return _LETTER_REPEATS.sub(r"\1", "".join(ch for ch in folded if _kept(ch)))


def _compound(raw: str) -> list[str]:
    """The number words of a hyphenated number ("seventy-two"); any other
    word as it is."""
    if "-" not in raw or any(ch.isdigit() for ch in raw):
        return [raw]
    pieces = raw.split("-")
    if all(piece and spoken_number_part(piece) is not None for piece in pieces):
        return pieces
    return [raw]


def _raw_words(text: str) -> list[str]:
    """The words of ``text``. A sign standing alone before a number is that
    number's: joined to a written one ("- 17" is "-17", "- .5" is "-.5"),
    the word for it before a spoken one. A hyphenated number is its words."""
    out: list[str] = []
    sign = ""
    for raw in caller_text(text or "").split():
        if raw in _LONE_SIGNS:
            sign = _LONE_SIGNS[raw]
            continue
        if sign:
            key = echo_word(raw)
            if key[:1].isdigit() or (key[:1] == "." and key[1:2].isdigit()):
                raw = sign + raw
            elif sign == "-" and all(spoken_number_part(piece) is not None for piece in _compound(raw)):
                out.append(_MINUS_WORD)
            sign = ""
        out.extend(_compound(raw))
    return out


def echo_words(text: str) -> list[str]:
    """Echo comparison keys of the words of ``text`` (empty keys dropped)."""
    return [key for key in (echo_word(w) for w in _raw_words(text)) if key]


_MINUS_WORD = "minus"
# Words that make the number after them negative, in every language pack.
_SIGN_KEYS = frozenset(
    key for key in (echo_word(word) for word in (*_lang.union("negative_number_words"), _MINUS_WORD)) if key
)
_SIGN = ("sign", "-")
# Words that turn a sentence around, in every language pack.
_NEGATION_KEYS = frozenset(key for key in (echo_word(word) for word in _lang.union("negation_words")) if key)
_CLOSERS = "\"'`)]}"


def _number_part(raw: str, key: str) -> tuple[str, str] | None:
    """What a word is to a number: ``("digits", "47")`` written whole
    digits, a part of a spoken number, the sign word before one, or None. A
    written number with a sign, a point or anything else in it is a plain
    word: it is compared exactly and stands for nothing else."""
    if any(ch.isdigit() for ch in key):
        return ("digits", key) if key.isdigit() else None
    if key in _SIGN_KEYS:
        return _SIGN
    return spoken_number_part(raw)


def _ends_clause(raw: str) -> bool:
    """Whether a clause ends with this word: it carries a comma, a full
    stop or any other script's mark of that kind after it."""
    end = len(raw)
    while end and (raw[end - 1] in _CLOSERS or unicodedata.category(raw[end - 1]) in ("Pe", "Pf", "Pi")):
        end -= 1
    last = raw[end - 1:end]
    return bool(last) and (last in ".,;:!?" or (not last.isascii() and unicodedata.category(last) == "Po"))


def _entries(text: str, at: float) -> list[tuple[str, float, tuple[str, str] | None, bool]]:
    """``(key, recorded at, part of a number or None, opens a clause)`` per
    word. The first word of a text opens a clause, and so does the word
    after a comma or a full stop: a number never reaches across either."""
    out = []
    opens = True
    for raw in _raw_words(text):
        key = echo_word(raw)
        if key:
            out.append((key, at, _number_part(raw, key), opens))
            opens = False
        if not key or _ends_clause(raw):
            opens = True
    return out


class _Run:
    """One number in the reference: its words, and the digits it is."""

    __slots__ = ("first", "end", "sign", "value", "serial")

    def __init__(self, first: int, end: int, sign: int | None, value: str | None, serial: int) -> None:
        self.first, self.end, self.sign, self.value, self.serial = first, end, sign, value, serial

    @property
    def proof(self) -> tuple[int, str | None]:
        """What vouching for this number names: where it starts AND what it
        is. Evidence for a number is no evidence for a longer one."""
        return (self.serial, self.value)


def _number_runs(reference: list[tuple]) -> tuple[list, list[bool]]:
    """Per reference word ``(key, part, serial, opens a clause)``: the
    number run it belongs to (or None), and whether it is a connector inside
    one, which carries no value and may be left out. A run stays inside its
    clause; the sign word right before it, in the same clause, is its sign."""
    size = len(reference)
    run_at: list = [None] * size
    connector = [False] * size
    i = 0
    while i < size:
        if reference[i][1] is None or reference[i][1] == _SIGN:
            i += 1
            continue
        parts = [reference[i][1]]
        j = i + 1
        while j < size and not reference[j][3]:
            part = reference[j][1]
            if part is not None and part != _SIGN:
                parts.append(part)
                j += 1
            elif (
                part is None and reference[j][0] == _CONNECTOR and parts[-1][0] == "magnitude"
                and j + 1 < size and not reference[j + 1][3]
                and reference[j + 1][1] not in (None, _SIGN)
                and reference[j + 1][1][0] != "magnitude"
            ):
                j += 1               # "one hundred and five": carries no value
            else:
                break
        sign = i - 1 if i and reference[i - 1][1] == _SIGN and not reference[i][3] else None
        readings = spoken_number_readings(parts)
        value = next(iter(readings)) if len(readings) == 1 else None
        if value is not None and sign is not None:
            value = "-" + value
        run = _Run(i, j, sign, value, reference[i][2])
        for k in range(i if sign is None else sign, j):
            run_at[k] = run
            connector[k] = reference[k][1] is None
        i = j
    return run_at, connector


class SpokenTextReference:
    """The most recent words the bot was given to speak, for echo matching."""

    def __init__(self, window_words: int = DEFAULT_WINDOW_WORDS) -> None:
        # (key, recorded at, number part, serial, opens a clause)
        self._words: deque[tuple[str, float, tuple[str, str] | None, int, bool]] = deque(
            maxlen=max(1, int(window_words)),
        )
        self._added = 0

    def add(self, text: str) -> None:
        """Record the words of a text the TTS is about to speak."""
        for key, at, part, opens in _entries(text, time.monotonic()):
            self._words.append((key, at, part, self._added, opens))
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

    def is_echo(self, text: str, words=None, *, numbers_as_spoken=False) -> bool:
        """Whether ``text`` is the bot's own words and nothing else (see
        ``echo_match``)."""
        return self.echo_match(text, words, numbers_as_spoken=numbers_as_spoken) is not None

    def echo_match(self, text: str, words=None, *, numbers_as_spoken=False) -> frozenset | None:
        """None when ``text`` is not the bot's own sentence; otherwise the
        numbers of the bot's sentence it vouches for.

        ``words`` is the reference to judge against: entries of
        ``entries_between``, or plain keys (default: everything kept). Every
        word of the transcript must be found, in order, inside one stretch of
        the reference no longer than the transcript plus a third. A word
        passed over is never one that carries the meaning: a word of a
        number, a sign, a negation ("do not stop" is not "do stop"). The
        "and" inside a number carries nothing. Fewer than two words of the
        bot's are never called echo.

        ``numbers_as_spoken``: which of the bot's spoken numbers a written
        number of the transcript may stand for — what an earlier
        ``echo_match`` of the same utterance returned (True: any; the
        default: none). It must be the whole number, with its sign, and the
        number must still be what it was when it was vouched for.

        A transcript vouches for a number when it has all of its words, or
        ends inside it having had it from its first word on.
        """
        heard = [(key, _number_part(raw, key)) for raw, key in (
            (raw, echo_word(raw)) for raw in _raw_words(text)) if key]
        if not heard:
            return None
        reference = [
            (item, None, -1, False) if isinstance(item, str) else (
                item[0], item[2], item[3] if len(item) > 3 else -1, bool(item[4]) if len(item) > 4 else False,
            )
            for item in (self._words if words is None else words)
        ]
        count, size = len(heard), len(reference)
        if not size:
            return None
        run_at, connector = _number_runs(reference)
        skippable = [
            run_at[k] is None and reference[k][0] not in _NEGATION_KEYS for k in range(size)
        ]
        allowed = numbers_as_spoken
        spare = count // ECHO_STRETCH_EXTRA
        failed: set[tuple[int, int, int]] = set()

        def same_word(i: int, at: int) -> bool:
            (key, part), (ref_key, ref_part, _, _) = heard[i], reference[at]
            if key != ref_key:
                return False
            # "teen" (three) and "ten" share a key and are not one number.
            return part is None or ref_part is None or part[1] == ref_part[1] or "digits" in (part[0], ref_part[0])

        def written_for(i: int, at: int):
            """The run a written number of the transcript stands for here."""
            key = heard[i][0]
            run = run_at[at]
            if not allowed or run is None or run.value is None or not _WRITTEN.fullmatch(key):
                return None
            if allowed is not True and run.proof not in allowed:
                return None
            if all(reference[k][1] is None or reference[k][1][0] == "digits" for k in range(run.first, run.end)):
                return None              # the bot's text had digits there: literal only
            if run.sign is not None:
                # "-17" for "minus seventeen"; or "17" right after a heard "minus".
                if at == run.sign and key == run.value:
                    return run
                if at == run.first and i and key == run.value[1:]:
                    return run
                return None
            return run if at == run.first and key == run.value else None

        def follows(i: int, at: int, left: int):
            """The reference places matched from here on, or None."""
            if i == count:
                return []
            if at >= size or (i, at, left) in failed:
                return None
            if same_word(i, at):
                rest = follows(i + 1, at + 1, left)
                if rest is not None:
                    return [(at, at + 1)] + rest
            run = written_for(i, at)
            if run is not None:
                rest = follows(i + 1, run.end, left)
                if rest is not None:
                    return [(at, run.end)] + rest
            if i and connector[at]:
                rest = follows(i, at + 1, left)
                if rest is not None:
                    return rest
            elif i and left and skippable[at]:
                rest = follows(i, at + 1, left - 1)
                if rest is not None:
                    return rest
            failed.add((i, at, left))
            return None

        for start in range(size):
            if count == 1 and written_for(0, start) is None:
                continue                 # one plain word is never called echo
            path = follows(0, start, spare)
            if path is None:
                continue
            if sum(b - a for a, b in path) < ECHO_TEXT_MIN_WORDS:
                continue
            matched = {k for a, b in path for k in range(a, b)}
            last = path[-1][1] - 1
            vouched = set()
            for run in {run_at[k] for k in matched if run_at[k] is not None}:
                if run.value is None or run.first not in matched:
                    continue             # the sign alone says nothing of the number
                upto = run.end if last >= run.end - 1 or run_at[last] is not run else last + 1
                if all(k in matched or reference[k][1] is None for k in range(run.first, upto)) and (
                    run.sign is None or run.sign in matched
                ):
                    vouched.add(run.proof)
            return frozenset(vouched)
        return None

    def clear(self) -> None:
        self._words.clear()


__all__ = [
    "DEFAULT_WINDOW_WORDS", "ECHO_STRETCH_EXTRA", "ECHO_TEXT_MIN_WORDS",
    "SpokenTextReference", "echo_word", "echo_words", "normalize_word", "normalize_words", "transliterate",
]
