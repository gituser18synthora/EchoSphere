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
from functools import lru_cache

from shared.orchestration import visit_datetime
from shared.orchestration.spoken_numbers import normalize_script_digits, verbalized_digits
from shared.orchestration.identifier_confirmation import identifier_sequence
from shared.orchestration.deterministic_answers import yes_no_polarity
from shared.orchestration.router import classify_user_signal, detect_do_not_call, detect_hangup
from shared.orchestration import lang as _lang
from shared.orchestration.lang.scripts import (
    ENGLISH_ANSWER_ALIASES, HINDI_ANSWER_SOUNDS, NAME_ENDINGS, NAME_VARIANTS,
    PROHIBITIVE_ENDINGS, STOP_WORDS, call_script, devanagari, word_stems,
)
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


def _words(text):
    normalized = unicodedata.normalize("NFC", text.casefold())
    return "".join(c if unicodedata.category(c)[0] in "LM" else " " for c in normalized).split()


@lru_cache(maxsize=1)
def _numerals():
    values = {}
    for code in ("te", "kn", "ml", "ta", "gu"):
        calendar = _lang.get(code).calendar
        for n, word in enumerate(calendar.numbers.split(), 1):
            values[unicodedata.normalize("NFC", word)] = n
        for word, n in calendar.number_variants:
            values[unicodedata.normalize("NFC", word)] = n
    return values


def _facts(text, today):
    words = _words(text)
    # Keep the relative order of spoken and written quantities too.
    spoken = tuple((i, _numerals()[w]) for i, part in enumerate(re.split(r"\d+", text))
                   for w in _words(part) if w in _numerals())
    stops = tuple(i for i, w in enumerate(words)
                  if w in STOP_WORDS or w.endswith(PROHIBITIVE_ENDINGS))
    # Attach spaced signs and units without joining adjacent dictated digits.
    text = re.sub(r"([+−-])\s+(?=\d)", r"\1", text.replace("−", "-"))
    text = re.sub(r"(?<=\d)\s+(?=[%‰])", "", text)
    text = re.sub(r"(?<=\d)\s*([.,:/])\s*(?=\d)", r"\1", text)
    # Preserve order, signs, separators, leading zeros and alphanumeric codes.
    numbers = re.findall(r"[+−-]?\d+(?:[.,:/-]\d+)*[%‰]?", text)
    codes = re.findall(r"[A-Za-z0-9_-]*\d[A-Za-z0-9_-]*", text)
    day = visit_datetime.extract_day(text, today)
    clock = visit_datetime.extract_time(text)
    return (spoken, stops, numbers, codes, re.findall(r"\d+", verbalized_digits(text)), identifier_sequence(text),
            visit_datetime.parse_day(text, today),
            visit_datetime.parse_time(text),
            visit_datetime.parse_day(day, today) if day else None,
            visit_datetime.parse_time(clock) if clock else None,
            detect_hangup(text), detect_do_not_call(text))


_ANSWER_END = re.compile(r"[\s.!\u0964\u0965]+$")


def _answer_kinds(text, today):
    """Only independently readable values qualify for cross-script recovery."""
    if yes_no_polarity(text, with_thanks=True):
        return ("yes_no",)
    if visit_datetime.parse_day(text, today).value:
        return ("date",)
    if re.fullmatch(r"\d+", verbalized_digits(text)) or text in _numerals():
        return ("number", "time")
    if visit_datetime.parse_time(text).candidates:
        # A visit date ask can also capture its accompanying hour.
        return ("date", "time")
    return ()


def same_sounds(heard: str, reread: str, *, english=False, capture=None,
                current="", detected="", ask=None) -> bool:
    """Veto conflicting evidence before considering acoustic similarity."""
    heard, reread = normalize_script_digits(heard), normalize_script_digits(reread)
    today = visit_datetime.now_in(visit_datetime.DEFAULT_TIMEZONE).date()
    if current and not english and not capture:
        # A declarative ending ("నహీ.", "హా జీ!", "नहीं।") is no part of the
        # answer: both readings are projected and compared without it. A
        # question mark is not removed.
        bare_heard, bare_reread = _ANSWER_END.sub("", heard), _ANSWER_END.sub("", reread)
        projected = call_script(bare_heard, current.lower().split("-")[0], detected.lower().split("-")[0])
        if projected:
            kinds = _answer_kinds(projected, today)
            if kinds:
                # The workflow still owns resolution when no ask is attached.
                if projected != bare_reread or (ask is not None and ask.get("kind") not in kinds):
                    return False
                original = yes_no_polarity(heard, with_thanks=True)
                if original and original != yes_no_polarity(projected, with_thanks=True):
                    return False
                numbers = re.findall(r"\d+", verbalized_digits(heard))
                if numbers and numbers != re.findall(r"\d+", verbalized_digits(projected)):
                    return False
                return (detect_hangup(heard) == detect_hangup(projected)
                        and detect_do_not_call(heard) == detect_do_not_call(projected))
    if _facts(heard, today) != _facts(reread, today):
        return False
    if capture and capture.candidate(heard) != capture.candidate(reread):
        return False
    polarity = yes_no_polarity(heard, with_thanks=True)
    signal = classify_user_signal(heard)
    negatives = _lang.union("negation_words") | _lang.union("negative_number_words")

    def negations(text):
        return [i for i, word in enumerate(_words(text)) if word in negatives]

    other = yes_no_polarity(reread, with_thanks=True)
    other_signal = classify_user_signal(reread)
    if english and polarity and polarity == other:
        expected = "affirm" if polarity == "yes" else "refusal"
        def pronunciation(value):
            return [HINDI_ANSWER_SOUNDS.get(w, w) for w in _words(value)]

        if (signal in (None, expected) and other_signal in (None, expected)
                and pronunciation(heard) == pronunciation(reread)):
            return True
    # English lookalikes can be unclassified fragments of a local answer.
    if english and not polarity and not signal and not negations(heard):
        if other or other_signal in ("affirm", "refusal"):
            return (" ".join(_words(heard)), " ".join(_words(reread))) in ENGLISH_ANSWER_ALIASES
        if negations(reread):
            return False
        return other_signal is None
    if (polarity != other
            or signal != other_signal
            or negations(heard) != negations(reread)):
        return False
    first, second = skeleton(heard), skeleton(reread)
    if min(len(first), len(second)) < 3:
        # Require the vowels and voicing too for very short words.
        full = transliterate(devanagari(heard)).casefold()
        return bool(first and first == second and _VOWELS.search(full)
                    and full == transliterate(devanagari(reread)).casefold())
    if min(len(first), len(second)) / max(len(first), len(second)) < _LENGTH_RATIO:
        return False
    return difflib.SequenceMatcher(None, first, second).ratio() >= SAME_SOUNDS


@lru_cache(maxsize=1)
def _names():
    forms = set()
    for name in (*_lang.union("language_names"), *NAME_VARIANTS):
        for word in _words(name):
            forms.add(word)
            for stem in word_stems(word):
                forms.update(unicodedata.normalize("NFC", stem + ending) for ending in NAME_ENDINGS)
    return forms


def names_a_language(text: str) -> bool:
    return not _names().isdisjoint(_words(text or ""))
