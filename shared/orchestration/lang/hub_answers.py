"""Positive replacement requests on inferred option menus."""
import re

_CHANGE_TO = re.compile(r"^(?:please\s+)?(?:change|switch|update)(?:\s+it)?\s+to\s+", re.I)
_WANTED = {"kn": "ಬೇಕು", "te": "కావాలి", "ml": "വേണം", "ta": "வேண்டும்", "gu": "જોઈએ"}


def requests_replacement(text: str, code: str) -> bool:
    """Require an explicit request in addition to the configured attribute match."""
    words = text.strip().rstrip(".!").split()
    return bool(_CHANGE_TO.match(text.strip()) or (len(words) > 1 and words[-1] == _WANTED.get(code)))
