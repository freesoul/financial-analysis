# pylint: disable=duplicate-code,line-too-long
"""Broker-specific provider policies (strict read-only pacing)."""

from __future__ import annotations

from ..data.policies import ProviderPolicy

IBKR_FLEX_POLICY = ProviderPolicy(
    provider="ibkr_flex",
    display_name="Interactive Brokers Flex Web Service",
    min_interval_seconds=1.0,
    requests_per_minute=10,
    daily_quota=500,
    monthly_quota=5000,
    max_concurrency=1,
    connect_timeout_seconds=15.0,
    read_timeout_seconds=60.0,
    max_retries=2,
    backoff_base_seconds=2.0,
    backoff_max_seconds=30.0,
    jitter_seconds=0.25,
    max_retry_after_seconds=120.0,
    freshness_seconds=0.0,
    stale_retention_seconds=0.0,
    allow_stale_on_error=False,
    negative_ttl_missing_seconds=60.0,
    negative_ttl_auth_seconds=60.0,
    negative_ttl_transient_seconds=30.0,
    negative_ttl_quota_seconds=120.0,
    circuit_failure_threshold=5,
    circuit_cooldown_seconds=120.0,
    cost_note="free_existing_broker_entitlement",
    usage_policy="Flex Web Service v3: max 1 request/second and 10 requests/minute per token; reports are generated asynchronously.",
)

ETORO_POLICY = ProviderPolicy(
    provider="etoro",
    display_name="eToro Public API",
    min_interval_seconds=0.25,
    requests_per_minute=55,
    daily_quota=2000,
    monthly_quota=20000,
    max_concurrency=1,
    connect_timeout_seconds=15.0,
    read_timeout_seconds=45.0,
    max_retries=3,
    backoff_base_seconds=1.0,
    backoff_max_seconds=30.0,
    jitter_seconds=0.2,
    max_retry_after_seconds=120.0,
    freshness_seconds=0.0,
    stale_retention_seconds=0.0,
    allow_stale_on_error=False,
    negative_ttl_missing_seconds=60.0,
    negative_ttl_auth_seconds=60.0,
    negative_ttl_transient_seconds=30.0,
    negative_ttl_quota_seconds=120.0,
    circuit_failure_threshold=5,
    circuit_cooldown_seconds=120.0,
    cost_note="free_existing_broker_entitlement",
    usage_policy="eToro Public API: limits are tracked per user key, with shared and endpoint-specific quotas; read-only permissions only.",
)

IBKR_GATEWAY_POLICY = ProviderPolicy(
    provider="ibkr_gateway",
    display_name="Interactive Brokers Client Portal Gateway (local, read-only)",
    min_interval_seconds=1.0,
    requests_per_minute=10,
    daily_quota=1000,
    monthly_quota=10000,
    max_concurrency=1,
    connect_timeout_seconds=10.0,
    read_timeout_seconds=30.0,
    max_retries=1,
    backoff_base_seconds=1.0,
    backoff_max_seconds=10.0,
    jitter_seconds=0.1,
    max_retry_after_seconds=30.0,
    freshness_seconds=0.0,
    stale_retention_seconds=0.0,
    allow_stale_on_error=False,
    negative_ttl_auth_seconds=30.0,
    negative_ttl_transient_seconds=15.0,
    negative_ttl_quota_seconds=60.0,
    circuit_failure_threshold=4,
    circuit_cooldown_seconds=60.0,
    cost_note="local_gateway_no_extra_subscription",
    usage_policy="Local Client Portal Gateway: global 10 requests/second, /portfolio/accounts 1 per 5 seconds, "
    "/iserver/orders and /iserver/trades 1 per 5 seconds; read-only allowlisted endpoints only.",
)

BROKER_POLICIES = {
    "ibkr_flex": IBKR_FLEX_POLICY,
    "etoro": ETORO_POLICY,
    "ibkr_gateway": IBKR_GATEWAY_POLICY,
}

# Only endpoints verified for this offline scaffold. Other providers have no
# permitted endpoints until their exact read-only routes have been reviewed.
BROKER_ENDPOINTS = {
    "ibkr_flex": {
        "host": "ndcdyn.interactivebrokers.com",
        "paths": [
            "/AccountManagement/FlexWebService/SendRequest",
            "/AccountManagement/FlexWebService/GetStatement",
        ],
        "query": {
            "/AccountManagement/FlexWebService/SendRequest": {"t", "q", "v", "fd", "td", "p"},
            "/AccountManagement/FlexWebService/GetStatement": {"t", "q", "v"},
        },
    },
}
