"""Tests for provider acquisition policies, resilience and monitoring."""

import json
import random
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

from invest.data.http import CachedHttpClient, RequestTimeouts
from invest.data.policies import ProviderPolicy, resolve_provider
from invest.errors import (
    AuthenticationError,
    CircuitOpenError,
    MissingDataError,
    QuotaExhaustedError,
    ResponseTimeoutError,
    TransientProviderError,
)


class FakeTime:
    """Controllable monotonic and wall clock for deterministic tests."""

    def __init__(self, wall=None):
        self.wall = wall or datetime(2026, 12, 22, 10, 0, tzinfo=UTC)
        self.monotonic_now = 0.0
        self.sleeps = []

    def clock(self):
        """Return current fake wall time."""
        return self.wall

    def monotonic(self):
        """Return current fake monotonic time."""
        return self.monotonic_now

    def sleep(self, seconds):
        """Record a sleep and advance fake monotonic time."""
        self.sleeps.append(seconds)
        self.monotonic_now += seconds

    def advance_wall(self, seconds):
        """Advance wall time for cache expiry tests."""
        self.wall += timedelta(seconds=seconds)

    def advance_monotonic(self, seconds):
        """Advance monotonic time for circuit cooldown tests."""
        self.monotonic_now += seconds


class ScriptedTransport:
    """Thread-safe test transport with per-call scripted responses."""

    def __init__(self, handler=None, delay=0.0):
        self.handler = handler
        self.delay = delay
        self.calls = []
        self.timeouts = []
        self._lock = threading.Lock()
        self.active = 0
        self.max_active = 0
        self.barrier = None

    def request(self, method, url, headers, body, timeout):
        """Execute a scripted request."""
        with self._lock:
            self.calls.append((method, url, headers, body))
            self.timeouts.append(timeout)
            self.active += 1
            self.max_active = max(self.max_active, self.active)
            call_number = len(self.calls)
        try:
            if self.barrier is not None:
                self.barrier.wait()
            if self.delay:
                time.sleep(self.delay)
            if self.handler is None:
                return 200, "application/json", b'{"ok": true}', {"x": "1"}
            result = self.handler(method, url, call_number, timeout)
            if isinstance(result, Exception):
                raise result
            if len(result) == 3:
                status, content_type, payload = result
                response_headers = {}
            else:
                status, content_type, payload, response_headers = result
            if isinstance(payload, (dict, list)):
                payload = json.dumps(payload).encode("utf-8")
            elif isinstance(payload, str):
                payload = payload.encode("utf-8")
            return status, content_type, payload, response_headers
        finally:
            with self._lock:
                self.active -= 1


def _policy(**overrides):
    base = ProviderPolicy(
        provider="test",
        display_name="Test Provider",
        min_interval_seconds=0.0,
        requests_per_minute=None,
        daily_quota=None,
        monthly_quota=None,
        max_concurrency=2,
        connect_timeout_seconds=1.5,
        read_timeout_seconds=7.5,
        max_retries=0,
        backoff_base_seconds=0.1,
        backoff_max_seconds=5.0,
        jitter_seconds=0.0,
        max_retry_after_seconds=10.0,
        freshness_seconds=10.0,
        stale_retention_seconds=100.0,
        allow_stale_on_error=True,
        negative_ttl_missing_seconds=100.0,
        negative_ttl_auth_seconds=20.0,
        negative_ttl_transient_seconds=5.0,
        negative_ttl_quota_seconds=7.0,
        circuit_failure_threshold=10,
        circuit_cooldown_seconds=30.0,
        cost_per_request_eur=0.01,
    )
    return replace(base, **overrides)


def _client(transport, fake, policy=None, **kwargs):
    policy = policy or _policy()
    settings = {
        "transport": transport,
        "policies": {"test": policy},
        "clock": fake.clock,
        "monotonic": fake.monotonic,
        "sleep": fake.sleep,
        "random_source": random.Random(0),
        "cache_dir": None,
    }
    settings.update(kwargs)
    return CachedHttpClient(**settings)


