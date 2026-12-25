"""Milestone 7.3.5 — persistent default acquisition cache and freshness-aware offline replay."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from invest.cli import _resolve_analyze_cache_dirs
from invest.data.http import CachedHttpClient, OfflineTransport
from invest.data.policies import ProviderPolicy


class _StubTransport:
    def __init__(self, payload: dict) -> None:
        self.payload = payload
        self.calls = 0

    def request(self, method, url, headers, body, timeout):
        self.calls += 1
        return 200, "application/json", json.dumps(self.payload).encode(), {}


def _args(**overrides):
    base = {"refresh": False, "cache_dir": None, "no_ai_cache": False}
    base.update(overrides)
    return SimpleNamespace(**base)


class DefaultAnalyzeCacheTests(unittest.TestCase):
    def test_default_is_persistent_cache_not_temp(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"INVEST_CACHE_DIR": tmp}):
            base, ai_cache = _resolve_analyze_cache_dirs(_args())
            self.assertEqual(base, Path(tmp) / "analyze")
            self.assertEqual(ai_cache, base / "_ai_cache")
            self.assertTrue(base.exists() and ai_cache.exists())
            # Two calls resolve to the same persistent dirs (reused across runs).
            base2, ai2 = _resolve_analyze_cache_dirs(_args())
            self.assertEqual((base, ai_cache), (base2, ai2))

    def test_explicit_cache_dir_is_used_verbatim(self):
        with tempfile.TemporaryDirectory() as tmp:
            explicit = Path(tmp) / "experiment"
            base, ai_cache = _resolve_analyze_cache_dirs(_args(cache_dir=str(explicit)))
            self.assertEqual(base, explicit)
            self.assertEqual(ai_cache, explicit / "_ai_cache")

    def test_refresh_uses_fresh_temporary_dir_and_never_persistent(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"INVEST_CACHE_DIR": tmp}):
            base, _ = _resolve_analyze_cache_dirs(_args(refresh=True, cache_dir=str(Path(tmp) / "explicit")))
            self.assertNotEqual(base, Path(tmp) / "analyze")
            self.assertNotEqual(base, Path(tmp) / "explicit")
            self.assertIn("invest_refresh_analyze_", base.name)

    def test_no_ai_cache_uses_separate_temporary_ai_cache_but_reuses_evidence(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"INVEST_CACHE_DIR": tmp}):
            base, ai_cache = _resolve_analyze_cache_dirs(_args(no_ai_cache=True))
            self.assertEqual(base, Path(tmp) / "analyze")
            self.assertNotEqual(ai_cache, base / "_ai_cache")
            self.assertIn("invest_ai_nocache_", ai_cache.name)


class FreshnessAwareCacheTests(unittest.TestCase):
    def _clock(self, start: datetime):
        state = {"now": start}

        def clock():
            return state["now"]

        return clock, state

    def test_offline_serves_recorded_response_after_freshness_expires(self):
        clock, state = self._clock(datetime(2026, 1, 1, tzinfo=UTC))
        transport = _StubTransport({"price": 100})
        policies = {"finnhub": ProviderPolicy(provider="finnhub", display_name="Finnhub", freshness_seconds=3600)}
        with tempfile.TemporaryDirectory() as tmp:
            warm = CachedHttpClient(cache_dir=Path(tmp), transport=transport, policies=policies, clock=clock, min_interval_seconds=0)
            first = warm.get_json("https://api.finnhub.io/quote?symbol=X", provider="finnhub")
            self.assertEqual(first, {"price": 100})
            self.assertEqual(transport.calls, 1)
            state["now"] = state["now"] + timedelta(seconds=4000)  # beyond the 1h freshness window
            offline = CachedHttpClient(cache_dir=Path(tmp), transport=OfflineTransport(), policies=policies, clock=clock, min_interval_seconds=0)
            calls_before = offline.external_calls
            replayed = offline.get_json("https://api.finnhub.io/quote?symbol=X", provider="finnhub")
            self.assertEqual(replayed, {"price": 100})
            self.assertEqual(offline.external_calls, calls_before)

    def test_price_refresh_does_not_invalidate_stable_filing(self):
        clock, state = self._clock(datetime(2026, 1, 1, tzinfo=UTC))
        price_transport = _StubTransport({"price": 100})
        sec_transport = _StubTransport({"filing": "10-K"})
        policies = {
            "finnhub": ProviderPolicy(provider="finnhub", display_name="Finnhub", freshness_seconds=3600),
            "sec": ProviderPolicy(provider="sec", display_name="SEC", freshness_seconds=21600),
        }
        with tempfile.TemporaryDirectory() as tmp:
            warm = CachedHttpClient(cache_dir=Path(tmp), transport=price_transport, policies=policies, clock=clock, min_interval_seconds=0)
            warm.get_json("https://api.finnhub.io/quote?symbol=X", provider="finnhub")
            sec_warm = CachedHttpClient(cache_dir=Path(tmp), transport=sec_transport, policies=policies, clock=clock, min_interval_seconds=0)
            sec_warm.get_json("https://data.sec.gov/submissions/CIK0000000001.json", provider="sec")
            self.assertEqual((price_transport.calls, sec_transport.calls), (1, 1))
            state["now"] = state["now"] + timedelta(seconds=4000)  # price stale; SEC filing still fresh (6h)
            # A refresh of the price uses a new transport response but leaves the filing untouched.
            refreshed_price = CachedHttpClient(cache_dir=Path(tmp), transport=_StubTransport({"price": 105}), policies=policies, clock=clock, min_interval_seconds=0)
            self.assertEqual(refreshed_price.get_json("https://api.finnhub.io/quote?symbol=X", provider="finnhub"), {"price": 105})
            after_transport = _StubTransport({"should": "not be called"})
            after = CachedHttpClient(cache_dir=Path(tmp), transport=after_transport, policies=policies, clock=clock, min_interval_seconds=0)
            self.assertEqual(after.get_json("https://data.sec.gov/submissions/CIK0000000001.json", provider="sec"), {"filing": "10-K"})
            self.assertEqual(after_transport.calls, 0)


if __name__ == "__main__":
    unittest.main()


class ResultCacheIsolationTests(unittest.TestCase):
    def test_result_cache_root_isolated_for_refresh_and_explicit_cache_dir(self):
        from invest.cli import _analyze_result_cache_root

        base = Path("/tmp/exp/analyze")
        usage = Path("/tmp/home/.cache/invest")
        self.assertIsNone(_analyze_result_cache_root(_args(refresh=True), base, usage))
        self.assertEqual(_analyze_result_cache_root(_args(cache_dir=str(base)), base, usage), base)
        self.assertEqual(_analyze_result_cache_root(_args(), base, usage), usage)

    def test_offline_client_does_not_persist_cache_metadata(self):
        from invest.data.http import OfflineViolation

        with tempfile.TemporaryDirectory() as tmp:
            client = CachedHttpClient(cache_dir=Path(tmp), transport=OfflineTransport(), policies={}, min_interval_seconds=0)
            with self.assertRaises(OfflineViolation):
                client.get_json("https://api.finnhub.io/quote?symbol=X", provider="finnhub")
            self.assertFalse((Path(tmp) / "metrics.json").exists())
            self.assertFalse((Path(tmp) / "quotas.json").exists())
