"""AI package: pricing, usage ledger and efficiency utilities (Milestone 7.3.5)."""

from .pricing import (
    DEFAULT_EUR_PER_USD,
    MODEL_PRICING,
    ModelPricing,
    compute_cost_usd,
    known_model,
    pricing_for,
    usd_to_eur,
)
from .provider import (
    AI_PROVIDER_ENDPOINTS,
    DEFAULT_AI_PROVIDER,
    PROVIDER_DEFAULT_MODELS,
    parse_ai_task_routes,
    resolve_ai_config,
    resolve_ai_model,
    resolve_ai_provider,
    resolve_ai_task_config,
)

__all__ = [
    "AI_PROVIDER_ENDPOINTS",
    "DEFAULT_AI_PROVIDER",
    "DEFAULT_EUR_PER_USD",
    "MODEL_PRICING",
    "PROVIDER_DEFAULT_MODELS",
    "ModelPricing",
    "compute_cost_usd",
    "known_model",
    "parse_ai_task_routes",
    "pricing_for",
    "resolve_ai_config",
    "resolve_ai_model",
    "resolve_ai_provider",
    "resolve_ai_task_config",
    "usd_to_eur",
]
