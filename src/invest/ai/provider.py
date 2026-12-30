"""Selectable AI provider configuration (OpenAI/OpenRouter) with fail-closed resolution.

Configuration contract:
- ``INVEST_AI_PROVIDER``: ``openai`` or ``openrouter``; absent/empty defaults to ``openrouter``.
- ``INVEST_AI_MODEL``: optional; when set it must be a priced model for the selected provider.
- ``INVEST_AI_REASONING_EFFORT``: optional global reasoning effort (see ``SUPPORTED_REASONING_EFFORTS``).
- ``INVEST_AI_TASK_ROUTES``: optional JSON object mapping a task/role key to any of
  ``provider``/``model``/``reasoning_effort`` overrides (see :func:`resolve_ai_task_config`).
- Credentials are read only from the env var matching the selected provider
  (``OPENAI_API_KEY`` or ``OPENROUTER_API_KEY``); there is no implicit cross-provider fallback.
- Endpoints are fixed constants, never taken from the environment.

An explicit ``provider`` argument wins over ``INVEST_AI_PROVIDER``. When neither is given but an
explicit model is supplied, the provider is inferred from that model's priced provider (an explicit
user choice, not a credential fallback); an unknown or mismatched model then fails closed.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

from ..config import env
from .pricing import MODEL_PRICING

SUPPORTED_AI_PROVIDERS = ("openai", "openrouter")

#: Built-in default provider across the project (still overridable via ``INVEST_AI_PROVIDER``).
DEFAULT_AI_PROVIDER = "openrouter"

SUPPORTED_REASONING_EFFORTS = ("none", "minimal", "low", "medium", "high", "xhigh")

TASK_ROUTE_FIELDS = frozenset({"provider", "model", "reasoning_effort"})

AI_PROVIDER_ENDPOINTS = {
    "openai": "https://api.openai.com/v1/chat/completions",
    "openrouter": "https://openrouter.ai/api/v1/chat/completions",
}

AI_PROVIDER_DISPLAY_NAMES = {
    "openai": "OpenAI",
    "openrouter": "OpenRouter",
}

AI_PROVIDER_ENV_VARS = {
    "openai": "OPENAI_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
}

PROVIDER_DEFAULT_MODELS = {
    "openai": "gpt-6.1-terra",
    "openrouter": "meta/muse-ember-1.1",
}

# Derived from the single pricing source of truth so a priced model always has exactly one provider.
PROVIDER_MODELS = {
    provider: frozenset(model for model, pricing in MODEL_PRICING.items() if pricing.provider == provider)
    for provider in SUPPORTED_AI_PROVIDERS
}
MODEL_PROVIDERS = {model: pricing.provider for model, pricing in MODEL_PRICING.items()}


@dataclass(frozen=True)
class AIProviderConfig:
    """Resolved AI provider configuration (no credential value is stored here)."""

    provider: str
    model: str
    endpoint: str
    api_key_env_var: str
    display_name: str


@dataclass(frozen=True)
class AITaskRoute:
    """One validated ``INVEST_AI_TASK_ROUTES`` entry (any field may be ``None`` = inherit)."""

    provider: str | None = None
    model: str | None = None
    reasoning_effort: str | None = None

    def to_dict(self) -> dict:
        """Serialize omitting unset fields, so exports round-trip through ``--task-routes`` parsing."""
        return {field: value for field, value in (("provider", self.provider), ("model", self.model), ("reasoning_effort", self.reasoning_effort)) if value is not None}


@dataclass(frozen=True)
class AITaskConfig:
    """Effective provider/model/reasoning for one call role after task-route resolution."""

    provider: str
    model: str
    reasoning_effort: str | None
    endpoint: str
    api_key_env_var: str
    display_name: str
    matched_route: str | None = None


def normalize_ai_provider(value: str | None) -> str:
    """Normalize an explicit provider value, failing closed for anything unsupported."""
    normalized = str(value or "").strip().lower()
    if normalized not in SUPPORTED_AI_PROVIDERS:
        raise ValueError("unsupported AI provider; expected 'openai' or 'openrouter'")
    return normalized


def provider_for_model(model: str) -> str | None:
    """Return the provider that prices ``model``, or ``None`` when it is not configured."""
    return MODEL_PROVIDERS.get(str(model or "").strip())


def resolve_ai_provider(provider: str | None = None, *, model: str | None = None) -> str:
    """Resolve the AI provider: explicit argument > ``INVEST_AI_PROVIDER`` > model inference > built-in default.

    Model inference applies only when an explicit model is supplied and no provider source is set;
    credential selection then follows the inferred provider (never the other provider's key).
    """
    if provider is not None and str(provider).strip() != "":
        return normalize_ai_provider(provider)
    env_provider = env("INVEST_AI_PROVIDER")
    if env_provider is not None and str(env_provider).strip() != "":
        return normalize_ai_provider(env_provider)
    if model is not None and str(model).strip() != "":
        inferred = provider_for_model(str(model).strip())
        if inferred is not None:
            return inferred
    return DEFAULT_AI_PROVIDER


def ai_provider_from_env() -> str | None:
    """Return the provider selected by ``INVEST_AI_PROVIDER`` (normalized), or ``None`` when unset.

    Raises ``ValueError`` for an unsupported configured value (fail closed, value not echoed).
    """
    env_provider = env("INVEST_AI_PROVIDER")
    if env_provider is None or str(env_provider).strip() == "":
        return None
    return normalize_ai_provider(env_provider)


def resolve_ai_model(provider: str, model: str | None = None) -> str:
    """Resolve and validate the model for ``provider``: explicit > ``INVEST_AI_MODEL`` > provider default."""
    resolved_provider = normalize_ai_provider(provider)
    candidate = str(model).strip() if model is not None and str(model).strip() != "" else None
    if candidate is None:
        env_model = env("INVEST_AI_MODEL")
        candidate = str(env_model).strip() if env_model is not None and str(env_model).strip() != "" else None
    if candidate is None:
        candidate = PROVIDER_DEFAULT_MODELS[resolved_provider]
    if candidate not in PROVIDER_MODELS[resolved_provider]:
        configured = ", ".join(sorted(PROVIDER_MODELS[resolved_provider]))
        raise ValueError(f"unsupported or unpriced AI model {candidate!r} for provider {resolved_provider!r}; configured models for provider: {configured}")
    return candidate


def resolve_ai_config(provider: str | None = None, *, model: str | None = None) -> AIProviderConfig:
    """Resolve provider, model, fixed endpoint and matching credential env var (fail closed)."""
    resolved_provider = resolve_ai_provider(provider, model=model)
    resolved_model = resolve_ai_model(resolved_provider, model)
    return AIProviderConfig(
        provider=resolved_provider,
        model=resolved_model,
        endpoint=AI_PROVIDER_ENDPOINTS[resolved_provider],
        api_key_env_var=AI_PROVIDER_ENV_VARS[resolved_provider],
        display_name=AI_PROVIDER_DISPLAY_NAMES[resolved_provider],
    )


def ai_api_key_env_var(provider: str) -> str:
    """Return the only credential env var that may be used for ``provider``."""
    return AI_PROVIDER_ENV_VARS[normalize_ai_provider(provider)]


def configured_ai_api_key(provider: str) -> str:
    """Return the configured key for ``provider`` only (empty string when unset); never falls back."""
    return (env(ai_api_key_env_var(provider)) or "").strip()


def ai_api_key_configured(provider: str | None = None, *, model: str | None = None) -> bool:
    """Return True when the matching credential env var for the resolved provider is set."""
    return bool(configured_ai_api_key(resolve_ai_provider(provider, model=model)))


def default_ai_model(provider: str | None = None, *, model: str | None = None) -> str:
    """Return the resolved default model for the resolved provider (explicit/env model honoured)."""
    return resolve_ai_config(provider, model=model).model


def argparse_default_ai_model() -> str | None:
    """Return the provider-aware argparse model default, or ``None`` to defer fail-closed resolution.

    Parser construction must not crash unrelated commands when AI configuration is invalid; the
    client/estimate constructors resolve strictly (and fail closed) when AI is actually used.
    """
    try:
        return resolve_ai_config().model
    except ValueError:
        return None


def ai_task_key_configured(
    role: str,
    *,
    baseline_provider: str | None = None,
    baseline_model: str | None = None,
) -> bool:
    """Return whether the effective routed provider for ``role`` has a configured key.

    Resolves the baseline from the global config and applies any matching task route, so a
    routed provider's key satisfies the check even when the baseline provider has none.
    """
    baseline = resolve_ai_config(baseline_provider, model=baseline_model)
    effective = resolve_ai_task_config(role, baseline.provider, baseline.model)
    return bool(configured_ai_api_key(effective.provider))


def ai_task_api_key_env_var(
    role: str,
    *,
    baseline_provider: str | None = None,
    baseline_model: str | None = None,
) -> str:
    """Return the credential env var name for ``role``'s effective routed provider."""
    baseline = resolve_ai_config(baseline_provider, model=baseline_model)
    return resolve_ai_task_config(role, baseline.provider, baseline.model).api_key_env_var


def normalize_reasoning_effort(value: str | None, *, source: str = "reasoning_effort") -> str | None:
    """Normalize a reasoning effort (lowercase) or return ``None`` when unset; fail closed otherwise."""
    if value is None:
        return None
    normalized = str(value).strip().lower()
    if normalized == "":
        return None
    if normalized not in SUPPORTED_REASONING_EFFORTS:
        raise ValueError(f"unsupported {source}; expected one of: {', '.join(SUPPORTED_REASONING_EFFORTS)}")
    return normalized


def global_ai_reasoning_effort() -> str | None:
    """Return the validated ``INVEST_AI_REASONING_EFFORT`` global default, if configured."""
    return normalize_reasoning_effort(env("INVEST_AI_REASONING_EFFORT"), source="INVEST_AI_REASONING_EFFORT")


class _DuplicateRouteKeyError(Exception):
    """Internal marker for duplicate JSON object keys (exact or normalized-equivalent)."""


def _object_without_duplicate_keys(pairs: list) -> dict:
    obj: dict = {}
    seen_normalized: set[str] = set()
    for key, value in pairs:
        normalized = str(key).strip().lower()
        if normalized in seen_normalized:
            raise _DuplicateRouteKeyError
        seen_normalized.add(normalized)
        obj[key] = value
    return obj


def _route_error(key: str, message: str) -> ValueError:
    # Task keys are role names (not secrets); configured values are never echoed.
    return ValueError(f"invalid INVEST_AI_TASK_ROUTES[{key!r}]: {message}")


def parse_ai_task_routes(raw: str | None = None) -> dict[str, AITaskRoute]:
    """Parse and validate ``INVEST_AI_TASK_ROUTES`` (or ``raw``) into normalized task routes.

    Fail-closed: bad JSON, a non-object document/entry, unknown fields, an unsupported provider,
    an unpriced model, a provider/model mismatch, or an unsupported reasoning effort all raise
    ``ValueError`` without echoing configured values. Empty/unset means no overrides.
    """
    if raw is None:
        raw = env("INVEST_AI_TASK_ROUTES")
    if raw is None or str(raw).strip() == "":
        return {}
    try:
        parsed = json.loads(raw, object_pairs_hook=_object_without_duplicate_keys)
    except _DuplicateRouteKeyError as exc:
        raise ValueError("INVEST_AI_TASK_ROUTES contains duplicate task or field keys") from exc
    except (json.JSONDecodeError, TypeError) as exc:
        raise ValueError("INVEST_AI_TASK_ROUTES must be a JSON object mapping task keys to route objects") from exc
    if not isinstance(parsed, dict):
        raise ValueError("INVEST_AI_TASK_ROUTES must be a JSON object mapping task keys to route objects")
    routes: dict[str, AITaskRoute] = {}
    for raw_key, value in parsed.items():
        if not isinstance(raw_key, str) or raw_key.strip() == "":
            raise ValueError("INVEST_AI_TASK_ROUTES task keys must be non-empty strings")
        key = raw_key.strip().lower()
        if key in routes:
            raise ValueError("INVEST_AI_TASK_ROUTES contains duplicate task keys")
        if not isinstance(value, dict):
            raise _route_error(key, "route must be an object with any of provider/model/reasoning_effort")
        if any(field not in TASK_ROUTE_FIELDS for field in value):
            raise _route_error(key, "unknown field(s) present; allowed fields: model, provider, reasoning_effort")
        provider: str | None = None
        model: str | None = None
        reasoning: str | None = None
        if "provider" in value:
            raw_provider = value["provider"]
            if not isinstance(raw_provider, str) or raw_provider.strip() == "":
                raise _route_error(key, "provider must be a non-empty string")
            try:
                provider = normalize_ai_provider(raw_provider)
            except ValueError:
                raise _route_error(key, "provider must be 'openai' or 'openrouter'") from None
        if "model" in value:
            raw_model = value["model"]
            if not isinstance(raw_model, str) or raw_model.strip() == "":
                raise _route_error(key, "model must be a non-empty string")
            model = raw_model.strip()
            inferred = provider_for_model(model)
            if provider is not None:
                if inferred != provider:
                    raise _route_error(key, "model is not priced for the route provider")
            elif inferred is None:
                raise _route_error(key, "unsupported or unpriced model")
            else:
                provider = inferred
        if "reasoning_effort" in value:
            raw_reasoning = value["reasoning_effort"]
            if not isinstance(raw_reasoning, str) or raw_reasoning.strip() == "":
                raise _route_error(key, "reasoning_effort must be a non-empty string")
            try:
                reasoning = normalize_reasoning_effort(raw_reasoning, source="reasoning_effort")
            except ValueError:
                raise _route_error(key, f"reasoning_effort must be one of: {', '.join(SUPPORTED_REASONING_EFFORTS)}") from None
        routes[key] = AITaskRoute(provider=provider, model=model, reasoning_effort=reasoning)
    return routes


def match_ai_task_route(role: str, routes: dict[str, AITaskRoute] | None = None) -> tuple[str | None, AITaskRoute | None]:
    """Match a call role to a task route: exact role, then role before ``:``, then ``_repair``-stripped base."""
    parsed = parse_ai_task_routes() if routes is None else routes
    normalized = str(role or "").strip().lower()
    if not normalized or not parsed:
        return None, None
    candidates = [normalized]
    base = normalized.split(":", 1)[0].strip()
    if base and base not in candidates:
        candidates.append(base)
    if base.endswith("_repair"):
        stripped = base[: -len("_repair")]
        if stripped and stripped not in candidates:
            candidates.append(stripped)
    for candidate in candidates:
        if candidate in parsed:
            return candidate, parsed[candidate]
    return None, None


def resolve_ai_task_config(
    role: str,
    baseline_provider: str,
    baseline_model: str,
    *,
    baseline_reasoning_effort: str | None = None,
    call_reasoning_effort: str | None = None,
    routes: dict[str, AITaskRoute] | None = None,
) -> AITaskConfig:
    """Resolve the effective provider/model/reasoning for ``role`` against a client baseline.

    A matched route overrides the baseline per field; unspecified fields inherit. Switching
    provider without a model uses that provider's built-in default model (never a mismatched
    baseline/global model); a model-only route infers its provider. Route reasoning wins over
    the per-call argument, which wins over the baseline reasoning.
    """
    resolved_baseline_provider = normalize_ai_provider(baseline_provider)
    resolved_baseline_model = str(baseline_model or "").strip()
    if resolved_baseline_model not in PROVIDER_MODELS[resolved_baseline_provider]:
        configured = ", ".join(sorted(PROVIDER_MODELS[resolved_baseline_provider]))
        raise ValueError(f"unsupported or unpriced AI model {resolved_baseline_model!r} for provider {resolved_baseline_provider!r}; configured models for provider: {configured}")
    matched_key, route = match_ai_task_route(role, routes)
    provider = resolved_baseline_provider
    model = resolved_baseline_model
    if route is not None:
        if route.model is not None:
            model = route.model
            provider = route.provider or provider_for_model(model) or resolved_baseline_provider
        elif route.provider is not None:
            provider = route.provider
            if provider != resolved_baseline_provider:
                model = PROVIDER_DEFAULT_MODELS[provider]
    if route is not None and route.reasoning_effort is not None:
        reasoning = route.reasoning_effort
    elif call_reasoning_effort is not None:
        reasoning = normalize_reasoning_effort(call_reasoning_effort)
    elif baseline_reasoning_effort is not None:
        reasoning = normalize_reasoning_effort(baseline_reasoning_effort)
    else:
        reasoning = None
    if model not in PROVIDER_MODELS[provider]:
        raise ValueError(f"unsupported or unpriced AI model {model!r} for provider {provider!r}")
    return AITaskConfig(
        provider=provider,
        model=model,
        reasoning_effort=reasoning,
        endpoint=AI_PROVIDER_ENDPOINTS[provider],
        api_key_env_var=AI_PROVIDER_ENV_VARS[provider],
        display_name=AI_PROVIDER_DISPLAY_NAMES[provider],
        matched_route=matched_key,
    )


def ai_routing_profile(
    *,
    baseline_provider: str | None = None,
    baseline_model: str | None = None,
    baseline_reasoning_effort: str | None = None,
    routes: dict[str, AITaskRoute] | None = None,
) -> dict:
    """Canonical current routing profile: baseline provider/model/reasoning plus parsed task routes."""
    baseline = resolve_ai_config(baseline_provider, model=baseline_model)
    parsed_routes = parse_ai_task_routes() if routes is None else routes
    reasoning = normalize_reasoning_effort(baseline_reasoning_effort) if baseline_reasoning_effort is not None else global_ai_reasoning_effort()
    return {
        "provider": baseline.provider,
        "model": baseline.model,
        "reasoning_effort": reasoning,
        "task_routes": {key: route.to_dict() for key, route in sorted(parsed_routes.items())},
    }


def ai_routing_fingerprint(profile: dict) -> str:
    """Stable fingerprint of a canonical routing profile dict."""
    canonical = json.dumps(profile, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def provenance_from_usage(usage: dict | None) -> dict:
    """Summarize effective provider/model provenance from a usage summary (mixed-aware).

    Reads per-call ``call_records`` first, then the per-provider breakdown, then the baseline
    ``provider``/``model`` fields. Single values stay scalar; multiple values become ``"mixed"``
    with the full sorted lists alongside.
    """
    summary = usage or {}
    providers: list[str] = []
    models: list[str] = []
    for record in summary.get("call_records") or []:
        if not isinstance(record, dict):
            continue
        if record.get("provider") and str(record["provider"]) not in providers:
            providers.append(str(record["provider"]))
        if record.get("model") and str(record["model"]) not in models:
            models.append(str(record["model"]))
    if not providers:
        breakdown = summary.get("provider_breakdown") if isinstance(summary.get("provider_breakdown"), dict) else {}
        for provider_id, bucket in breakdown.items():
            if isinstance(bucket, dict) and bucket.get("calls"):
                providers.append(str(provider_id))
                for model_id in bucket.get("models") or {}:
                    if str(model_id) not in models:
                        models.append(str(model_id))
    if not providers and summary.get("provider"):
        providers.append(str(summary["provider"]))
    if not models and summary.get("model"):
        models.append(str(summary["model"]))
    providers.sort()
    models.sort()
    return {
        "provider": providers[0] if len(providers) == 1 else ("mixed" if providers else None),
        "model": models[0] if len(models) == 1 else ("mixed" if models else None),
        "providers": providers,
        "models": models,
    }


__all__ = [
    "AI_PROVIDER_DISPLAY_NAMES",
    "AI_PROVIDER_ENDPOINTS",
    "AI_PROVIDER_ENV_VARS",
    "DEFAULT_AI_PROVIDER",
    "MODEL_PROVIDERS",
    "PROVIDER_DEFAULT_MODELS",
    "PROVIDER_MODELS",
    "SUPPORTED_AI_PROVIDERS",
    "SUPPORTED_REASONING_EFFORTS",
    "TASK_ROUTE_FIELDS",
    "AIProviderConfig",
    "AITaskConfig",
    "AITaskRoute",
    "ai_api_key_configured",
    "ai_api_key_env_var",
    "ai_provider_from_env",
    "ai_routing_fingerprint",
    "ai_routing_profile",
    "ai_task_api_key_env_var",
    "ai_task_key_configured",
    "argparse_default_ai_model",
    "configured_ai_api_key",
    "default_ai_model",
    "global_ai_reasoning_effort",
    "match_ai_task_route",
    "normalize_ai_provider",
    "normalize_reasoning_effort",
    "parse_ai_task_routes",
    "provenance_from_usage",
    "provider_for_model",
    "resolve_ai_config",
    "resolve_ai_model",
    "resolve_ai_provider",
    "resolve_ai_task_config",
]
