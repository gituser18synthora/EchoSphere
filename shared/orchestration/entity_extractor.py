"""Deterministic entity extraction used by the intent/entity test consoles
and the runtime slot pre-fill. Regex- and lexicon-based — no LLM calls.

Masking: values of entities flagged sensitive (pii/masking_enabled) are
masked before they are returned to logs or transcripts.
"""

import functools
import re
from functools import lru_cache
from typing import Any

# Built-in patterns per data_type. Deliberately conservative: false negatives
# are recoverable in conversation, false positives are not.
_TYPE_PATTERNS: dict[str, str] = {
    "identifier": r"(?<![A-Za-z0-9])([A-Za-z]{0,4}\d[A-Za-z0-9]{3,31})(?![A-Za-z0-9])",
    "number": r"-?\d+(?:[.,]\d+)?",
    "integer": r"-?\d+",
    "decimal": r"-?\d+[.,]\d+",
    "date": r"\b(?:\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}-\d{2}-\d{2}|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]* \d{1,2}(?:,? \d{4})?)\b",
    "time": r"\b\d{1,2}(?::\d{2})?\s?(?:am|pm|hrs|hours)?\b",
    "duration": r"\b\d+\s?(?:minutes?|mins?|hours?|hrs?|days?|weeks?|months?|years?)\b",
    "currency": r"(?:₹|rs\.?|inr|\$|usd|€|eur)\s?\d+(?:[.,]\d+)*(?:\s?(?:lakhs?|crores?|thousand|k|million|m))?",
    "percentage": r"\b\d+(?:\.\d+)?\s?(?:%|percent)\b",
    "phone": r"(?<!\d)(\+?\d{10,15})(?!\d)",
    "email": r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}",
    "account_number": r"\b\d{9,18}\b",
    "policy_number": r"\b[A-Z]{2,4}[-/]?\d{6,12}\b",
    "claim_number": r"\b(?:CLM|CL|C)[-/]?\d{6,12}\b",
    "card_last4": r"\b(?:ending(?: in)?|last(?: four| 4)?(?: digits)?)\s*:?\s*(\d{4})\b",
}

_MASK = "•••"


def _mask_value(value: str, data_type: str) -> str:
    if data_type in ("card_last4",):
        return f"{_MASK}{value[-4:]}" if len(value) >= 4 else _MASK
    if len(value) > 4:
        return value[:2] + _MASK + value[-2:]
    return _MASK


# Data types whose values are digit sequences: for these, a failed match is
# retried on the spoken-number normalization of the utterance ("six zero one
# zero double one" / "छह शून्य…" / "6 0 1 0 1 1" → "601011"), so callers can
# dictate identifiers in any supported language. Explicit regex entities opt
# in the same way when their pattern visibly expects digits.
_DIGIT_DATA_TYPES = frozenset({
    "number", "integer", "decimal", "currency", "percentage", "phone",
    "account_number", "policy_number", "claim_number", "card_last4", "identifier",
})
_DIGIT_PATTERN_HINT = re.compile(r"\\d|\[0-9|\[\^?0-9")


def _expects_digits(entity: dict[str, Any]) -> bool:
    """Whether this entity's value is a numeric sequence (id/OTP/phone/…)."""
    data_type = entity.get("dataType") or entity.get("data_type") or "text"
    if data_type in _DIGIT_DATA_TYPES:
        return True
    pattern = entity.get("regexPattern") or entity.get("regex_pattern") or ""
    if _DIGIT_PATTERN_HINT.search(str(pattern)):
        return True
    # The ordered ``regexPatterns`` list opts in the same way: a text entity
    # whose contextual patterns capture a digit run ("500 rupees katega")
    # must also match its spoken form ("paanch sau rupaye katega").
    patterns = entity.get("regexPatterns") or entity.get("regex_patterns") or []
    return any(_DIGIT_PATTERN_HINT.search(str(x)) for x in patterns if x)


def _patterns_expect_digits(entity: dict[str, Any]) -> bool:
    """Whether the entity's canonical ``synonymPatterns`` look for digit runs.

    A yes/no-shaped lookahead such as amount_informed ("500 rupees katega" ⇒
    yes) must also match the spoken form "paanch sau rupaye katega". This is
    deliberately separate from :func:`_expects_digits`: it only widens the
    extractor's spoken-number RETRY, never turns the ask into a numeric
    identifier dictation (the entity's value is still a canonical word).
    """
    patterns = entity.get("synonymPatterns") or entity.get("synonym_patterns")
    if not isinstance(patterns, dict):
        return False
    for alternatives in patterns.values():
        if isinstance(alternatives, str):
            alternatives = [alternatives]
        if any(_DIGIT_PATTERN_HINT.search(str(x)) for x in alternatives or [] if x):
            return True
    return False


