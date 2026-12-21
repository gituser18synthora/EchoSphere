"""Complete local calendar expressions, with offsets into the digit-folded input."""
import re

from . import lang
from .lang.calendar_words import MIXED_BOUNDS, MIXED_REFUSALS, modern_chillu
from .lang.scripts import CHILLU_LETTERS, INDIC_LETTERS, VIRAMAS, word_stems

PACKS = [p for p in lang.packs() if p.calendar]
LOCAL = re.compile("[" + "".join(p.letters for p in PACKS) + "]")
LEFT = rf"(?<![a-zA-Z{INDIC_LETTERS}])"
RIGHT = rf"(?![a-zA-Z{INDIC_LETTERS}])"
PERIODS = ("morning", "afternoon", "evening", "night")
REASONS = ("day_unclear", "day_missing", "day_past", "day_invalid",
           "time_past", "time_ambiguous", "time_unclear")


def vocabulary(locale):
    pack = lang.get(locale)
    return pack.calendar if pack else None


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
DAY = rf"{NUMBER}(?:[ –-]*{ORD})?(?:\s*{NOUN})?{RIGHT}"
YEAR = r"(?:,?\s*(?P<year>\d{4})(?!\d))?"
# A bare digit may touch the month. Never strip the beginning of a longer number.
DATE = re.compile(
    LEFT + r"(?<!\d)(?:(?:" +
    rf"(?:(?P<prefix_year>\d{{4}})\s+)?(?:(?P<first>{NUMBER})(?:[ –-]*{ORD})?(?:\s*{NOUN})?\s*(?P<month>{MONTH})"
    rf"|(?P<leading>{MONTH})\s+(?P<last>{DAY}))"
    rf"|(?P<single>{NUMBER})(?:[ –-]*{ORD})?\s*{NOUN}{RIGHT}"
    rf"){YEAR}|(?P<relative>{alt(RELATIVE)}){RIGHT}|(?P<weekday>{alt(WEEKDAYS)}){RIGHT})"
)
EXPLICIT = re.compile(LEFT + MONTH + rf"|{LEFT}{LINK}{RIGHT}|(?<!\d)\d{{4}}(?!\d)")
NEG = alt({w for p in PACKS for w in p.negation_words | p.bare_no} | set(words("declines")) | set(MIXED_REFUSALS.split()))
REFUSAL = re.compile(LEFT + NEG + RIGHT, re.I)
BOUND = re.compile(alt(words("bound_endings")) + RIGHT)
STOP = re.compile(LEFT + alt(words("past") + words("ranges") +
                  [w for p in PACKS for w in p.alternative_words] +
                  MIXED_BOUNDS.split() + ["last", "previous", "or", "yesterday", "to"]) + RIGHT, re.I)


def blocked(text):
    if REFUSAL.search(text) or BOUND.search(text):
        return True
    # An infinitive in a booking request is not an interval.
    return bool(STOP.search(re.sub(r"\bto\s+(?=book\b)", "", text, flags=re.I)))


MONTH_STEM = re.compile(LEFT + alt(stem for p in PACKS for group in p.month_words.values()
                                  for w in group for stem in word_stems(w) if len(stem) >= 3))
# Catch internal misspellings as well as unknown inflections. Do not
# classify short ordinary words by a one- or two-letter month prefix.
_LONG_MONTHS = {w for p in PACKS for group in p.month_words.values() for w in group if len(w) >= 5}
_MONTH_PREFIXES = {w[:4] for w in _LONG_MONTHS}
_MONTH_TAILS = {w[-5:] for w in _LONG_MONTHS if len(w) >= 6}
_MONTH_TOKENS = re.compile(rf"[{INDIC_LETTERS}a-z]{{4,}}", re.I)
_EN_MONTH = re.compile(r"^(?:janu|febr|marc|apri|june|july|augu|sept|octo|nove|dece)", re.I)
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
TOKEN = re.compile(NUMBER)
WEEKDAY_NAMES = "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split()


def key(token):
    return " ".join(token.split())


def day_expression(text, other_months, legacy, reserved):
    """Collect disjoint native and legacy mentions before choosing a date."""
    rest = mask(text, reserved, "#")
    if UNBOUND.search(rest):
        return None
    dates = list(DATE.finditer(rest))
    residue = mask(rest, [m.span() for m in dates], "#")
    # The legacy pattern is large. No need to scan a fully allocated turn.
    others = list(legacy.finditer(residue)) if residue.strip("# ,.!?") else []
    residue = mask(residue, [m.span() for m in others]).strip("# ,.!?")
    if residue and (EXPLICIT.search(residue) or other_months.search(residue) or unknown_month(residue)):
        return None
    if not dates and not others:
        return None
    if re.search(r"\d", residue) or EXTRA_NUMBER.search(residue):
        return None
    mentions = [(m.span(), m[0]) for m in others]
    for m in dates:
        year = m["prefix_year"] or m["year"]
        if year and (int(year) < 1000 or m["single"] or (m["prefix_year"] and m["year"])):
            return None
        if m["relative"]:
            value = ("today", "tomorrow", "day after tomorrow")[RELATIVE[key(m["relative"])]]
        elif m["weekday"]:
            value = WEEKDAY_NAMES[WEEKDAYS[key(m["weekday"])]]
        else:
            token = key(TOKEN.match(m["first"] or m["last"] or m["single"])[0])
            number = DAY_NUMBERS.get(token, token)
            if m["single"]:
                value = f"{number} tarikh"
            else:
                month = MONTHS[(m["month"] or m["leading"]).split()[0]]
                value = f"{number}/{month}" + (f"/{year}" if year else "")
        mentions.append((m.span(), value))
    mentions.sort()
    return mentions
