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

import bisect
import math
import re
import time
import unicodedata
from collections import deque
from typing import Any

from shared.orchestration import lang as _lang
from shared.orchestration.spoken_numbers import spoken_number_part, spoken_number_readings, spoken_number_value
from shared.transcript_text import caller_text

#: How far apart the matched words may lie in the bot's sentence: a stretch
#: of the transcript's length plus a third (the recogniser may drop a word of
#: the return). Two and three words must be next to each other. A word that
#: carries the meaning — of a number, a sign, a negation — is never the one
#: passed over.
ECHO_STRETCH_EXTRA = 3
#: A text the TTS is given continues the one before when that did not end
#: a sentence and came this recently (a length flush, a pause in the
#: stream); after longer it is the next reply.
CONTINUATION_S = 3.0
#: A one-word transcript ("haan", "nahi") is too short to call echo.
ECHO_TEXT_MIN_WORDS = 2

#: How many ways of reading a transcript against the bot's words are kept
#: per step: enough for every distinct place it fits, without letting a
#: repetitive reference grow the search.
_MATCH_WAYS = 32
# The most matcher states one judgment evaluates. Long natural sentences
# against several returns take a few hundred (under 3 ms); an utterance and
# a reference of the same word over and over would take seconds. Beyond it,
# what was found stands (no match found is no echo).
_MATCH_WORK = 1500
# The most places one judgment weighs: each way (a reading of the rest of
# the transcript) is weighed by every state that reaches it, place by
# place, so a repeated amount, or a long transcript of one word over and
# over, can multiply that work past any state count. Long natural sentences
# weigh up to about 9,000 (a few ms), a prompt repeated four times about
# 42,000. Beyond it, as beyond ``_MATCH_WORK``, what was found stands, even
# in the middle of weighing a state's ways (no match found is no echo).
_MATCH_PLACES = 150_000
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
# An operator written between two amounts is a word of its own: "5 × 4" is
# not "5 ÷ 4", and neither is "5 4".
_OPERATORS = {"\u00d7": "times", "\u00f7": "divided"}
# A comparison between amounts is one too: "≤ 5" is not "≥ 5", "5 ≠ 4" is not
# "5 = 4". The word names it; a voice may read it in more than one way.
_COMPARISONS = {
    "<": "lessthan", ">": "greaterthan", "\u2264": "atmost", "\u2265": "atleast",
    "=": "equals", "\u2260": "notequal",
}
_SYMBOLS = {**_OPERATORS, **_COMPARISONS}
_SYMBOL_CHARS = "".join(_SYMBOLS)
_SYMBOL_SPLIT = re.compile("([" + re.escape(_SYMBOL_CHARS) + "])")
# What may stand next to an operator or a comparison written onto it: an
# amount, signed or not, with its unit written on ("4", "-5", "40mm", "5%"),
# or a unit spelled on its own ("mm"). Letters are not ("M×L", "a=b").
_OPERAND = re.compile(r"[+-]?\.?\d[\d.,]*[a-z%]*")
# Ornamental quotation marks: symbols, not punctuation, used as quotes are
# ("❝+ F2❞"). They open or close a word like the punctuation of any script.
_ORNAMENT_QUOTES = frozenset("\u275b\u275c\u275d\u275e\u275f\u2760\u276e\u276f")
# A dial string of three groups or more ("1-800-555-0100"); not a range ("4-7").
_DIAL = re.compile(r"\d+(?:-\d+){2,}")
_BARE_NUMBER = re.compile(r"\.?\d[\d.,]*")
# What may follow an amount and belong to it ("60+", "10 %", "40mm", "20 V"):
# a qualifier or a unit, each its own word with one spelling, written joined
# to the digits or not ("40mm" is "40 mm"). Next to a number it is never the
# word passed over.
# The one spelling is the unit's name, so that comparison keys stay apart
# ("mm" and "m" would both fold to "m").
_UNIT_NAMES = {
    "plus": ("+", "plus"), "percent": ("%", "percent", "per cent"),
    "millimetre": ("mm", "millimetre", "millimetres", "millimeter", "millimeters"),
    "centimetre": ("cm", "centimetre", "centimetres", "centimeter", "centimeters"),
    "metre": ("m", "metre", "metres", "meter", "meters"),
    "kilometre": ("km", "kilometre", "kilometres", "kilometer", "kilometers"),
    "kilogram": ("kg", "kgs", "kilogram", "kilograms", "kilo", "kilos"),
    "gram": ("g", "gm", "gram", "grams"),
    "milligram": ("mg", "milligram", "milligrams"),
    "millilitre": ("ml", "millilitre", "millilitres", "milliliter", "milliliters"),
    "litre": ("l", "ltr", "litre", "litres", "liter", "liters"),
    "kilowatt": ("kw", "kilowatt", "kilowatts"),
    "kilowatthour": ("kwh", "kilowatt hour", "kilowatt hours", "kilowatt-hour", "kilowatt-hours"),
    "watt": ("w", "watt", "watts"), "volt": ("v", "volt", "volts"),
    "milliamphour": ("mah",), "megabyte": ("mb", "megabyte", "megabytes"),
    "gigabyte": ("gb", "gigabyte", "gigabytes"), "terabyte": ("tb", "terabyte", "terabytes"),
    "hertz": ("hz", "hertz"), "kilohertz": ("khz", "kilohertz"), "gigahertz": ("ghz", "gigahertz"),
}
_UNITS = {spelling: name for name, spellings in _UNIT_NAMES.items() for spelling in spellings}
_PAIR_FIRSTS = frozenset(spelling.split()[0] for spelling in _UNITS if " " in spelling)   # "per" of "per cent"
_AMOUNT = re.compile(r"([+-]?)(\.?\d[\d.,]*)([a-z%+]*)")
# Dashes that stand for a minus inside or before a written number.
_DASHES = str.maketrans({"\u2212": "-", "\u2013": "-", "\u2012": "-", "\u2010": "-", "\u2011": "-"})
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
        return ch in marks or ch in _ORNAMENT_QUOTES or (not ch.isascii() and unicodedata.category(ch)[0] in "PZ")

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
        body = _strip_edges(folded.translate(_DASHES))
        while body[:1] in ".-+" and not body[1:2].isdigit() and body[1:2] != ".":
            body = body[1:]
        if body.startswith(".") and not body[1:2].isdigit():
            body = body.lstrip(".")
        # Letters inside stay as written ("22mm" is not "22m", "AA12" is not
        # "A12"), and so does a trailing plus ("60+" is not "60").
        return _GROUPING.sub("", body.rstrip("-"))
    return _LETTER_REPEATS.sub(r"\1", "".join(ch for ch in folded if _kept(ch)))


def _number_word(raw: str) -> tuple[str, str] | None:
    """``spoken_number_part`` of a word without the punctuation of any
    script around it ("six،", "छब्बीस।")."""
    start, end = 0, len(raw)
    while start < end and unicodedata.category(raw[start])[0] in "PZ":
        start += 1
    while end > start and unicodedata.category(raw[end - 1])[0] in "PZ":
        end -= 1
    return spoken_number_part(raw[start:end]) if end > start else None


def _compound(raw: str) -> list[str]:
    """The number words of a hyphenated number ("seventy-two"); any other
    word as it is."""
    if "-" not in raw or any(ch.isdigit() for ch in raw):
        return [raw]
    pieces = raw.split("-")
    if all(piece and _number_word(piece) is not None for piece in pieces):
        return pieces
    return [raw]


def _split_amount(raw: str) -> list[str] | None:
    """A written amount as its parts ("-17" is "minus 17", "40mm" is "40 mm",
    "60+" is "60 plus"), or None when ``raw`` is not one: an identifier
    ("A12", "2nd", "4-7") stays a word of its own."""
    folded = _ascii_digits(unicodedata.normalize("NFKC", raw).casefold().translate(_DASHES))
    match = _AMOUNT.fullmatch(_strip_edges(folded))
    if match is None:
        return None
    sign, amount, unit = match.groups()
    if unit and unit not in _UNITS:
        return None
    if sign == "+" and not unit:
        return None                  # "+91": a written number, kept as it is
    out = [_MINUS_WORD] if sign == "-" else (["plus"] if sign == "+" else [])
    out.append(amount.rstrip(".,"))
    if unit:
        out.append(_UNITS[unit])
    # The punctuation after it stays with its last part: "2." still ends the
    # sentence, "40mm," still pauses.
    out[-1] += raw[_marks_start(raw):]
    return out


