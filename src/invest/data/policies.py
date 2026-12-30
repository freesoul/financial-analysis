"""Central provider policies for rate limits, quotas, retries and caching."""

import os
import urllib.parse
from dataclasses import dataclass


@dataclass(frozen=True)
class ProviderPolicy:
    """Configurable acquisition policy for one provider."""

    provider: str
    display_name: str
    min_interval_seconds: float = 0.05
    requests_per_minute: int | None = 60
    daily_quota: int | None = None
    monthly_quota: int | None = None
    max_concurrency: int = 2
    connect_timeout_seconds: float = 10.0
    read_timeout_seconds: float = 30.0
    max_retries: int = 2
    backoff_base_seconds: float = 0.1
    backoff_max_seconds: float = 5.0
    jitter_seconds: float = 0.05
    max_retry_after_seconds: float = 60.0
    freshness_seconds: float = 3600.0
    stale_retention_seconds: float = 604800.0
    allow_stale_on_error: bool = True
    negative_ttl_missing_seconds: float = 3600.0
    negative_ttl_auth_seconds: float = 300.0
    negative_ttl_transient_seconds: float = 30.0
    negative_ttl_quota_seconds: float = 60.0
    circuit_failure_threshold: int = 5
    circuit_cooldown_seconds: float = 60.0
    cost_per_request_eur: float = 0.0
    cost_note: str = "free_public"
    usage_policy: str = ""


