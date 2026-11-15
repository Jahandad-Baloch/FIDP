# FILE: packages/core/src/fidp_core/cost.py
"""LLM cost arithmetic. Prices come from the model catalog (USD per million tokens)."""

from fidp_contracts.llm import TokenUsage


def compute_cost(
    usage: TokenUsage,
    input_cost_per_mtok: float | None,
    output_cost_per_mtok: float | None,
    cached_input_cost_per_mtok: float | None,
) -> float | None:
    """Cost in USD, or None when the catalog has no price for the model."""
    if input_cost_per_mtok is None or output_cost_per_mtok is None:
        return None

    # Weight cached input tokens by cached token rate
    cached_rate = (
        cached_input_cost_per_mtok
        if cached_input_cost_per_mtok is not None
        else input_cost_per_mtok
    )

    return (
        usage.input_tokens * input_cost_per_mtok
        + usage.output_tokens * output_cost_per_mtok
        + usage.cached_input_tokens * cached_rate
    ) / 1_000_000
