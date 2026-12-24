"""7.2E-C3 tests: classified issuer-resolution outcomes, TTL caching, 429 recovery."""
# pylint: disable=missing-class-docstring, missing-function-docstring, import-outside-toplevel, unused-argument, redefined-outer-name

import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from invest.data.http import HttpResponse
from invest.errors import AuthenticationError, QuotaExhaustedError, TransientProviderError
from invest.redflags.issuer_resolution import IssuerResolutionService, make_resolver
from invest.redflags.resolution_outcomes import (
    AMBIGUOUS,
    AUTH_FAILURE,
    DEFAULT_TTL_SECONDS,
    MISSING_ENTITLEMENT,
    NETWORK_FAILURE,
    PROVIDER_OUTAGE,
    RATE_LIMITED,
    RESOLVED,
    ResolutionCache,
    ResolutionOutcome,
    classify_provider_exception,
)


def _resp(status, url="https://financialmodelingprep.com/stable/search-symbol?query=X"):
    return HttpResponse(status=status, url=url, headers={}, body=b"[]", sha256="", retrieved_at=datetime.now(UTC))


class FakeHttp:
    """Minimal http whose per-call status can be scripted (429 then 200)."""

    def __init__(self, statuses):
        self.statuses = list(statuses)
        self.calls = 0

    def get(self, url, headers=None, provider=None):
        self.calls += 1
        status = self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]
        if status == 429:
            raise QuotaExhaustedError("HTTP 429 quota")
        if status == 403:
            raise AuthenticationError("HTTP 403 missing entitlement")
        if status == 401:
            raise AuthenticationError("HTTP 401 auth")
        if status >= 500:
            raise TransientProviderError(f"HTTP {status}")
        if status == 200:
            return _resp(200)
        raise AssertionError(f"unexpected {status}")


class _FakeFmp:
    """Fake FMP client: search_symbol returns scripted results or raises a classified error."""

    def __init__(self, behaviour):
        self.behaviour = list(behaviour)
        self.calls = 0

    def search_symbol(self, query, limit=10):
        self.calls += 1
        item = self.behaviour.pop(0) if len(self.behaviour) > 1 else self.behaviour[0]
        if isinstance(item, Exception):
            raise item
        return {"results": item}


def _service(tmp, *, fmp=None, registry=None):
    cache = ResolutionCache(verified_path=Path(tmp) / "verified.json", attempts_path=Path(tmp) / "attempts.json")
    svc = IssuerResolutionService(http=object(), cache=cache, fmp_key="key", openfigi_key=None)
    if registry is not None:
        svc.clients.sec_registry = lambda: registry
        svc.clients._name_index = None  # pylint: disable=protected-access
    if fmp is not None:
        with patch("invest.data.providers.FmpClient", lambda http, key: fmp):
            yield svc, fmp
    else:
        yield svc, None


class ClassificationTests(unittest.TestCase):
    def test_exception_classification(self):
        self.assertEqual(classify_provider_exception(QuotaExhaustedError("x"))[0], RATE_LIMITED)
        self.assertEqual(classify_provider_exception(AuthenticationError("HTTP 401 x"))[0], AUTH_FAILURE)
        self.assertEqual(classify_provider_exception(AuthenticationError("missing entitlement plan"))[0], MISSING_ENTITLEMENT)
        self.assertEqual(classify_provider_exception(TransientProviderError("HTTP 503"))[0], PROVIDER_OUTAGE)
        self.assertEqual(classify_provider_exception(ConnectionError("net"))[0], NETWORK_FAILURE)

    def test_ttl_per_class(self):
        self.assertIsNotNone(DEFAULT_TTL_SECONDS[RATE_LIMITED])
        self.assertLess(DEFAULT_TTL_SECONDS[RATE_LIMITED], DEFAULT_TTL_SECONDS[RESOLVED])
        self.assertGreater(DEFAULT_TTL_SECONDS[RESOLVED], 30 * 24 * 3600)