DEFAULT_PROVIDER_POLICIES = {
    "default": ProviderPolicy(
        provider="default",
        display_name="Generic HTTP",
        usage_policy="Generic conservative defaults; override per provider.",
    ),
    "sec": ProviderPolicy(
        provider="sec",
        display_name="SEC EDGAR",
        min_interval_seconds=0.15,
        requests_per_minute=240,
        daily_quota=5000,
        monthly_quota=50000,
        max_concurrency=2,
        freshness_seconds=21600,
        stale_retention_seconds=1209600,
        usage_policy=("SEC public data policy: declared User-Agent contact, below 10 requests/second, respect fair-access limits."),
    ),
    "gleif": ProviderPolicy(
        provider="gleif",
        display_name="GLEIF",
        min_interval_seconds=0.2,
        requests_per_minute=60,
        daily_quota=1000,
        monthly_quota=10000,
        max_concurrency=2,
        freshness_seconds=604800,
        stale_retention_seconds=2592000,
        usage_policy="GLEIF public API terms; verify redistribution terms before sharing.",
    ),
    "openfigi": ProviderPolicy(
        provider="openfigi",
        display_name="OpenFIGI",
        min_interval_seconds=0.5,
        requests_per_minute=20,
        daily_quota=500,
        monthly_quota=5000,
        max_concurrency=2,
        freshness_seconds=2592000,
        stale_retention_seconds=7776000,
        usage_policy="OpenFIGI mapping API terms; anonymous tier is rate-limited.",
    ),
    "marketstack": ProviderPolicy(
        provider="marketstack",
        display_name="Marketstack",
        min_interval_seconds=1.0,
        requests_per_minute=15,
        daily_quota=500,
        monthly_quota=5000,
        max_concurrency=1,
        freshness_seconds=86400,
        stale_retention_seconds=604800,
        cost_note="existing_configured_plan",
        usage_policy="Marketstack plan terms; internal research use only.",
    ),
    "finnhub": ProviderPolicy(
        provider="finnhub",
        display_name="Finnhub",
        min_interval_seconds=0.2,
        requests_per_minute=50,
        daily_quota=5000,
        monthly_quota=50000,
        max_concurrency=2,
        freshness_seconds=3600,
        stale_retention_seconds=604800,
        cost_note="existing_configured_plan",
        usage_policy="Finnhub plan terms; some local-market endpoints require higher tier.",
    ),
    "fmp": ProviderPolicy(
        provider="fmp",
        display_name="Financial Modeling Prep",
        min_interval_seconds=0.2,
        requests_per_minute=60,
        daily_quota=250,
        monthly_quota=5000,
        max_concurrency=2,
        freshness_seconds=86400,
        stale_retention_seconds=604800,
        cost_note="existing_configured_plan",
        usage_policy="FMP plan terms; stable endpoints only on current plan.",
        negative_ttl_quota_seconds=1800.0,
    ),
    "eodhd": ProviderPolicy(
        provider="eodhd",
        display_name="EODHD",
        min_interval_seconds=0.2,
        requests_per_minute=60,
        daily_quota=1000,
        monthly_quota=20000,
        max_concurrency=2,
        freshness_seconds=86400,
        stale_retention_seconds=604800,
        cost_note="existing_configured_plan",
        usage_policy="EODHD terms; EOD data only on current plan; no intraday redistribution.",
    ),
    "ecb": ProviderPolicy(
        provider="ecb",
        display_name="ECB Data Portal",
        min_interval_seconds=0.2,
        requests_per_minute=60,
        daily_quota=1000,
        monthly_quota=10000,
        max_concurrency=2,
        freshness_seconds=86400,
        stale_retention_seconds=2592000,
        usage_policy="ECB statistical data terms; reference rates only.",
    ),
    "mops": ProviderPolicy(
        provider="mops",
        display_name="Taiwan MOPS",
        min_interval_seconds=1.0,
        requests_per_minute=30,
        daily_quota=500,
        monthly_quota=5000,
        max_concurrency=1,
        connect_timeout_seconds=15.0,
        read_timeout_seconds=60.0,
        freshness_seconds=604800,
        stale_retention_seconds=2592000,
        usage_policy="Taiwan MOPS public filing pages; conservative rate limits.",
    ),
    "esef": ProviderPolicy(
        provider="esef",
        display_name="ESEF / filings.xbrl.org",
        min_interval_seconds=1.0,
        requests_per_minute=10,
        daily_quota=200,
        monthly_quota=2000,
        max_concurrency=1,
        connect_timeout_seconds=20.0,
        read_timeout_seconds=90.0,
        max_retries=2,
        freshness_seconds=2592000,
        stale_retention_seconds=7776000,
        usage_policy="ESEF public filing index; avoid aggressive polling of flaky endpoints.",
    ),
    "openai": ProviderPolicy(
        provider="openai",
        display_name="OpenAI",
        min_interval_seconds=0.5,
        requests_per_minute=60,
        daily_quota=500,
        monthly_quota=5000,
        max_concurrency=2,
        connect_timeout_seconds=10,
        read_timeout_seconds=60,
        max_retries=1,
        freshness_seconds=86400,
        stale_retention_seconds=604800,
        cost_note="paid_token_usage_budget_guarded",
        usage_policy="OpenAI API paid usage; budget guard and token/cost logging required; do not log secrets.",
    ),
    "openrouter": ProviderPolicy(
        provider="openrouter",
        display_name="OpenRouter",
        min_interval_seconds=0.5,
        requests_per_minute=60,
        daily_quota=500,
        monthly_quota=5000,
        max_concurrency=2,
        connect_timeout_seconds=10,
        read_timeout_seconds=60,
        max_retries=1,
        freshness_seconds=86400,
        stale_retention_seconds=604800,
        cost_note="paid_token_usage_budget_guarded",
        usage_policy="OpenRouter API paid usage; budget guard and token/cost logging required; do not log secrets.",
    ),
    "news_rss": ProviderPolicy(
        provider="news_rss",
        display_name="Public news RSS",
        min_interval_seconds=1.0,
        requests_per_minute=20,
        daily_quota=500,
        monthly_quota=5000,
        max_concurrency=1,
        freshness_seconds=3600,
        stale_retention_seconds=604800,
        usage_policy="Public RSS headline/snippet metadata only; link to publisher; not used as sole quantitative evidence.",
    ),
    "fred": ProviderPolicy(
        provider="fred",
        display_name="FRED / ALFRED",
        min_interval_seconds=0.2,
        requests_per_minute=100,
        daily_quota=5000,
        monthly_quota=50000,
        max_concurrency=2,
        freshness_seconds=3600,
        stale_retention_seconds=2592000,
        cost_note="free_public_key",
        usage_policy="FRED/ALFRED API terms: free API key; preserve vintage and release dates.",
    ),
    "cboe": ProviderPolicy(
        provider="cboe",
        display_name="Cboe public indices",
        min_interval_seconds=0.3,
        requests_per_minute=30,
        daily_quota=1000,
        monthly_quota=10000,
        max_concurrency=2,
        freshness_seconds=86400,
        stale_retention_seconds=2592000,
        usage_policy="Cboe public daily index history; internal research use; VIX has no volume.",
    ),
    "treasury": ProviderPolicy(
        provider="treasury",
        display_name="US Treasury",
        min_interval_seconds=0.3,
        requests_per_minute=30,
        daily_quota=1000,
        monthly_quota=10000,
        max_concurrency=2,
        freshness_seconds=86400,
        stale_retention_seconds=2592000,
        usage_policy="US Treasury public yield-curve CSV; internal research use.",
    ),
    "worldbank": ProviderPolicy(
        provider="worldbank",
        display_name="World Bank",
        min_interval_seconds=0.3,
        requests_per_minute=30,
        daily_quota=1000,
        monthly_quota=10000,
        max_concurrency=2,
        freshness_seconds=86400 * 30,
        stale_retention_seconds=2592000,
        usage_policy="World Bank Indicators API public data; check attribution/terms.",
    ),
    "federalregister": ProviderPolicy(
        provider="federalregister",
        display_name="Federal Register",
        min_interval_seconds=0.3,
        requests_per_minute=30,
        daily_quota=1000,
        monthly_quota=10000,
        max_concurrency=2,
        freshness_seconds=86400,
        stale_retention_seconds=2592000,
        usage_policy="Federal Register public API; internal research use.",
    ),
    "gdelt": ProviderPolicy(
        provider="gdelt",
        display_name="GDELT DOC 2.0",
        min_interval_seconds=2.0,
        requests_per_minute=10,
        daily_quota=200,
        monthly_quota=2000,
        max_concurrency=1,
        connect_timeout_seconds=15.0,
        freshness_seconds=3600,
        stale_retention_seconds=604800,
        negative_ttl_quota_seconds=900.0,
        usage_policy="GDELT DOC 2.0 public API; free/keyless; discovery-only metadata, respect rate limits and historical window.",
    ),
    "federalreserve": ProviderPolicy(
        provider="federalreserve",
        display_name="Federal Reserve public feeds",
        min_interval_seconds=0.5,
        requests_per_minute=30,
        daily_quota=1000,
        monthly_quota=10000,
        max_concurrency=1,
        freshness_seconds=3600,
        stale_retention_seconds=604800,
        usage_policy="Federal Reserve public RSS/release feeds; official statements only, internal research use.",
    ),
    "eia": ProviderPolicy(
        provider="eia",
        display_name="US Energy Information Administration",
        min_interval_seconds=0.5,
        requests_per_minute=20,
        daily_quota=500,
        monthly_quota=5000,
        max_concurrency=1,
        freshness_seconds=21600,
        stale_retention_seconds=604800,
        negative_ttl_quota_seconds=900.0,
        usage_policy="EIA API v2 public key optional; preserve units/series definitions; internal research use.",
    ),
    "equibles": ProviderPolicy(
        provider="equibles",
        display_name="Equibles",
        min_interval_seconds=0.25,
        requests_per_minute=60,
        daily_quota=8000,
        monthly_quota=None,
        max_concurrency=1,
        max_retries=0,
        max_retry_after_seconds=300.0,
        freshness_seconds=86400,
        stale_retention_seconds=7776000,
        negative_ttl_missing_seconds=1800.0,
        negative_ttl_auth_seconds=300.0,
        negative_ttl_transient_seconds=30.0,
        negative_ttl_quota_seconds=300.0,
        circuit_failure_threshold=3,
        circuit_cooldown_seconds=300.0,
        usage_policy=(
            "Equibles REST API: Free tier 100 requests/day and Plus 10,000 requests/day, shared with MCP, "
            "resets 00:00 UTC. Default automated budget is 8,000/day to reserve ~2,000 interactive "
            "requests; override with INVEST_EQUIBLES_DAILY_BUDGET (clamped to 0-10000). Credentials are "
            "sent only in the Authorization Bearer header "
            "and must never be logged, cached in URLs or emitted. Personal/private research and sending "
            "data to an AI assistant for the user's own analysis are permitted; display or redistribution "
            "requires Equibles Pro/written permission. Persist raw responses only in gitignored caches."
        ),
    ),
}


