"""What a call's model requests cost, counted per service tier.

``recorder.usage`` keeps the call's totals for its two engines: ``llm_*`` (the
conversation model) and ``decision_llm_*`` (the Goal Engine). A provider bills
the same tokens at other rates on another service tier, so the tokens that ran
off the standard tier are also kept apart in ``recorder.llm_tier_usage``; at
the end of the call each tier becomes a usage event of its own.

Requests the provider never answered for (timed out, or cancelled because the
caller spoke on) report no tokens. OpenAI does not say whether it bills them,
so they are counted and shown on the event, never given an invented cost.
"""

from __future__ import annotations

from shared.billing.request_rates import normalized_tier

REPLY, DECISION = "llm", "decision_llm"
_COUNTS = ("requests", "input_tokens", "output_tokens", "cached_tokens", "cache_write_tokens")


def note_tier(recorder, engine: str, tier: str | None, **counts: int) -> None:
    """Keep tokens that ran off the standard tier apart (totals: the caller's)."""
    name = normalized_tier(tier)
    buckets = getattr(recorder, "llm_tier_usage", None)
    if name is None or not isinstance(buckets, dict):
        return
    bucket = buckets.setdefault(engine, {}).setdefault(name, dict.fromkeys(_COUNTS, 0))
    for key, value in counts.items():
        bucket[key] += int(value or 0)


def note_mixed_tiers(recorder, engine: str, tiers: dict, tokens: dict) -> None:
    """Several requests whose tokens are known only as one sum: shared out by
    each tier's number of requests."""
    total = sum(int(count) for count in tiers.values())
    for tier, count in tiers.items():
        if total > 0:
            note_tier(recorder, engine, tier, requests=int(count), **{
                key: int(tokens.get(key) or 0) * int(count) // total for key in _COUNTS[1:]
            })


def note_decision(recorder, usage: tuple[int, int] | None, meta: dict | None) -> None:
    """One answered request of the Goal Engine: a decision, an option re-read
    or the call-start warm-up. All are billed under the DECISION model."""
    if usage is None:
        return
    meta = meta or {}
    counts = {
        "requests": 1, "input_tokens": usage[0], "output_tokens": usage[1],
        "cached_tokens": int(meta.get("cached_tokens") or 0),
        "cache_write_tokens": int(meta.get("cache_write_tokens") or 0),
    }
    for key, value in counts.items():
        if key == "cache_write_tokens" and not value:
            continue   # most models never report writes
        name = f"{DECISION}_{key}"
        recorder.usage[name] = recorder.usage.get(name, 0) + value
    note_tier(recorder, DECISION, meta.get("service_tier"), **counts)


def note_unreported_decision(recorder) -> None:
    """A Goal Engine request that ended before the provider answered."""
    name = f"{DECISION}_unreported_requests"
    recorder.usage[name] = recorder.usage.get(name, 0) + 1


def billable_parts(recorder, engine: str) -> list[tuple[str | None, dict[str, int]]]:
    """The engine's usage as (tier, counts), one part per tier it ran on.

    None is the standard tier and holds whatever no other tier claims, so
    tokens counted without a tier are still billed.
    """
    rest = {key: int(recorder.usage.get(f"{engine}_{key}") or 0) for key in _COUNTS}
    parts: list[tuple[str | None, dict[str, int]]] = []
    for tier, bucket in sorted((getattr(recorder, "llm_tier_usage", None) or {}).get(engine, {}).items()):
        part = {key: min(bucket[key], rest[key]) for key in _COUNTS}
        rest = {key: rest[key] - part[key] for key in _COUNTS}
        parts.append((tier, part))
    if any(rest.values()) or not parts:
        parts.insert(0, (None, rest))
    return parts