def _mark_at_end(raw: str) -> int:
    """Where the punctuation at the end of ``raw`` begins (any script:
    "mm।", "cent."), "%" and "+" being part of the word."""
    end = len(raw)
    while end and unicodedata.category(raw[end - 1])[0] == "P" and raw[end - 1] not in "%+":
        end -= 1
    return end


def _marks_start(raw: str) -> int:
    """``_mark_at_end`` of a word as written, each character judged in its
    compatibility form: "％" is a percent sign and part of the word, "．"
    punctuation. The marks themselves stay as written."""
    end = len(raw)
    while end:
        folded = unicodedata.normalize("NFKC", raw[end - 1])
        if not folded or not all(unicodedata.category(ch)[0] == "P" and ch not in "%+" for ch in folded):
            break
        end -= 1
    return end


def _unit_starts(raws: list[str], n: int) -> bool:
    """Whether a unit (of one word, or of two without a pause between them)
    begins at ``raws[n]``, read in its compatibility form ("％", "ｍｍ")."""
    if n >= len(raws):
        return False
    first = unicodedata.normalize("NFKC", raws[n]).casefold()
    end = _mark_at_end(first)
    if first[:end] in _UNITS:
        return True
    if n + 1 < len(raws) and end == len(first):
        second = unicodedata.normalize("NFKC", raws[n + 1]).casefold()
        return first + " " + second[:_mark_at_end(second)] in _UNITS
    return False


def _opening(folded: str) -> int:
    """How many marks open ``folded`` (its dashes already "-"): those a word
    may start with in ASCII, and every other script's punctuation (quotes
    and brackets: "“", "‘", "«", "「", "【")."""
    start = 0
    while start < len(folded) and folded[start] not in _SYMBOL_CHARS and (
        folded[start] in _LEADING or folded[start] in _ORNAMENT_QUOTES
        or (not folded[start].isascii() and unicodedata.category(folded[start])[0] in "PZ")
    ):
        start += 1
    return start


def _lone_sign(raw: str) -> str:
    """The sign ``raw`` is when it is one standing alone, after any marks
    that open it ("+", "−", "＋", "(+", "“-"); "" when it is not one."""
    folded = unicodedata.normalize("NFKC", raw).translate(_DASHES)
    rest = folded[_opening(folded):]
    return rest if rest in ("+", "-") else ""


def _signed_code(raw: str) -> tuple[str, str] | None:
    """A sign written onto a code that starts with a letter and has a digit
    in it ("+F2", "(-A12)", "“+F2”", "−F२"): the sign's word, and the code
    without the sign (the marks that open it kept, those that close it as
    written). None for anything else: an amount ("+91", "-5") is read as
    one, and a word with no digit keeps its own spelling."""
    folded = unicodedata.normalize("NFKC", raw).translate(_DASHES)
    start = _opening(folded)
    if start >= len(folded) or folded[start] not in "+-":
        return None
    rest = folded[start + 1:]
    body = _strip_edges(_ascii_digits(rest.casefold()))
    if not body or not body[0].isalpha() or not any(ch.isdigit() for ch in body):
        return None
    word = _MINUS_WORD if folded[start] == "-" else "plus"
    return word, folded[:start] + rest[:_mark_at_end(rest)] + raw[_marks_start(raw):]


def _pieces(raw: str) -> list[str]:
    """``raw`` as the words written together in it. An operator or a
    comparison written onto an amount, a unit or a sign is a word of its
    own, as when written apart ("4×5", "(4×5)", "<5", "mm×", "≤-" are
    "4 × 5", "4 × 5", "< 5", "mm ×", "≤ -"), and so is one written onto a
    currency mark or a sign word ("≤₹", "≤negative" are "≤ ₹", "≤ negative")
    and a sign written onto a bracketed number ("+(91)" is "+ (91)"). The marks that open such a word
    mean nothing to it and go; those that close it stay on its last word.
    Anything else is one word, as written ("M×L", "a=b", "A+12", "(+91)")."""
    folded = _ascii_digits(unicodedata.normalize("NFKC", raw).casefold()).translate(_DASHES)
    end = _mark_at_end(folded)
    tail = raw[_marks_start(raw):]
    if 0 < end < len(folded) and folded[end] == "-" and folded[end - 1] in _SYMBOL_CHARS:
        # "≤-": the sign of the amount to come, not a mark of the symbol.
        end, tail = end + 1, tail[1:]
    core = folded[_opening(folded):end]
    if len(core) > 2 and core[0] in "+-":
        inner = core[1:]
        opened = _opening(inner)
        if opened and inner[opened:opened + 1].isdigit():
            return [core[0], inner + tail]                    # "+(91)": the sign, then the number
    parts = _SYMBOL_SPLIT.split(core)
    if len(parts) == 1:
        return [raw]
    operands = parts[0::2]
    for k, operand in enumerate(operands):
        if operand and not (_OPERAND.fullmatch(operand) or operand in _UNITS
                            or (k == len(operands) - 1 and (operand in ("+", "-") or _opens_amount(operand)))):
            return [raw]                                       # letters: "a=b", a URL
    written = [operand for operand in operands if operand]
    # A sign, a sign word or a currency mark is no letter ("mm×-" is "mm × -").
    lettered = [operand for operand in written if not (operand in ("+", "-") or _opens_amount(operand))]
    if len(lettered) > 1 and not any(ch.isdigit() for operand in written for ch in operand):
        return [raw]                                           # "M×L": letters on both sides
    out = [part for part in parts if part]
    out[-1] += tail
    return out


def _opens_amount(operand: str) -> bool:
    """A currency mark or a sign word written onto an operator or a
    comparison ("≤₹", "≤negative", "≥plus"): it opens the amount that
    follows, so the symbol is a word of its own, as when written apart
    ("≤ ₹ 300" and "≤₹ 300" both read "atmost 300"; round 29, R29A1)."""
    key = echo_word(operand)
    return _currency(operand) or key in _SIGN_KEYS or key == _PLUS_KEY


def _number_starts(raws: list[str], n: int) -> bool:
    """Whether an amount begins at ``raws[n]``: after one sign (written, or
    a word: "-", "minus", "negative") or currency mark ("₹"), a number,
    written or spelled ("5", "twenty-six"). Two words alone are not one."""
    if n < len(raws) and (
        _lone_sign(raws[n]) or echo_word(raws[n]) in _SIGN_KEYS or echo_word(raws[n]) == _PLUS_KEY
        or _currency(raws[n])
    ):
        n += 1
    if n >= len(raws):
        return False
    return _is_number(raws[n]) or all(_number_word(piece) is not None for piece in _compound(raws[n]))


def _currency(raw: str) -> bool:
    """A currency mark standing alone ("₹", "$")."""
    folded = unicodedata.normalize("NFKC", raw)
    return bool(folded) and all(unicodedata.category(ch) == "Sc" for ch in folded)


