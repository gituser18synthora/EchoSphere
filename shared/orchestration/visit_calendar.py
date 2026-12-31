"""Complete local calendar expressions, with offsets into the digit-folded input."""
import re
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar

from . import lang
from .lang.calendar_words import MIXED_BOUNDS, MIXED_CONNECTORS, MIXED_REFUSALS, modern_chillu
from .lang.scripts import CHILLU_LETTERS, INDIC_LETTERS, VIRAMAS, word_stems

PACKS = [p for p in lang.packs() if p.calendar]
LOCAL = re.compile("[" + "".join(p.letters for p in PACKS) + "]")
_SCRIPTS = {p.code: re.compile(f"[{p.letters}]") for p in PACKS}
_LANGUAGES = ContextVar("visit_languages", default=None)
LEFT = rf"(?<![a-zA-Z{INDIC_LETTERS}])"
RIGHT = rf"(?![a-zA-Z{INDIC_LETTERS}])"
PERIODS = ("morning", "afternoon", "evening", "night")
REASONS = ("day_unclear", "day_missing", "day_past", "day_invalid",
           "time_past", "time_ambiguous", "time_unclear")


def vocabulary(locale):
    pack = lang.get(locale)
    return pack.calendar if pack else None


@contextmanager
def configured_languages(locales):
    """Limit every nested capture and validation to this call, including async graph steps."""
    codes = frozenset(p.code for code in locales if (p := lang.get(code)) and p.calendar)
    token = _LANGUAGES.set(codes)
    try:
        yield
    finally:
        _LANGUAGES.reset(token)


def workflow_languages(locale):
    """Graph-only callers supply a single locale. A voice call already supplied its list."""
    return configured_languages([locale]) if _LANGUAGES.get() is None else nullcontext()


def enabled(locale):
    pack = lang.get(locale)
    codes = _LANGUAGES.get()
    return bool(pack and pack.calendar and (codes is None or pack.code in codes))


def alt(words):
    ordered = sorted(set(words), key=lambda w: (-len(w), w))
    return "(?:" + "|".join(re.escape(w).replace(r"\ ", r"\s+") for w in ordered) + ")"


def forms(words, endings):
    for word in words:
        yield word
        stems = word_stems(word)
        if len(word) <= 3 and word[-1] in CHILLU_LETTERS:
            stems.extend(word[:-1] + c for c in CHILLU_LETTERS[word[-1]])
        for stem in stems:
            for ending in endings.split():
                yield stem + ending
                if stem[-1] in VIRAMAS:
                    yield stem + "\u200c" + ending


def table(attr, suffix=None):
    return {word: n for p in PACKS for n, words in getattr(p, attr).items()
            for word in forms(words, getattr(p.calendar, suffix) if suffix else "")}


def words(field):
    return [w for p in PACKS for w in getattr(p.calendar, field).split()]


MONTHS = table("month_words", "month_endings")
WEEKDAYS = table("weekday_words", "weekday_endings")
RELATIVE = table("day_words")
NUMBERS = {w: n for p in PACKS for n, w in enumerate(p.calendar.numbers.split(), 1)}
HALVES = {w: n for p in PACKS for n, w in enumerate(p.calendar.halves.split(), 1)}
FRACTIONS = {}
for pack in PACKS:
    ending = pack.calendar.half_ending
    if ending:
        for n, word in enumerate(pack.calendar.halves.split(), 1):
            HALVES[word.removesuffix(ending)] = n
    FRACTIONS.update(pack.calendar.fractions)
    if pack.calendar.half_prefix:
        FRACTIONS[pack.calendar.half_prefix] = 30
    NUMBERS.update(pack.calendar.number_variants)
    HALVES.update(pack.calendar.half_variants)
DAY_NUMBERS = NUMBERS.copy()
for pack in PACKS:
    cal = pack.calendar
    MONTHS.update(cal.month_variants)
    if cal.spoken_months:
        MONTHS.update({w: i for i, w in enumerate(cal.spoken_months.split(), 1)})
    endings, replacement = cal.ordinal_change
    for n, word in enumerate(cal.numbers.split(), 1):
        if word[-1] in endings:
            DAY_NUMBERS[word[:-1] + replacement] = n
    units = dict(zip(cal.numbers.split()[:9], range(1, 10)))
    units.update((word, n) for word, n in cal.number_variants if n <= 9)
    units.update(zip(cal.ordinal_units.split(), range(1, 10)))
    DAY_NUMBERS.update(units)
    for base, stems in zip((20, 30), cal.tens):
        for stem in stems.split():
            for word, n in units.items():
                if base + n <= 31:
                    DAY_NUMBERS[f"{stem} {word}"] = base + n

