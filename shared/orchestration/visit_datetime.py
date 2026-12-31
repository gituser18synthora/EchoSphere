"""Future-date/time validation for ask nodes (node config ``validation``).

A workflow that captures an appointment day and time as SPOKEN TEXT (regex
captures such as "कल", "10 October", "शाम 5 बजे") has no idea whether that
moment is still ahead. This module turns those texts into a calendar check
against the current time in a configured timezone, so a flow can refuse a
past or impossible value and ask again — without inventing anything: an
expression it cannot parse is accepted as spoken.

Node config (opt-in, nothing happens without it)::

    "validation": {
        "type": "future_datetime",
        "timezone": "Asia/Kolkata",
        "dayVariables": ["visit_day"],          # first = the value checked;
        "timeVariables": ["visit_time"],        # all cleared on rejection
        "replyByLanguage": {                    # optional overrides
            "day_past": {"hi": "...", "en": "..."}, "day_invalid": {...},
            "time_past": {...}, "time_ambiguous": {...}, "time_invalid": {...}
        },
        "normalizedDayVariable": "visit_date_iso",    # optional: where the
        "normalizedTimeVariable": "visit_time_24h"    # resolved values go
    }

Normalized companions (opt-in): every accepted answer also writes the day
the parser resolved — against the clock at THAT utterance, in the configured
zone, so "kal" said after midnight is the right calendar day — as
``YYYY-MM-DD``, and the time as ``HH:MM`` (24-hour) for an exact time or the
period name (``morning`` | ``afternoon`` | ``evening`` | ``night``) for a
window, '' when no time was given. The spoken slots are untouched (readbacks
keep the caller's words); a rejection clears both companions.

Rules (``now`` in the configured zone):

* day: today/aaj/आज, kal/कल/tomorrow (= tomorrow — the scheduling reading
  of the ambiguous Hindi word), parso/परसों (= day after tomorrow), weekday
  names (next occurrence, never today), ``DD tarikh`` (this month, else next),
  ``DD Month`` / ``Month DD`` (en/hi months; a date more than ~6 months back
  is read as next year), ``DD/MM[/YYYY]``, ``YYYY-MM-DD``. A date that does
  not exist → ``day_invalid``; one before today → ``day_past``.
* more ways a caller says a day (words in ``lang/visit_words.py``): English
  written in Devanagari ("नेक्स्ट मंडे", "टुमॉरो", "फर्स्ट जनवरी"), other
  Hindi names (इतवार, वीरवार, तरसों, "मंगल को"), number words with a month
  ("पाँच जनवरी", "मार्च की 5 तारीख"), a count ("दो दिन बाद", "after a week"
  = today plus the count), and a weekday of a named week ("अगले हफ्ते
  शुक्रवार" = that week's Friday, Monday to Sunday). "पिछले सोमवार" /
  "last Monday" is ``day_past``. A day that is only a limit or an exclusion
  ("सोमवार के बाद", "before the 5th", "रविवार को छोड़कर") is not the visit
  day: ``day_unclear``, asked again.
* Telugu, Kannada, Malayalam, Tamil and Gujarati (words in their language
  files and ``visit_calendar.py``) read the same kinds: English written in
  the script of the call ("నెక్స్ట్ మండే", "மண்டேக்கு", "સેવન એએમ"), a count
  ("రెండు రోజుల తర్వాత"), a weekday of a named week ("அடுத்த வாரம்
  வெள்ளிக்கிழமை"), next month's day ("വരുന്ന മാസം 5-ാം തീയതി") and a weekday
  that is over ("ಕಳೆದ ಸೋಮವಾರ" is ``day_past``). An English day or time beside
  a word of the language that refuses or limits it ("Monday వద్దు", "మండే
  తర్వాత") is asked again.
* time (only checked when the day is TODAY): hour with am/pm or a period
  word (subah/सुबह, dopahar/दोपहर, sham/शाम, raat/रात, morning …), 24-hour
  values, or a period alone; English written in Devanagari is read the same
  way ("सेवन एएम", "इवनिंग 5 बजे", "फोर पीएम"). Not after now → ``time_past``; a bare hour that
  is past as AM but ahead as PM → ``time_ambiguous``; impossible → ``time_invalid``.
* anything else (a future day, an unparseable phrase, no time) → ok.
* a time said without any day (a free-text ask such as "when should we call
  you back?" answered "शाम 5 बजे call करना"): read on its own — an exact time
  or a window is accepted and normalized next to an empty day; a bare hour
  is ``time_ambiguous`` and an unreadable time ``time_unclear`` exactly as
  with a day. It cannot be checked against the clock without a day.
"""

from __future__ import annotations

import calendar
import re
import unicodedata
from functools import lru_cache
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from shared.orchestration import lang as _lang
from shared.orchestration import visit_calendar as _local
from shared.orchestration.lang import scripts as _scripts
from shared.orchestration.lang import visit_words as _more
from shared.orchestration.lang.calendar_words import YEAR_NOUN_WORDS
from shared.orchestration.time_context import resolve_zone

DEFAULT_TIMEZONE = "Asia/Kolkata"
VALIDATION_TYPE = "future_datetime"

_DEV_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
# Devanagari letters and marks — the danda (। ॥) is punctuation, so a word
# before it ("परसों।", "बजे।", as Sarvam ends sentences) still ends there.
_DEV = "\u0900-\u0963\u0966-\u097f"


def now_in(timezone_name: str | None) -> datetime:
    """The current time in the zone (module-level so tests can patch it)."""
    return datetime.now(resolve_zone(timezone_name or DEFAULT_TIMEZONE))


_NUKTA = "\u093c"


def fold_text(text) -> str:
    """Drop the Devanagari nukta (ख़ → ख, combining or precomposed): STT
    writes it inconsistently ("तारीख़", "साढ़े") and no vocabulary word
    depends on it."""
    decomposed = unicodedata.normalize("NFD", str(text or ""))
    return unicodedata.normalize("NFC", "".join(ch for ch in decomposed if ch != _NUKTA))


def _ascii_digits(text: str) -> str:
    """Decimal digits of every script as 0-9 (a recognizer may write them)."""
    return "".join(str(unicodedata.decimal(ch)) if not ch.isascii() and ch.isdecimal() else ch for ch in text)


def _norm(text) -> str:
    return " ".join(fold_text(text).translate(_DEV_DIGITS).lower().split())


def _boundary(word: str) -> str:
    """One vocabulary word as a guarded regex alternative."""
    esc = re.escape(word).replace(r"\ ", r"\s+")
    if _scripts.suffixing(word):
        return _local.LEFT + esc + _local.RIGHT
    if re.search(r"[\u0900-\u097f]", word):
        return rf"(?<![{_DEV}]){esc}(?![{_DEV}])"
    return rf"\b{esc}\b"


# What follows a day number: "22nd", or a pack's ordinal ending.
_EN_ORD_SUFFIX = "(?:st|nd|rd|th)"
_ORD_SUFFIX = "(?:" + "|".join(
    ["st", "nd", "rd", "th"] + sorted({re.escape(s) for s in _lang.union("ordinal_suffixes")}, key=len, reverse=True)
) + ")"


# ── vocab ────────────────────────────────────────────────────────────────────

_RELATIVE = {
    0: ("today", "aaj", "ajj", "आज"),
    1: ("tomorrow", "kal", "कल"),
    2: ("day after tomorrow", "parso", "parson", "parsoon", "परसों"),
}
_WEEKDAYS = {
    0: ("monday", "somvar", "somwar", "सोमवार"),
    1: ("tuesday", "mangalvar", "mangalwar", "मंगलवार"),
    2: ("wednesday", "budhvar", "budhwar", "बुधवार"),
    3: ("thursday", "guruvar", "guruwar", "brihaspativar", "गुरुवार", "बृहस्पतिवार"),
    4: ("friday", "shukravar", "shukrawar", "शुक्रवार"),
    5: ("saturday", "shanivar", "shaniwar", "शनिवार"),
    6: ("sunday", "ravivar", "raviwar", "रविवार"),
}

for _n, _extra in _more.RELATIVE.items():
    _RELATIVE[_n] = _RELATIVE.get(_n, ()) + tuple(w for w in _extra if w not in _RELATIVE.get(_n, ()))
for _n, _extra in _more.WEEKDAYS.items():
    _WEEKDAYS[_n] += _extra

_MONTHS = {
    1: ("january", "jan", "जनवरी"), 2: ("february", "feb", "फरवरी", "फ़रवरी"),
    3: ("march", "mar", "मार्च"), 4: ("april", "apr", "अप्रैल"), 5: ("may", "मई"),
    6: ("june", "jun", "जून"), 7: ("july", "jul", "जुलाई"), 8: ("august", "aug", "अगस्त"),
    9: ("september", "sept", "sep", "सितंबर", "सितम्बर"),
    10: ("october", "oct", "अक्टूबर", "अक्तूबर"), 11: ("november", "nov", "नवंबर", "नवम्बर"),
    12: ("december", "dec", "दिसंबर", "दिसम्बर"),
}

_PERIODS = {
    "morning": ("morning", "subah", "subha", "सुबह"),
    "afternoon": ("afternoon", "dopahar", "dopehar", "दोपहर", "noon"),
    "evening": ("evening", "sham", "shaam", "शाम"),
    "night": ("night", "raat", "रात"),
}
# Minute of day at which each period is over (for a period given alone).
_PERIOD_ENDS = {"morning": 12 * 60, "afternoon": 17 * 60, "evening": 21 * 60, "night": 24 * 60,
                "a": 12 * 60, "p": 24 * 60}  # a/p = a bare "AM"/"PM" answer


@lru_cache(maxsize=256)
def _word(words: tuple[str, ...]) -> re.Pattern:
    # Latin words need \b; Devanagari has no \w boundary, so guard with a
    # "not a Devanagari letter" look-around instead; a word of a script whose
    # words take endings also has a full-token guard (``_boundary``).
    return re.compile("|".join(_boundary(w) for w in sorted(words, key=len, reverse=True)), re.I)


_RELATIVE_RE = {n: _word(w) for n, w in _RELATIVE.items()}
_WEEKDAY_RE = {n: _word(w) for n, w in _WEEKDAYS.items()}
_MONTH_WORDS = {w: m for m, words in _MONTHS.items() for w in words}
_LEGACY_MONTH = _word(tuple(_MONTH_WORDS))
_MONTH_ALT = "|".join(
    re.escape(w)
    for w in sorted(_MONTH_WORDS, key=len, reverse=True)
)
_DAY_MONTH_RE = re.compile(
    rf"(?<![\d])(\d{{1,2}}){_EN_ORD_SUFFIX}?\s*(?:of\s+)?({_MONTH_ALT})(?![a-z{_DEV}])"
    rf"(?:,?\s*(\d{{4}}))?", re.I)
_MONTH_DAY_RE = re.compile(
    rf"(?<![a-z{_DEV}])({_MONTH_ALT})\s+(\d{{1,2}}){_EN_ORD_SUFFIX}?(?!\d)(?:,?\s*(\d{{4}}))?", re.I)
