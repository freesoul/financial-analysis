"""Regression tests for provider-agnostic market-data routing in the unified analysis pipeline.

These simulate the failure that produced an empty NFLX report: EODHD (or FMP) returning HTTP 402
and taking the pipeline down. The router must fall back across providers, classify failures and,
when every price source fails, return ``price=None`` instead of raising so independent research
continues and valuation is explicitly refused.
"""

from __future__ import annotations

import json
import os
import unittest
import urllib.parse
from datetime import UTC, datetime

from invest.analysis import market_data
from invest.analysis.acquisition import _profile_snapshot, estimate_robust_beta
from invest.data.http import CachedHttpClient
from invest.data.policies import ProviderPolicy, get_policy
from invest.errors import QuotaExhaustedError

AS_OF = datetime(2026, 12, 24, 15, 0, tzinfo=UTC)


class _ScriptedTransport:
    """Transport that dispatches by URL host/path to canned responses."""

    def __init__(self, handler):
        self.handler = handler
        self.calls: list[str] = []

    def request(self, method, url, headers, body, timeout):
        self.calls.append(url)
        result = self.handler(method, url)
        status, payload = result
        if isinstance(payload, (dict, list)):
            payload = json.dumps(payload).encode("utf-8")
        elif isinstance(payload, str):
            payload = payload.encode("utf-8")
        return status, "application/json", payload, {}


def _client(handler) -> CachedHttpClient:
    transport = _ScriptedTransport(handler)
    # Tighten retries so 402/429/5xx do not slow the tests; keep committed defaults elsewhere.
    policies = {
        "eodhd": _fast(get_policy("eodhd")),
        "fmp": _fast(get_policy("fmp")),
        "finnhub": _fast(get_policy("finnhub")),
        "marketstack": _fast(get_policy("marketstack")),
        "default": _fast(get_policy("default")),
    }
    client = CachedHttpClient(
        transport=transport,
        policies=policies,
        cache_dir=None,
        min_interval_seconds=0.0,
    )
    return client


def _fast(policy: ProviderPolicy) -> ProviderPolicy:
    from dataclasses import replace

    return replace(policy, max_retries=0, backoff_base_seconds=0.0, jitter_seconds=0.0)


def _yahoo_chart_payload(symbol, price=650.0, currency="USD", months=30):
    now = int(AS_OF.timestamp())
    timestamps = [now - (months - i) * 30 * 86400 for i in range(months)]
    closes = [price - (months - i) * 0.5 for i in range(months)]
    return {
        "chart": {
            "result": [
                {
                    "meta": {"currency": currency, "regularMarketPrice": price, "regularMarketTime": now - 3600},
                    "timestamp": timestamps,
                    "indicators": {"quote": [{"close": closes}], "adjclose": [{"adjclose": closes}]},
                }
            ],
            "error": None,
        }
    }


def _route(method, url, *, eodhd_status=402, fmp_status=429, finnhub_status=403, marketstack_status=402, yahoo_ok=True, yahoo_status=200):
    host = urllib.parse.urlparse(url).hostname or ""
    if "eodhd.com" in host:
        if eodhd_status != 200:
            return eodhd_status, {"error": "Payment required"}
        return 200, [{"date": AS_OF.date().isoformat(), "close": 100.0, "adjusted_close": 100.0}]
    if "financialmodelingprep.com" in host:
        if fmp_status != 200:
            return fmp_status, {"error": "invalid api key"}
        return 200, [
            {
                "symbol": "NFLX",
                "price": 650.0,
                "exchange": "NASDAQ",
                "sector": "Communication Services",
                "industry": "Entertainment",
                "currency": "USD",
                "marketCap": 280e9,
                "beta": 1.2,
            }
        ]
    if "finnhub.io" in host:
        return finnhub_status, {"c": 0} if finnhub_status != 200 else {"c": 651.0, "t": int(AS_OF.timestamp()) - 3600}
    if "marketstack.com" in host:
        return marketstack_status, {"data": []} if marketstack_status != 200 else {"data": [{"symbol": "NFLX", "close": 652.0, "date": AS_OF.date().isoformat()}]}
    if "finance.yahoo.com" in host:
        if not yahoo_ok:
            return yahoo_status, {"chart": {"result": None, "error": {"code": "Not Found"}}}
        return 200, _yahoo_chart_payload("NFLX")
    return 200, {}


@unittest.skipUnless(os.environ.get("EODHD_API_KEY"), "provider key env required to exercise configured-key routes")
def _patched_env(**values):
    """Context manager to set env vars for the duration of a test."""
    import contextlib

    @contextlib.contextmanager
    def _cm():
        old = {k: os.environ.get(k) for k in values}
        os.environ.update(values)
        try:
            yield
        finally:
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    return _cm()


class _EnvVars:
    def __init__(self, **values):
        self.values = values
        self.old: dict[str, str | None] = {}

    def __enter__(self):
        for k, v in self.values.items():
            self.old[k] = os.environ.get(k)
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        market_data.reset_provider_availability()

    def __exit__(self, *exc):
        for k, v in self.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        market_data.reset_provider_availability()