# Bounds used when configuration provides none: wide enough for any real
# identifier, tight enough to keep buffers finite.
_DEFAULT_MIN_DIGITS = 4
_DEFAULT_MAX_DIGITS = 32
# Varied probe digits so a pattern with value constraints still sees plausible
# input (a run of one repeated digit can defeat e.g. "no all-same" rules).
_LENGTH_PROBE = "98765432101234567890987654321012"


@lru_cache(maxsize=256)
def _pattern_length_bounds(pattern: str) -> tuple[int, int] | None:
    """Digit-count bounds an authored pattern accepts, derived by PROBING.

    Quantifier parsing breaks on alternations and lookarounds
    ("([0-9]{10}|[0-9]{7})", "(?<![0-9])…"); probing the compiled pattern with
    pure digit strings of every candidate length asks the pattern itself. A
    length is acceptable only when the match consumes the WHOLE probe — a
    12-digit probe that merely contains a 10-digit match means 12 is NOT a
    valid identifier length. Patterns that need non-digit context (literal
    prefixes like "BK\\d{6}") match no probe and fall back to wide defaults.
    """
    try:
        compiled = re.compile(pattern, re.IGNORECASE)
    except re.error:
        return None
    acceptable = [
        length
        for length in range(1, _DEFAULT_MAX_DIGITS + 1)
        if (m := compiled.search(_LENGTH_PROBE[:length])) is not None
        and m.end() - m.start() == length
    ]
    if not acceptable:
        return None
    return min(acceptable), max(acceptable)


def identifier_length_bounds(entity: dict[str, Any]) -> tuple[int, int]:
    """(min, max) digit-count an identifier entity accepts, from its config.

    Derived from the authored regex when present (by probing — see
    :func:`_pattern_length_bounds`), from the values in ``allowedValues`` when
    they are digit strings, and from conservative per-type defaults otherwise.
    Used to bound dictation buffers and to detect impossible (overflowing)
    candidates — never to validate a value (the entity's own matcher stays
    authoritative).
    """
    pattern = str(entity.get("regexPattern") or entity.get("regex_pattern") or "")
    if pattern:
        bounds = _pattern_length_bounds(pattern)
        if bounds is not None:
            return bounds
    allowed = entity.get("allowedValues") or entity.get("allowed_values") or []
    digit_values = [str(v) for v in allowed if str(v).isdigit()]
    if digit_values:
        lengths = [len(v) for v in digit_values]
        return min(lengths), max(lengths)
    data_type = entity.get("dataType") or entity.get("data_type") or "text"
    if data_type == "phone":
        return 8, 15  # E.164 bounds
    if data_type == "card_last4":
        return 4, 4
    if data_type == "account_number":
        return 9, 18
    return _DEFAULT_MIN_DIGITS, _DEFAULT_MAX_DIGITS


@functools.lru_cache(maxsize=2048)
def _compiled(pattern: str) -> "re.Pattern | None":
    try:
        return re.compile(pattern, re.IGNORECASE)
    except re.error:
        return None


# Keys under which a configuration document carries regular expressions
# that :func:`_compiled` will be asked for: an entity's own (``regexPattern``
# / ``regexPatterns`` / ``synonymPatterns``, either spelling) and an ask
# node's ``pattern`` (it becomes the ask entity's ``regexPattern``).
_PATTERN_KEYS = frozenset({
    "regexPattern", "regex_pattern", "regexPatterns", "regex_patterns",
    "synonymPatterns", "synonym_patterns", "pattern",
})


def _patterns_in(document: Any, found: dict[str, None]) -> None:
    """Collect every regex string under a pattern key, in document order."""
    if isinstance(document, dict):
        for key, value in document.items():
            if key in _PATTERN_KEYS:
                if isinstance(value, str):
                    candidates: list[Any] = [value]
                elif isinstance(value, dict):  # {canonical: regex | [regex…]}
                    candidates = []
                    for alternatives in value.values():
                        if isinstance(alternatives, str):
                            candidates.append(alternatives)
                        elif isinstance(alternatives, (list, tuple)):
                            candidates.extend(alternatives)
                elif isinstance(value, (list, tuple)):
                    candidates = list(value)
                else:
                    candidates = []
                for candidate in candidates:
                    if candidate and isinstance(candidate, (str, int, float)):
                        found.setdefault(str(candidate))
            _patterns_in(value, found)
    elif isinstance(document, (list, tuple)):
        for item in document:
            _patterns_in(item, found)