PERIOD = {w: key for p in PACKS for key, group in zip(PERIODS, p.calendar.periods)
          for w in group.split()}
NOUN = alt(w for p in PACKS for w0 in p.date_words for w in forms([w0], p.calendar.date_endings))
LINK = alt(words("links"))
MONTH = alt(MONTHS) + RIGHT + rf"(?:\s+{LINK}{RIGHT})?"
ORD = alt([s.lstrip("-") for p in PACKS for s in p.ordinal_suffixes] + words("day_cases"))
NUMBER = rf"(?:\d{{1,2}}(?!\d)|{alt(DAY_NUMBERS)})"
# An English day beside a month or date word of the call's language
# ("first జనవరి", "second తేదీ").
_EN_UNITS = "one two three four five six seven eight nine".split()
_EN_ORDINAL_UNITS = "first second third fourth fifth sixth seventh eighth ninth".split()
EN_DAYS = {
    **{w: n for n, w in enumerate(_EN_UNITS + (
        "ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty").split(), 1)},
    **{w: n for n, w in enumerate(_EN_ORDINAL_UNITS + (
        "tenth eleventh twelfth thirteenth fourteenth fifteenth sixteenth seventeenth eighteenth "
        "nineteenth twentieth").split(), 1)},
    **{f"twenty {w}": 20 + n for words in (_EN_UNITS, _EN_ORDINAL_UNITS) for n, w in enumerate(words, 1)},
    "thirty": 30, "thirtieth": 30, "thirty one": 31, "thirty first": 31,
}
DAY_NUMBER = rf"(?:{NUMBER}|(?i:{alt(EN_DAYS)}))"
DAY = rf"{DAY_NUMBER}(?:[ –-]*{ORD})?(?:\s*{NOUN})?{RIGHT}"
# "two days later", "after a week" (today plus the count); "next week" and
# "this week", which decide which Friday "next week Friday" is; and a
# weekday that is over ("last Monday").
COUNT_UNITS = {**{w: 1 for w in words("count_days")}, **{w: 7 for w in words("count_weeks")}}
COUNTED = {w: n * 7 for p in PACKS for w, n in p.calendar.counted_weeks}
WHICH = {**{w: "next" for w in words("coming")}, **{w: "this" for w in words("current")}}
LATER = (rf"(?P<later>(?:(?P<count>{NUMBER})\s*(?P<per>{alt(COUNT_UNITS)})|(?P<counted>{alt(COUNTED)})){RIGHT}"
         rf"\s+{alt(words('after_count'))}{RIGHT})")
WEEK = rf"(?P<week>(?P<which>{alt(WHICH)}){RIGHT}\s+{alt(words('count_weeks'))}{RIGHT})"
GONE = rf"(?:(?P<gone>{alt(words('past'))}){RIGHT}\s+)?"
YEAR = r"(?:,?\s*(?P<year>\d{4})(?!\d))?"
# A bare digit may touch the month. Never strip the beginning of a longer number.
DATE = re.compile(
    LEFT + r"(?<!\d)(?:(?:" +
    rf"(?:(?P<prefix_year>\d{{4}})\s+)?(?:(?P<first>{DAY_NUMBER})(?:[ –-]*{ORD})?(?:\s*{NOUN})?\s*(?P<month>{MONTH})"
    rf"|(?P<leading>{MONTH})\s+(?P<last>{DAY}))"
    rf"|(?P<single>{DAY_NUMBER})(?:[ –-]*{ORD})?\s*{NOUN}{RIGHT}"
    rf"){YEAR}|{LATER}|{WEEK}|(?P<relative>{alt(RELATIVE)}){RIGHT}|{GONE}(?P<weekday>{alt(WEEKDAYS)}){RIGHT})"
)
MONTH_MODIFIER = re.compile(LEFT + rf"(?P<which>{alt(WHICH)}){RIGHT}\s+{LINK}{RIGHT}")
EXPLICIT = re.compile(LEFT + MONTH + rf"|{LEFT}{LINK}{RIGHT}|(?<!\d)\d{{4}}(?!\d)")
NEG = alt({w for p in PACKS for w in p.negation_words | p.bare_no}
          | set(words("declines") + words("exclusion") + MIXED_REFUSALS.split()))
