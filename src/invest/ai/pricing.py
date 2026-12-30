"""AI model pricing and token-cost computation (Milestone 7.3.5).

OpenAI prices are **standard**, **cached-input**, **long-context** and **batch** rates in USD per 1,000,000
tokens, verified against https://platform.openai.com/docs/pricing on 2026-12-25. The OpenRouter entry uses
the public OpenRouter catalog prices for its exact model id. They are configuration, not invariants:
``MODEL_PRICING`` is the single source of truth and every consumer (reserve guard, usage ledger, CLI
estimate) reads from here so the estimate and the actual computation agree. Each entry records the provider
that prices it; provider/model/credential resolution lives in :mod:`invest.ai.provider`.

:func:`pricing_for` raises for an unknown model rather than silently assuming a price, so a misconfigured
model is a visible error, not a billing surprise.
"""

from __future__ import annotations

from dataclasses import dataclass

#: USD -> EUR conversion used when the provider bills in USD. Overridable per client.
DEFAULT_EUR_PER_USD = 1.0 / 1.0707


@dataclass(frozen=True)
class ModelPricing:
    """Per-model token prices in USD per million tokens."""

    model: str
    input_usd_per_m: float
    output_usd_per_m: float
    cached_input_usd_per_m: float
    #: Long-context (>272K input) rates; ``None`` means "no distinct long rate" (same as short).
    long_input_usd_per_m: float | None = None
    long_output_usd_per_m: float | None = None
    #: Batch rates (fifty-percent discount by default); ``None`` means batch pricing is the standard rate times 0.5.
    batch_input_usd_per_m: float | None = None
    batch_output_usd_per_m: float | None = None
    batch_cached_input_usd_per_m: float | None = None
    #: Provider that prices this model (``openai`` unless stated otherwise).
    provider: str = "openai"

    def cached_rate(self) -> float:
        """Return cached input rate."""
        return self.cached_input_usd_per_m

    def input_rate(self, *, long_context: bool = False) -> float:
        """Return the applicable input rate."""
        if long_context and self.long_input_usd_per_m is not None:
            return self.long_input_usd_per_m
        return self.input_usd_per_m

    def output_rate(self, *, long_context: bool = False) -> float:
        """Return the applicable output rate."""
        if long_context and self.long_output_usd_per_m is not None:
            return self.long_output_usd_per_m
        return self.output_usd_per_m

    def batch_input_rate(self) -> float:
        """Return the batch input rate."""
        return self.batch_input_usd_per_m if self.batch_input_usd_per_m is not None else self.input_usd_per_m * 0.5

    def batch_output_rate(self) -> float:
        """Return the batch output rate."""
        return self.batch_output_usd_per_m if self.batch_output_usd_per_m is not None else self.output_usd_per_m * 0.5

    def batch_cached_rate(self) -> float:
        """Return the batch cached-input rate."""
        return self.batch_cached_input_usd_per_m if self.batch_cached_input_usd_per_m is not None else self.cached_input_usd_per_m * 0.5


#: Standard-context boundary (tokens). Above this the long-context rate applies to the whole request.
LONG_CONTEXT_THRESHOLD = 272_000

MODEL_PRICING: dict[str, ModelPricing] = {
    # https://platform.openai.com/docs/pricing (Standard, per 1M tokens), verified 2026-12-25.
    "gpt-6.1-terra": ModelPricing(
        model="gpt-6.1-terra",
        input_usd_per_m=1.00,
        output_usd_per_m=5.00,
        cached_input_usd_per_m=0.05,
        long_input_usd_per_m=2.00,
        long_output_usd_per_m=7.50,
        batch_input_usd_per_m=0.50,
        batch_output_usd_per_m=2.50,
        batch_cached_input_usd_per_m=0.025,
    ),
    "gpt-6.1-sol": ModelPricing(
        model="gpt-6.1-sol",
        input_usd_per_m=2.00,
        output_usd_per_m=10.00,
        cached_input_usd_per_m=0.10,
        long_input_usd_per_m=4.00,
        long_output_usd_per_m=15.00,
        batch_input_usd_per_m=1.00,
        batch_output_usd_per_m=5.00,
        batch_cached_input_usd_per_m=0.05,
    ),
    # OpenRouter public catalog (per 1M tokens): input $0.07, output $0.35, cache read $0.002.
    "meta/muse-ember-1.1": ModelPricing(
        model="meta/muse-ember-1.1",
        input_usd_per_m=0.07,
        output_usd_per_m=0.35,
        cached_input_usd_per_m=0.002,
        provider="openrouter",
    ),
}


def known_model(model: str) -> bool:
    """Return True if the model has an explicit price table entry."""
    return model in MODEL_PRICING


def pricing_for(model: str) -> ModelPricing:
    """Return pricing for ``model``; raise ``ValueError`` for an unknown (unpriced) model."""
    try:
        return MODEL_PRICING[model]
    except KeyError as exc:  # pragma: no cover - configuration error path
        raise ValueError(f"no price table entry for model {model!r}; add it to MODEL_PRICING") from exc


def compute_cost_usd(
    model: str,
    *,
    input_tokens: int,
    cached_input_tokens: int = 0,
    output_tokens: int = 0,
    reasoning_tokens: int = 0,
    long_context: bool | None = None,
    batch: bool = False,
) -> float:
    """Compute the USD cost of one response from its token breakdown.

    ``input_tokens`` is the **total** prompt token count reported by the provider (it already includes the
    cached portion). Cached input is billed at the cached rate, the remainder at the ordinary (or long) rate,
    and output (which includes reasoning tokens for these models) at the output rate. Reasoning tokens are a
    subset of output tokens, so they are not added again; they are accepted only for validation/reporting.
    """
    pricing = pricing_for(model)
    total_in = max(0, int(input_tokens))
    cached = min(max(0, int(cached_input_tokens)), total_in)
    uncached = total_in - cached
    out = max(0, int(output_tokens))
    if reasoning_tokens and reasoning_tokens > out:  # pragma: no cover - defensive
        out = int(reasoning_tokens)
    if long_context is None:
        long_context = total_in > LONG_CONTEXT_THRESHOLD

    if batch:
        in_cost = uncached / 1_000_000 * pricing.batch_input_rate()
        cached_cost = cached / 1_000_000 * pricing.batch_cached_rate()
        out_cost = out / 1_000_000 * pricing.batch_output_rate()
    else:
        in_cost = uncached / 1_000_000 * pricing.input_rate(long_context=long_context)
        cached_cost = cached / 1_000_000 * pricing.cached_rate()
        out_cost = out / 1_000_000 * pricing.output_rate(long_context=long_context)
    return in_cost + cached_cost + out_cost


def usd_to_eur(usd: float, eur_per_usd: float = DEFAULT_EUR_PER_USD) -> float:
    """Convert USD to EUR using the configured rate."""
    return usd * eur_per_usd


__all__ = [  # noqa: RUF022 - avoid duplicate export blocks
    "DEFAULT_EUR_PER_USD",
    "LONG_CONTEXT_THRESHOLD",
    "MODEL_PRICING",
    "usd_to_eur",
    "ModelPricing",
    "compute_cost_usd",
    "known_model",
    "pricing_for",
]
