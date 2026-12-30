"""Offline (hermetic) helpers: build a cache-only HTTP client and AI client; block external calls.

Set ``INVEST_OFFLINE=1`` (or pass the offline transport explicitly) to make every cache miss raise
``OfflineViolation`` instead of silently contacting a provider. Warm local caches (HTTP response cache and AI
result cache) continue to serve normally. Existing tests pass explicit stub transports and are unaffected.
"""

from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path

from ..ai.provider import PROVIDER_DEFAULT_MODELS, normalize_reasoning_effort, parse_ai_task_routes, resolve_ai_config, resolve_ai_provider
from ..company.ai import OpenAIClient
from ..data.http import CachedHttpClient, OfflineTransport, OfflineViolation, offline_mode_requested
from ..data.policies import DEFAULT_PROVIDER_POLICIES


def offline_http(cache_dir: Path | str, *, policies: dict | None = None) -> CachedHttpClient:
    """Build a cache-only HTTP client whose transport refuses any external request."""
    return CachedHttpClient(
        cache_dir=Path(cache_dir),
        transport=OfflineTransport(),
        policies=policies
        or {
            "openai": DEFAULT_PROVIDER_POLICIES["openai"],
            "openrouter": DEFAULT_PROVIDER_POLICIES["openrouter"],
        },
        min_interval_seconds=0,
    )


def offline_ai_client(
    cache_dir: Path | str,
    *,
    usage_root: Path | str | None = None,
    budget_eur: float = 5.0,
    result_cache: bool = True,
    provider: str | None = None,
    model: str | None = None,
) -> OpenAIClient:
    """Build a cache-only AI client (zero external calls; cache miss -> OfflineViolation).

    Provider/model resolution follows the same contract as the live client (explicit argument >
    ``INVEST_AI_PROVIDER``/``INVEST_AI_MODEL`` > built-in OpenRouter/Muse default; pass
    ``provider="openai"`` for recorded OpenAI fixtures). The placeholder key is never sent: cache
    hits are served locally and misses are refused by the offline transport.
    """
    # Resolve first and bind the placeholder key to the resolved provider explicitly, so the
    # placeholder can never be treated as an unbound legacy key for an env-selected provider.
    _config = resolve_ai_config(provider, model=model)
    client = OpenAIClient(
        api_key="offline-placeholder",
        provider=_config.provider,
        model=_config.model,
        budget_eur=budget_eur,
        http=offline_http(cache_dir),
        cache_dir=Path(cache_dir),
        usage_root=Path(usage_root) if usage_root is not None else Path(cache_dir),
    )
    client.use_result_cache = result_cache
    return client


def replay_provider_env(
    provider: str | None = "openai",
    model: str | None = None,
    *,
    task_routes: str | None = None,
    reasoning_effort: str | None = None,
) -> dict[str, str]:
    """Return subprocess env pinning a replay provider/model, independent of ambient config.

    Dev replay/prompt-capture default to the recorded OpenAI legacy fixtures (``openai`` /
    ``gpt-6.1-terra``) even when the ambient environment selects OpenRouter; callers may override
    with an explicit provider/model. Model defaults to the pinned provider's default. Ambient
    task routes/global reasoning are cleared unless explicitly supplied (validated) overrides
    are given for reproducibility.
    """
    pinned_provider = resolve_ai_provider(provider or "openai")
    _config = resolve_ai_config(pinned_provider, model=model or PROVIDER_DEFAULT_MODELS[pinned_provider])
    routes_value = ""
    if task_routes is not None:
        parse_ai_task_routes(task_routes)  # validate fail-closed before pinning
        routes_value = task_routes
    reasoning_value = normalize_reasoning_effort(reasoning_effort, source="reasoning_effort") if reasoning_effort is not None else None
    return {
        "INVEST_AI_PROVIDER": _config.provider,
        "INVEST_AI_MODEL": _config.model,
        "INVEST_AI_TASK_ROUTES": routes_value,
        "INVEST_AI_REASONING_EFFORT": reasoning_value or "",
    }


@contextmanager
def offline_env():
    """Context manager that sets INVEST_OFFLINE=1 for the duration of a block."""
    previous = os.environ.get("INVEST_OFFLINE")
    os.environ["INVEST_OFFLINE"] = "1"
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop("INVEST_OFFLINE", None)
        else:
            os.environ["INVEST_OFFLINE"] = previous


__all__ = ["OfflineViolation", "offline_ai_client", "offline_env", "offline_http", "offline_mode_requested", "replay_provider_env"]