def _read(raws: list[str]) -> tuple[list[str], str, list[int]]:
    """The words of the written words ``raws``, the sign standing alone at
    their very end (the next text of the same sentence may bring its
    number), and the index in ``raws`` each word was read from.

    A sign standing alone before a number is that number's ("- 17", "- .5",
    "- seventeen" are "minus 17", "minus .5", "minus seventeen"); a plus
    before bare digits is the written prefix it stands for ("+ 91" is
    "+91"), and so is a plus before a dial string of three groups or more
    ("+ 1-800-555-0100"). Before a code with a digit in it, or written onto
    one, a sign is a word of its own ("+ F2" and "+F2" are "plus F2"), the
    marks that open it aside ("(+ F2)", "“+F2”"). An amount is its parts:
    sign, digits, unit. A unit or qualifier written next to an amount,
    nothing between, belongs to it ("40 mm", "60 +"; not "40, mm"), and
    takes its one spelling. An operator or a comparison next to an amount
    (its unit with it), or before one, is a word ("5 × 4", "4 mm ÷ 2",
    "5, × 4", "≤ 5"); written onto the amount it is the same ("5×4"); between
    letters it is not ("M × L"). Signs, units and operators written in
    another width are the same. A hyphenated number is its words. The
    reading of a word depends only on the words next to it within its
    sentence."""
    pieces: list[str] = []
    sources: list[int] = []
    for index, raw in enumerate(raws):
        for piece in _pieces(raw):
            pieces.append(piece)
            sources.append(index)
    out: list[str] = []
    origins: list[int] = []
    sign = ""
    unit = False                     # the last word is the unit of an amount: with it, an operand

    def put(words: list[str], source: int, is_unit: bool = False) -> None:
        nonlocal unit
        out.extend(words)
        origins.extend([source] * len(words))
        unit = is_unit

    n = 0
    while n < len(pieces):
        source = sources[n]
        raw = pieces[n]
        n += 1
        if not any(_kept(ch) for ch in raw):
            raw = unicodedata.normalize("NFKC", raw)   # "＋", "－": the signs they are
        low = unicodedata.normalize("NFKC", raw).casefold()
        mark = _mark_at_end(low)
        bare = low[:mark]
        marks = raw[_marks_start(raw):]
        prev = out[-1] if out else ""
        number = bool(prev) and (any(ch.isdigit() for ch in prev) or _number_word(prev) is not None)
        going_on = bool(prev) and _trailing_mark(prev) != _HARD    # "tray 2. M is ...": a new sentence
        adjacent = number and _mark_at_end(prev) == len(prev)      # nothing between them
        if not sign and adjacent and n < len(pieces) and mark == len(low):
            following = unicodedata.normalize("NFKC", pieces[n]).casefold()
            pair = bare + " " + following[:_mark_at_end(following)]
            if pair in _UNITS:
                # "per cent", "kilowatt hours।": read from the second word,
                # which ends it (a sentence ending there starts after it).
                put([_UNITS[pair] + pieces[n][_marks_start(pieces[n]):]], sources[n], True)
                n += 1
                continue
        if not sign and adjacent and bare in _UNITS:
            put([_UNITS[bare] + marks], source, True)   # "60 +", "10 %", "40 mm।", "forty mm"
            continue
        if not sign and bare in _SYMBOLS and (((number or unit) and going_on) or _number_starts(pieces, n)):
            put([_SYMBOLS[bare] + marks], source)       # "5 × 4", "4 mm × 5 mm", "5, × 4", "≤ 5"
            continue
        lone = _lone_sign(raw)
        if lone:
            sign = lone
            continue
        code = _signed_code(raw)
        if code is not None:
            put([code[0], *_compound(code[1])], source)   # "+F2": "plus F2"
            sign = ""
            continue
        parts = _split_amount(raw)
        if parts is None and mark == len(low) and low[:1] == "+":
            plus = _AMOUNT.fullmatch(_ascii_digits(low))
            if plus is not None and not plus.group(3) and _unit_starts(pieces, n):
                parts = ["plus", plus.group(2)]   # "+40 mm", "＋４０ per cent": a signed measure, its unit next
        if sign:
            given, sign = sign, ""
            word = _MINUS_WORD if given == "-" else "plus"
            ahead = mark == len(low) and _unit_starts(pieces, n)   # its unit next, nothing between
            if (
                given == "+" and parts is not None and len(parts) == 1 and not ahead
                and _BARE_NUMBER.fullmatch(parts[0][:_mark_at_end(parts[0])] or "")
            ):
                put(["+" + parts[0]], source)    # "+ 91": the written prefix "+91", kept as it is
                continue
            if given == "+" and parts is None and _DIAL.fullmatch(_ascii_digits(low)[:mark].translate(_DASHES)):
                put(["+" + raw], source)         # "+ 1-800-555-0100": as written onto it
                continue
            if parts is not None or (echo_word(raw)[:1] == "." and echo_word(raw)[1:2].isdigit()):
                if parts is None or parts[0] not in (_MINUS_WORD, "plus"):
                    put([word], source)
            elif all(_number_word(piece) is not None for piece in _compound(raw)):
                put([word], source)              # "- seventeen", "+ forty"
            elif any(ch.isdigit() for ch in echo_word(raw)):
                # "Shift + F2": the operator as a word, the identifier as it is.
                put([word], source)
        if parts is not None:
            last = parts[-1][:_mark_at_end(parts[-1])]
            put(parts, source, len(parts) > 1 and last in _UNIT_NAMES)
        else:
            put(_compound(raw), source)
    return out, sign, origins


def _raw_words_and_sign(text: str) -> tuple[list[str], str]:
    """The words of ``text`` and the sign standing alone at its very end
    (see ``_read``)."""
    words, sign, _ = _read(caller_text(text or "").split())
    return words, sign


def _raw_words(text: str) -> list[str]:
    """The words of ``text`` (see ``_raw_words_and_sign``)."""
    return _raw_words_and_sign(text)[0]


def echo_words(text: str) -> list[str]:
    """Echo comparison keys of the words of ``text`` (empty keys dropped)."""
    return [key for key in (echo_word(w) for w in _raw_words(text)) if key]


_MINUS_WORD = "minus"
_PLUS_KEY = "plus"                   # the word a "+" is read as: no number run takes it as its sign
_UNIT_KEYS = frozenset(echo_word(name) for name in _UNIT_NAMES)
# Words that make the number after them negative, in every language pack.
_SIGN_KEYS = frozenset(
    key for key in (echo_word(word) for word in (*_lang.union("negative_number_words"), _MINUS_WORD)) if key
)
_SIGN = ("sign", "-")
# Words that turn a sentence around, in every language pack ...
_NEGATION_KEYS = frozenset(key for key in (echo_word(word) for word in _lang.union("negation_words")) if key)
# ... and those of them that may also follow what they turn around
# ("band karna nahin"): English negations come before it ("not the red
# one" after "the blue box" contrasts, it does not negate).
_POSTPOSED_KEYS = _NEGATION_KEYS - frozenset(
    key for key in (echo_word(word) for word in _lang.union("negation_words", ("en",))) if key
)
# Words that join the items of a list ("one, two or three"), and those of
# them that offer alternatives ("or").
_LIST_KEYS = frozenset(key for key in (echo_word(word) for word in _lang.union("list_conjunctions")) if key)
_ALTERNATIVE_KEYS = frozenset(key for key in (echo_word(word) for word in _lang.union("alternative_words")) if key)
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
    return _number_word(raw)


_HARD, _SOFT = 2, 1
# Marks that end a sentence (the language packs' and other scripts').
_TERMINATORS = frozenset(".!?\u06d4\u061f\u3002\uff01\uff1f") | frozenset(_lang.sentence_terminators())
_PAUSES = frozenset(",;:")


def _trailing_mark(raw: str) -> int:
    """What the punctuation after a word says: a sentence ends (``_HARD``),
    a pause (``_SOFT``: a comma, or another script's mark of that kind), or
    nothing (0)."""
    end = len(raw)
    while end and (raw[end - 1] in _CLOSERS or raw[end - 1] in _ORNAMENT_QUOTES
                   or unicodedata.category(raw[end - 1]) in ("Pe", "Pf", "Pi")):
        end -= 1
    last = raw[end - 1:end]
    if not last:
        return 0
    if last in _TERMINATORS:
        return _HARD
    if last in _PAUSES or (not last.isascii() and unicodedata.category(last) == "Po"):
        return _SOFT
    return 0


def _is_number(raw: str) -> bool:
    key = echo_word(raw)
    return any(ch.isdigit() for ch in key) or _number_word(raw) is not None


def _unsigned_number(raw: str) -> bool:
    """A number with no sign written on it: what an abbreviation before it
    names ("no. 26", "no. F2", "no. nine"). "+44" and "plus 40" (from
    "+ 40 mm") are not; whatever the flush, the same words decide."""
    return _is_number(raw) and echo_word(raw)[:1] not in "+-"


def _maybe_abbreviation(raw: str, key: str, mark: int) -> bool:
    """A short word with a full stop that is not a number ("no.", "Rs.").
    Followed by a number it is an abbreviation, not the end of a sentence."""
    return (
        mark == _HARD and raw.rstrip(_CLOSERS).endswith(".") and key.isalpha() and len(key) <= 4
        and not _is_number(raw)
    )


def _entries(words: list[str], at: float, boundary: int, index: list | None = None) -> tuple[list[tuple], int]:
    """``(key, recorded at, part of a number or None, boundary before it,
    a negation)`` per word, and the boundary its last word leaves.
    ``index``, when given, gets the position in ``words`` of each.

    ``boundary`` is what comes before the first word: a text the TTS is
    given after one that did not end a sentence (a length flush inside a
    long sentence, a pause in the stream) continues it. A full stop after a
    word that is followed by a number with no sign is an abbreviation ("box
    no. 26"): neither the end of a sentence nor, for "no.", a negation. A
    number word with a full stop after it ends its sentence ("twenty six.
    Do...")."""
    out = []
    for n, raw in enumerate(words):
        key = echo_word(raw)
        mark = _trailing_mark(raw)
        abbreviation = (
            _maybe_abbreviation(raw, key, mark) and n + 1 < len(words) and _unsigned_number(words[n + 1])
        )
        if abbreviation:
            mark = 0
        if key:
            out.append((key, at, _number_part(raw, key), boundary, key in _NEGATION_KEYS and not abbreviation))
            if index is not None:
                index.append(n)
            boundary = mark
        else:
            boundary = max(boundary, mark or _SOFT)     # a dash or a mark standing alone is a pause
    return out, boundary


