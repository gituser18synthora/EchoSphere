"""How one request's service tier and cache writes change a model's token rates.

``provider_pricing`` holds a model's STANDARD rates. OpenAI bills the same
tokens differently in two cases, both published as a ratio of those rates
(developers.openai.com/api/docs/pricing, read 2026-12-27):

- the service tier a request RAN on. "fast" (older models answer "priority"
  for the same tier) costs more, "flex" less. A fast request that OpenAI
  served at standard speed answers "default" and is billed at standard rates;
- prompt tokens WRITTEN to the prompt cache. GPT-5.6 and later bill them at
  1.25x the input rate, instead of the input rate. Earlier models have no
  write charge: their written tokens are ordinary input.

Only published ratios are listed. Any other model on another tier keeps its
standard rates and the event says that the tier was not priced.
"""

from __future__ import annotations

from decimal import Decimal

STANDARD_TIERS = frozenset({"", "default", "standard", "auto", "unreported"})
_TIER_ALIASES = {"priority": "fast"}

# (provider, model) -> tier -> (numerator, denominator) of the standard rates.
_TIER_RATIOS: dict[tuple[str, str], dict[str, tuple[int, int]]] = {
    ("openai", "gpt-6-luna"): {"fast": (2, 1), "flex": (1, 2)},
    ("openai", "gpt-5.6-luna"): {"fast": (2, 1)},
    ("openai", "gpt-5.6-terra"): {"fast": (2, 1)},
    ("openai", "gpt-5.6-sol"): {"fast": (2, 1)},
    ("openai", "gpt-5.1"): {"fast": (2, 1)},
    ("openai", "gpt-4.1"): {"fast": (7, 4)},
    ("openai", "gpt-4.1-mini"): {"fast": (7, 4)},
    ("openai", "gpt-4o"): {"fast": (17, 10)},
    ("openai", "gpt-4o-mini"): {"fast": (5, 3)},
}

CACHE_WRITE_RATIO = (5, 4)
_CACHE_WRITE_MODELS = frozenset({
    ("openai", "gpt-6-luna"), ("openai", "gpt-5.6-luna"),
    ("openai", "gpt-5.6-terra"), ("openai", "gpt-5.6-sol"),
})

# provider_pricing.unit_price is Numeric(18, 10).
_RATE_QUANT = Decimal("0.0000000001")


def normalized_tier(tier: str | None) -> str | None:
    """The tier's billing name, or None when it is billed at standard rates."""
    name = str(tier or "").strip().lower()
    return None if name in STANDARD_TIERS else _TIER_ALIASES.get(name, name)


def tier_ratio(provider: str, model: str | None, tier: str | None) -> tuple[int, int] | None:
    """The tier's ratio of the standard rates; None when it is not published."""
    name = normalized_tier(tier)
    if name is None:
        return (1, 1)
    return _TIER_RATIOS.get((provider, model or ""), {}).get(name)


def charges_cache_writes(provider: str, model: str | None) -> bool:
    return (provider, model or "") in _CACHE_WRITE_MODELS


def scaled(rate: Decimal, ratio: tuple[int, int]) -> Decimal:
    """``rate`` times ``ratio``, at the precision rates are stored with."""
    if ratio == (1, 1):
        return rate
    return (rate * ratio[0] / ratio[1]).quantize(_RATE_QUANT)