class RateLimitAndQuotaTests(unittest.TestCase):
    """Tests for centralized rate limits, concurrency and quota protection."""

    def test_provider_rate_limit_min_interval_and_per_minute(self):
        fake = FakeTime()
        transport = ScriptedTransport()
        policy = _policy(min_interval_seconds=0.5, requests_per_minute=2)
        client = _client(transport, fake, policy)
        for path in ("a", "b", "c"):
            response = client.get(f"https://example.test/{path}", provider="test")
            self.assertEqual(response.status, 200)
        self.assertEqual(len(transport.calls), 3)
        self.assertEqual(len(fake.sleeps), 2)
        self.assertAlmostEqual(fake.sleeps[0], 0.5, places=6)
        self.assertGreater(fake.sleeps[1], 59.0)

    def test_daily_monthly_quota_persistent_and_reset(self):
        fake = FakeTime()
        transport = ScriptedTransport()
        policy = _policy(daily_quota=2, monthly_quota=3)
        with tempfile.TemporaryDirectory() as tmp:
            quota_path = Path(tmp) / "quotas.json"
            client = _client(transport, fake, policy, quota_path=quota_path)
            self.assertEqual(client.get("https://example.test/1", provider="test").status, 200)
            self.assertEqual(client.get("https://example.test/2", provider="test").status, 200)
            with self.assertRaises(QuotaExhaustedError):
                client.get_json("https://example.test/3", provider="test")
            self.assertEqual(client.external_calls, 2)
            self.assertEqual(client.metrics()["totals"]["quota_rejections"], 1)
            recreated = _client(transport, fake, policy, quota_path=quota_path)
            with self.assertRaises(QuotaExhaustedError):
                recreated.get("https://example.test/3", provider="test")
            fake.advance_wall(86400)
            next_day = _client(transport, fake, policy, quota_path=quota_path)
            self.assertEqual(next_day.get_json("https://example.test/3", provider="test"), {"ok": True})
            self.assertEqual(next_day.quotas.snapshot()["test"]["month_count"], 3)
            with self.assertRaises(QuotaExhaustedError):
                next_day.get("https://example.test/4", provider="test")
            fake.advance_wall(32 * 86400)
            next_month = _client(transport, fake, policy, quota_path=quota_path)
            self.assertEqual(next_month.get("https://example.test/4", provider="test").status, 200)

    def test_retry_cannot_exceed_quota_or_keep_spending(self):
        fake = FakeTime()
        transport = ScriptedTransport(handler=lambda *_args: (500, "text/plain", "boom", {}))
        policy = _policy(daily_quota=1, max_retries=2)
        client = _client(transport, fake, policy)
        with self.assertRaises(QuotaExhaustedError):
            client.get_json("https://example.test/retry", provider="test")
        self.assertEqual(len(transport.calls), 1)
        self.assertEqual(client.external_calls, 1)

    def test_retries_are_bounded_by_max_retries(self):
        fake = FakeTime()
        transport = ScriptedTransport(handler=lambda *_args: (503, "text/plain", "down", {}))
        policy = _policy(max_retries=2)
        client = _client(transport, fake, policy)
        with self.assertRaises(TransientProviderError):
            client.get_json("https://example.test/down", provider="test")
        self.assertEqual(len(transport.calls), 3)
        self.assertEqual(client.metrics()["totals"]["retries"], 2)

    def test_configurable_concurrency_limit_per_provider(self):
        fake = FakeTime()
        transport = ScriptedTransport(delay=0.05)
        policy = _policy(max_concurrency=2)
        client = _client(transport, fake, policy)

        def fetch(index):
            return client.get(f"https://example.test/{index}", provider="test").status

        with ThreadPoolExecutor(max_workers=6) as pool:
            statuses = list(pool.map(fetch, range(6)))
        self.assertEqual(statuses, [200] * 6)
        self.assertLessEqual(transport.max_active, 2)
        self.assertEqual(transport.max_active, 2)


