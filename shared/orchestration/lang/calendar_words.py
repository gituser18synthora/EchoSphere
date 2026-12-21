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