REFUSAL = re.compile(LEFT + NEG + RIGHT, re.I)
BOUND = re.compile(alt(words("bound_endings")) + RIGHT)
BOUND_UNIT = re.compile(LEFT + alt(words("bound_unit")) + RIGHT)
FUSED_EXCLUSION = re.compile(LEFT + alt(
    day + p.calendar.exclusion for p in PACKS for group in p.day_words.values() for day in group
) + RIGHT)
PAST = re.compile(LEFT + alt(words("past") + ["last", "previous", "yesterday"]) + RIGHT, re.I)
_CONNECTOR = alt([w for p in PACKS for w in p.alternative_words] + MIXED_CONNECTORS.split())
_LIMIT = alt(words("ranges") + MIXED_BOUNDS.split())
_PREFIX = alt("before after by until till between from through within around deadline earlier later past".split())
_GAP = r"[\s,]*"
INTERVAL = re.compile(rf"#{_GAP}{_CONNECTOR}{_GAP}#", re.I)
LIMIT = re.compile(rf"{LEFT}(?:{_PREFIX}|{_LIMIT}){_GAP}#"
                   rf"|#{_GAP}(?:{_LIMIT}|{alt(words('after_count'))}|(?:at\s+the\s+)?latest|onwards?|earlier|later)"
                   rf"{RIGHT}", re.I)


def blocked(rest, original=""):
    """Each # run in the residue represents a reserved day or clock."""
    # An infinitive in a booking request is not an interval.
    return bool(REFUSAL.search(rest.replace("’", "'")) or PAST.search(rest)
                or BOUND.search(rest) or FUSED_EXCLUSION.search(original)
                or BOUND_UNIT.search(original) or INTERVAL.search(rest) or LIMIT.search(rest))


MONTH_STEM = re.compile(LEFT + alt(stem for p in PACKS for group in p.month_words.values()
                                  for w in group for stem in word_stems(w) if len(stem) >= 3))
# Catch internal misspellings as well as unknown inflections. Do not
# classify short ordinary words by a one- or two-letter month prefix.
_LONG_MONTHS = {w for p in PACKS for group in p.month_words.values() for w in group if len(w) >= 5}
_MONTH_PREFIXES = {w[:4] for w in _LONG_MONTHS}
_MONTH_TAILS = {w[-5:] for w in _LONG_MONTHS if len(w) >= 6}
_MONTH_TOKENS = re.compile(rf"[{INDIC_LETTERS}a-z]{{4,}}", re.I)
_EN_MONTH = re.compile(r"^(?:janu|febr|febuary$|marc|apri|june|july|augu|sept|octo|nove|dece)", re.I)
_UNUSED_NOUN = re.compile(LEFT + NOUN + RIGHT)


def unknown_month(rest):
    return bool(MONTH_STEM.search(rest) or _UNUSED_NOUN.search(rest) or any(
        word[:4] in _MONTH_PREFIXES or word[-5:] in _MONTH_TAILS or _EN_MONTH.match(word)
        for word in _MONTH_TOKENS.findall(rest)
    ))


UNIT = alt(words("units")) + RIGHT
MINUTE = alt(words("minutes")) + RIGHT
PART = alt(PERIOD) + RIGHT
EN_HOURS = {word: n for n, word in enumerate(
    "one two three four five six seven eight nine ten eleven twelve".split(), 1)}
HOUR = rf"(?:\d{{1,2}}(?:[:.]\d{{2}})?(?!\d)|{alt(w for w,n in NUMBERS.items() if n <= 12)}{RIGHT})"
CLOCK = re.compile(
    LEFT + r"(?<![\d:.])" +
    rf"(?:(?P<lead>{PART})\s*)?"
    rf"(?:(?P<half>{alt(HALVES)}){RIGHT}|(?P<prefix>{alt(FRACTIONS)})\s*(?P<base>{HOUR})"
    rf"|(?P<hour>{HOUR}|{alt(EN_HOURS)}(?=\s*{UNIT})))"
    rf"(?:\s*(?P<unit>{UNIT})(?:\s*(?P<minute>\d{{1,2}}|{alt(NUMBERS)})\s*{MINUTE})?)?"
    rf"(?:\s*(?P<ampm>[ap]\.?m\.?)(?![a-z])(?:\s*{UNIT})?)?", re.I)