def _env_daily_budget(default: int) -> int:
    """Read a configurable positive integer daily budget from the environment."""
    raw = str(os.environ.get("INVEST_EQUIBLES_DAILY_BUDGET", "")).strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return max(0, min(10000, value))


PROVIDER_HOSTS = {
    "data.sec.gov": "sec",
    "www.sec.gov": "sec",
    "api.gleif.org": "gleif",
    "api.openfigi.com": "openfigi",
    "api.marketstack.com": "marketstack",
    "finnhub.io": "finnhub",
    "financialmodelingprep.com": "fmp",
    "eodhd.com": "eodhd",
    "data-api.ecb.europa.eu": "ecb",
    "mopsov.twse.com.tw": "mops",
    "mops.twse.com.tw": "mops",
    "filings.xbrl.org": "esef",
    "cdn.cboe.com": "cboe",
    "home.treasury.gov": "treasury",
    "api.worldbank.org": "worldbank",
    "www.federalregister.gov": "federalregister",
    "api.stlouisfed.org": "fred",
    "api.gdeltproject.org": "gdelt",
    "www.federalreserve.gov": "federalreserve",
    "www.ecb.europa.eu": "ecb",
    "api.eia.gov": "eia",
    "api.equibles.com": "equibles",
    "api.openai.com": "openai",
    "openrouter.ai": "openrouter",
    "news.google.com": "news_rss",
}


def resolve_provider(url: str) -> str:
    """Resolve a provider id from a request URL hostname."""
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    for candidate, provider in PROVIDER_HOSTS.items():
        if host == candidate or host.endswith("." + candidate):
            return provider
    return "default"


def get_policy(
    provider: str,
    overrides: dict[str, ProviderPolicy] | None = None,
) -> ProviderPolicy:
    """Return a provider policy with optional explicit overrides."""
    if overrides and provider in overrides:
        return overrides[provider]
    policy = DEFAULT_PROVIDER_POLICIES.get(provider, DEFAULT_PROVIDER_POLICIES["default"])
    if provider == "equibles" and policy.daily_quota is not None:
        budget = _env_daily_budget(policy.daily_quota)
        if budget != policy.daily_quota:
            policy = dataclass_replace(policy, daily_quota=budget)
    return policy


def dataclass_replace(policy: ProviderPolicy, **changes) -> ProviderPolicy:
    """Return a copy of a provider policy with selected fields replaced."""
    return ProviderPolicy(**{**policy.__dict__, **changes})