DAY_WORDS_ROMAN = {
    "ek": 1, "do": 2, "teen": 3, "tin": 3, "char": 4, "chaar": 4, "paanch": 5, "panch": 5,
    "chhe": 6, "che": 6, "saat": 7, "sat": 7, "aath": 8, "ath": 8, "nau": 9, "das": 10, "dus": 10,
    "gyarah": 11, "gyara": 11, "barah": 12, "bara": 12, "terah": 13, "tera": 13, "chaudah": 14,
    "chauda": 14, "pandrah": 15, "pandra": 15, "solah": 16, "sola": 16, "satrah": 17, "satra": 17,
    "atharah": 18, "athara": 18, "unnis": 19, "unees": 19, "bees": 20, "bis": 20, "ikkis": 21,
    "ikkees": 21, "bais": 22, "baees": 22, "teis": 23, "tees": 30, "chaubis": 24, "chobis": 24,
    "pachees": 25, "pachchis": 25, "pachis": 25, "chhabbis": 26, "chabbis": 26, "sattais": 27,
    "satais": 27, "atthais": 28, "athais": 28, "untis": 29, "untees": 29, "ikattis": 31, "ektis": 31,
}
# Devanagari day-of-month words (Sarvam writes numbers as words: "चौबीस
# तारीख", live call cv_5e67e44a2ffd) with the common spellings.
DAY_WORDS_HI = {
    "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पाँच": 5, "पांच": 5, "पाच": 5, "छह": 6, "छः": 6, "छे": 6,
    "सात": 7, "आठ": 8, "नौ": 9, "दस": 10, "ग्यारह": 11, "ग्यारा": 11, "बारह": 12, "बारा": 12,
    "तेरह": 13, "तेरा": 13, "चौदह": 14, "चौदा": 14, "पंद्रह": 15, "पन्द्रह": 15, "पंद्रा": 15,
    "सोलह": 16, "सोला": 16, "सत्रह": 17, "सत्रा": 17, "अठारह": 18, "अठारा": 18, "उन्नीस": 19, "उनीस": 19,
    "बीस": 20, "इक्कीस": 21, "इकीस": 21, "बाईस": 22, "बाइस": 22, "तेईस": 23, "तेइस": 23,
    "चौबीस": 24, "चौवीस": 24, "चोबीस": 24, "पच्चीस": 25, "पचीस": 25, "छब्बीस": 26, "छबीस": 26,
    "सत्ताईस": 27, "सताईस": 27, "अट्ठाईस": 28, "अठाईस": 28, "उनतीस": 29, "उन्तीस": 29,
    "तीस": 30, "इकतीस": 31, "इक्तीस": 31, "एकतीस": 31,
}
# English ordinal words ("the twenty fourth"); "24th" is read from digits.
ORDINAL_WORDS_EN = {
    "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7,
    "eighth": 8, "ninth": 9, "tenth": 10, "eleventh": 11, "twelfth": 12, "thirteenth": 13,
    "fourteenth": 14, "fifteenth": 15, "sixteenth": 16, "seventeenth": 17, "eighteenth": 18,
    "nineteenth": 19, "twentieth": 20, "twenty first": 21, "twenty second": 22, "twenty third": 23,
    "twenty fourth": 24, "twenty fifth": 25, "twenty sixth": 26, "twenty seventh": 27,
    "twenty eighth": 28, "twenty ninth": 29, "thirtieth": 30, "thirty first": 31,
}
# English cardinals ("five January", "twenty five tarikh").
_EN_UNITS = "one two three four five six seven eight nine".split()
DAY_WORDS_EN = {
    **{w: n for n, w in enumerate(_EN_UNITS, 1)},
    **{w: n for n, w in enumerate(
        "ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split(), 10)},
    **{f"twenty {w}": 20 + n for n, w in enumerate(_EN_UNITS, 1)},
    "thirty": 30, "thirty one": 31,
}
# "पहली", "दूसरी", and every number word with the ordinal ending ("सातवीं").
ORDINAL_WORDS_LOCAL = {
    **_more.ORDINALS,
    **{w + e: n for w, n in DAY_WORDS_HI.items() if n > 6 for e in _more.ORDINAL_ENDINGS},
}
DAY_WORDS = {**DAY_WORDS_ROMAN, **DAY_WORDS_HI, **ORDINAL_WORDS_EN, **DAY_WORDS_EN, **ORDINAL_WORDS_LOCAL}
# "तारीख" as STT writes it: long/short i, ख/क, a transliterated Odia "तारिख".
_LEGACY_TARIKH = r"(?:tarikh|taarikh|tareekh|tareek|tarik|tarike|तार[ीि][खक]|तरीख)"
_TARIKH = _LEGACY_TARIKH[:-1] + "".join(
    "|" + _boundary(word) for word in sorted(_lang.union("date_words"), key=len, reverse=True)
) + ")"
_MONTH_NEXT_WORDS = ("अगले", "अगला", "आने वाले", "next", "agle", "agla", "aane wale", "coming")
_MONTH_THIS_WORDS = ("इस", "इसी", "this", "is", "isi", "same")
_MONTH_NOUN_WORDS = ("महीने", "महीना", "महिने", "month", "mahine", "mahina", "mahiney")
_OF_WORDS = r"(?:\s+(?:की|के|का|ki|ke|ka|in))?"


def _guarded(words) -> str:
    """Alternation of whole words; Devanagari words get letter look-arounds
    (no \b there), words of scripts that take endings use full guards (``_boundary``), multi-word phrases accept any whitespace."""
    return "(?:" + "|".join(_boundary(w) for w in sorted(words, key=len, reverse=True)) + ")"


_DAY_NUM = rf"(?:\d{{1,2}}|{_guarded(DAY_WORDS)})"
_ORD_SINGLE = [w for w in ORDINAL_WORDS_EN if " " not in w]     # "second", "first": need "the …"
_ORD_DOUBLE = [w for w in ORDINAL_WORDS_EN if " " in w]         # "twenty fourth": stands alone
_ORDINAL = (rf"(?:the\s+(?:\d{{1,2}}(?:st|nd|rd|th)|{_guarded(ORDINAL_WORDS_EN)})"
            rf"|(?<![\d])\d{{1,2}}(?:st|nd|rd|th)|{_guarded(_ORD_DOUBLE)})(?![\d])")
_RANGE_JOIN = r"(?:\s*(?:या|ya|or|/|से|se|to)\s*|\s+)"   # "24 या 25", "24 25" (not "-": a DD-MM date)
_NEXT_MONTH_RE = re.compile(
    rf"{_guarded(_MONTH_NEXT_WORDS)}\s+{_guarded(_MONTH_NOUN_WORDS)}|\bnext\s+month\b", re.I)
_THIS_MONTH_RE = re.compile(
    rf"{_guarded(_MONTH_THIS_WORDS)}\s+{_guarded(_MONTH_NOUN_WORDS)}|\bthis\s+month\b", re.I)
_MONTH_MOD_RE = re.compile(
    rf"(?:{_guarded(_MONTH_NEXT_WORDS + _MONTH_THIS_WORDS)}\s+{_guarded(_MONTH_NOUN_WORDS)}{_OF_WORDS})", re.I)
_YEAR_MOD_RE = re.compile(
    rf"{_guarded(_MONTH_NEXT_WORDS + _MONTH_THIS_WORDS)}\s+{_guarded(YEAR_NOUN_WORDS)}", re.I)
# Day of month without a month name: "24 तारीख", "chaubis tarikh", "24 को",
# "24th" / "the twenty fourth", or a bare number next to a month modifier.
_TARIKH_RE = re.compile(
    rf"(?<![\d])(?P<day>{_DAY_NUM}){_EN_ORD_SUFFIX}?\s*(?:{_LEGACY_TARIKH}|(?=\s*(?:को|ko)(?![a-z{_DEV}])))", re.I)
_ORDINAL_RE = re.compile(
    rf"(?:the\s+(?P<day>\d{{1,2}}(?=st|nd|rd|th)|{_guarded(ORDINAL_WORDS_EN)})"
    rf"|(?<![\d])(?P<day2>\d{{1,2}})(?=st|nd|rd|th)|(?P<day3>{_guarded(_ORD_DOUBLE)}))(?:st|nd|rd|th)?(?![\d])", re.I)
_DAY_RANGE_RE = re.compile(rf"(?<![\d]){_DAY_NUM}{_RANGE_JOIN}{_DAY_NUM}{_EN_ORD_SUFFIX}?\s*{_LEGACY_TARIKH}", re.I)
_MOD_DAY_RE = re.compile(
    rf"{_MONTH_MOD_RE.pattern}\s*(?P<day>{_DAY_NUM})(?![\d])|(?P<day2>{_DAY_NUM})(?![\d])\s+(?:of\s+)?(?:next|this)\s+month", re.I)


def _day_number(token: str) -> int | None:
    token = token.lower()
    if token.isdigit():
        return int(token)
    return DAY_WORDS.get(token)


def _day_of_month(t: str) -> int | None:
    """The day-of-month a normalized text names without a month name; -1
    when it names two ("24 या 25 तारीख"), which is not one day."""
    if _DAY_RANGE_RE.search(t):
        return -1
    for pattern in (_TARIKH_RE, _ORDINAL_RE, _MOD_DAY_RE, _MONTH_NOUN_DAY_RE):
        m = pattern.search(t)
        if m:
            raw = next((v for k, v in m.groupdict().items() if k.startswith("day") and v), None)
            if raw:
                return _day_number(raw)
    return None
_NUMERIC_RE = re.compile(r"(?<!\d)(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?(?!\d)")
_ISO_RE = re.compile(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)")
_PERIOD_RE = {name: _word(words) for name, words in _PERIODS.items()}
_HOUR_RE = re.compile(
    r"(?<![\d:])(\d{1,2})(?:[:.](\d{2}))?\s*(a\.?\s?m\b|p\.?\s?m\b|baje|bje|बजे|o'?\s?clock|hrs|hours)?",
    re.I)


# ── day ──────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class DayResult:
    kind: str                 # ok | past | invalid | unknown
    value: date | None = None


def _safe_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _seen(text: str) -> str:
    """The text as the readers take it: an English day or clock word written
    in the script of the call ("నెక్స్ట్ మండే", "सेवन एएम") in Latin."""
    return _more.latin(_local.modern_chillu(text), _local.KNOWN)


def _is_local(text) -> bool:
    """Whether the text is read by the calendar of one of the pack languages."""
    return _local.has_evidence(_seen(str(text or "")))


_NOT_PACK_WORD = re.compile(rf"[a-zA-Z{_DEV}]")
_ENDING_AFTER = re.compile(rf"\s*(?:{'|'.join(map(re.escape, _more.ENDINGS))}){_local.RIGHT}")


def _refused_beside(view: str, candidates) -> bool:
    """An English day or time among words of a pack language that refuse or
    limit it ("Monday వద్దు", "మండే తర్వాత", "7 AM வேண்டாம்"). The English
    words alone are read by the Hindi/English reader, which does not know
    those words, so the pack's own rule is asked."""
    if not candidates or not _local.LOCAL.search(view):
        return False
    spans = []
    for a, b, _ in candidates:
        ending = _ENDING_AFTER.match(view, b)              # "Monday க்கு பிறகு"
        spans.append((a, ending.end() if ending else b))
    return bool(_local.blocked(_NOT_PACK_WORD.sub(" ", _local.mask(view, spans, "#")), view))


def _pack_day(text, today):
    hits, invalid = _clock_parts(text)
    if invalid or _bad_clock(hits):
        return None
    return _resolve_pack_day(text, today, hits)


def _resolve_pack_day(text, today, hits):
    # Relative years have no legacy resolution. Never reduce one to a
    # yearless month/day and silently let the anchor choose its year.
    if _YEAR_MOD_RE.search(text):
        return None
    mentions = _local.day_expression(text, _LEGACY_MONTH, _DAY_CAPTURE_RE, hits, _MONTH_MOD_RE)
    if not mentions:
        return None
    # A weekday constrains a stated date even beyond the coming week.
    weekdays = set()
    resolved = []
    named, weeks = [], []
    for span, value in mentions:
        weekday = next((n for n, pattern in _WEEKDAY_RE.items() if pattern.search(value)), None)
        if weekday is not None:
            weekdays.add(weekday)
            named.append((span, value))
        elif _NEXT_WEEK_RE.fullmatch(_norm(value)) or _THIS_WEEK_RE.fullmatch(_norm(value)):
            weeks.append((span, value))
        else:
            resolved.append((span, _parse_legacy_day(_norm(value), today)))
    if len(weekdays) > 1 or len(weeks) > 1:
        return None
    if weeks and len(named) == 1:
        # "వచ్చే వారం శుక్రవారం": the week decides which Friday.
        (a, b), week = weeks[0]
        (c, d), weekday = named[0]
        resolved.append(((min(a, c), max(b, d)), _parse_legacy_day(_norm(f"{week} {weekday}"), today)))
    elif weeks and not named and not resolved:
        # The week alone is no day; beside a stated date it adds nothing.
        resolved.extend((span, _parse_legacy_day(_norm(value), today)) for span, value in weeks)
    if not resolved:
        # "గత సోమవారం వచ్చారు, ఈ సోమవారం రండి": the one that is over is the story.
        span, value = next((m for m in named if not _PAST_DAY_RE.match(_norm(m[1]))), mentions[0])
        resolved.append((span, _parse_legacy_day(_norm(value), today)))
    (a, b), day = resolved[0]
    if any(other != day for _, other in resolved):
        return None
    if weekdays and (not day.value or day.value.weekday() not in weekdays):
        return None
    return (a, b), day


def parse_day(text, today: date) -> DayResult:
    """Resolve a spoken day against ``today``; unknown phrasing is 'unknown'."""
    t = _norm(text)
    if not t:
        return DayResult("unknown")
    t = _seen(t)
    if _local.has_evidence(t):
        result = _pack_day(_ascii_digits(t), today)
        return result[1] if result else DayResult("unknown")
    if _refused_beside(t, _candidate_spans(t, _LEGACY_DAY_CAPTURE_RE)):
        return DayResult("unknown")
    return _parse_legacy_day(t, today)


def _parse_legacy_day(t: str, today: date) -> DayResult:
    """Read a normalized mention once, including mixed-script ordinals."""
    if _limited(t):
        return DayResult("unknown")           # "सोमवार के बाद": a limit, not the day
    for read in (_past_day, _later_day):
        found = read(t, today)
        if found is not None:
            return found
    # Longest phrase first: "day after tomorrow" contains "tomorrow".
    for offset in sorted(_RELATIVE_RE, reverse=True):
        if _RELATIVE_RE[offset].search(t):
            return DayResult("ok", today + timedelta(days=offset))
    m = _ISO_RE.search(t)
    if m:
        d = _safe_date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        return _judge(d, today)
    m = _NUMERIC_RE.search(t)
    if m:
        day, month, year = int(m.group(1)), int(m.group(2)), m.group(3)
        if month > 12:
            return DayResult("invalid")
        if year:
            y = int(year)
            y = y + 2000 if y < 100 else y
            return _judge(_safe_date(y, month, day), today)
        return _judge_yearless(month, day, today)
    m = _DAY_MONTH_RE.search(t) or None
    month = day = year = None
    if m:
        day, month, year = int(m.group(1)), _MONTH_WORDS[m.group(2).lower()], m.group(3)
    else:
        m = _MONTH_DAY_RE.search(t)
        if m:
            month, day, year = _MONTH_WORDS[m.group(1).lower()], int(m.group(2)), m.group(3)
        else:
            m = _WORD_DAY_MONTH_RE.search(t) or _MONTH_WORD_DAY_RE.search(t)
            named = _day_number(m["day"]) if m else None
            if named:
                month, day, year = _MONTH_WORDS[m["month"].lower()], named, m["year"]
    if month is not None:
        if year:
            return _judge(_safe_date(int(year), month, day), today)
        return _judge_yearless(month, day, today)
    day = _day_of_month(t)
    if day == -1:
        return DayResult("unknown")           # "24 या 25 तारीख": two days, ask
    if day is not None:
        if not 1 <= day <= 31:
            return DayResult("invalid")
        year, month = today.year, today.month
        if _NEXT_MONTH_RE.search(t):          # "अगले महीने की 24 तारीख": said month wins
            month = month % 12 + 1
            year += month == 1
        elif _THIS_MONTH_RE.search(t):        # "इस महीने की 10": this month even if past
            pass
        elif day < today.day:                 # "10 tarikh" on the 19th → next month's 10th
            month = month % 12 + 1
            year += month == 1
        if day > calendar.monthrange(year, month)[1]:
            return DayResult("invalid")       # "31 तारीख" in a 30-day month: ask
        return _judge(date(year, month, day), today)
    weekday = _weekday_named(t)
    if weekday is not None:
        monday = today - timedelta(days=today.weekday())
        if _NEXT_WEEK_RE.search(t):           # "अगले हफ्ते शुक्रवार": that week's, not tomorrow
            return DayResult("ok", monday + timedelta(days=7 + weekday))
        if _THIS_WEEK_RE.search(t):
            return _judge(monday + timedelta(days=weekday), today)
        delta = (weekday - today.weekday()) % 7 or 7
        return DayResult("ok", today + timedelta(days=delta))
    return DayResult("unknown")


def _judge(d: date | None, today: date) -> DayResult:
    if d is None:
        return DayResult("invalid")
    return DayResult("past" if d < today else "ok", d)


def _judge_yearless(month: int, day: int, today: date) -> DayResult:
    d = _safe_date(today.year, month, day)
    if d is None:
        # 29 Feb on a non-leap year is still invalid next year in most cases;
        # 31 Feb / 32 Oct never exist.
        return DayResult("invalid")
    if d < today and (today - d).days > 180:
        nxt = _safe_date(today.year + 1, month, day)
        return DayResult("ok", nxt) if nxt else DayResult("invalid")
    return _judge(d, today)


# ── time ─────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class TimeResult:
    kind: str                       # exact | ambiguous | period | invalid | unknown
    candidates: tuple[int, ...] = ()  # minutes from midnight (1 for exact, 2 for ambiguous)
    period: str | None = None


# Spoken hour words — Sarvam writes Hindi numbers as WORDS ("कल सुबह नौ बजे",
# "कल सुबह दस बजे" on live calls), so a time capture must read them. These
# tables are the single vocabulary: the Jeeves setup script builds the capture
# regexes from them, and the parser below reads what those regexes capture.
HOUR_WORDS_HI = {
    "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पाँच": 5, "पांच": 5, "पाच": 5,
    "छह": 6, "छः": 6, "छे": 6, "सात": 7, "आठ": 8, "नौ": 9, "दस": 10,
    "ग्यारह": 11, "बारह": 12,
}
HOUR_WORDS_ROMAN = {
    "ek": 1, "do": 2, "teen": 3, "tin": 3, "char": 4, "chaar": 4,
    "paanch": 5, "panch": 5, "pach": 5, "chhe": 6, "che": 6, "cheh": 6, "chah": 6,
    "saat": 7, "sat": 7, "aath": 8, "ath": 8, "nau": 9, "das": 10, "dus": 10,
    "gyarah": 11, "gyara": 11, "barah": 12, "bara": 12,
}
HOUR_WORDS_EN = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
}
HOUR_WORDS = {**HOUR_WORDS_HI, **HOUR_WORDS_ROMAN, **HOUR_WORDS_EN}
# Fractions spoken BEFORE the hour: value = (hour offset, minutes).
FRACTION_WORDS = {
    "साढ़े": (0, 30), "साढे": (0, 30), "साडे": (0, 30), "sadhe": (0, 30), "saadhe": (0, 30),
    "sade": (0, 30), "saade": (0, 30), "half past": (0, 30),
    "सवा": (0, 15), "sawa": (0, 15), "sava": (0, 15), "quarter past": (0, 15),
    "पौने": (-1, 45), "paune": (-1, 45), "pone": (-1, 45), "quarter to": (-1, 45),
}
# Whole spoken times: value = (hour, minutes), ambiguous AM/PM like a bare hour.
SPECIAL_TIMES = {
    "ढाई": (2, 30), "dhai": (2, 30), "dhaai": (2, 30),
    "डेढ़": (1, 30), "डेढ": (1, 30), "dedh": (1, 30), "derh": (1, 30),
}
# Minutes spoken AFTER the hour: English words after an hour word ("four
# twenty"), Hindi / romanised words after बजकर / bajkar ("चार बजकर बीस मिनट").
# Single-digit minutes are not read from bare words ("four five" is a
# conflict, never 4:05); after बजकर any number word counts.
MINUTE_WORDS_EN = {
    "ten": 10, "fifteen": 15, "twenty": 20, "twenty five": 25, "twenty-five": 25,
    "thirty": 30, "thirty five": 35, "thirty-five": 35, "forty": 40,
    "forty five": 45, "forty-five": 45, "fifty": 50, "fifty five": 55, "fifty-five": 55,
}
MINUTE_WORDS_HI = {
    "दस": 10, "पंद्रह": 15, "पन्द्रह": 15, "बीस": 20, "पच्चीस": 25, "तीस": 30, "पैंतीस": 35,
    "चालीस": 40, "पैंतालीस": 45, "पचास": 50, "पचपन": 55,
    "das": 10, "dus": 10, "pandrah": 15, "pandra": 15, "bees": 20, "bis": 20, "pachees": 25,
    "pachis": 25, "tees": 30, "tis": 30, "paintees": 35, "paintis": 35, "chalis": 40,
    "chaalis": 40, "paintalis": 45, "paintaalis": 45, "pachas": 50, "pachpan": 55,
}
_MINUTE_MARKERS = frozenset({"बजकर", "बजके", "bajkar", "bajke", "bajakar"})   # minutes follow
_HOUR_MARKERS = frozenset({"बजे", "baje", "bje"})                      # minutes follow only with a unit
_MINUTE_UNITS = frozenset({"मिनट", "मिनिट", "minute", "minutes", "min", "mint"})
PERIOD_WORDS = {name: words for name, words in _PERIODS.items()}
_AMPM_RE = re.compile(r"(?<![a-z])([ap])\.?\s?m\.?(?![a-z])", re.I)
_TOKEN_RE = re.compile(rf"\d{{1,2}}(?:[:.]\d{{2}})?|[a-z]+(?:'[a-z]+)?|[{_DEV}]+")


def _phrase_hit(phrases: dict, t: str) -> str | None:
    """Longest phrase from ``phrases`` present in the text (word-bounded)."""
    for phrase in sorted(phrases, key=len, reverse=True):
        if _word((phrase,)).search(t):
            return phrase
    return None


def _minute_number(tok: str) -> int | None:
    """A minute count named by one token after बजकर / बजे (digits or words)."""
    if tok.isdigit():
        value = int(tok)
        return value if value <= 59 else None
    for table in (MINUTE_WORDS_HI, HOUR_WORDS, DAY_WORDS_ROMAN, MINUTE_WORDS_EN):
        if tok in table:
            return table[tok]
    return None


_MINUTE_PHRASES_EN = sorted(((re.split(r"[\s-]+", words), value) for words, value in MINUTE_WORDS_EN.items()),
                            key=lambda item: -len(item[0]))


def _clock_readings(tokens: list[str]) -> list[tuple[int, int]]:
    """Every (hour, minute) a token list names, in order: "4", "4:30",
    "four twenty", "4 30 बजे", "4 बजकर 30 मिनट", "4 baje 30 minute". Two
    different readings mean the text is not one time."""
    readings: list[tuple[int, int]] = []
    i, n = 0, len(tokens)
    while i < n:
        tok = tokens[i]
        if tok[0].isdigit():
            h, _, m = tok.partition(":") if ":" in tok else tok.partition(".")
            hour, minute, explicit = int(h), int(m or 0), bool(m)
        elif tok in HOUR_WORDS:
            hour, minute, explicit = HOUR_WORDS[tok], 0, False
        else:
            i += 1
            continue
        j = i + 1
        if not explicit:
            if not tok[0].isdigit():                      # "four twenty"
                for phrase, value in _MINUTE_PHRASES_EN:
                    if tokens[j:j + len(phrase)] == phrase:
                        minute, j = value, j + len(phrase)
                        break
            elif j < n and tokens[j].isdigit() and 10 <= int(tokens[j]) <= 59:   # "4 30 बजे"
                minute, j = int(tokens[j]), j + 1
            if minute == 0 and j < n and (tokens[j] in _MINUTE_MARKERS or tokens[j] in _HOUR_MARKERS):
                k = j + 1
                value = _minute_number(tokens[k]) if k < n else None
                if value is not None:
                    unit = k + 1 < n and tokens[k + 1] in _MINUTE_UNITS
                    if tokens[j] in _MINUTE_MARKERS or unit:   # बजकर 30 | बजे 30 मिनट
                        minute, j = value, k + 1 + (1 if unit else 0)
        readings.append((hour, minute))
        i = j
    return readings


_WORD_MINUTES = _word(tuple(MINUTE_WORDS_EN) + tuple(MINUTE_WORDS_HI) + tuple(_MINUTE_UNITS))
_LEGACY_CLOCK_WORD = re.compile(
    rf"{_guarded(HOUR_WORDS)}(?:\s+{_guarded(MINUTE_WORDS_EN)})?|{_guarded(FRACTION_WORDS)}", re.I)


_LEGACY_SCRIPT = re.compile(rf"[a-zA-Z{_DEV}]")
_CLOCK_OPERAND = re.compile(rf"\d|{_guarded(HOUR_WORDS)}|{_guarded(SPECIAL_TIMES)}", re.I)
_NOON = re.compile(_local.LEFT + "noon" + _local.RIGHT, re.I)


def _clock_parts(text):
    """Keep offsets in the folded input, including evidence outside pack hits."""
    hits = _local.clocks(text)
    rest = _local.mask(text, hits, "#")
    mixed = _LEGACY_SCRIPT.search(rest)
    if not mixed:
        # No more clock offsets are needed. Avoid scanning long runs of mask characters.
        rest = re.sub("#+", "#", rest)
    day_pattern = _DAY_CAPTURE_RE if mixed else _local.DATE
    rest = _local.mask(rest, [m.span() for m in day_pattern.finditer(rest)], "#")
    if day_pattern is _local.DATE:
        rest = _local.mask(rest, [m.span() for m in _local.NUMERIC.finditer(rest)], "#")
    if _LEGACY_SCRIPT.search(rest):
        for pattern in (_NOON, _TIME_CAPTURE_RE, _LEGACY_CLOCK_WORD):
            extra = [(*m.span(), m[0]) for m in pattern.finditer(rest)]
            hits.extend(extra)
            rest = _local.mask(rest, extra, "#")
    # Separate anchored hours cannot be re-tokenized as adjacent HH MM.
    if len(hits) > 1 and any(_NOON.fullmatch(value) for _, _, value in hits):
        return hits, True
    if sum(bool(_CLOCK_OPERAND.search(value)) for _, _, value in hits) > 1:
        return hits, True
    invalid = (_local.blocked(rest, text) or _local.UNBOUND.search(rest)
               or (_LEGACY_SCRIPT.search(rest) and _WORD_MINUTES.search(rest))
               or re.search(r"\d|#:", rest) or _local.EXTRA_NUMBER.search(rest))
    return sorted(hits), bool(invalid)


def parse_time(text) -> TimeResult:
    """Read a spoken time: digits or hour words, fraction words, periods, am/pm.

    Minutes are kept whole: "4:30", "four twenty", "4 30 बजे", "4 बजकर 30
    मिनट", "4 baje 30 minute", साढ़े/सवा/पौने and half/quarter past. A text
    naming two different readings ("5 बजे या 6 बजे", "4 5 बजे", "4 बजे 30")
    or two different periods ("सुबह या शाम"), or "रात 12" (midnight,
    ambiguous about the date), is ``unknown``: said, not understood — the
    flow asks again rather than keeping either reading or dropping a part.
    """
    t = _norm(text)
    if not t:
        return TimeResult("unknown")
    t = _seen(t)
    local = _local.has_evidence(t)
    if local:
        t = _ascii_digits(t)
        hits, invalid = _clock_parts(t)
        if invalid and (hits or _local.UNBOUND.search(t) or _local.blocked(t, t)):
            return TimeResult("unknown")
        if hits:
            t = " ".join(h[2] for h in hits)
        elif t in _local.NUMBERS:
            t = str(_local.NUMBERS[t])
        elif _local.DATE.search(t) or _local.NUMERIC.search(t):
            return TimeResult("unknown")
    elif _refused_beside(t, _candidate_spans(t, _TIME_CAPTURE_RE)):
        return TimeResult("unknown")
    return _read_clock(t, bool(local))


def _bad_clock(hits):
    if not hits:
        return False
    value = " ".join(h[2] for h in hits)
    return _read_clock(value, True).kind in ("unknown", "invalid")


def _read_clock(t, local):
    if local and len(_AMPM_RE.findall(t)) > 1:
        return TimeResult("unknown")
    periods = [name for name, p in _PERIOD_RE.items() if p.search(t)]
    if len(periods) > 1:
        return TimeResult("unknown")
    period = periods[0] if periods else None
    readings = _clock_readings(_TOKEN_RE.findall(t))
    if len(set(readings)) > 1:
        return TimeResult("unknown")
    ampm = _AMPM_RE.search(t)
    ampm = ampm.group(1).lower() if ampm else None
    hour = minute = None
    special = _phrase_hit(SPECIAL_TIMES, t)
    if special:
        if readings:
            return TimeResult("unknown")   # "ढाई बजे या तीन बजे"
        hour, minute = SPECIAL_TIMES[special]
    elif readings:
        hour, minute = readings[0]
        fraction = _phrase_hit(FRACTION_WORDS, t)
        if fraction and minute == 0:
            offset, minute = FRACTION_WORDS[fraction]
            hour = hour + offset
            if hour == 0:
                hour = 12
    if hour is None:
        if local and (ampm and period or _phrase_hit(FRACTION_WORDS, t)
                      or _WORD_MINUTES.search(t)):
            return TimeResult("unknown")
        if re.search(r"\bnoon\b", t):
            return TimeResult("exact", (12 * 60,), "afternoon")
        if period:
            return TimeResult("period", period=period)
        if ampm:
            return TimeResult("period", period=ampm)
        return TimeResult("unknown")
    if hour > 23 or minute > 59:
        return TimeResult("invalid")
    if local and ampm and not 1 <= hour <= 12:
        return TimeResult("unknown")
    if ampm:
        hour = hour % 12 + (12 if ampm == "p" else 0)
    elif 1 <= hour <= 12:
        if period == "night" and hour == 12:
            return TimeResult("unknown")   # midnight: which night? ask
        if hour < 12:
            if not period:
                return TimeResult("ambiguous", (hour * 60 + minute, (hour + 12) * 60 + minute))
            if period in ("afternoon", "evening") or (period == "night" and hour >= 6):
                hour += 12
    if local and period and _period_of(hour) != period:
        return TimeResult("unknown")
    return TimeResult("exact", (hour * 60 + minute,), period)


def compose_time(answer_text, pending_text) -> str | None:
    """The clarification answer joined with the hour it clarifies.

    After "4 baje" was refused as ambiguous, "शाम" / "evening" / "PM" alone is
    the missing half: the composed value keeps the caller's own words
    ("शाम 4 baje", "4 baje PM"). None when the answer is not a bare period.
    """
    answer = " ".join(str(answer_text or "").split())
    pending = " ".join(str(pending_text or "").split())
    if not answer or not pending:
        return None
    parsed = parse_time(answer)
    if parsed.kind != "period":
        return None
    if _is_local(f"{pending} {answer}"):
        # Keep the parked hour (including its minutes) and only use the
        # answer to select one of its two candidates.
        prior = parse_time(pending)
        if prior.kind != "ambiguous":
            return None
        combined = f"{pending} {answer}"
        resolved = parse_time(combined)
        if resolved.kind == "exact" and resolved.candidates[0] in prior.candidates:
            return combined
        return None
    if parsed.period in ("a", "p"):
        return f"{pending} {parsed.period.upper()}M"
    english = re.search(r"\b(morning|afternoon|evening|night)\b", answer, re.I)
    if english:
        return f"{pending} in the {english.group(1).lower()}"
    return f"{answer} {pending}"


# ── capture: candidate spans chosen by the parser ────────────────────────────
#
# The capture regexes are built from the vocabulary above, so the words the
# parser reads are exactly the words the capture finds. They only FIND
# candidate spans; choosing among them is the parser's job (extract_time /
# extract_day), never the regex engine's leftmost rule: on live call
# cv_0b1e4d99ac69 "कल कर दो शाम के पाँच बजे" the leftmost match was "दो शाम" —
# the verb particle of "कर दो" plus the period word — read as 2 PM, while the
# complete "शाम के पाँच बजे" started later in the sentence.

PERIOD_SURFACE = [w for words in PERIOD_WORDS.values() for w in words
                  if w != "noon"] + ["सवेरे", "savere", "subha"]


def time_capture_regex() -> str:
    """Regex matching one spoken time expression (digits or hour words,
    fractions, periods before/after with को/के/ko/ke, बजे/baje/am/pm, "at
    four", "four thirty", 16:30, a bare period or AM/PM). Every alternative
    is anchored so a number inside a date ("25 October") is never a time."""
    period = _guarded(PERIOD_SURFACE)
    ko = r"(?:\s+(?:ko|को|mein|में|me))?"
    hour_digit = r"(?<![\d:.])\d{1,2}(?:[:.]\d{2}|\s[1-5]\d)?(?![\d])"
    hour = f"(?:{hour_digit}|{_guarded(HOUR_WORDS)})"
    frac = _guarded(FRACTION_WORDS)
    special = _guarded(SPECIAL_TIMES)
    min_en = rf"(?:\s+{_guarded(MINUTE_WORDS_EN)})?"
    ampm = r"(?:\s*(?<![a-z])[ap]\.?\s?m\.?(?![a-z]))"
    minute_number = rf"(?:\d{{1,2}}(?![\d])|{_guarded({**MINUTE_WORDS_HI, **HOUR_WORDS, **DAY_WORDS_ROMAN, **MINUTE_WORDS_EN})})"
    unit = rf"(?:\s*{_guarded(_MINUTE_UNITS)})"
    suffix = (rf"(?:\s*{_guarded(_MINUTE_MARKERS)}(?:\s+{minute_number}{unit}?)?"      # बजकर 30 [मिनट]
              rf"|\s*(?:{_guarded(_HOUR_MARKERS)}|o'?\s?clock|hrs)(?:\s+{minute_number}{unit}|\s+[1-5]\d(?![\d]))?)"   # बजे 30 मिनट / बजे 30 (asked again)
              rf"{ampm}?|{ampm}")
    trail = rf"(?:\s+(?:in\s+the\s+)?{period}{ko})?"
    lead = rf"{period}\s+(?:ko\s+|को\s+|ke\s+|के\s+)?"
    alternatives = [
        rf"{lead}(?:{frac}\s+)?{hour}{min_en}(?:{suffix})?{trail}",     # सुबह नौ बजे / subah 10
        rf"{frac}\s+{hour}{min_en}(?:{suffix})?{trail}",                # साढ़े चार बजे / half past four
        rf"(?:{lead})?{special}(?:{suffix})?{trail}",                    # ढाई बजे / दोपहर डेढ़ बजे
        rf"{hour}{min_en}(?:{suffix}){trail}",                           # 4 PM / nau baje subah
        rf"{hour}{min_en}\s+(?:in\s+the\s+)?{period}{ko}",            # 10 in the morning / nau sham ko
        rf"(?<=\bat ){hour}{min_en}(?:{suffix})?{trail}",                 # (at) four
        rf"{_guarded(HOUR_WORDS_EN)}\s+(?:thirty|fifteen|forty[\s-]?five)\b",  # four thirty
        r"(?<![\d:.])(?:1[3-9]|2[0-3])[:.][0-5]\d(?![\d])",            # 16:30
        rf"{period}(?!\s+(?:ko\s+|को\s+|ke\s+|के\s+)?(?:{frac}|{hour}|{special}))|(?<![a-z])[ap]\.?\s?m\.?(?![a-z])",  # bare period / PM
    ]
    return "(?i)(" + "|".join(alternatives) + ")"


_WEEK_WORDS = ("week", "hafte", "hafta", "हफ्ते", "हफ़्ते", "सप्ताह")
_NEXT_WORDS = ("this", "next", "coming", "agle", "agla", "aane wale", "is", "अगले", "आने वाले", "इस")


# ── more ways to say a day ───────────────────────────────────────────────────
#
# Number words next to a month ("पाँच जनवरी", "first January", "मार्च की 5
# तारीख"), a count of days or weeks ("दो दिन बाद", "after a week"), a weekday
# inside a named week ("next week Friday"), a weekday without "वार" ("मंगल
# को"), and a day that is only a limit ("सोमवार के बाद", "before the 5th"):
# the limit is not the day, so it is asked again.

_ABBREVIATED_MONTHS = frozenset("jan feb mar apr may jun jul aug sep sept oct nov dec".split())
_NAMED_MONTH_ALT = "|".join(
    re.escape(w) for w in sorted(_MONTH_WORDS, key=len, reverse=True) if w not in _ABBREVIATED_MONTHS)
_NUMBER_WORD = _guarded(DAY_WORDS)
_ON_DAY = _guarded(_more.ON_DAY)
_AFTER_A_DAY = rf"(?=\s*(?:$|[^\sa-z0-9{_DEV}]|{_ON_DAY}))"
_NOT_A_VERB = "".join(rf"(?<!{re.escape(v)}\s)" for v in _more.VERB_BEFORE_NUMBER)
_WORD_DAY_MONTH = (
    rf"{_NOT_A_VERB}(?P<day>{_NUMBER_WORD})(?:\s*{_LEGACY_TARIKH})?\s+(?:of\s+)?"
    rf"(?P<month>{_NAMED_MONTH_ALT})(?![a-z{_DEV}])(?:,?\s*(?P<year>\d{{4}}))?")
_MONTH_WORD_DAY = (
    rf"(?<![a-z{_DEV}])(?P<month>{_NAMED_MONTH_ALT}){_OF_WORDS}\s+(?:the\s+)?"
    rf"(?P<day>\d{{1,2}}|{_NUMBER_WORD}){_EN_ORD_SUFFIX}?(?![\d])"
    rf"(?:\s*{_LEGACY_TARIKH}|{_AFTER_A_DAY})(?:,?\s*(?P<year>\d{{4}}))?")
_WORD_DAY_MONTH_RE = re.compile(_WORD_DAY_MONTH, re.I)
_MONTH_WORD_DAY_RE = re.compile(_MONTH_WORD_DAY, re.I)
_MONTH_NOUN_DAY_RE = re.compile(
    rf"{_guarded(_MONTH_NOUN_WORDS)}{_OF_WORDS}\s+(?P<day>{_DAY_NUM})(?![\d]){_AFTER_A_DAY}", re.I)

_COUNT = rf"(?:(?<![\d])\d{{1,2}}|{_NUMBER_WORD}|\ba\b|\ban\b|{_guarded(_more.A_FEW)})"
_COUNT_RANGE = rf"(?P<range>(?:(?<![\d])\d{{1,2}}|{_NUMBER_WORD})(?:\s*-\s*|{_RANGE_JOIN}))?"
_LATER = (
    rf"(?:{_COUNT_RANGE}(?P<count>{_COUNT})\s+(?P<unit>{_guarded(_more.DAY_UNIT + _more.WEEK_UNIT)})"
    rf"(?:\s+{_guarded(_more.OF)})?\s+{_guarded(_more.LATER)}"
    rf"|\b(?:after|in)\s+(?P<count2>{_COUNT})\s+(?P<unit2>days?|weeks?)\b)")
_LATER_RE = re.compile(_LATER, re.I)
_WEEK_UNITS = frozenset(w.lower() for w in _more.WEEK_UNIT)
_A_FEW = frozenset(w.lower() for w in _more.A_FEW)

_NEXT_WEEK = rf"{_guarded(_MONTH_NEXT_WORDS)}\s+{_guarded(_WEEK_WORDS)}"
_THIS_WEEK = rf"{_guarded(_MONTH_THIS_WORDS)}\s+{_guarded(_WEEK_WORDS)}"
_NEXT_WEEK_RE = re.compile(_NEXT_WEEK, re.I)
_THIS_WEEK_RE = re.compile(_THIS_WEEK, re.I)
_LEAD = _guarded(_MONTH_NEXT_WORDS + _MONTH_THIS_WORDS)
_SHORT_WEEKDAY_RE = {
    n: re.compile(
        rf"{_LEAD}\s+{_guarded(words)}(?:\s+{_ON_DAY})?" + (
            "" if n in _more.SHORT_NEEDS_LEAD else rf"|{_guarded(words)}\s+{_ON_DAY}"), re.I)
    for n, words in _more.SHORT_WEEKDAYS.items()
}
_PAST_LEAD = _guarded(_more.PAST_LEAD)
_BETWEEN = rf"(?:{_guarded(_more.OF + _more.ON_DAY)}\s+)?"
_SHORT_NAMES = _guarded([w for words in _more.SHORT_WEEKDAYS.values() for w in words])
_ANY_WEEKDAY = rf"(?:{_guarded([w for ws in _WEEKDAYS.values() for w in ws])}|{_SHORT_NAMES})"
_PAST_WEEK_RE = re.compile(rf"{_PAST_LEAD}\s+{_guarded(_WEEK_WORDS)}", re.I)
_PAST_DAY = rf"{_PAST_LEAD}\s+(?:{_guarded(_WEEK_WORDS)}\s+{_BETWEEN})?{_ANY_WEEKDAY}"
_PAST_DAY_RE = re.compile(_PAST_DAY, re.I)
_LIMIT_AFTER_RE = re.compile(rf"\s*{_guarded(_more.LIMIT_AFTER)}", re.I)
_LIMIT_BEFORE_RE = re.compile(
    rf"(?:^|[^a-z])(?:{'|'.join(_more.LIMIT_BEFORE)})\s+(?:the\s+|on\s+)?$".replace(" ", r"\s+"), re.I)
_VAGUE = _guarded(_more.WEEKEND + _more.MONTH_END) + rf"|{_LEAD}\s+{_guarded(_MONTH_NOUN_WORDS)}"


def _unnamed(pattern: str) -> str:
    return re.sub(r"\(\?P<\w+>", "(?:", pattern)


def _weekday_named(t: str) -> int | None:
    for table in (_WEEKDAY_RE, _SHORT_WEEKDAY_RE):
        for weekday, pattern in table.items():
            if pattern.search(t):
                return weekday
    return None


def _past_day(t: str, today: date) -> DayResult | None:
    """"पिछले सोमवार", "last week Monday": the weekday that is over, so the
    flow says the day has passed. A past week said apart from a weekday
    ("पिछले हफ्ते नहीं आए, शनिवार को आइए") leaves the weekday as it is."""
    m = _PAST_DAY_RE.search(t)
    if not m:
        return None
    weekday = next(n for n in range(7)
                   if _word(_WEEKDAYS[n] + _more.SHORT_WEEKDAYS[n]).search(m.group(0)))
    if _PAST_WEEK_RE.match(m.group(0)):
        return DayResult("past", today - timedelta(days=today.weekday() + 7 - weekday))
    return DayResult("past", today - timedelta(days=(today.weekday() - weekday) % 7 or 7))


def _later_day(t: str, today: date) -> DayResult | None:
    """"दो दिन बाद", "after 3 days", "एक हफ्ते बाद": today plus the count. A
    range ("दो तीन दिन बाद") or "कुछ दिन बाद" is said, but it is no one day."""
    m = _LATER_RE.search(t)
    if not m:
        return None
    count, unit = (m["count"] or m["count2"]).lower(), (m["unit"] or m["unit2"]).lower()
    if m["range"] or count in _A_FEW:
        return DayResult("unknown")
    n = 1 if count in ("a", "an") else _day_number(count)
    if not n:
        return DayResult("unknown")
    return DayResult("ok", today + timedelta(days=n * (7 if unit in _WEEK_UNITS else 1)))


def _limit_around(t: str, start: int, end: int) -> tuple[int, int] | None:
    """The span widened by the limit word around it ("सोमवार के बाद", "after
    Monday"), or None when the day stands on its own."""
    after = _LIMIT_AFTER_RE.match(t, end)
    if after:
        return start, after.end()
    before = _LIMIT_BEFORE_RE.search(t[:start])
    if before:
        return before.start() + (0 if before.group(0)[0].isalpha() else 1), end
    return None


def _limited(t: str) -> bool:
    return any(_limit_around(t, *m.span()) for m in _LEGACY_DAY_CAPTURE_RE.finditer(t))


def day_capture_regex(*, local=True) -> str:
    """Regex matching one spoken day expression: today/kal/परसों, weekdays
    (with next/agle/अगले), "next week"/"agle hafte" (captured so validation
    can ask for a specific day), DD Month / Month DD (en/hi months, optional
    year), DD/MM[/YYYY], ISO, and a day of month without a month name —
    "24 तारीख" / "chaubis tarikh" / "चौबीस तारीख", "24th" / "the twenty
    fourth", "24 को" — with an optional this-/next-month modifier before or
    after ("अगले महीने की 24 तारीख", "24th of next month")."""
    ordinal = _ORD_SUFFIX if local else _EN_ORD_SUFFIX
    noun = _TARIKH if local else _LEGACY_TARIKH
    months = _guarded(list(_MONTH_WORDS))
    weekdays = _guarded([w for ws in _WEEKDAYS.values() for w in ws])
    relative = _guarded([w for ws in _RELATIVE.values() for w in ws])
    mod = rf"(?:{_MONTH_MOD_RE.pattern}\s*)?"
    mod_after = r"(?:\s+(?:of\s+)?(?:next|this)\s+month)?"
    short_weekdays = "|".join(p.pattern for p in _SHORT_WEEKDAY_RE.values())
    alternatives = [
        _unnamed(_LATER),
        rf"(?<!\d)\d{{1,2}}{ordinal}?\s*(?:of\s+)?{months}(?:,?\s*\d{{4}})?",
        rf"{months}\s+\d{{1,2}}{ordinal}?(?!\d)(?:,?\s*\d{{4}})?",
        _unnamed(_WORD_DAY_MONTH),
        _unnamed(_MONTH_WORD_DAY),
        r"(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)",
        r"(?<!\d)\d{1,2}[/-]\d{1,2}(?:[/-]\d{2,4})?(?!\d)",
        rf"{mod}(?<!\d){_DAY_NUM}(?:{_RANGE_JOIN}{_DAY_NUM})?{ordinal}?\s*{noun}{mod_after}",
        rf"{mod}{_ORDINAL}{mod_after}",
        rf"{mod}(?<!\d){_DAY_NUM}\s*(?:को|ko)(?![a-z{_DEV}])",
        rf"{_MONTH_MOD_RE.pattern}\s*{_DAY_NUM}(?![\d])",
        _PAST_DAY,
        rf"(?:{_NEXT_WEEK}|{_THIS_WEEK})\s+{_BETWEEN}(?:{weekdays}|{short_weekdays})",
        rf"(?:{weekdays}|{short_weekdays})\s+(?:of\s+)?(?:{_NEXT_WEEK}|{_THIS_WEEK})",
        rf"(?:{_guarded(_NEXT_WORDS)}\s+)?(?:{weekdays}|{_guarded(_WEEK_WORDS)})",
        short_weekdays,
        _unnamed(_MONTH_NOUN_DAY_RE.pattern),
        relative,
        _VAGUE,
    ]
    if local:
        alternatives.append(re.sub(r"\(\?P<\w+>", "(?:", _local.DATE.pattern))
    return "(?i)(" + "|".join(alternatives) + ")"


_TIME_CAPTURE_RE = re.compile(time_capture_regex())
_DAY_CAPTURE_RE = re.compile(day_capture_regex())
_LEGACY_DAY_CAPTURE_RE = re.compile(day_capture_regex(local=False))
_TIME_MARKER_RE = re.compile(r"बजे|बजकर|बजके|\bbaje\b|\bbje\b|\bbajka?r\b|\bbajke\b|o'?\s?clock|\bhrs\b|(?<![a-z])[ap]\.?\s?m\.?(?![a-z])", re.I)
# "X नहीं" / "X nahi" / "X not" right after a span (an optional तो/ही/भी/to/hi
# between) negates it; English "not X" / "no X" before it does too. A Hindi
# नहीं BEFORE a span is the answer "no" followed by the correction, not a
# negation of it ("नहीं, कल कर दो"), and a bare English "no" AFTER one is
# usually "no problem" — neither counts.
_NEG_AFTER_RE = re.compile(
    rf"^\s*,?\s*(?:(?:to|hi|bhi|ko|me|mein|par|तो|ही|भी|को|में|पर)\s+)?(?:nahi|nahin|nahee|nhi|mat|not|नहीं|नही|मत)(?![a-z{_DEV}])", re.I)
_NEG_BEFORE_RE = re.compile(r"(?:^|[^a-z])(?:not|no)\s+(?:(?:on|at|for)\s+)?$", re.I)
_NO_AFTER_RE = re.compile(r"\s*,?\s*(?:no|nope)\b", re.I)
_TOKEN_START_RE = re.compile(r"(?:^|(?<=[\s,.;:!?।(\-]))\S")


@dataclass(frozen=True)
class _Span:
    start: int
    end: int
    text: str
    parsed: object      # TimeResult | DayResult

    def overlaps(self, other: "_Span") -> bool:
        return self.start < other.end and other.start < self.end


def _candidate_spans(text: str, pattern: re.Pattern) -> list[tuple[int, int, str]]:
    """Every match starting at a token boundary (overlapping spans allowed)."""
    out, seen = [], set()
    for m in _TOKEN_START_RE.finditer(text):
        hit = pattern.match(text, m.start())
        if hit and hit.group(0).strip():
            span = (hit.start(), hit.end(), hit.group(0).strip())
            if span not in seen:
                seen.add(span)
                out.append(span)
    return out


def _negated(text: str, start: int, end: int) -> bool:
    return bool(_NEG_AFTER_RE.search(text[end:]) or _NEG_BEFORE_RE.search(text[:start]))


def _negated_ranges(text: str, candidates) -> list[tuple[int, int]]:
    """Spans that are negated — a shorter reading inside one ("24th" inside
    "not the 24th") is negated with it."""
    return [(s, e) for s, e, _ in candidates if _negated(text, s, e)]


def _inside(start: int, end: int, ranges) -> bool:
    return any(start >= a and end <= b for a, b in ranges)


def _hour_word_unanchored(span: str) -> bool:
    """A Hindi / romanised-Hindi hour WORD that is neither followed by a
    time marker nor preceded by a period or fraction word — "दो" in "कर दो
    शाम", "ek" in "ek baar" — is a verb particle or a determiner, not an hour.
    Digits and English hour words ("four in the evening") stand on their own."""
    tokens = _norm(span).split()
    if not tokens:
        return True
    first = tokens[0]
    hindi_hour = first in HOUR_WORDS_HI or first in HOUR_WORDS_ROMAN
    return hindi_hour and not _TIME_MARKER_RE.search(span)


def extract_time(text) -> str | None:
    """The one spoken time expression in ``text`` the parser stands behind,
    as the caller said it — or None.

    All candidate spans are read (not just the leftmost), negated spans are
    dropped, and the most complete reading wins (exact > bare hour > period;
    with a बजे/baje/AM/PM marker; longest). A bare hour in one place and a
    bare period in another ("5 बजे … शाम को") are composed into one exact
    time. Two readings that disagree ("5 बजे या 6 बजे", "सुबह या शाम") are
    returned together, as said, which :func:`parse_time` cannot read — so
    validation asks for the time again instead of either reading being kept.
    """
    whole = _local.modern_chillu(fold_text(text))
    # "सेवन एएम", "సెవెన్ ఏఎం" are read as "seven am"; what is returned is
    # still what the caller said.
    raw, said = _more.latin_view(whole, _local.KNOWN)
    if _local.has_evidence(raw):
        folded = _ascii_digits(raw)
        hits, invalid = _clock_parts(folded)
        if hits:
            if invalid:
                return whole
            # Dropping the pack date must not disable the conflict check
            # for a clock expressed entirely in the legacy vocabulary.
            if not _local.LOCAL.search(" ".join(raw[a:b] for a, b, _ in hits)) and _bad_clock(hits):
                return whole
            return " ".join(said(a, b) for a, b, _ in hits)
        if folded.strip() in _local.NUMBERS and _local.NUMBERS[folded.strip()] <= 12:
            return whole.strip()
        return None
    spans: list[_Span] = []
    candidates = _candidate_spans(raw, _TIME_CAPTURE_RE)
    if _refused_beside(raw, candidates):
        return whole                       # said, not understood: asked again
    negated = _negated_ranges(raw, candidates)
    for start, end, span in candidates:
        if _hour_word_unanchored(span) or _inside(start, end, negated):
            continue
        # A span the parser refuses ("रात 12 बजे") stays a candidate: as the
        # fullest reading of its mention it must not degrade into a shorter
        # one it contains ("12 बजे" = noon); validation will ask again.
        spans.append(_Span(start, end, span, parse_time(span)))
    spans = _drop_corrected(raw, spans)
    if not spans:
        return None
    rank = {"exact": 3, "ambiguous": 2, "period": 1, "unknown": 0, "invalid": 0}

    def score(s: _Span):
        return (rank[s.parsed.kind], bool(_TIME_MARKER_RE.search(s.text)),
                s.parsed.period is not None, len(s.text))

    def words(*chosen: _Span) -> str:
        """The caller's own words from the first to the last chosen mention."""
        return said(min(s.start for s in chosen), max(s.end for s in chosen)).strip()

    mentions = _mentions(spans, lambda s: (len(s.text), score(s)))   # fullest reading per mention
    best, *others = sorted(mentions, key=score, reverse=True)
    if best.parsed.kind in ("unknown", "invalid"):
        return words(best)
    if best.parsed.kind == "ambiguous":
        period = next((s for s in others if s.parsed.kind == "period"), None)
        if period is not None:
            composed = compose_time(period.text, best.text)
            if composed and parse_time(composed).kind == "exact":
                rest = [s for s in others if s is not period and not _agrees(s, period)]
                if rest:
                    return words(best, period, *rest)
                spoken = compose_time(words(period), words(best))
                return spoken if spoken and parse_time(spoken) == parse_time(composed) else composed
    disagreeing = [s for s in others if not _agrees(s, best)]
    if disagreeing:
        return words(best, *disagreeing)
    return words(best)


def _agrees(s: _Span, best: _Span) -> bool:
    """Whether ``s`` is the same time as ``best`` said less completely:
    the same window ("शाम 5 बजे … शाम को"), the same bare hour ("5 बजे …
    शाम 5 बजे"), or the same reading."""
    a, b = s.parsed, best.parsed
    if a.kind == "period":
        return b.period == a.period
    if a.kind == "ambiguous" and b.kind == "exact":
        return b.candidates[0] in a.candidates
    return _time_value(s) == _time_value(best)


def _drop_corrected(raw: str, spans: list[_Span]) -> list[_Span]:
    """A bare English "no" right after a span is a correction only when
    another span follows ("Tomorrow, no, make it Monday" → Monday); alone it
    is "no problem" and keeps the span."""
    kept = []
    for s in spans:
        if _NO_AFTER_RE.match(raw[s.end:]) and any(t.start >= s.end for t in spans if t is not s):
            continue
        kept.append(s)
    return kept


def _mentions(spans: list[_Span], score) -> list[_Span]:
    """Overlapping spans are readings of ONE mention ("शाम 5 बजे" also
    contains "5 बजे"): keep the best-scoring reading of each mention, best
    mention first."""
    kept: list[_Span] = []
    for s in sorted(spans, key=score, reverse=True):
        if not any(s.overlaps(k) for k in kept):
            kept.append(s)
    return kept


def _time_value(s: _Span):
    p = s.parsed
    return (p.kind, p.candidates, p.period if p.kind == "period" else None)


def extract_day(text, today: date | None = None) -> str | None:
    """The one spoken day expression in ``text``, as said — or None.

    Every candidate span is read against ``today`` (default: now in the
    default zone); negated spans are dropped ("कल नहीं परसों" → परसों, "not
    tomorrow, Monday" → Monday); a resolvable day beats one the parser cannot
    place ("next week"), which is still returned alone so validation can ask
    for a specific day. Two different resolvable days ("कल या परसों") give
    None, so the flow asks instead of picking one.
    """
    # English words written in the script of the call ("नेक्स्ट मंडे",
    # "నెక్స్ట్ మండే") are read in their Latin spelling; what is returned is
    # still what the caller said.
    raw, said = _more.latin_view(_local.modern_chillu(fold_text(text)), _local.KNOWN)
    if _local.has_evidence(raw):
        result = _pack_day(_ascii_digits(raw), today or now_in(DEFAULT_TIMEZONE).date())
        if not result:
            return None
        (a, b), _ = result
        return said(a, b)
    today = today or now_in(DEFAULT_TIMEZONE).date()
    # A number that belongs to a time expression ("शाम 5 को") is not a day.
    clock_spans = [(a, b) for a, b, span in _candidate_spans(raw, _TIME_CAPTURE_RE)
                   if parse_time(span).kind in ("exact", "ambiguous")]
    spans: list[_Span] = []
    candidates = _candidate_spans(raw, _LEGACY_DAY_CAPTURE_RE)
    if _refused_beside(raw, candidates):
        return None
    negated = _negated_ranges(raw, candidates)
    # A day that is only a limit ("सोमवार के बाद", "after Monday") is not the
    # visit day — and neither is a shorter reading inside it.
    limits = [wide for a, b, _ in candidates if (wide := _limit_around(raw, a, b))]
    for start, end, span in candidates:
        if _inside(start, end, negated) or _inside(start, end, limits):
            continue
        if any(start < b and a < end for a, b in clock_spans):
            continue
        spans.append(_Span(start, end, span, parse_day(span, today)))
    spans = _drop_corrected(raw, spans)
    if not spans:
        # Returned whole, so validation asks which day instead of silence.
        return said(*limits[0]).strip() if limits else None
    rank = {"ok": 3, "past": 2, "invalid": 2, "unknown": 1}
    mentions = _mentions(spans, lambda s: (len(s.text), rank[s.parsed.kind]))   # fullest reading per mention
    best, *others = sorted(mentions, key=lambda s: (rank[s.parsed.kind], len(s.text)), reverse=True)
    for s in others:
        if s.parsed.kind == "unknown":
            continue   # "next week … Monday": the vague one is refined, not contradicted
        if best.parsed.kind == "ok" and s.parsed.kind == "past" and _PAST_DAY_RE.match(s.text):
            continue   # "पिछले सोमवार नहीं आए, इस शनिवार आइए": the past one is the story
        if (s.parsed.kind, s.parsed.value) != (best.parsed.kind, best.parsed.value):
            return None
    # "अगले हफ्ते आ जाइए, शुक्रवार को": the week said apart still decides
    # which Friday, so the two are kept and read together.
    week = next((s for s in others if _NEXT_WEEK_RE.fullmatch(s.text) or _THIS_WEEK_RE.fullmatch(s.text)), None)
    if week is not None and best.parsed.kind == "ok" and _weekday_named(_norm(best.text)) is not None:
        a, b = min(best.start, week.start), max(best.end, week.end)
        if parse_day(raw[a:b], today).kind in ("ok", "past"):
            return said(a, b).strip()
    return said(best.start, best.end).strip()


# ── spoken forms of resolved values ──────────────────────────────────────────
#
# A confirmation that repeats the caller's words cannot expose a wrong month
# ("10 तारीख" said on the 19th is next month's 10th). These render the
# RESOLVED date and time the way a person says them, so the readback states
# the weekday and month ("शुक्रवार, 24 अक्टूबर को शाम 5 बजे") and a
# misunderstanding is caught by the customer. Nothing is invented: the
# weekday is computed from the resolved date, the time from the normalized
# clock value.

_WEEKDAYS_HI = ("सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार")
_WEEKDAYS_EN = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_MONTHS_HI = ("जनवरी", "फरवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर")
_MONTHS_EN = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")
_WINDOW_HI = {"morning": "सुबह", "afternoon": "दोपहर", "evening": "शाम", "night": "रात"}


def spoken_day(d: date, today: date, lang: str) -> str:
    """"कल" / "परसों" for the next two days, else weekday + date (+ year when
    it differs): "शुक्रवार, 24 अक्टूबर को" / "on Friday, 24 October"."""
    delta = (d - today).days
    hi = (lang or "hi").split("-")[0].lower() != "en"
    local = _local.vocabulary(lang)
    if local:
        if 0 <= delta <= 2:
            return local.relative[delta]
        pack = _lang.get(lang)
        weekday = pack.weekday_words[d.weekday()][0] + local.weekday_tail
        month = (local.spoken_months.split()[d.month - 1] if local.spoken_months
                 else pack.month_words[d.month][0])
        year = f"{d.year} " if d.year != today.year else ""
        return f"{weekday}, {year}" + local.date_format.format(month=month, day=d.day)
    if delta == 0:
        return "आज" if hi else "today"
    if delta == 1:
        return "कल" if hi else "tomorrow"
    if delta == 2:
        return "परसों" if hi else "day after tomorrow"
    year = f" {d.year}" if d.year != today.year else ""
    if hi:
        return f"{_WEEKDAYS_HI[d.weekday()]}, {d.day} {_MONTHS_HI[d.month - 1]}{year} को"
    return f"on {_WEEKDAYS_EN[d.weekday()]}, {d.day} {_MONTHS_EN[d.month - 1]}{year}"


def _period_of(hour: int) -> str:
    if hour < 4:
        return "night"
    if hour < 12:
        return "morning"
    if hour < 16:
        return "afternoon"
    if hour < 20:
        return "evening"
    return "night"


def spoken_time(normalized: str, lang: str) -> str:
    """"शाम 5 बजे" / "शाम साढ़े 4 बजे" / "सुबह 10 बजकर 20 मिनट" / "शाम" (a
    window); "at 5 PM" / "at 4:30 PM" / "in the evening". '' for no time."""
    text = str(normalized or "").strip().lower()
    hi = (lang or "hi").split("-")[0].lower() != "en"
    if not text:
        return ""
    local = _local.vocabulary(lang)
    if local:
        labels = {k: v.split()[0] for k, v in zip(_local.PERIODS, local.periods)}
        if text in labels:
            return labels[text]
        hour, minute = map(int, text.split(":"))
        h = hour % 12 or 12
        period = labels[_period_of(hour)]
        unit = local.units.split()[0]
        if minute == 30:
            halves = local.halves.split()
            if h <= len(halves):
                clock = halves[h-1]
                if local.half_includes_unit:
                    return f"{period} {clock}"
            else:
                clock = f"{local.half_prefix} {h}"
        else:
            clock = f"{h}:{minute:02}" if minute else str(h)
        return f"{period} {clock} {unit}"
    if text in PERIOD_WORDS:
        return _WINDOW_HI[text] if hi else f"in the {text}"
    hour, minute = (int(part) for part in text.split(":"))
    h12 = hour % 12 or 12
    if not hi:
        suffix = "AM" if hour < 12 else "PM"
        return f"at {h12} {suffix}" if minute == 0 else f"at {h12}:{minute:02d} {suffix}"
    period = _WINDOW_HI[_period_of(hour)]
    if minute == 0:
        return f"{period} {h12} बजे"
    if minute == 30:
        if h12 == 1:
            return f"{period} डेढ़ बजे"
        if h12 == 2:
            return f"{period} ढाई बजे"
        return f"{period} साढ़े {h12} बजे"
    if minute == 15:
        return f"{period} सवा {h12} बजे"
    if minute == 45:
        return f"{period} पौने {h12 % 12 + 1} बजे"
    return f"{period} {h12} बजकर {minute} मिनट"


# ── verdict ──────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Verdict:
    ok: bool
    reason: str | None = None   # day_past | day_invalid | day_unclear | time_past | time_ambiguous | time_unclear | time_invalid
    clear: tuple[str, ...] = field(default_factory=tuple)


def normalize_time(t: TimeResult) -> str:
    """``HH:MM`` (24-hour) for an exact time, the period name for a window
    (``morning`` | ``afternoon`` | ``evening`` | ``night``), '' otherwise —
    a window is never turned into a clock time."""
    if t.kind == "exact" and t.candidates:
        return "%02d:%02d" % divmod(t.candidates[0] % (24 * 60), 60)
    if t.kind == "period" and t.period in PERIOD_WORDS:
        return t.period
    return ""


@dataclass(frozen=True)
class VisitResolution:
    """What the parser made of a spoken day/time pair against ``now``."""
    ok: bool
    reason: str | None = None
    day: DayResult = field(default_factory=lambda: DayResult("unknown"))
    time: TimeResult = field(default_factory=lambda: TimeResult("unknown"))

    @property
    def iso_date(self) -> str:
        """``YYYY-MM-DD`` of the resolved day ('' when none was resolved)."""
        return self.day.value.isoformat() if self.day.kind == "ok" and self.day.value else ""

    @property
    def normalized_time(self) -> str:
        return normalize_time(self.time)


def resolve_visit(day_text, time_text, now: datetime, *,
                  accept_unparsed_day: bool = False) -> VisitResolution:
    """Parse and judge a spoken day/time against ``now`` (zone-aware).

    A day the parser cannot read ("next week", "agle hafte") is
    ``day_unclear`` — the flow asks for a specific day rather than confirming
    an unverified one — unless ``accept_unparsed_day`` opts into the old
    accept-as-spoken behaviour. An EMPTY day is simply "not given yet": a
    time said with it is read on its own (it cannot be judged against the
    clock, but a bare hour or an unreadable time is still asked again). A
    day that was said but not resolved keeps the time unread.
    """
    today = now.date()
    day = parse_day(day_text, today)
    if day.kind == "invalid":
        return VisitResolution(False, "day_invalid", day)
    if day.kind == "past":
        return VisitResolution(False, "day_past", day)
    if day.kind == "unknown" and _norm(day_text) and not accept_unparsed_day:
        return VisitResolution(False, "day_unclear", day)
    if not _norm(time_text) or (day.kind != "ok" and _norm(day_text)):
        return VisitResolution(True, None, day)
    t = parse_time(time_text)
    if t.kind == "invalid":
        return VisitResolution(False, "time_invalid", day, t)
    if t.kind == "unknown":
        return VisitResolution(False, "time_unclear", day, t)   # said, not understood: ask, never guess
    if day.kind != "ok":
        # No day at all: nothing to compare the time with, but a bare hour
        # is as unusable here as on a day — ask morning or evening.
        if t.kind == "ambiguous":
            return VisitResolution(False, "time_ambiguous", day, t)
        return VisitResolution(True, None, day, t)
    is_today = day.value == today
    now_minutes = now.hour * 60 + now.minute
    if t.kind == "ambiguous":
        # A bare hour is never accepted: morning or evening is asked on any
        # day; when both readings are already gone today it is simply past.
        if is_today and all(c <= now_minutes for c in t.candidates):
            return VisitResolution(False, "time_past", day, t)
        return VisitResolution(False, "time_ambiguous", day, t)
    if not is_today:
        return VisitResolution(True, None, day, t)
    if t.kind == "exact" and t.candidates[0] <= now_minutes:
        return VisitResolution(False, "time_past", day, t)
    if t.kind == "period" and _PERIOD_ENDS.get(t.period, 24 * 60) <= now_minutes:
        return VisitResolution(False, "time_past", day, t)
    return VisitResolution(True, None, day, t)


def validate_visit(day_text, time_text, now: datetime, *,
                   accept_unparsed_day: bool = False) -> tuple[bool, str | None]:
    """(ok, reason) for a spoken day/time — see :func:`resolve_visit`."""
    r = resolve_visit(day_text, time_text, now, accept_unparsed_day=accept_unparsed_day)
    return r.ok, r.reason


def _first_filled(slots: dict, names: list) -> str:
    for name in names:
        value = slots.get(str(name))
        if value is not None and str(value).strip():
            return str(value)
    return ""


def pending_time_variable(config: dict) -> str:
    """Slot that holds a refused bare hour while its morning/evening is asked."""
    time_vars = [str(v) for v in (config.get("timeVariables") or []) if str(v).strip()]
    return str(config.get("pendingTimeVariable") or (f"{time_vars[0]}_pending" if time_vars else ""))


def unsafe_visit(text, locale, *, pending=""):
    """Veto the entire turn before either the primary or companion slot changes."""
    with _local.workflow_languages(locale):
        t = _seen(_norm(text))
        if not _local.has_evidence(t):
            # Keep the legacy reader for a legacy answer. A pending native
            # hour still needs protection from a bounded clarification, and
            # an explicit AM/PM cannot contradict its own stated window.
            native_pending = _is_local(pending)
            if not (_local.enabled(locale) or native_pending):
                return False
            clocks = list(_TIME_CAPTURE_RE.finditer(t))
            if not clocks:
                return False
            if native_pending and _local.blocked(
                    _local.mask(t, [m.span() for m in clocks], "#")):
                return True
            for m in clocks:
                if _AMPM_RE.search(m[0]):
                    clock = _read_clock(m[0], False)
                    if (clock.kind == "exact" and clock.period
                            and _period_of(clock.candidates[0] // 60) != clock.period):
                        return True
            return False
        return _unsafe_pack_visit(_ascii_digits(t))


def _unsafe_pack_visit(t):
    hits, invalid = _clock_parts(t)
    if invalid or _bad_clock(hits):
        return True
    rest = _local.mask(t, hits, "#")
    if _local.DATE.search(rest) or _DAY_CAPTURE_RE.search(rest):
        day = _resolve_pack_day(t, now_in(DEFAULT_TIMEZONE).date(), hits)
        return day is None or day[1].value is None
    return bool(_local.unknown_month(rest) or _LEGACY_MONTH.search(rest))


def validate_ask(config: dict, slots: dict, now: datetime | None = None) -> Verdict:
    """Apply a node's ``validation`` config to the slots as they stand.

    Mutates the pending-hour slot — a bare hour refused as ``time_ambiguous``
    is parked there, and a later bare period answer ("शाम", "PM") is composed
    with it into every time slot, so the caller's clarification completes the
    time instead of replacing it — and the optional normalized companions
    (``normalizedDayVariable`` / ``normalizedTimeVariable``): written from
    the resolution whenever a day is accepted ('' time for a day alone),
    cleared on every rejection. ``spokenVariables`` ({"day": name, "time":
    name, "languages": ["hi", "en"]}) adds ``<name>_<lang>`` companions with
    the resolved values as a person says them (:func:`spoken_day`,
    :func:`spoken_time`) for the confirmation readback. The caller's own
    slots are never rewritten.
    """
    if not isinstance(config, dict) or config.get("type") != VALIDATION_TYPE:
        return Verdict(True)
    day_vars = [str(v) for v in (config.get("dayVariables") or []) if str(v).strip()]
    time_vars = [str(v) for v in (config.get("timeVariables") or []) if str(v).strip()]
    normalized = tuple(
        str(config.get(key) or "").strip()
        for key in ("normalizedDayVariable", "normalizedTimeVariable")
    )
    spoken = config.get("spokenVariables") if isinstance(config.get("spokenVariables"), dict) else {}
    spoken_langs = [str(l) for l in (spoken.get("languages") or ["hi", "en"]) if str(l).strip()]
    spoken_vars = [(str(spoken.get("day") or ""), str(spoken.get("time") or ""), lang) for lang in spoken_langs]
    companions = tuple(n for n in normalized if n) + tuple(
        f"{name}_{lang}" for day, time, lang in spoken_vars for name in (day, time) if name)
    pending_var = pending_time_variable(config)
    pending = str(slots.get(pending_var) or "").strip() if pending_var else ""
    time_text = _first_filled(slots, time_vars)
    if pending and time_text:
        composed = compose_time(time_text, pending)
        if not composed and _is_local(f"{pending} {time_text}") and parse_time(time_text).kind == "period":
            return Verdict(False, "time_unclear", tuple(time_vars) + companions)
        if composed:
            for name in time_vars:
                slots[name] = composed
            time_text = composed
        slots.pop(pending_var, None)   # consumed, or superseded by a full time
    current = now or now_in(config.get("timezone") or DEFAULT_TIMEZONE)
    resolved = resolve_visit(
        _first_filled(slots, day_vars), time_text, current,
        accept_unparsed_day=config.get("acceptUnparsedDay") is True,
    )
    if resolved.ok:
        if resolved.iso_date or resolved.normalized_time:
            # A resolved day (with or without a time), or a time said without
            # any day: the companions say exactly what was resolved, '' for
            # the half that was not given.
            for name, value in zip(normalized, (resolved.iso_date, resolved.normalized_time)):
                if name:
                    slots[name] = value
            for day_name, time_name, lang in spoken_vars:
                if day_name and resolved.iso_date:
                    slots[f"{day_name}_{lang}"] = spoken_day(resolved.day.value, current.date(), lang)
                if time_name:
                    slots[f"{time_name}_{lang}"] = spoken_time(resolved.normalized_time, lang)
        return Verdict(True)
    reason = resolved.reason or "day_unclear"
    if reason == "time_ambiguous" and pending_var and time_text:
        slots[pending_var] = time_text
        # Keep a confirmed local day while the caller clarifies AM or PM.
        if normalized[0] and resolved.iso_date and _is_local(_first_filled(slots, day_vars)):
            slots[normalized[0]] = resolved.iso_date
            companions = tuple(n for n in companions if n != normalized[0])
    clear = tuple(day_vars if reason.startswith("day_") else time_vars) + companions
    return Verdict(False, reason, clear)


# ``day_missing`` is not a rejection: the turn carried a time but no day (the
# ask's own slot is still empty), so the flow keeps the time and asks for the
# day instead of handing the turn to the model.
_DEFAULT_REPLIES = {
    "day_unclear": {
        "en": "I did not quite catch the date. Please tell me the day, for example tomorrow, the day after, or a specific date.",
        "hi": "मुझे date ठीक से समझ नहीं आई। आप दिन बताइए, जैसे कल, परसों, या कोई तारीख।",
    },
    "day_missing": {
        "en": "Noted the time. And on which day would you like the visit, for example tomorrow or the day after?",
        "hi": "समय note कर लिया। और visit किस दिन करवाना चाहेंगे, जैसे कल या परसों?",
    },
    "day_past": {
        "en": "That date has already passed. Please tell me an upcoming date, for example tomorrow or the day after.",
        "hi": "ये date निकल चुकी है। आप आने वाली कोई date बताइए, जैसे कल या परसों।",
    },
    "day_invalid": {
        "en": "That does not seem to be a valid date. Please tell me the date again, for example tomorrow or the day after.",
        "hi": "ये date सही नहीं लग रही। आप date फिर से बताइए, जैसे कल या परसों।",
    },
    "time_past": {
        "en": "That time today has already passed. Please tell me a later time today, or another day.",
        "hi": "आज का वो समय निकल चुका है। आप आज का कोई बाद का समय बताइए, या कोई और दिन।",
    },
    "time_ambiguous": {
        "en": "Is that in the morning or in the evening? Please tell me, for example 4 PM.",
        "hi": "ये समय सुबह का है या शाम का? आप बताइए, जैसे शाम 4 बजे।",
    },
    "time_unclear": {
        "en": "I could not understand that time. Please tell me the time again, for example 4 PM.",
        "hi": "ये समय समझ नहीं आया। आप समय फिर से बताइए, जैसे शाम 4 बजे।",
    },
    "time_invalid": {
        "en": "I could not understand that time. Please tell me the time again, for example 4 PM.",
        "hi": "ये समय समझ नहीं आया। आप समय फिर से बताइए, जैसे शाम 4 बजे।",
    },
}


def rejection_reply(config: dict, reason: str, lang: str) -> str:
    """The configured reply for a rejection reason (``replyByLanguage``),
    else the language pack default, with the legacy fallback for other locales."""
    locale = (lang or "").split("-")[0].lower() or "hi"
    configured = ((config or {}).get("replyByLanguage") or {}).get(reason) or {}
    if isinstance(configured, dict):
        text = configured.get(locale) or configured.get("hi") or configured.get("en")
        if text:
            return str(text)
    elif isinstance(configured, str) and configured.strip():
        return configured
    local = _local.vocabulary(locale)
    if local:
        key = "time_unclear" if reason == "time_invalid" else reason
        if key in _local.REASONS:
            return local.replies[_local.REASONS.index(key)]
    defaults = _DEFAULT_REPLIES.get(reason) or {}
    return defaults.get(locale) or defaults.get("hi") or ""


__all__ = [
    "DEFAULT_TIMEZONE", "VALIDATION_TYPE", "DayResult", "TimeResult", "Verdict", "VisitResolution",
    "HOUR_WORDS", "HOUR_WORDS_HI", "HOUR_WORDS_ROMAN", "HOUR_WORDS_EN", "FRACTION_WORDS",
    "SPECIAL_TIMES", "MINUTE_WORDS_EN", "MINUTE_WORDS_HI", "PERIOD_WORDS", "DAY_WORDS_ROMAN",
    "DAY_WORDS_HI", "ORDINAL_WORDS_EN", "DAY_WORDS", "fold_text",
    "now_in", "parse_day", "parse_time", "normalize_time", "compose_time", "resolve_visit",
    "validate_visit", "validate_ask", "pending_time_variable", "rejection_reply",
    "time_capture_regex", "day_capture_regex", "extract_time", "extract_day",
    "spoken_day", "spoken_time",
]
