"""Spoken visit vocabulary. Lists of numbers start at one, periods at morning."""
from dataclasses import dataclass


@dataclass(frozen=True)
class CalendarWords:
    numbers: str
    periods: tuple[str, str, str, str]
    units: str
    minutes: str
    halves: str
    half_prefix: str
    month_endings: str
    weekday_endings: str
    date_endings: str
    links: str
    past: str
    ranges: str
    relative: tuple[str, str, str]
    date_format: str
    replies: tuple[str, str, str, str, str, str, str]
    weekday_tail: str = ""
    half_includes_unit: bool = False
    spoken_months: str = ""
    number_variants: tuple[tuple[str, int], ...] = ()
    half_variants: tuple[tuple[str, int], ...] = ()
    fractions: tuple[tuple[str, int], ...] = ()
    half_ending: str = ""
    # Replace a final vowel sign with the ordinal ending.
    ordinal_change: tuple[str, str] = ("", "")
    # Compound stems for twenty and thirty before a separate unit word.
    tens: tuple[str, str] = ("", "")
    ordinal_units: str = ""
    day_cases: str = ""
    declines: str = ""
    bound_endings: str = ""
    exclusion: str = ""
    bound_unit: str = ""
    month_variants: tuple[tuple[str, int], ...] = ()
    # "two days later", "after a week": the unit words, the word after them,
    # and a count written into the week word ("ഒരാഴ്ച").
    count_days: str = ""
    count_weeks: str = ""
    counted_weeks: tuple[tuple[str, int], ...] = ()
    after_count: str = ""
    # "next" and "this" before a week or a month.
    coming: str = ""
    current: str = ""


def modern_chillu(text: str) -> str:
    """Fold Malayalam consonant + virama + ZWJ before computing spans."""
    for old, new in zip("ണനരലളക", "ൺൻർൽൾൿ"):
        text = text.replace(old + "്‍", new)
    return text


MIXED_REFUSALS = ("नहीं नही मत ना nahi nahin nahee nhi mat not no nope never cannot cancel refuse "
                  "don't can't won't doesn't wouldn't except excluding")
MIXED_BOUNDS = "पहले बाद तक से pehle baad tak se"
MIXED_CONNECTORS = "या ya or to"
YEAR_NOUN_WORDS = ("year", "साल", "वर्ष", "saal")