class RetryAndBackoffTests(unittest.TestCase):
    """Tests for retries, jitter, Retry-After and timeout configuration."""

    def test_exponential_backoff_and_jitter(self):
        fake = FakeTime()
        statuses = iter((500, 500, 200))
        transport = ScriptedTransport(handler=lambda *_args: (next(statuses), "application/json", '{"ok": true}', {}))
        policy = _policy(max_retries=2, backoff_base_seconds=0.1, jitter_seconds=0.0)
        client = _client(transport, fake, policy)
        response = client.get_json("https://example.test/backoff", provider="test")
        self.assertEqual(response, {"ok": True})
        self.assertEqual(len(transport.calls), 3)
        self.assertEqual(fake.sleeps, [0.1, 0.2])
        self.assertEqual(client.metrics()["totals"]["retries"], 2)

        fake_jitter = FakeTime()
        statuses = iter((500, 200))
        transport_jitter = ScriptedTransport(
            handler=lambda *_args: (next(statuses), "application/json", '{"ok": true}', {})
        )
        policy_jitter = _policy(max_retries=1, backoff_base_seconds=0.1, jitter_seconds=0.05)
        client_jitter = _client(
            transport_jitter,
            fake_jitter,
            policy_jitter,
            random_source=random.Random(0),
        )
        client_jitter.get_json("https://example.test/jitter", provider="test")
        self.assertEqual(len(fake_jitter.sleeps), 1)
        self.assertGreaterEqual(fake_jitter.sleeps[0], 0.1)
        self.assertLessEqual(fake_jitter.sleeps[0], 0.15)

    def test_retry_after_honored_and_capped(self):
        fake = FakeTime()
        statuses = iter(
            (
                (429, "application/json", "throttled", {"retry-after": "1"}),
                (200, "application/json", '{"ok": true}', {}),
            )
        )
        transport = ScriptedTransport(handler=lambda *_args: next(statuses))
        policy = _policy(max_retries=1, jitter_seconds=0.0)
        client = _client(transport, fake, policy)
        self.assertEqual(
            client.get_json("https://example.test/retry-after", provider="test"),
            {"ok": True},
        )
        self.assertEqual(len(transport.calls), 2)
        self.assertEqual(fake.sleeps, [1.0])

        fake_long = FakeTime()
        transport_long = ScriptedTransport(
            handler=lambda *_args: (
                429,
                "application/json",
                "throttled",
                {"retry-after": "120"},
            )
        )
        client_long = _client(transport_long, fake_long, policy)
        with self.assertRaises(QuotaExhaustedError):
            client_long.get_json("https://example.test/long", provider="test")
        self.assertEqual(len(transport_long.calls), 1)
        self.assertEqual(fake_long.sleeps, [])

    def test_configurable_timeouts_and_cost_latency_metrics(self):
        fake = FakeTime()
        transport = ScriptedTransport()
        policy = _policy(
            connect_timeout_seconds=1.25,
            read_timeout_seconds=6.5,
            cost_per_request_eur=0.02,
        )
        client = _client(transport, fake, policy)
        client.get("https://example.test/timeout", provider="test")
        self.assertEqual(transport.timeouts[0], RequestTimeouts(1.25, 6.5))
        metrics = client.metrics()
        row = metrics["providers"]["test"]
        self.assertEqual(row["external_calls"], 1)
        self.assertEqual(row["requests"], 1)
        self.assertAlmostEqual(row["estimated_cost_eur"], 0.02)
        self.assertGreaterEqual(row["latency_ms_total"], 0.0)
        self.assertEqual(metrics["totals"]["external_calls"], 1)

    def test_transport_timeout_is_classified_as_transient(self):
        fake = FakeTime()
        transport = ScriptedTransport(handler=lambda *_args: ResponseTimeoutError("read timed out"))
        policy = _policy(max_retries=1)
        client = _client(transport, fake, policy)
        with self.assertRaises(ResponseTimeoutError):
            client.get("https://example.test/slow", provider="test")
        self.assertEqual(len(transport.calls), 2)
        self.assertEqual(
            client.metrics()["providers"]["test"]["errors_by_type"]["ResponseTimeoutError"],
            2,
        )


