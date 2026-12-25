"""Offline (hermetic) helpers: build a cache-only HTTP client and AI client; block external calls.

Set ``INVEST_OFFLINE=1`` (or pass the offline transport explicitly) to make every cache miss raise
``OfflineViolation`` instead of silently contacting a provider. Warm local caches (HTTP response cache and AI
result cache) continue to serve normally. Existing tests pass explicit stub transports and are unaffected.
"""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path

from ..company.ai import OpenAIClient
from ..data.http import CachedHttpClient, OfflineTransport, OfflineViolation, offline_mode_requested
from ..data.policies import DEFAULT_PROVIDER_POLICIES


def offline_http(cache_dir: Path | str, *, policies: dict | None = None) -> CachedHttpClient:
    """Build a cache-only HTTP client whose transport refuses any external request."""
    return CachedHttpClient(
        cache_dir=Path(cache_dir),
        transport=OfflineTransport(),
        policies=policies or {"openai": DEFAULT_PROVIDER_POLICIES["openai"]},
        min_interval_seconds=0,
    )


def offline_ai_client(
    cache_dir: Path | str,
    *,
    usage_root: Path | str | None = None,
    budget_eur: float = 5.0,
    result_cache: bool = True,
) -> OpenAIClient:
    """Build a cache-only OpenAI client (zero external calls; cache miss -> OfflineViolation)."""
    client = OpenAIClient(
        api_key="offline-placeholder",
        budget_eur=budget_eur,
        http=offline_http(cache_dir),
        cache_dir=Path(cache_dir),
        usage_root=Path(usage_root) if usage_root is not None else Path(cache_dir),
    )
    client.use_result_cache = result_cache
    return client


@contextmanager
def offline_env():
    """Context manager that sets INVEST_OFFLINE=1 for the duration of a block."""
    import os

    previous = os.environ.get("INVEST_OFFLINE")
    os.environ["INVEST_OFFLINE"] = "1"
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop("INVEST_OFFLINE", None)
        else:
            os.environ["INVEST_OFFLINE"] = previous


__all__ = ["OfflineViolation", "offline_ai_client", "offline_env", "offline_http", "offline_mode_requested"]
