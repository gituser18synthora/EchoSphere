"""Pure joins and short-interruption rules for the shadow comparison."""

from collections.abc import Mapping
from dataclasses import dataclass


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
