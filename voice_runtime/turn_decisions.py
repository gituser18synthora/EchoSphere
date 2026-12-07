"""Pure rules for shadow turn, recovery and guidance comparisons."""

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from statistics import median

from shared.orchestration import lang
from shared.orchestration.deterministic_answers import contact_check_only
from voice_runtime.endpointing import ends_with_continuation_cue, is_short_complete_reply, utterance_looks_complete


_STOP_WORDS = "|".join(sorted(re.escape(word) for word in lang.union("directed_stop_words", ("en", "hi"))))
_STOP_PUNCTUATION = re.escape(lang.sentence_terminators(("en", "hi")) + "…")
DIRECTED_STOP = re.compile(rf"(?:{_STOP_WORDS})[{_STOP_PUNCTUATION}\s]*")


def refined_short_word_class(
    text: str, brain_class: str | None, *, hearing_probe_pending: bool,
    presence_check_only: Callable[[str], bool] | None, attention_only_turn: Callable[[str], bool] | None,
) -> str | None:
    """Refine the captured class with the brain's two stateless lexical predicates."""
    if brain_class == "attention" and DIRECTED_STOP.fullmatch((text or "").strip().casefold()):
        return "stop"
    if brain_class == "answer" or (
        brain_class == "attention" and hearing_probe_pending and presence_check_only and presence_check_only(text)
    ):
        return "answer"
    if contact_check_only(text) or (attention_only_turn and attention_only_turn(text)):
        return "contact"
    # Every current brain attention branch is accounted for above. An
    # unrecognized branch must not become a directed stop in the snapshot.
    return None if brain_class == "attention" else brain_class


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
    """Callers supplying the unrefined class may still use 'attention' as an alias for 'stop'."""
    if word_class in ("stop", "answer", "attention") and episode is not None and generation_audible:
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


def critical_statement(legacy_unheard: bool | None, workflow_side_effects: bool | None,
                       tool_executed_same_turn: bool | None) -> bool | None:
    if None in (legacy_unheard, workflow_side_effects, tool_executed_same_turn):
        return None
    return legacy_unheard and (workflow_side_effects or tool_executed_same_turn)


def recovery_candidate(trigger: str, critical: bool | None, legacy_action: str | None) -> str:
    """For a cut reply, legacy_action is the ordinary repair selected without the cut."""
    if trigger == "missing_final_cut":
        if legacy_action not in ("ask_repeat", "reask_pending_question"):
            return "unknown"
        return "prepend_reply_then_" + legacy_action if critical is True else legacy_action
    return {
        "notice_only": "redeliver_once",
        "reply_still_playing": "none",
        "provisional_released": "resume_parked",
    }.get(trigger, "unknown")


def rejection_class(reason: str | None) -> str:
    if reason in ("no_speech", "noise_duration", "impossible_rate"):
        return "intelligibility"
    if reason and reason.startswith("weak_signal:"):
        flags = reason.removeprefix("weak_signal:").split("+")
        if all(flags):
            return "excluded" if "bot_audio_overlap" in flags else "intelligibility"
    if reason in ("unsupported_language", "unsupported_script", "recording_announcement", "empty", "low_confidence"):
        return "excluded"
    return "unknown"


@dataclass(frozen=True, slots=True)
class GuidanceAttempt:
    episode: tuple[str, int]
    at_ms: float
    outcome: str
    blocker: str | None = None


def guidance_decision(attempts, repairs, now_ms, budget_used, opted_out):
    """Score the current opportunity. Repairs are shadow delivery timestamps in ms."""
    if opted_out:
        return "suppress", "opted_out"
    if not attempts:
        return "suppress", "not_eligible"
    current = attempts[-1]
    if current.blocker:
        return "suppress", current.blocker
    if current.outcome != "failure" or not 0 <= now_ms - current.at_ms <= 60_000:
        return "suppress", "not_eligible"
    if budget_used >= 2:
        return "suppress", "budget"
    recent = set()
    failures = 0
    for attempt in reversed(attempts):
        if not 0 <= now_ms - attempt.at_ms <= 60_000:
            continue
        if attempt.outcome == "understood":
            break
        if attempt.outcome == "excluded" or attempt.blocker in ("unknown_source", "hold", "closing", "pending_final"):
            continue
        if attempt.episode in recent:
            continue
        recent.add(attempt.episode)
        failures += attempt.outcome == "failure"
        if len(recent) == 3:
            break
    if failures < 2:
        return "suppress", "single_failure"
    if any(0 <= now_ms - at_ms < 60_000 for at_ms in repairs):
        return "suppress", "cooldown"
    return "deliver", None