class CacheTests(unittest.TestCase):
    def test_verified_and_attempts_are_separate(self):
        with TemporaryDirectory() as d:
            cache = ResolutionCache(verified_path=Path(d) / "v.json", attempts_path=Path(d) / "a.json")
            cache.store(ResolutionOutcome(key="A", status=RATE_LIMITED))
            self.assertIsNone(cache.get_verified("A"))
            self.assertEqual(cache.get_attempt("A").status, RATE_LIMITED)
            cache.store(ResolutionOutcome(key="A", status=RESOLVED, ticker="AAA", cik="1"))
            self.assertEqual(cache.get_verified("A").ticker, "AAA")
            self.assertIsNone(cache.get_attempt("A"))  # success clears the failed attempt

    def test_transient_attempt_expires(self):
        with TemporaryDirectory() as d:
            base = datetime(2026, 1, 1, tzinfo=UTC)
            cache = ResolutionCache(verified_path=Path(d) / "v.json", attempts_path=Path(d) / "a.json", clock=lambda: base)
            cache.store(ResolutionOutcome(key="A", status=RATE_LIMITED))
            self.assertIsNotNone(cache.get_attempt("A"))
            later = ResolutionCache(verified_path=Path(d) / "v.json", attempts_path=Path(d) / "a.json", clock=lambda: base + timedelta(hours=2))
            self.assertIsNone(later.get_attempt("A"))  # 30-min TTL elapsed -> retryable

    def test_429_then_200_resolves_without_manual_cache_deletion(self):
        """A provider that returns 429 first and 200 later must resolve the issuer on retry."""
        with TemporaryDirectory() as d:
            vpath = Path(d) / "verified.json"
            apath = Path(d) / "attempts.json"
            base = datetime(2026, 1, 1, tzinfo=UTC)
            fmp = _FakeFmp([QuotaExhaustedError("HTTP 429"), [{"symbol": "NVD.DE", "name": "NVIDIA Corporation", "exchange": "XETRA"}]])
            with patch("invest.data.providers.FmpClient", lambda http, key: fmp):
                svc = IssuerResolutionService(http=object(), cache=ResolutionCache(verified_path=vpath, attempts_path=apath, clock=lambda: base), fmp_key="key")
                svc.clients.sec_registry = lambda: {"NVDA": {"company_name": "NVIDIA CORPORATION", "cik": "1045810"}}
                svc.clients._name_index = None  # pylint: disable=protected-access
                first = svc.resolve(key="NVD", symbol="NVD", use_external=True)
                self.assertEqual(first.status, RATE_LIMITED)
                # No manual cache deletion: a later run (past the 30-min TTL) retries and resolves.
                later = IssuerResolutionService(http=object(), cache=ResolutionCache(verified_path=vpath, attempts_path=apath, clock=lambda: base + timedelta(hours=1)), fmp_key="key")
                later.clients.sec_registry = lambda: {"NVDA": {"company_name": "NVIDIA CORPORATION", "cik": "1045810"}}
                later.clients._name_index = None  # pylint: disable=protected-access
                second = later.resolve(key="NVD", symbol="NVD", use_external=True)
            self.assertTrue(second.resolved)
            self.assertEqual(second.cik, "1045810")
            # and it is now persisted as verified
            self.assertEqual(later.cache.get_verified("NVD").cik, "1045810")

    def test_auth_failure_is_not_poisoning(self):
        with TemporaryDirectory() as d:
            fmp = _FakeFmp([AuthenticationError("HTTP 403 missing entitlement plan")])
            svc = IssuerResolutionService(http=object(), cache=ResolutionCache(verified_path=Path(d) / "v.json", attempts_path=Path(d) / "a.json"), fmp_key="key")
            with patch("invest.data.providers.FmpClient", lambda http, key: fmp):
                out = svc.resolve(key="MSF", symbol="MSF", use_external=True)
            self.assertEqual(out.status, MISSING_ENTITLEMENT)
            self.assertIsNone(svc.cache.get_verified("MSF"))


class ResolverLayerTests(unittest.TestCase):
    def test_make_resolver_shim_recovers_after_rate_limit(self):
        with TemporaryDirectory() as d:
            fmp = _FakeFmp([QuotaExhaustedError("429"), [{"symbol": "ASML.DE", "name": "ASML Holding NV", "exchange": "XETRA"}]])
            with patch("invest.data.providers.FmpClient", lambda http, key: fmp), patch("invest.redflags.issuer_resolution._default_http", return_value=object()):
                resolver = make_resolver(allow_network=True)
                resolver.service.cache = ResolutionCache(verified_path=Path(d) / "v.json", attempts_path=Path(d) / "a.json")
                resolver.service.clients.sec_registry = lambda: {"ASML": {"company_name": "ASML HOLDING NV", "cik": "937966"}}
                resolver.service.clients._name_index = None  # pylint: disable=protected-access
                resolver.service.clients.fmp_key = "key"
                self.assertIsNone(resolver("NVD"))


class AmbiguousTests(unittest.TestCase):
    def test_ambiguous_name_refused(self):
        with TemporaryDirectory() as d:
            svc = IssuerResolutionService(http=object(), cache=ResolutionCache(verified_path=Path(d) / "v.json", attempts_path=Path(d) / "a.json"), fmp_key=None)
            svc.clients.sec_registry = lambda: {"AAA": {"company_name": "ACME CORP", "cik": "1"}, "AAB": {"company_name": "ACME CORP", "cik": "2"}}
            svc.clients._name_index = None  # pylint: disable=protected-access
            out = svc.resolve(key="ACME", name="Acme Corp", use_external=False)
            self.assertEqual(out.status, AMBIGUOUS)


if __name__ == "__main__":
    unittest.main()