class ProviderFallbackTests(unittest.TestCase):
    """EODHD 402 must not prevent price acquisition via another provider."""

    def test_eodhd_402_falls_back_to_yahoo(self):
        client = _client(lambda m, u: _route(m, u, fmp_status=429, eodhd_status=402))
        with _EnvVars(EODHD_API_KEY="test-key", FMP_API_KEY="test-key", FINNHUB_API_KEY="test-key", MARKETSTACK_API_KEY="test-key"):
            result = market_data.fetch_listing_price("NFLX", http=client, as_of=AS_OF)
        self.assertEqual(result["quote_state"], "ok")
        self.assertIsNotNone(result["price"])
        self.assertEqual(result["provider"], "yahoo")
        self.assertTrue(result["fallback_used"])
        outcomes = {a["provider"]: a["outcome"] for a in result["attempts"]}
        self.assertEqual(outcomes["fmp"], "quota")
        self.assertEqual(outcomes["yahoo"], "ok")

    def test_eodhd_402_is_classified_as_quota_and_not_retried_repeatedly(self):
        calls = {"eodhd": 0}

        def handler(m, u):
            host = urllib.parse.urlparse(u).hostname or ""
            if "eodhd.com" in host:
                calls["eodhd"] += 1
            return _route(m, u, fmp_status=429, eodhd_status=402)

        client = _client(handler)
        with _EnvVars(EODHD_API_KEY="test-key", FMP_API_KEY="test-key", FINNHUB_API_KEY=None, MARKETSTACK_API_KEY=None):
            first = market_data.fetch_listing_price("NFLX", http=client, as_of=AS_OF)
            self.assertEqual(first["provider"], "yahoo")
            second = market_data.fetch_listing_price("AAPL", http=client, as_of=AS_OF)
        self.assertEqual(second["provider"], "yahoo")
        # Sticky: the second ticker must not re-hit the quota-exhausted providers.
        self.assertEqual(calls["eodhd"], 0)

    def test_quota_exhausted_error_class_matches_402(self):
        client = _client(lambda m, u: (402, {"error": "payment required"}))
        response = client.get("https://eodhd.com/api/eod/NFLX.US?api_token=x")
        with self.assertRaises(QuotaExhaustedError):
            client.raise_for_status(response)


class AlternativeProviderFailureTests(unittest.TestCase):
    """When the primary and one alternative fail, the next reliable provider still answers."""

    def test_yahoo_failure_falls_through_to_eodhd(self):
        client = _client(lambda m, u: _route(m, u, fmp_status=429, eodhd_status=200, yahoo_ok=False, yahoo_status=503))
        with _EnvVars(EODHD_API_KEY="test-key", FMP_API_KEY="test-key", FINNHUB_API_KEY=None, MARKETSTACK_API_KEY=None):
            result = market_data.fetch_listing_price("NFLX", http=client, as_of=AS_OF)
        self.assertEqual(result["quote_state"], "ok")
        self.assertEqual(result["provider"], "eodhd")
        outcomes = {a["provider"]: a["outcome"] for a in result["attempts"]}
        self.assertEqual(outcomes["yahoo"], "timeout")
        self.assertEqual(outcomes["eodhd"], "ok")

    def test_fmp_402_auth_and_timeout_classified_separately(self):
        client = _client(lambda m, u: _route(m, u, fmp_status=402, eodhd_status=403, finnhub_status=500, yahoo_ok=False, yahoo_status=401))
        with _EnvVars(EODHD_API_KEY="test-key", FMP_API_KEY="test-key", FINNHUB_API_KEY="test-key", MARKETSTACK_API_KEY=None):
            result = market_data.fetch_listing_price("NFLX", http=client, as_of=AS_OF)
        outcomes = {a["provider"]: a["outcome"] for a in result["attempts"]}
        self.assertEqual(outcomes["fmp"], "quota")
        self.assertEqual(outcomes["yahoo"], "auth")
        self.assertEqual(outcomes["eodhd"], "auth")
        self.assertEqual(outcomes["finnhub"], "timeout")
        self.assertEqual(result["quote_state"], "unavailable")


class CompletePriceUnavailabilityTests(unittest.TestCase):
    """If every provider fails, the profile must return price=None and never raise."""

    def test_profile_snapshot_degrades_without_price(self):
        def handler(m, u):
            host = urllib.parse.urlparse(u).hostname or ""
            if "sec.gov" in host or "data.sec.gov" in host:
                if "/submissions/" in u:
                    return 200, {
                        "cik": "0001065280",
                        "name": "Netflix, Inc.",
                        "sic": "7841",
                        "sicDescription": "Services-Video Tape Rental",
                        "addresses": {"business": {"stateOrCountry": "CA"}},
                        "exchanges": ["NASDAQ"],
                    }
                return 200, {}
            return _route(m, u, fmp_status=402, eodhd_status=402, finnhub_status=403, marketstack_status=402, yahoo_ok=False, yahoo_status=502)

        client = _client(handler)
        identity = {"cik": "0001065280", "name": "Netflix, Inc."}
        with _EnvVars(EODHD_API_KEY="test-key", FMP_API_KEY="test-key", FINNHUB_API_KEY="test-key", MARKETSTACK_API_KEY="test-key"):
            market = _profile_snapshot("NFLX", client, identity, AS_OF)
        self.assertIsNone(market["price"])
        self.assertEqual(market["quote_state"], "unavailable")
        self.assertIn("price_unavailable_reason", market)
        self.assertTrue(market["market_data_attempts"])
        self.assertIsNone(market["beta"])  # beta also unavailable, not fabricated

    def test_robust_beta_does_not_raise_when_history_unavailable(self):
        def handler(m, u):
            return _route(m, u, yahoo_ok=False, yahoo_status=502, fmp_status=402, eodhd_status=402)

        client = _client(handler)
        with _EnvVars(EODHD_API_KEY="test-key", FMP_API_KEY="test-key"):
            beta = estimate_robust_beta("NFLX", peers=None, http=client, as_of=AS_OF, market={"beta": None})
        # Falls back to the disclosed market-beta anchor instead of raising.
        self.assertIsNotNone(beta.get("selected_own_beta"))
        self.assertIn("fallback", (beta.get("reliability") or "").lower() or beta.get("selection_basis") or "")


if __name__ == "__main__":
    unittest.main()