# The most words left open at the end of what a reply has said (no plain
# word and no end of a sentence among them): past it, the next text is read
# on its own.
_OPEN_WORDS = 64


def _plain(raw: str) -> bool:
    """A word that reads the same whatever is around it and makes nothing
    around it read differently: letters and no digit; not a number word,
    a unit or the first word of one, a sign, an operator or an abbreviation."""
    low = unicodedata.normalize("NFKC", raw).casefold()
    bare = low[:_mark_at_end(low)]
    if not any(ch.isalpha() for ch in bare) or any(ch.isdigit() for ch in low) or not echo_word(raw):
        return False                 # a letter with no key is a pause, as a mark is
    if bare in _UNITS or bare in _PAIR_FIRSTS or bare in _SYMBOLS or _lone_sign(raw):
        return False
    if echo_word(raw) in _SIGN_KEYS:
        return False                 # "minus": an operator before it reads on through it
    if any(_number_word(piece) is not None for piece in _compound(raw)):
        return False
    return not _maybe_abbreviation(raw, echo_word(raw), _trailing_mark(raw))


def _open_start(raws: list[str], words: list[str], origins: list[int], before: int) -> tuple[int, int | None]:
    """Where in ``raws`` (read as ``words``, each from ``origins``) the end a
    next text may still read differently begins, and the boundary before
    it: after the last end of a sentence (a full stop that cannot be an
    abbreviation's: a number after "no." makes it one) or the last plain
    word (``_plain``), whichever is later. Nothing before that point reads
    differently whatever follows, and nothing after it depends on what
    came before. ``(len(raws), None)`` when more than ``_OPEN_WORDS`` are
    open: the next text is read on its own, after the boundary its last
    word leaves."""
    read_from: dict = {}
    for word, source in zip(words, origins):
        read_from.setdefault(source, []).append(word)
    start, edge = 0, before
    for k, (word, source) in enumerate(zip(words, origins)):
        mark = _trailing_mark(word)
        last = k + 1 == len(words) or origins[k + 1] != source    # a stop inside a written word is no edge
        if mark == _HARD and last and not _maybe_abbreviation(word, echo_word(word), mark):
            start, edge = source + 1, _HARD
        elif read_from[source] == [raws[source]] and _plain(raws[source]):
            start, edge = source + 1, mark
    return (start, edge) if len(raws) - start <= _OPEN_WORDS else (len(raws), None)


class _Run:
    """One number in the reference: its words, and the digits it is."""

    __slots__ = ("first", "end", "sign", "value", "serial", "joined")

    def __init__(self, first: int, end: int, sign: int | None, value: str | None, serial: int) -> None:
        self.first, self.end, self.sign, self.value, self.serial = first, end, sign, value, serial
        self.joined = False          # its parts were read with pauses between them

    @property
    def proof(self) -> tuple[int, str | None]:
        """What vouching for this number names: where it starts AND what it
        is. Evidence for a number is no evidence for a longer one."""
        return (self.serial, self.value)


def _digit_like(parts) -> bool:
    return bool(parts) and all(kind in ("unit", "digits", "repeat") for kind, _ in parts)


def _identity(entry) -> Any:
    """A word in one version, whatever its validity says now: (serial,
    valid from) for an entry that has them, the entry itself otherwise."""
    return (entry[3], entry[6]) if isinstance(entry, tuple) and len(entry) > 7 else entry


def _meaning_start(chosen: list, begin: int) -> int:
    """``begin`` (the first word of a window of ``chosen``, entries in the
    order recorded) moved back, inside its sentence, over what gives that
    word its meaning as the matcher reads it: the rest of an amount it is
    part of (its first words, its sign, a connector inside it), the sign
    right before an amount ("minus", or "plus", which no run holds), the
    amount a unit at the edge belongs to, and a negation within reach
    before it ("do not ever | remove"). Never across the start of a
    sentence."""
    if not begin or any(len(entry) < 8 for entry in chosen):
        return begin
    items = [(entry[0], entry[2], entry[3], int(entry[4]), bool(entry[5])) for entry in chosen]
    run_at, _ = _number_runs(items)

    def amount(k: int) -> bool:
        return run_at[k] is not None or any(ch.isdigit() for ch in items[k][0])

    while begin and items[begin][3] != _HARD:     # nothing before a sentence's start governs it
        first, run = items[begin], run_at[begin]
        if run is not None and (run.first if run.sign is None else min(run.first, run.sign)) < begin:
            begin = run.first if run.sign is None else min(run.first, run.sign)
        elif first[3] == 0 and amount(begin) and (items[begin - 1][1] == _SIGN or items[begin - 1][0] == _PLUS_KEY):
            begin -= 1                   # the sign of an amount: "minus", or "plus" (no run holds it)
        elif first[3] == 0 and first[0] in _UNIT_KEYS and (amount(begin - 1) or items[begin - 1][0] in _UNIT_KEYS):
            begin -= 1                   # the amount of a unit (or the unit's first word)
        else:
            # A negation it reads under: the matcher's reach (``governed``).
            negation = next((
                k for k in (begin - 1, begin - 2)
                if k >= 0 and items[k][4] and all(items[j][3] == 0 for j in range(k + 1, begin + 1))
            ), None)
            if negation is None:
                break
            begin = negation
    return begin


def _shared_words(earlier: list[tuple], later: list[tuple]) -> int:
    """How many words at the start of ``later`` are the last words of
    ``earlier``, the same words of the bot's (by serial): a later view of
    the same text. 0 when they share none."""
    for k in range(min(len(earlier), len(later)), 0, -1):
        if all(0 <= earlier[len(earlier) - k + j][2] == later[j][2] for j in range(k)):
            return k
    return 0


def _number_runs(reference: list[tuple]) -> tuple[list, list[bool]]:
    """Per reference word ``(key, part, serial, boundary before it, negation)``:
    the number run it belongs to (or None), and whether it is a connector
    inside one, which carries no value and may be left out.

    A run never crosses the end of a sentence (or of a reply). It goes on
    across a pause only where the pause is inside one number: a grouped
    amount ("one lakh, twenty thousand"; "one hundred, and twelve"), or
    digits read one by one as an identifier — beginning with zero, or four
    and more of them ("zero, three, two, eight"; a last "and eight" belongs
    to it). Fewer digits read with pauses are choices ("one, two or three"),
    and "twenty six, two keys" is two numbers. The sign word right before a
    run, with nothing between, is its sign."""
    size = len(reference)
    run_at: list = [None] * size
    connector = [False] * size

    def number(k: int) -> bool:
        return k < size and reference[k][1] not in (None, _SIGN)

    def segment(j: int) -> tuple[list, int]:
        """The number words from ``j`` up to the next boundary (an "and"
        right after a pause that follows a magnitude belongs to them). Never
        across the end of a sentence or a reply."""
        parts, k = [], j
        if k < size and reference[k][0] == _CONNECTOR and reference[k][1] is None:
            k += 1                   # "one hundred, and twelve"
            if k < size and reference[k][3] != 0:
                return [], k
        start = k
        while number(k) and (k == start or reference[k][3] == 0):
            parts.append(reference[k][1])
            k += 1
        return parts, k

    def identifier(j: int) -> bool:
        """Whether digit-like words from ``j`` on, read with pauses, are an
        identifier: it begins with zero, or has four digits or more — its
        last one counted, also after "and" at the end of the sentence. Digits
        before "or" are choices, whatever they begin with."""
        count, k = 0, j
        while number(k) and (k == j or reference[k][3] != _HARD) and _digit_like([reference[k][1]]):
            count += 1
            k += 1
        if k < size and reference[k][3] != _HARD and reference[k][1] is None:
            if reference[k][0] in _ALTERNATIVE_KEYS and number(k + 1):
                return False         # "one, two, three, four or five"; "zero, one or two"
            if (
                reference[k][0] in _LIST_KEYS and number(k + 1) and reference[k + 1][3] == 0
                and _digit_like([reference[k + 1][1]]) and (k + 2 >= size or reference[k + 2][3] != 0)
            ):
                count += 1           # "seven, one, four and three": its fourth digit
        return reference[j][1] == ("unit", "0") or count >= 4

    i = 0
    while i < size:
        if reference[i][1] is None or reference[i][1] == _SIGN:
            i += 1
            continue
        parts = [reference[i][1]]
        since_pause = 0
        joined = False
        readback = _digit_like(parts) and identifier(i)
        j = i + 1
        while j < size:
            boundary, part = reference[j][3], reference[j][1]
            if boundary == 0 and part is not None and part != _SIGN:
                parts.append(part)
                j += 1
            elif (
                boundary == 0 and part is None and reference[j][0] == _CONNECTOR and parts[-1][0] == "magnitude"
                and j + 1 < size and reference[j + 1][3] == 0
                and reference[j + 1][1] not in (None, _SIGN)
                and reference[j + 1][1][0] != "magnitude"
            ):
                j += 1               # "one hundred and five": carries no value
            elif boundary == _SOFT and (
                (part is not None and part != _SIGN)
                or (part is None and reference[j][0] == _CONNECTOR and parts[-1][0] == "magnitude")
            ):
                following, end = segment(j)
                if following and (
                    (readback and _digit_like(parts[since_pause:]) and _digit_like(following))
                    or (parts[-1][0] == "magnitude" and spoken_number_value(parts + following) is not None)
                ):
                    since_pause = len(parts)
                    parts.extend(following)
                    joined = True
                    if reference[j][1] is None:
                        connector[j] = True
                    j = end
                else:
                    break
            elif (
                # Never after "or", at each absorption: a second connector
                # ("seven, one, four and three, or five") reaches this again.
                readback and joined and reference[j][0] in _LIST_KEYS and reference[j][0] not in _ALTERNATIVE_KEYS
                and reference[j][1] is None
                and reference[j][3] != _HARD and number(j + 1) and reference[j + 1][3] == 0
                and _digit_like([reference[j + 1][1]]) and (j + 2 >= size or reference[j + 2][3] != 0)
            ):
                connector[j] = True  # "zero, three, two and eight": its last digit
                parts.append(reference[j + 1][1])
                j += 2
            else:
                break
        sign = i - 1 if i and reference[i - 1][1] == _SIGN and reference[i][3] == 0 else None
        readings = spoken_number_readings(parts)
        value = next(iter(readings)) if len(readings) == 1 else None
        if value is not None and sign is not None:
            value = "-" + value
        run = _Run(i, j, sign, value, reference[i][2])
        run.joined = joined
        for k in range(i if sign is None else sign, j):
            run_at[k] = run
            connector[k] = reference[k][1] is None
        i = j
    return run_at, connector


