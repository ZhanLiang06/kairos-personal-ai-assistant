"""
What a model call costs, at Google's published paid-tier price.

An estimate, not a bill: a key on the free tier is charged nothing, and
grounding or explicit cache storage (Kairos uses neither) would be extra.

Money is held as whole nano-dollars, because a price in dollars per million
tokens is exactly a thousand times that many nano-dollars per token. Sums
are then integer sums, with no float drift however many calls add up.
"""

from __future__ import annotations

from dataclasses import dataclass

NANOS_PER_USD = 1_000_000_000


@dataclass(frozen=True)
class Price:
    """Nano-dollars per token. Output includes thinking tokens, as Google bills them."""

    input: int
    cached: int
    output: int


# https://ai.google.dev/gemini-api/docs/pricing, standard paid tier, read
# 2026-12-26. Each call stores its cost when it is made, so editing a price
# here changes future calls only.
PRICES: dict[str, Price] = {
    "gemini-3.5-flash-lite": Price(input=300, cached=30, output=2_500),
    # Free tier only: Google sells no paid tier for it.
    "gemma-4-31b-it": Price(input=0, cached=0, output=0),
}


def cost_nanos(model: str, input_tokens: int, cached_tokens: int, output_tokens: int) -> int | None:
    """The cost of one call, or None for a model with no price listed here."""
    price = PRICES.get(model)
    if price is None:
        return None
    fresh = max(0, input_tokens - cached_tokens)
    return fresh * price.input + cached_tokens * price.cached + output_tokens * price.output