class CacheAndBreakerTests(unittest.TestCase):
    """Tests for single-flight, freshness, stale degradation and breakers."""

    def test_single_flight_deduplicates_concurrent_identical_requests(self):
        fake = FakeTime()
        started = threading.Event()
        release = threading.Event()

        def handler(*_args):
            started.set()
            release.wait(timeout=5)
            return 200, "application/json", '{"ok": true}', {}

        transport = ScriptedTransport(handler=handler)
        client = _client(transport, fake, _policy(max_retries=0))
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(client.get, "https://example.test/same", None, "test")
            self.assertTrue(started.wait(timeout=2))
            second = pool.submit(client.get, "https://example.test/same", None, "test")
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                if client.metrics()["totals"]["deduplicated_requests"] >= 1:
                    break
                time.sleep(0.01)
            release.set()
            results = [first.result(timeout=5), second.result(timeout=5)]
        self.assertEqual(len(transport.calls), 1)
        self.assertEqual(client.external_calls, 1)
        self.assertEqual(client.metrics()["totals"]["deduplicated_requests"], 1)
        self.assertEqual({result.status for result in results}, {200})
        self.assertTrue(any(result.deduplicated for result in results))

    def test_persistent_cache_freshness_and_explicit_stale_degradation(self):
        fake = FakeTime()
        calls = {"count": 0}

        def handler(*_args):
            calls["count"] += 1
            if calls["count"] == 1:
                return 200, "application/json", '{"v": 1}', {}
            return TransientProviderError("upstream down")

        transport = ScriptedTransport(handler=handler)
        policy = _policy(freshness_seconds=10, stale_retention_seconds=100)
        with tempfile.TemporaryDirectory() as tmp:
            client = _client(transport, fake, policy, cache_dir=Path(tmp))
            url = "https://example.test/cache"
            first = client.get(url, provider="test")
            self.assertEqual(first.status, 200)
            self.assertFalse(first.stale)
            self.assertEqual(client.external_calls, 1)
            fake.advance_wall(5)
            fresh_cached = client.get(url, provider="test")
            self.assertTrue(fresh_cached.from_cache)
            self.assertFalse(fresh_cached.stale)
            self.assertEqual(client.external_calls, 1)
            self.assertEqual(client.metrics()["totals"]["fresh_cache_hits"], 1)
            fake.advance_wall(15)
            stale = client.get(url, provider="test")
            self.assertTrue(stale.stale)
            self.assertTrue(stale.from_cache)
            self.assertEqual(stale.stale_reason, "TransientProviderError")
            self.assertEqual(stale.json(), {"v": 1})
            self.assertEqual(client.external_calls, 2)
            self.assertEqual(client.metrics()["totals"]["stale_served"], 1)
            self.assertEqual(client.metrics()["totals"]["cache_hits"], 2)

    def test_negative_cache_failure_specific_expiry_and_error_types(self):
        fake = FakeTime()
        status_map = {
            "missing": ((404, "text/plain", "missing", {}), MissingDataError),
            "auth": ((401, "text/plain", "denied", {}), AuthenticationError),
            "quota": ((429, "text/plain", "throttled", {"retry-after": "3"}), QuotaExhaustedError),
            "server": ((500, "text/plain", "boom", {}), TransientProviderError),
        }
        transport = ScriptedTransport(
            handler=lambda method, url, _call, _timeout: status_map[url.rsplit("/", 1)[-1]][0]
        )
        policy = _policy(
            max_retries=0,
            negative_ttl_missing_seconds=100,
            negative_ttl_auth_seconds=20,
            negative_ttl_transient_seconds=5,
            negative_ttl_quota_seconds=7,
        )
        with tempfile.TemporaryDirectory() as tmp:
            client = _client(transport, fake, policy, cache_dir=Path(tmp))
            for name, (_response, error_type) in status_map.items():
                url = f"https://example.test/{name}"
                with self.assertRaises(error_type):
                    client.get_json(url, provider="test")
                calls_after_first = len(transport.calls)
                with self.assertRaises(error_type):
                    client.get_json(url, provider="test")
                self.assertEqual(len(transport.calls), calls_after_first)
            metrics = client.metrics()["providers"]["test"]
            self.assertEqual(metrics["negative_cache_hits"], 4)
            self.assertEqual(metrics["errors_by_type"]["MissingDataError"], 1)
            self.assertEqual(metrics["errors_by_type"]["AuthenticationError"], 1)
            self.assertEqual(metrics["errors_by_type"]["QuotaExhaustedError"], 1)
            self.assertEqual(metrics["errors_by_type"]["TransientProviderError"], 1)
            fake.advance_wall(25)
            with self.assertRaises(AuthenticationError):
                client.get_json("https://example.test/auth", provider="test")
            calls_before = len(transport.calls)
            with self.assertRaises(TransientProviderError):
                client.get_json("https://example.test/server", provider="test")
            self.assertEqual(len(transport.calls), calls_before + 1)

    def test_circuit_breaker_opens_half_opens_and_serves_marked_stale(self):
        fake = FakeTime()
        calls = {"count": 0}

        def handler(*_args):
            calls["count"] += 1
            if calls["count"] == 1:
                return 200, "application/json", '{"v": 1}', {}
            return 500, "text/plain", "boom", {}

        transport = ScriptedTransport(handler=handler)
        policy = _policy(
            max_retries=0,
            freshness_seconds=10,
            stale_retention_seconds=100,
            circuit_failure_threshold=2,
            circuit_cooldown_seconds=30,
        )
        with tempfile.TemporaryDirectory() as tmp:
            client = _client(transport, fake, policy, cache_dir=Path(tmp))
            url = "https://example.test/breaker"
            client.get(url, provider="test")
            fake.advance_wall(20)
            first_stale = client.get(url, provider="test")
            self.assertTrue(first_stale.stale)
            self.assertEqual(first_stale.stale_reason, "TransientProviderError")
            second_stale = client.get(url, provider="test")
            self.assertTrue(second_stale.stale)
            third_stale = client.get(url, provider="test")
            self.assertTrue(third_stale.stale)
            self.assertEqual(third_stale.stale_reason, "circuit_open")
            self.assertEqual(len(transport.calls), 3)
            self.assertEqual(client.metrics()["totals"]["circuit_rejections"], 1)

        fake2 = FakeTime()
        transport2 = ScriptedTransport(
            handler=lambda *_args: (
                500,
                "text/plain",
                "boom",
                {},
            )
        )
        client2 = _client(transport2, fake2, _policy(max_retries=0, circuit_failure_threshold=2))
        with self.assertRaises(TransientProviderError):
            client2.get_json("https://example.test/open", provider="test")
        with self.assertRaises(TransientProviderError):
            client2.get_json("https://example.test/open", provider="test")
        with self.assertRaises(CircuitOpenError):
            client2.get_json("https://example.test/open", provider="test")
        self.assertEqual(len(transport2.calls), 2)
        fake2.advance_monotonic(31)
        transport2.handler = lambda *_args: (200, "application/json", '{"ok": true}', {})
        self.assertEqual(
            client2.get_json("https://example.test/open", provider="test"),
            {"ok": True},
        )
        self.assertEqual(len(transport2.calls), 3)


class PolicyResolutionTests(unittest.TestCase):
    """Tests for centralized host-to-provider resolution."""

    def test_host_resolution_for_configured_providers(self):
        self.assertEqual(resolve_provider("https://data.sec.gov/submissions/x.json"), "sec")
        self.assertEqual(resolve_provider("https://api.gleif.org/api/v1/lei-records/x"), "gleif")
        self.assertEqual(resolve_provider("https://filings.xbrl.org/x.json"), "esef")
        self.assertEqual(resolve_provider("https://mopsov.twse.com.tw/x"), "mops")
        self.assertEqual(resolve_provider("https://unknown.example/x"), "default")
        self.assertIsInstance(resolve_provider("https://finnhub.io/x"), str)


if __name__ == "__main__":
    unittest.main()