TRAILING = re.compile(LEFT + rf"(?<![\d:.])(?P<hour>{HOUR})\s+(?P<part>{PART})")
BARE = re.compile(LEFT + PART)
UNBOUND = re.compile(LEFT + rf"(?:{UNIT}|{MINUTE})|\d:\d")
NUMERIC = re.compile(r"(?<!\d)(?:\d{4}-\d\d-\d\d|\d{1,2}[/-]\d{1,2}(?:[/-]\d{2,4})?)(?!\d)")
_NUMBERED_ORDINAL = re.compile(rf"(?<!\d)\d{{1,2}}[ –-]*{ORD}{RIGHT}")
_NAMED_MONTH = re.compile(LEFT + MONTH)
_LOCAL_SUFFIX = re.compile(rf"(?<=\d)[ –-]*{ORD}{RIGHT}")
_ADJACENT_WORD = re.compile(rf"[a-z{INDIC_LETTERS}]+\s*$", re.I)


def has_evidence(text):
    """Require the configured script *inside* a date or clock, not elsewhere in the turn."""
    if not LOCAL.search(text):
        return False
    codes = _LANGUAGES.get()
    if codes is not None and not any(_SCRIPTS[code].search(text) for code in codes):
        return False
    folded = modern_chillu(text)
    if folded.strip() in NUMBERS:
        return NUMBERS[folded.strip()] <= 12
    # Digit folding preserves offsets. Check the original spelling of each
    # operand so a native numeric date still belongs to the right calendar.
    digits = "".join(str(int(c)) if c.isdecimal() else c for c in folded)
    spans = [m.span() for pattern in (DATE, BARE, NUMERIC, _NUMBERED_ORDINAL, _NAMED_MONTH,
                                     FUSED_EXCLUSION, BOUND_UNIT)
             for m in pattern.finditer(digits)]
    spans.extend(m.span() for m in CLOCK.finditer(digits)
                 if m["unit"] or m["ampm"] or m["half"] or m["prefix"] or ":" in m[0] or "." in m[0])
    evidence = " ".join(folded[a:b] for a, b in spans)
    if not LOCAL.search(evidence):
        return False
    return codes is None or all(code in codes for code, script in _SCRIPTS.items()
                                if script.search(evidence))


def mask(text, matches, fill=" "):
    for a, b, *_ in matches:
        text = text[:a] + fill * (b-a) + text[b:]
    return text


def clocks(text):
    """Reserve anchored clocks only. A standalone number may belong to a date."""
    hits = []
    for m in CLOCK.finditer(text):
        hour = m["hour"] or ""
        if not any(m[k] for k in ("lead", "unit", "ampm", "half", "prefix")) and not re.search("[:.]", hour):
            continue
        if m["half"]:
            value = f'{HALVES[m["half"]]}:30'
        elif m["prefix"]:
            token = m["base"]
            offset = FRACTIONS[m["prefix"]]
            if ":" in token or "." in token:
                value = "99:99"
            else:
                base = int(NUMBERS.get(token, token))
                if offset < 0:
                    base = base - 1 or 12
                value = f"{base}:{offset % 60:02}"
        else:
            value = str(EN_HOURS.get(hour.lower(), NUMBERS.get(hour, hour)))
        if m["minute"]:
            if ":" in value or "." in value:
                value = "99:99"
            else:
                value += f':{int(NUMBERS.get(m["minute"], m["minute"])):02}'
        parts = [PERIOD.get(m["lead"]), value, m["ampm"]]
        hits.append((*m.span(), " ".join(x for x in parts if x)))
    # A following period can qualify an hour, but never steal a month-first
    # day. Reserve leading periods and explicitly marked clocks first.
    free = mask(text, hits, "#")
    free = mask(free, [m.span() for m in NUMERIC.finditer(free)], "#")
    for m in TRAILING.finditer(free):
        if any(d.start("last") == m.start() for d in DATE.finditer(free) if d["last"]):
            continue
        token = m["hour"]
        hits.append((*m.span(), f'{NUMBERS.get(token, token)} {PERIOD[m["part"]]}'))
    hits.extend((*m.span(), PERIOD[m[0]]) for m in BARE.finditer(mask(text, hits)))
    return sorted(hits)