class SpokenTextReference:
    """The most recent words the bot was given to speak, for echo matching."""

    def __init__(self, window_words: int = DEFAULT_WINDOW_WORDS) -> None:
        # (key, recorded at, number part, serial, boundary before it,
        # negation, valid from, valid until). A word read again with the
        # next piece of its sentence ("40 per" + "cent") gets a new version;
        # the old one stays, valid until then, for audio captured before.
        # Judging takes the last ``window`` words valid at the moment that
        # matters (``as_of``); more are kept, so words recorded after a
        # capture never push it out.
        self._window = max(1, int(window_words))
        self._words: deque[tuple] = deque(maxlen=self._window * 4)
        self._added = 0
        # (recorded at, reply) of each text added: which reply a stretch of
        # bot audio played, as far as the TTS context says.
        self._credits: deque[tuple[float, Any]] = deque(maxlen=64)
        # The moment of the newest credit let go of: another text credited at
        # that same moment may have been of another reply, so no word
        # recorded by then has a known reply any more.
        self._let_go_at = -math.inf
        self._tail = _HARD           # what the last word added left
        self._tail_at = -math.inf
        self._reply: Any = None      # the reply the last text belonged to (the TTS context)
        # The end of the reply's text so far that the next text may still
        # read differently (``_open_start``), as written; the boundary before
        # it; and the keys of its words as kept, the last ones kept.
        self._open: list[str] = []
        self._open_before = _HARD
        self._open_keys: tuple = ()

    def add(self, text: str, reply: Any = None) -> None:
        """Record the words of a text the bot is saying now (the output has
        reached its first sound).

        ``reply`` names the reply it belongs to (the TTS context): a text of
        the same reply continues the previous one when that did not end a
        sentence (a length flush, a pause in the stream); a text of another
        reply never does. Without it, a text continues one added at most
        ``CONTINUATION_S`` before.

        A text that continues a sentence is read with the end of it that
        could still read differently (back to its last plain word), as one
        text: wherever the flushes fell, the sentence reads as it would have
        read whole ("+ 40 per" + "cent", "Box no." + "+ 40", "Set 5," + "×
        4"). A word that stays as it was keeps its
        version; from the first that reads differently on, the words get a
        new reading, valid from now (the earlier one stays, valid until
        then, for audio captured before): with the same identity while they
        are the same words, as new words after."""
        now = time.monotonic()
        if len(self._credits) == self._credits.maxlen:
            self._let_go_at = max(self._let_go_at, self._credits[0][0])   # the oldest goes now
        self._credits.append((now, reply))
        if reply is not None or self._reply is not None:
            continues = reply == self._reply
        else:
            continues = now - self._tail_at <= CONTINUATION_S
        raws = (caller_text(text or "") or "").split()
        opened, before, current = [], _HARD, []
        if continues:
            opened, before = self._open, self._open_before
            if self._open_keys:
                current = [n for n, entry in enumerate(self._words) if entry[7] == math.inf][-len(self._open_keys):]
                if [self._words[n][0] for n in current] != list(self._open_keys):
                    # What was kept of it is gone: this text is read on its own.
                    opened, before, current = [], self._tail, []
        written = opened + raws
        words, _, origins = _read(written)
        index: list[int] = []
        entries, end = _entries(words, now, before, index)
        stored = [self._words[n] for n in current]
        first = 0                                    # the first word that reads differently
        while (
            first < min(len(stored), len(entries)) and stored[first][0] == entries[first][0]
            and (stored[first][2], stored[first][4], stored[first][5]) == entries[first][2:]
        ):
            first += 1
        same = first                                 # ... and the words after it that are still the same words
        while same < min(len(stored), len(entries)) and stored[same][0] == entries[same][0]:
            same += 1
        for n in current[first:]:
            self._words[n] = self._words[n][:7] + (now,)   # valid until now: the earlier reading
        for k in range(first, len(entries)):
            key, at, part, boundary, negation = entries[k]
            if k < same:
                # The same word, heard when it was, with the same identity
                # (what a partial vouched for stays vouched): a new reading.
                self._words.append((key, stored[k][1], part, stored[k][3], boundary, negation, now, math.inf))
                continue
            self._words.append((key, at, part, self._added, boundary, negation, now, math.inf))
            self._added += 1
        start, edge = _open_start(written, words, origins, before)
        if edge is None:
            start, edge = len(written), end
        self._open = written[start:]
        self._open_before = edge
        self._open_keys = tuple(entry[0] for entry, n in zip(entries, index) if origins[n] >= start)
        self._tail = end
        self._tail_at = now
        self._reply = reply

    def as_of(self, entries=None, moment: float | None = None) -> tuple:
        """The words to judge against: the last ``window`` of ``entries``
        (default: all kept) heard by ``moment`` and in the version valid
        then (default: the current one), with all of the text the last of
        them belongs to."""
        chosen = self._valid(entries, moment)
        return tuple(chosen[self._window_start(chosen):])

    def held_at(self, entries=None, moment: float | None = None) -> tuple:
        """What sound captured at ``moment`` is judged against: ``as_of``,
        its first word moved back, within its sentence, over the words that
        give it its meaning. The matcher reads a word with those: without
        them "six" of "twenty six" reads as six, and "remove" after "do not"
        as the opposite instruction."""
        chosen = self._valid(entries, moment)
        return tuple(chosen[_meaning_start(chosen, self._window_start(chosen)):])

    def _valid(self, entries, moment: float | None) -> list:
        """``entries`` (default: all kept) heard by ``moment``, each in the
        version valid then (default: the current one)."""
        pool = self._words if entries is None else entries
        if moment is None:
            return [entry for entry in pool if len(entry) < 8 or entry[7] == math.inf]
        return [
            entry for entry in pool
            if entry[1] <= moment and (len(entry) < 8 or entry[6] <= moment < entry[7])
        ]

    def _window_start(self, chosen: list) -> int:
        """Where the last ``window`` of ``chosen`` begins, with all of the
        text the last of them belongs to."""
        begin = max(0, len(chosen) - self._window)
        if begin and len(chosen[-1]) > 7:
            # The text being said then is held from its first word: its sound
            # starts there, and a long one fills the window by itself.
            latest = chosen[-1][6]
            while begin and len(chosen[begin - 1]) > 7 and chosen[begin - 1][6] == latest:
                begin -= 1
        return begin

    def supported(self, start: float | None, times, kept=()) -> set:
        """The serials of the words sound captured at ``times`` could hold,
        the bot saying the words recorded from ``start``: at each capture,
        its window (``held_at`` then). The window moves only when a text is
        added, so one capture between two additions stands for all of
        them. A word recorded between two words held was said while the
        sound was captured: it is held too, so no word the bot said between
        them is ever missing from what is read (its words on either side
        were never said together). ``kept``: see ``_pool``."""
        pool = self._pool(start, kept=kept)
        changes = sorted({entry[6] for entry in pool if len(entry) > 7})
        serials: set = set()
        seen: set = set()
        for t in sorted(times):
            step = bisect.bisect_right(changes, t)
            if step in seen:
                continue
            seen.add(step)
            serials.update(entry[3] for entry in self.held_at(pool, t) if len(entry) > 3)
        if serials:
            low, high = min(serials), max(serials)
            serials.update(entry[3] for entry in pool if len(entry) > 3 and low < entry[3] < high)
        return serials

    def resolve(self, start: float | None, serials, moment: float, kept=()) -> tuple:
        """The words recorded from ``start`` with these serials, each in the
        version valid at ``moment`` (a word a later text completed is read
        completed, one it replaced is gone), in the order recorded. No
        window is taken again: each serial was held by a capture's own.
        ``kept``: see ``_pool``."""
        return tuple(
            entry for entry in self._pool(start, moment, kept)
            if len(entry) > 7 and entry[3] in serials and entry[6] <= moment < entry[7]
        )

    def reply_of(self, entry) -> Any:
        """The reply the text that recorded this version of a word belonged
        to, or None: unknown (unnamed, or its credit let go of, or another
        credited at that same moment let go of), or two texts of different
        replies recorded at that same moment."""
        if not isinstance(entry, tuple) or len(entry) < 8 or entry[6] <= self._let_go_at:
            return None
        replies = {reply for at, reply in self._credits if at == entry[6]}
        return next(iter(replies)) if len(replies) == 1 else None

    def completion_between(self, start: float | None, after: int, before: int, moment: float, kept=()) -> tuple | None:
        """How the words between ``after`` and ``before`` finish the sentence
        ``after`` ends: the serials, still said at ``moment``, to read with
        it, and whether they reach ``before`` with no sentence starting
        between; None when nothing finishes it so.

        A word between that is no longer said must have been read again by
        the time ``before`` was first recorded. ``after`` itself may have
        been read again ("+40" with the "mm" after it): then it ended by
        then, the first word between still said is its replacement (first
        recorded when it ended), and that one may keep the sentence start of
        the first of the words read again with it.
        ``after`` (as it was last said), every word read and ``before`` are
        words of one and the same known reply, all recorded from ``start``
        (the later view's floor)."""
        pool = self._pool(start, kept=kept)
        versions: dict = {}
        for entry in pool:
            if len(entry) > 7:
                versions.setdefault(entry[3], []).append(entry)
        if after not in versions or before not in versions:
            return None

        def said(serial: int):
            return next((entry for entry in versions.get(serial, ()) if entry[6] <= moment < entry[7]), None)

        born = min(entry[6] for entry in versions[before])
        upcoming = said(before)
        reply = self.reply_of(upcoming) if upcoming is not None else None
        if reply is None:
            return None
        end = said(after)
        opening = None                       # the sentence start a reading of ``after`` may keep
        if end is None:
            end = max(versions[after], key=lambda entry: entry[7])
            replaced_at = end[7]             # read again then: by the time ``before`` began
            if replaced_at > born:
                return None
            # The words read again with it, before it ("+40 per" read again
            # as "plus 40 percent"): the reading keeps the start of the
            # first of them, if that started a sentence.
            opening, serial = end, after - 1
            while serial in versions and said(serial) is None:
                earlier = max(versions[serial], key=lambda entry: entry[7])
                if earlier[7] != replaced_at or self.reply_of(earlier) != reply:
                    break
                opening, serial = earlier, serial - 1
        else:
            replaced_at = None
        if self.reply_of(end) != reply:
            return None
        held: set = set()
        for serial in range(after + 1, before):
            if serial not in versions:
                return None                  # a word between not known from ``start``
            entry = said(serial)
            if entry is None:
                if max(version[7] for version in versions[serial]) > born:
                    return None              # gone, but not read again by then
                continue
            if self.reply_of(entry) != reply:
                return None
            replacement = replaced_at is not None and not held
            if replacement and min(version[6] for version in versions[serial]) != replaced_at:
                return None                  # what "after" was read as is not what follows it
            if entry[4] == _HARD and not (replacement and opening is not None and opening[4] == _HARD):
                return ((held, False) if held else None)   # a sentence starts here: the earlier one ends before it
            held.add(serial)
        if replaced_at is not None and not held:
            return None                      # read again, and its reading is not between
        return (held, True) if held else None

    def replaced_between(self, start: float | None, after: int, before: int, kept=()) -> bool:
        """Whether every word recorded from ``start`` with a serial between
        ``after`` and ``before`` was read again by the time ``before`` was
        first recorded: no version of any of them is valid from then on.
        Only a text going on in the same sentence reads words again, and the
        words it reads them as come after them, so these were all read on
        into ``before`` and what follows it (once, or again and again).
        True with none between. ``kept``: see ``_pool``."""
        wanted = set(range(after + 1, before))
        if not wanted:
            return True
        pool = self._pool(start, kept=kept)
        born = min((entry[6] for entry in pool if len(entry) > 7 and entry[3] == before), default=None)
        ends: dict = {}
        for entry in pool:
            if len(entry) > 7 and entry[3] in wanted:
                ends[entry[3]] = max(ends.get(entry[3], -math.inf), entry[7])
        return born is not None and set(ends) == wanted and all(until <= born for until in ends.values())

    def _pool(self, start: float | None, end: float | None = None, kept=()) -> tuple:
        """``entries_between``, with the words of ``kept`` (what a speech's
        own snapshot held when it ended) the store has let go of since:
        words recorded later never push a closed speech's words out. The
        store lets go of its oldest first, so those come before the rest."""
        live = self.entries_between(start, end)
        if not kept:
            return live
        have = {(entry[3], entry[6]) for entry in self._words if len(entry) > 7}
        gone = tuple(
            entry for entry in kept
            if len(entry) > 7 and (entry[3], entry[6]) not in have
            and (start is None or entry[1] >= start) and (end is None or entry[1] <= end)
        )
        return gone + live

    @property
    def words(self) -> list[str]:
        return [entry[0] for entry in self.as_of()]

    @property
    def added(self) -> int:
        """Words recorded over the call (evidence for the call review)."""
        return self._added

    def distinct_since(self, moment: float) -> bool:
        """Whether every text recorded after ``moment`` belongs to a named
        reply none of whose text was recorded at or before it (a reply of
        its own, not one going on), and at least one text was."""
        after = [reply for at, reply in self._credits if at > moment]
        if not after or any(reply is None for reply in after):
            return False
        return not {reply for at, reply in self._credits if at <= moment}.intersection(after)

    def in_order(self, text: str, words) -> bool:
        """Whether every word of ``text`` is one of ``words`` (entries), in
        the order they were said: a word may repeat in place and words may
        be left out between. A number word is the same word only with the
        same value ("teen", three, is not "ten")."""
        heard = [(key, _number_part(raw, key)) for raw, key in (
            (raw, echo_word(raw)) for raw in _raw_words(text)) if key]
        said = [(entry[0], entry[2]) if not isinstance(entry, str) else (entry, None) for entry in words]
        at = 0
        for key, part in heard:
            while at < len(said) and not (key == said[at][0] and (
                part is None or said[at][1] is None or part[1] == said[at][1][1]
                or "digits" in (part[0], said[at][1][0])
            )):
                at += 1
            if at == len(said):
                return False
        return bool(heard)

    def merged(self, *views) -> tuple:
        """The entries of several views (``as_of`` results), each once, in
        the order said: by serial, then version. A word in one version is
        one entry however its validity changed since the view was taken,
        and one the store has let go of (a closed speech's own) is kept."""
        chosen: dict = {}
        for view in views:
            for entry in view:
                chosen.setdefault(_identity(entry), entry)
        entries = list(chosen.values())
        if all(isinstance(entry, tuple) and len(entry) > 7 for entry in entries):
            return tuple(sorted(entries, key=lambda entry: (entry[3], entry[6])))
        wanted = set(entries)
        return tuple(entry for entry in self._words if entry in wanted)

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
        if not words or not self.as_of():
            return 0.0
        spoken = set(self.words)
        return sum(1 for w in words if w in spoken) / len(words)

    def is_echo(self, text: str, words=None, *, numbers_as_spoken=False, whole=False) -> bool:
        """Whether ``text`` is the bot's own words and nothing else (see
        ``echo_match``)."""
        return self.echo_match(text, words, numbers_as_spoken=numbers_as_spoken, whole=whole) is not None

    def echo_match(self, text: str, words=None, *, numbers_as_spoken=False, whole=False) -> frozenset | None:
        """None when ``text`` is not the bot's own sentence; otherwise the
        numbers of the bot's sentence it vouches for.

        ``words`` is the reference to judge against: entries of
        ``entries_between``, or plain keys (default: everything kept). Every
        word of the transcript must be found, in order, inside one stretch of
        the reference no longer than the transcript plus a third. A word
        passed over is never one that carries the meaning: a word of a
        number, a sign, a negation ("do not stop" is not "do stop"), a word
        with a digit in it ("10%", "22mm"). The "and" inside a number carries
        nothing. Fewer than two words of the bot's are never called echo.

        ``whole``: the transcript is a final, all that was heard. It is then
        not the bot's sentence when it leaves out a negation right next to
        it in the same sentence, before it ("do not | end the call") or
        after it ("band karna | nahin"): that is the opposite instruction. A
        partial may still be growing toward the word after it.

        ``numbers_as_spoken``: which of the bot's spoken numbers a written
        number of the transcript may stand for — what an earlier
        ``echo_match`` of the same utterance returned (True: any; the
        default: none). It must be the whole number, with its sign, and the
        number must still be what it was when it was vouched for. Digits
        written in groups ("0 4 7 1 6") stand for it together.

        A transcript vouches for a number when it has all of its words, or
        ends inside it having had it from its first word on. Every place the
        whole transcript fits vouches for its own numbers.
        """
        return self._echo_match(text, [self.as_of() if words is None else words], numbers_as_spoken, whole)

    def echo_match_returns(self, text: str, returns, *, numbers_as_spoken=False, whole=False) -> frozenset | None:
        """``echo_match`` against several returns at once. ``returns`` are the
        views of the bot's words that each stretch of returned sound can
        hold, in the order the sound was captured. The transcript is the
        bot's own words when it is one of them, as for ``echo_match``, or
        pieces of returns in that order, each later piece further on in what
        the bot was given (no word read twice, none read back). Each piece
        holds at least two of the bot's words (a written number with its
        proof counts for its spoken words). At each join, the earlier piece
        reaches the end of its sentence, or the later one starts at the
        beginning of its own: a return is clipped at its edges, not in its
        middle. With ``whole``, no piece leaves out a negation, sign or unit
        right next to it."""
        return self._echo_match(text, list(returns), numbers_as_spoken, whole)

    def _echo_match(self, text: str, segments: list, numbers_as_spoken, whole) -> frozenset | None:
        heard = [(key, _number_part(raw, key)) for raw, key in (
            (raw, echo_word(raw)) for raw in _raw_words(text)) if key]
        if not heard:
            return None
        reference: list[tuple] = []
        seg_of: list[int] = []
        seg_start: list[int] = []
        seg_end: list[int] = []
        for words in segments:
            items = [
                (item, None, -1, 0, item in _NEGATION_KEYS) if isinstance(item, str) else (
                    item[0], item[2], item[3] if len(item) > 3 else -1,
                    int(item[4]) if len(item) > 4 else 0,
                    bool(item[5]) if len(item) > 5 else item[0] in _NEGATION_KEYS,
                )
                for item in words
            ]
            if not items:
                continue
            # Against all that was read so far, not just the last return: a
            # view that starts inside an earlier one shares those words too,
            # and the edges already drawn among them stay.
            shared = _shared_words(reference, items)
            if shared and items[shared:] and items[shared][3] == _HARD:
                # The words both hold are read once; what follows starts a
                # sentence of its own, so the edge of the return stays.
                items = items[shared:]
                seg_start.append(len(reference))
            elif shared:
                # A later view of the same text, taken after more of it was
                # given: the words both hold are read once, and the rest goes
                # on from them. An earlier view's end is no place to cut.
                items = items[shared:]
                if not items:
                    continue
                seg_end.pop()
            elif (
                reference and reference[-1][2] >= 0 and items[0][2] == reference[-1][2] + 1
                and items[0][3] != _HARD
            ):
                # This return goes on in the sentence right where the last
                # one ended in what the bot said: one text, read on as said.
                seg_end.pop()
            else:
                if reference:
                    # Words of the bot's lie between the two returns: nothing
                    # reads on from one into the other.
                    items[0] = items[0][:3] + (_HARD,) + items[0][4:]
                seg_start.append(len(reference))
            for item in items:
                reference.append(item)
                seg_of.append(len(seg_start) - 1)
            seg_end.append(len(reference))
        count, size = len(heard), len(reference)
        if not size:
            return None
        run_at, connector = _number_runs(reference)
        def amount(k: int) -> bool:
            return 0 <= k < size and (run_at[k] is not None or any(ch.isdigit() for ch in reference[k][0]))

        skippable = [
            run_at[k] is None and reference[k][1] != _SIGN and not reference[k][4]
            and not any(ch.isdigit() for ch in reference[k][0])
            and not (reference[k][0] in _UNIT_KEYS and (amount(k - 1) or amount(k + 1)))
            for k in range(size)
        ]
        allowed = numbers_as_spoken
        spare = count // ECHO_STRETCH_EXTRA

        def same_word(i: int, at: int) -> bool:
            (key, part), (ref_key, ref_part) = heard[i], reference[at][:2]
            if key != ref_key:
                return False
            # "teen" (three) and "ten" share a key and are not one number.
            return part is None or ref_part is None or part[1] == ref_part[1] or "digits" in (part[0], ref_part[0])

        def same_sign(i: int, at: int) -> bool:
            """A sign word in any language is the same word ("minus", the
            Hindi one): the written "-17" brings the English one."""
            return heard[i][1] == _SIGN and reference[at][1] == _SIGN

        def spoken_run(at: int):
            """The run at ``at`` a written number may stand for, or None."""
            run = run_at[at]
            if not allowed or run is None or run.value is None:
                return None
            if allowed is not True and run.proof not in allowed:
                return None
            if all(reference[k][1] is None or reference[k][1][0] == "digits" for k in range(run.first, run.end)):
                return None              # the bot's text had digits there: literal only
            return run

        def written_for(i: int, at: int):
            """The run a written number of the transcript stands for here,
            and how many of the transcript's words it takes."""
            key = heard[i][0]
            run = spoken_run(at)
            if run is None or not _WRITTEN.fullmatch(key):
                return None
            if run.sign is not None:
                # "-17" for "minus seventeen"; or "17" right after a heard "minus".
                if at == run.sign and key == run.value:
                    return run, 1
                if at == run.first and i and key == run.value[1:]:
                    return run, 1
                return None
            if at != run.first:
                return None
            if key == run.value:
                return run, 1
            joined = key
            for n in range(i + 1, count):        # "0 4 7 1 6" for "zero, four, seven, one, six"
                if not heard[n][0].isdigit() or len(joined) >= len(run.value):
                    break
                joined += heard[n][0]
                if joined == run.value:
                    return run, n + 1 - i
            return None

        found_ways: dict = {}
        onward_ways: dict = {}
        work = [0, 0, False]             # states evaluated, places weighed, places over their bound

        def spent() -> bool:
            """Whether no further state may be evaluated (counting the one
            about to be): what was found stands, and is still read on."""
            work[0] += 1
            return work[0] > _MATCH_WORK or work[2]

        def weighed(places: int) -> bool:
            """Count ``places`` weighed. Once over their bound, nothing more
            is weighed, not even what was found before: it stands as it is."""
            work[1] += places
            work[2] = work[2] or work[1] > _MATCH_PLACES
            return work[2]

        def coalesced(ways: list, seg: int, going_on: bool) -> tuple:
            """One way per outcome. Inside a piece every number word, sign,
            negation and unit beside an amount is matched (only a connector
            or a skippable word is passed over), so where the pieces begin
            and end is all the whole-text guards and the proof read: ways
            that put them in the same places are one, and keeping just one
            of them leaves room under the cap for readings that differ.
            ``going_on``: the first piece began before these ways, so only
            its end tells them apart. A final stands on no way that leaves
            out a negation, sign or unit beside one of the pieces it decides
            (``stands``): those go here, wherever they are found, and never
            take the place of one that stands."""
            seen, kept = set(), []
            for way in ways:
                if weighed(len(way) or 1):
                    break                # bounded work: what is weighed by now stands
                groups: list = []
                for a, b in way:
                    if groups and groups[-1][0] == seg_of[a]:
                        groups[-1][2] = b
                    else:
                        groups.append([seg_of[a], a, b])
                if groups and going_on and groups[0][0] == seg:
                    groups[0][1] = None
                key = tuple(tuple(group) for group in groups)
                if key in seen:
                    continue
                seen.add(key)            # the guards judge the places alone
                if not whole or stands(way, seg, going_on):
                    kept.append(way)
            if len(kept) <= _MATCH_WAYS:
                return tuple(kept)
            # Over the cap: first a way for each amount it enters that no way
            # kept before enters (each one at least once, never every
            # combination of them: that grows past any bound), then the rest
            # in order.
            covered, first, rest = set(), [], []
            for way in kept:
                gives = {run_at[a].proof for a, _ in way if run_at[a] is not None and run_at[a].first == a}
                if gives <= covered:
                    rest.append(way)
                else:
                    first.append(way)
                    covered |= gives
            return tuple(first + rest[:max(0, _MATCH_WAYS - len(first))])

        def stands(way: tuple, seg: int, going_on: bool) -> bool:
            """Whether no piece the way decides leaves out a negation, sign or
            unit beside it: all of each piece, but only the end of one that
            began before it (its start is the caller's)."""
            pieces: list = []
            for a, b in way:
                if pieces and pieces[-1][0] == seg_of[a]:
                    pieces[-1][2] = b - 1
                else:
                    pieces.append([seg_of[a], a, b - 1])
            for n, (piece_seg, a, last) in enumerate(pieces):
                if n == 0 and going_on and piece_seg == seg:
                    if spoils_end(last):
                        return False
                elif governed(a, last) or cut_off(a, last):
                    return False
            return True

        def spoils_end(last: int) -> bool:
            """The end-side half of ``governed`` and ``cut_off``."""
            after = last + 1
            if after < size and reference[after][3] == 0 and reference[after][0] in _UNIT_KEYS and amount(last):
                return True
            for k in range(last + 1, min(size, last + 3)):
                if reference[k][3] != 0:
                    break
                if reference[k][4] and reference[k][0] in _POSTPOSED_KEYS:
                    return True
            return False

        def follows(i: int, at: int, left: int, got: int, seg: int, first: int = 0) -> tuple:
            """The ways (a bounded few) the transcript from word ``i`` on
            reads in return ``seg`` from place ``at``: the places matched.
            ``got``: the bot's words this piece has matched so far, up to
            two. ``first``: the transcript word this piece began at, whose
            share of words passed over (``left``) is its own."""
            if work[2]:
                return ()                # bounded work: what is found by now stands
            key = (i, at, left, got, seg, first)
            if key in found_ways:
                return found_ways[key]
            if spent():
                return ()
            ways: list = []
            if i == count:
                if got >= ECHO_TEXT_MIN_WORDS:
                    ways.append(())
            elif at < seg_end[seg]:
                if same_word(i, at) or same_sign(i, at):
                    ways.extend(
                        ((at, at + 1),) + rest for rest in onward(i + 1, at + 1, left, min(got + 1, 2), seg, first)
                    )
                hit = written_for(i, at)
                if hit is not None:
                    run, taken = hit
                    ways.extend(
                        ((at, run.end),) + rest
                        for rest in onward(i + taken, run.end, left, min(got + run.end - at, 2), seg, first)
                    )
                if got and connector[at]:
                    ways.extend(follows(i, at + 1, left, got, seg, first))
                elif got and left and skippable[at]:
                    ways.extend(follows(i, at + 1, left - 1, got, seg, first))
            found_ways[key] = coalesced(ways, seg, got > 0)
            return found_ways[key]

        def onward(i: int, at: int, left: int, got: int, seg: int, first: int) -> tuple:
            """After a match: read on in this return or, with two of its
            words matched and no more passed over than its own words allow,
            go on in a later one with an allowance of its own."""
            if work[2]:
                return ()
            key = (i, at, left, got, seg, first)
            if key in onward_ways:
                return onward_ways[key]
            if spent():
                return ()
            ways = list(follows(i, at, left, got, seg, first))
            passed = (count - first) // ECHO_STRETCH_EXTRA - left
            if got >= ECHO_TEXT_MIN_WORDS and i < count and passed <= (i - first) // ECHO_STRETCH_EXTRA:
                ends = at == seg_end[seg] or reference[at][3] == _HARD
                last = reference[at - 1][2]
                for later in range(seg + 1, len(seg_start)):
                    places = range(seg_start[later], seg_end[later])
                    # Where a sentence (or the return) begins, then the middle
                    # of one (when this piece ends its own), wherever the next
                    # word of the transcript is the bot's word there: a piece
                    # begins with a word it matches, never with one passed
                    # over. The budgets bound the rest.
                    starts = [b for b in places if b == seg_start[later] or reference[b][3] == _HARD]
                    inside = [b for b in places if ends and not (b == seg_start[later] or reference[b][3] == _HARD)]
                    for b in (*starts, *inside):
                        if last >= 0 and 0 <= reference[b][2] <= last:
                            continue         # not further on in what the bot was given
                        if not (same_word(i, b) or same_sign(i, b) or written_for(i, b) is not None):
                            continue         # nothing of the transcript's next word there
                        ways.extend(follows(i, b, (count - i) // ECHO_STRETCH_EXTRA, 0, later, i))
            onward_ways[key] = coalesced(ways, seg, True)
            return onward_ways[key]

        def cut_off(first: int, last: int) -> bool:
            """The stretch leaves out part of an amount at its edge: the sign
            right before its number, or the unit right after it."""
            run = run_at[first]
            if run is not None and run.sign is not None and first == run.first:
                return True
            if (
                first > 0 and reference[first - 1][1] == _SIGN and reference[first][3] == 0
                and any(ch.isdigit() for ch in reference[first][0])
            ):
                return True              # "-4.5": the sign before a written amount
            after = last + 1
            return (
                after < size and reference[after][3] == 0 and reference[after][0] in _UNIT_KEYS and amount(last)
            )

        def governed(first: int, last: int) -> bool:
            """A negation that governs the stretch, in the same sentence with
            nothing but a word between: before it ("do not ever | cancel"),
            or after it for a negation that may follow ("kholna bilkul mana")."""
            for k in range(first - 1, max(-1, first - 3), -1):
                if reference[k + 1][3] != 0:
                    break
                if reference[k][4]:
                    return True
            for k in range(last + 1, min(size, last + 3)):
                if reference[k][3] != 0:
                    break
                if reference[k][4] and reference[k][0] in _POSTPOSED_KEYS:
                    return True
            return False

        found: set | None = None
        for start in range(size):
            if count == 1 and written_for(0, start) is None:
                continue                 # one plain word is never called echo
            for path in follows(0, start, spare, 0, seg_of[start]):
                if sum(b - a for a, b in path) < ECHO_TEXT_MIN_WORDS:
                    continue
                pieces: list[list] = []
                for place in path:
                    if pieces and seg_of[pieces[-1][-1][0]] == seg_of[place[0]]:
                        pieces[-1].append(place)
                    else:
                        pieces.append([place])
                if whole and any(
                    governed(piece[0][0], piece[-1][1] - 1) or cut_off(piece[0][0], piece[-1][1] - 1)
                    for piece in pieces
                ):
                    continue
                matched = {k for a, b in path for k in range(a, b)}
                last = path[-1][1] - 1
                vouched = set()
                for run in {run_at[k] for k in matched if run_at[k] is not None}:
                    if run.value is None or run.first not in matched:
                        continue             # the sign alone says nothing of the number
                    if run.joined and last < run.end - 1 and run_at[last] is run:
                        continue             # read with pauses: only the whole of it is evidence
                    upto = run.end if last >= run.end - 1 or run_at[last] is not run else last + 1
                    if all(k in matched or reference[k][1] is None for k in range(run.first, upto)) and (
                        run.sign is None or run.sign in matched
                    ):
                        vouched.add(run.proof)
                # Every place the whole transcript fits vouches for its own
                # numbers: the same spoken value twice is proved where it was
                # matched, each time, not only at the first.
                found = vouched if found is None else found | vouched
        return None if found is None else frozenset(found)

    def clear(self) -> None:
        self._words.clear()
        self._tail = _HARD
        self._reply = None
        self._open = []
        self._open_before = _HARD
        self._open_keys = ()


__all__ = [
    "DEFAULT_WINDOW_WORDS", "ECHO_STRETCH_EXTRA", "ECHO_TEXT_MIN_WORDS",
    "SpokenTextReference", "echo_word", "echo_words", "normalize_word", "normalize_words", "transliterate",
]