def patterns_in(document: Any) -> list[str]:
    """Every distinct regex string a configuration document carries, in
    document order (nothing is compiled)."""
    found: dict[str, None] = {}
    _patterns_in(document, found)
    return list(found)


def precompile_patterns(document: Any) -> int:
    """Compile every regex a configuration document carries; returns how many.

    Matching compiles a pattern the first time it is used, and for a voice
    call that first use is on the event loop in the middle of a turn. A
    large flow's structured ``synonymPatterns`` are tens of kilobytes each
    and take 100-250 ms apiece to compile. Callers run this in a worker
    thread when a definition is first loaded, so matching finds the patterns
    in the cache. Matching is unchanged: the same strings, the same flags,
    the same cache, and an invalid pattern is skipped here as it is there.
    """
    return compile_patterns(patterns_in(document))


def compile_patterns(patterns: Any) -> int:
    """Compile the given regex strings into the matching cache; returns how many."""
    count = 0
    for pattern in patterns:
        _compiled(pattern)
        count += 1
    return count


def _match_synonym_patterns(text: str, patterns: Any) -> str | None:
    """Structured canonical matching: ``synonymPatterns`` = {canonical: [regex…]}.

    Spoken answers rarely repeat a fixed surface string: "माँ को दे दिया",
    "उनके माँ को प्रोडक्ट दिया", "mummy ke paas de diya" all hand the order to
    the mother, while "माँ के पास दे दो" (the customer's instruction) and "माँ
    को नहीं दिया" do not. A per-canonical regex expresses that structure
    (recipient → postposition → optional object words → past-tense handover
    verb, negation excluded) once, instead of enumerating word orders.
    Canonicals are tried in authored order, so negative/"no" canonicals may
    be listed first to win over their positive counterparts; the first
    canonical with any matching pattern wins.
    """
    if not isinstance(patterns, dict):
        return None
    for canonical, alternatives in patterns.items():
        if isinstance(alternatives, str):
            alternatives = [alternatives]
        for pattern in alternatives or []:
            compiled = _compiled(str(pattern))
            if compiled is not None and compiled.search(text):
                return str(canonical)
    return None


# Spoken day / time expressions: the parser reads every candidate span and
# chooses (shared.orchestration.visit_datetime) — a regex's leftmost match is
# not a safe choice for these ("कल कर दो शाम के पाँच बजे" → "दो शाम", 2 PM).
_SPOKEN_DATETIME_TYPES = frozenset({"spoken_day", "spoken_time"})


def _match_entity_text(text: str, entity: dict[str, Any]) -> tuple[str | None, str]:
    """One matching pass over one candidate text: spoken day/time → regex →
    patterns → lexicon → builtin."""
    kind = entity.get("kind", "custom")
    data_type = entity.get("dataType") or entity.get("data_type") or "text"
    lowered = text.lower()

    # 0. Spoken day/time: parser-chosen among all candidate spans.
    if data_type in _SPOKEN_DATETIME_TYPES:
        from shared.orchestration.visit_datetime import extract_day, extract_time

        value = (extract_day if data_type == "spoken_day" else extract_time)(text)
        return (value, data_type) if value else (None, "")

    # 1. Explicit regex wins. ``regexPatterns`` (a list) is tried in order,
    #    each pattern with its own capturing group — the way to extract one
    #    value ("the guard's name") from several unrelated phrasings without
    #    a giant alternation whose group is None on the other branches.
    patterns = entity.get("regexPatterns") or entity.get("regex_patterns") or []
    pattern = entity.get("regexPattern") or entity.get("regex_pattern")
    if kind == "regex" and not pattern:
        pattern = None
    for candidate in ([pattern] if pattern else []) + [str(x) for x in patterns if x]:
        compiled = _compiled(candidate)
        m = compiled.search(text) if compiled is not None else None
        if m:
            value = m.group(1) if m.groups() else m.group(0)
            if value:
                return value, "regex"

    # 1b. Structured per-canonical patterns (order-tolerant, negation-aware).
    canonical = _match_synonym_patterns(
        text, entity.get("synonymPatterns") or entity.get("synonym_patterns")
    )
    if canonical is not None:
        return canonical, "lexicon_pattern"

    # 2. Allowed values + synonyms lexicon.
    allowed = entity.get("allowedValues") or entity.get("allowed_values") or []
    synonyms = entity.get("synonyms") or {}
    lexicon: list[tuple[str, str]] = [(v, v) for v in allowed]
    for canonical, alts in (synonyms or {}).items():
        if entity.get("matchCanonicalValues") is not False:
            lexicon.append((canonical, canonical))
        for alt in alts or []:
            lexicon.append((alt, canonical))
    for surface, canonical in sorted(lexicon, key=lambda p: -len(p[0])):
        if surface and surface.lower() in lowered:
            return canonical, "lexicon"

    # Authored identifier constraints are authoritative. Falling through to
    # the broad built-in after a failed 7-8 digit matcher accepted short IDs
    # such as 1234. Explicit semantic/unavailable outcomes above still work.
    if (pattern or patterns) and (
        data_type in {"identifier", "reference", "account_number", "policy_number", "claim_number", "phone"}
        or entity.get("preserveAlphanumeric") is True
    ):
        return None, ""

    # 3. Built-in data-type pattern.
    builtin = _TYPE_PATTERNS.get(data_type)
    if builtin:
        m = re.search(builtin, text, re.IGNORECASE)
        if m:
            return (m.group(1) if m.groups() else m.group(0)), "type_pattern"

    return None, ""


