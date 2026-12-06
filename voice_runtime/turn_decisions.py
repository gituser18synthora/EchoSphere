"""Pure interruption and end-of-thought rules for shadow comparisons."""

from collections.abc import Mapping
from dataclasses import dataclass
from statistics import median

from voice_runtime.endpointing import ends_with_continuation_cue, is_short_complete_reply, utterance_looks_complete


@dataclass(frozen=True, slots=True)
class SpeechSpan:
    source: str
    number: int
    opened_ns: int
    closed_ns: int | None = None

    @property
    def key(self) -> tuple[str, int]:
        return self.source, self.number


def episode_span(
    preferred: str, spans: Mapping[str, SpeechSpan], timestamp: int, lookback_ns: int,
) -> SpeechSpan | None:
    """Prefer the mode's source once observed. Before that use an open span,
    or the most recently closed span within the same lookback.
    """
    primary = spans.get(preferred)
    candidates = (primary,) if primary is not None else spans.values()
    eligible = (
        span for span in candidates if span.opened_ns <= timestamp and
        (span.closed_ns is None or 0 <= timestamp - span.closed_ns <= lookback_ns)
    )
    return max(eligible, key=lambda s: (s.closed_ns is None, s.closed_ns or s.opened_ns), default=None)


def short_word_decision(word_class: str | None, episode: SpeechSpan | None, generation_audible: bool) -> str:
    if word_class in ("attention", "answer") and episode is not None and generation_audible:
        return "accept"
    return "no_candidate"


@dataclass(frozen=True, slots=True)
class VetoResult:
    """An already-qualified result. The timestamp of its observation is its availability."""
    source: str
    episode: int
    generation: int
    classification: str


def positive_veto(result: VetoResult | None) -> str:
    if result is not None and result.classification in ("echo_only", "background_only"):
        return result.classification
    return "none"


def candidate_cap_ms(turn_mode: str) -> int | None:
    return {
        "local_legacy_sarvam": 1200, "local_sarvam_realtime_manual": 500,
        "sarvam_realtime_native_vad": 600, "deepgram_flux": 400, "segmented": 1200,
    }.get(turn_mode)


def exact_option(text: str, options: tuple[str, ...]) -> bool:
    normalized = text.strip().casefold()
    return any(normalized == option.strip().casefold() for option in options)


@dataclass(frozen=True, slots=True)
class EndpointFeatures:
    cue: bool
    complete: bool
    short: bool
    ends_with_digit: bool
    exact_option: bool
    identifier_delay_ms: float | None
    word_count: int


def endpoint_features(text: str, options: tuple[str, ...], identifier_delay_s: float | None) -> EndpointFeatures:
    return EndpointFeatures(
        cue=ends_with_continuation_cue(text),
        complete=utterance_looks_complete(text),
        short=is_short_complete_reply(text),
        ends_with_digit=text.rstrip()[-1:].isdecimal(),
        exact_option=exact_option(text, options),
        identifier_delay_ms=None if identifier_delay_s is None else identifier_delay_s * 1000,
        word_count=len(text.split()),
    )


def within_thought_pause_ms(gaps_ms) -> float | None:
    recent = tuple(gaps_ms)[-3:]
    return median(recent) if len(recent) >= 2 else None


def extra_pause_ms(ask_kind: str | None, features: EndpointFeatures | None,
                   base_pause_ms: float | None, cadence_ms: float | None) -> tuple[float, int, str]:
    # Each row's hard cap is the 3000 ms discretionary budget plus its maximum extension.
    maximum = {"choice": 150, "number": 350, "date": 250, "time": 250, "free_text": 500}.get(ask_kind, 0)
    hard_cap = 3000 + maximum
    if features is None:
        return 0, hard_cap, "unknown_features"
    if features.identifier_delay_ms is not None:
        return 0, hard_cap, "identifier"
    if features.short or (features.complete and not features.cue):
        return 0, hard_cap, "complete"
    condition = features.cue and maximum > 0
    if ask_kind == "choice":
        condition = condition and not features.complete and not features.exact_option
    elif ask_kind == "number":
        condition = condition and not features.complete and features.ends_with_digit
    if not condition:
        return 0, hard_cap, "no_condition"
    if cadence_ms is None:
        return 0, hard_cap, "unknown_cadence"
    if base_pause_ms is None:
        return 0, hard_cap, "unknown_base_pause"
    return min(maximum, 0.25 * base_pause_ms, max(0, cadence_ms - base_pause_ms)), hard_cap, "cue"
