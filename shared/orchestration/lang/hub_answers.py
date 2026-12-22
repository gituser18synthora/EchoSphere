"""Positive replacement requests on inferred option menus."""
import re

_CHANGE_TO = re.compile(r"^(?:please\s+)?(?:change|switch|update)(?:\s+it)?\s+to\s+", re.I)
_WANTED = {"kn": "ಬೇಕು", "te": "కావాలి", "ml": "വേണം", "ta": "வேண்டும்", "gu": "જોઈએ"}


def requests_replacement(text: str, code: str) -> bool:
    """Require an explicit request in addition to the configured attribute match."""
    return bool(replacement_value(text, code))


def replacement_value(text: str, code: str) -> str:
    """Only the requested phrase can supply a correction."""
    words = text.rstrip(" .!।").split()
    if words and words[-1].lower() == "please":
        words.pop()
    phrase = " ".join(words).rstrip(" .!।")
    if _CHANGE_TO.match(phrase):
        phrase = _CHANGE_TO.sub("", phrase)
    elif len(words) > 1 and words[-1].rstrip(".!।") in (_WANTED.get(code), _CHANGE.get(code)):
        phrase = " ".join(words[:-1])
    else:
        return ""
    # A mention in an earlier statement is not the requested value.
    return re.split(r"[.!।]|\bbut\b", phrase, flags=re.I)[-1].strip()


_CHANGE = {"te": "మార్చండి", "kn": "ಬದಲಿಸಿ", "ml": "മാറ്റൂ", "ta": "மாற்றவும்", "gu": "બદલો"}


def rejected_attribute(text, config):
    """Check the excluded phrase with the same matcher used by alsoCapture."""
    rejected = re.search(r"\bnot\s+(.+?)(?:\s+but\b|$)", text, re.I)
    variable = config.get("correctionCaptureVariable")
    if not rejected or not variable:
        return False
    from shared.orchestration.entity_extractor import extract_entity

    for spec in config.get("alsoCapture") or ():
        if isinstance(spec, dict) and spec.get("variable") == variable:
            entity = spec.get("entity")
            if isinstance(entity, dict) and extract_entity(
                rejected[1], {"name": variable, **entity}
            ).get("matched"):
                return True
    return False