TENS = [w for p in PACKS for stems in p.calendar.tens for w in stems.split()]
EXTRA_NUMBER = re.compile(LEFT + alt(list(DAY_NUMBERS) + TENS) + RIGHT)
TOKEN = re.compile(DAY_NUMBER)
# Every word of the vocabulary: none of them is an English word in disguise.
KNOWN = frozenset(
    token for table_ in (MONTHS, WEEKDAYS, RELATIVE, NUMBERS, DAY_NUMBERS, HALVES, FRACTIONS, PERIOD, COUNT_UNITS,
                         COUNTED, WHICH)
    for word in table_ for token in word.split()
) | frozenset(
    w for field in ("units", "minutes", "links", "past", "ranges", "after_count") for w in words(field)
) | frozenset(w for p in PACKS for w0 in p.date_words for w in forms([w0], p.calendar.date_endings))
WEEKDAY_NAMES = "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split()


def key(token):
    return " ".join(token.split())


def day_expression(text, other_months, legacy, reserved, month_modifier):
    """Collect disjoint native and legacy mentions before choosing a date."""
    rest = mask(text, reserved, "#")
    if UNBOUND.search(rest):
        return None
    dates = list(DATE.finditer(rest))
    residue = mask(rest, [m.span() for m in dates], "#")
    # The legacy pattern is large. No need to scan a fully allocated turn.
    others = list(legacy.finditer(residue)) if residue.strip("# ,.!?") else []
    residue = mask(residue, [m.span() for m in others], "#")
    modifiers = sorted(
        [(*m.span(), m[0]) for m in month_modifier.finditer(residue)]
        + [(*m.span(), WHICH[key(m["which"])] + " month") for m in MONTH_MODIFIER.finditer(residue)])
    if modifiers and (len(modifiers) != 1 or sum(bool(m["single"]) for m in dates) != 1):
        return None
    unallocated = mask(residue, modifiers, "#")
    residue = unallocated.strip("# ,.!?")
    if residue and (EXPLICIT.search(residue) or other_months.search(residue) or unknown_month(residue)):
        return None
    if not dates and not others:
        return None
    if re.search(r"\d", residue) or EXTRA_NUMBER.search(residue):
        return None
    # The legacy parser receives the number without its already vetted
    # local ordinal. Keep the complete caller spelling in the capture span.
    mentions = [(m.span(), _LOCAL_SUFFIX.sub("", m[0])) for m in others]
    for m in dates:
        start, end = m.span()
        year = m["prefix_year"] or m["year"]
        if year and (int(year) < 1000 or m["single"] or (m["prefix_year"] and m["year"])):
            return None
        if m["relative"]:
            value = ("today", "tomorrow", "day after tomorrow")[RELATIVE[key(m["relative"])]]
        elif m["weekday"]:
            value = ("last " if m["gone"] else "") + WEEKDAY_NAMES[WEEKDAYS[key(m["weekday"])]]
        elif m["later"]:
            count = key(m["count"]) if m["count"] else "1"
            days = int(DAY_NUMBERS.get(count, count)) * COUNT_UNITS[key(m["per"])] if m["per"] else COUNTED[m["counted"]]
            value = f"after {days} days"
        elif m["week"]:
            value = WHICH[key(m["which"])] + " week"
        else:
            token = key(TOKEN.match(m["first"] or m["last"] or m["single"])[0])
            number = DAY_NUMBERS.get(token, EN_DAYS.get(token.lower(), token))
            if m["single"]:
                value = f"{number} tarikh"
                if modifiers:
                    before, after, said = modifiers[0]
                    if after <= start and not rest[after:start].strip():
                        start = before
                    elif before >= end and rest[end:before].strip().lower() in ("", "of"):
                        end = after
                    else:
                        return None
                    value = f"{said} {value}"
                # A word still occupying the month position cannot be
                # discarded to make a bare day in the anchor month.
                elif _ADJACENT_WORD.search(unallocated[:start]):
                    return None
            else:
                month = MONTHS[(m["month"] or m["leading"]).split()[0]]
                value = f"{number}/{month}" + (f"/{year}" if year else "")
        mentions.append(((start, end), value))
    mentions.sort()
    return mentions