def extract_entity(text: str, entity: dict[str, Any]) -> dict[str, Any]:
    """Extract a single entity definition from text.

    entity: {name, kind, dataType, regexPattern, allowedValues, synonyms,
             maskingEnabled, pii}
    Returns {name, matched, value, maskedValue, method, normalized} — `value`
    is None when not matched; masked entities never expose the raw value in
    maskedValue. `normalized` is True when the match came from the
    spoken-number rewrite of the utterance rather than the raw transcript.
    """
    name = entity.get("name", "")
    data_type = entity.get("dataType") or entity.get("data_type") or "text"

    alphanumeric = data_type == "identifier" or entity.get("preserveAlphanumeric") is True
    if alphanumeric:
        from shared.orchestration.identifier_confirmation import identifier_spelling_valid, spoken_identifier_text
        if not identifier_spelling_valid(text):
            return {"name": name, "matched": False, "value": None, "maskedValue": None,
                    "sensitive": bool(entity.get("pii") or entity.get("maskingEnabled")
                                      or entity.get("masking_enabled")), "method": "", "normalized": False}
        candidate_text = spoken_identifier_text(text)
    elif data_type == "phone" and not (entity.get("regexPattern") or entity.get("regexPatterns")):
        from shared.orchestration.spoken_numbers import spoken_digit_text
        candidate_text = spoken_digit_text(text)
    else:
        candidate_text = text
    matched_value, method = _match_entity_text(candidate_text, entity)
    normalized = candidate_text != text and matched_value is not None
    if alphanumeric and any(entity.get(key) for key in (
        "synonymPatterns", "synonym_patterns", "synonyms", "allowedValues", "allowed_values",
        "regexPattern", "regex_pattern", "regexPatterns", "regex_patterns",
    )):
        # Dictation normalization can rewrite ordinary words (Hindi "do"
        # means two). Keep authored outcomes such as "I do not have it"
        # recognizable on the original utterance.
        literal_value, literal_method = _match_entity_text(text, entity)
        if (literal_method in {"lexicon", "lexicon_pattern"}
                or (literal_value and literal_value.isalpha()
                    and literal_value.casefold() == text.strip().casefold())):
            matched_value, method, normalized = literal_value, literal_method, False

    # Spoken-number fallback, digit-expecting entities only: the raw
    # transcript may carry the value as digit words or spaced digit groups.
    if matched_value is None and text and not alphanumeric and (
        _expects_digits(entity) or _patterns_expect_digits(entity)
    ):
        from shared.orchestration.spoken_numbers import spoken_digit_text

        rewritten = spoken_digit_text(text)
        if rewritten != text:
            matched_value, method = _match_entity_text(rewritten, entity)
            normalized = matched_value is not None

    sensitive = bool(entity.get("pii") or entity.get("maskingEnabled")
                     or entity.get("masking_enabled"))
    masked = _mask_value(matched_value, data_type) if (matched_value and sensitive) else matched_value
    return {
        "name": name,
        "matched": matched_value is not None,
        "value": None if sensitive and matched_value else matched_value,
        "maskedValue": masked,
        "sensitive": sensitive,
        "method": method,
        "normalized": normalized,
    }


def extract_entities(text: str, entities: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [extract_entity(text, e) for e in entities]
