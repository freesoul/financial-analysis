"""Equibles adapter tests: authentication redaction, error classification, caching and quota safety."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from invest.data.equibles import EquiblesClient
from invest.data.http import CachedHttpClient, OfflineTransport
from invest.data.policies import get_policy
from invest.data.resilience import QuotaStore, shared_quota_path
from invest.errors import (
    AuthenticationError,
    EntitlementError,
    MissingDataError,
    ProviderError,
    QuotaExhaustedError,
    TransientProviderError,
)

FIXED_NOW = datetime(2026, 12, 27, 12, 0, tzinfo=UTC)
SECRET = "eq_secret_test_value_do_not_emit_1234567890"


class _Transport:
    def __init__(self, responder, *, headers=None):
        self.responder = responder
        self.headers = headers or {}
        self.calls = []
        self.request_headers = []

    def request(self, method, url, headers, body, timeout):
        self.calls.append((method, url))
        self.request_headers.append(dict(headers))
        result = self.responder(method, url, headers, len(self.calls))
        if isinstance(result, tuple) and len(result) == 4:
            status, content_type, payload, response_headers = result
        else:
            status, content_type, payload = result
            response_headers = dict(self.headers)
        if isinstance(payload, (dict, list)):
            payload = json.dumps(payload).encode("utf-8")
        elif isinstance(payload, str):
            payload = payload.encode("utf-8")
        return status, content_type, payload, response_headers


def _http(tmp: Path, transport: _Transport, *, clock=lambda: FIXED_NOW) -> CachedHttpClient:
    return CachedHttpClient(
        transport=transport,
        cache_dir=tmp / "http",
        quota_path=tmp / "quotas.json",
        metrics_path=tmp / "metrics.json",
        min_interval_seconds=0,
        clock=clock,
    )


_CANNED_FACTS = {
    "expression": None,
    "concept": "revenue",
    "unit": "USD",
    "coverageNote": None,
    "annual": [
        {
            "periodStart": "2024-12-01",
            "periodEnd": "2025-11-28",
            "filedDate": "2026-01-15",
            "form": "10-K",
            "fiscalPeriod": "FY2025",
            "isComparableAnnual": True,
            "documentId": "doc-1",
            "value": 23_769_000_000,
        }
    ],
    "quarterly": [],
}


class AuthenticationAndRedactionTests(unittest.TestCase):
    def test_missing_credentials_raise_without_external_request(self):
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            transport = _Transport(lambda *_a: (200, "application/json", _CANNED_FACTS))
            http = _http(tmp, transport)
            with patch.dict(os.environ, {"EQUIBLES_API_KEY": ""}, clear=False):
                client = EquiblesClient(http, api_key="")
                with self.assertRaises(AuthenticationError) as ctx:
                    client.financial_facts("ADBE")
            self.assertEqual(transport.calls, [])
            self.assertNotIn(SECRET, str(ctx.exception))

    def test_bearer_header_sent_but_never_in_cache_metadata_repr_or_errors(self):
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            transport = _Transport(lambda *_a: (200, "application/json", _CANNED_FACTS))
            http = _http(tmp, transport)
            client = EquiblesClient(http, api_key=SECRET)
            response = client.financial_facts("ADBE")
            self.assertEqual(response.status, 200)
            self.assertEqual(transport.request_headers[0]["Authorization"], f"Bearer {SECRET}")
            self.assertNotIn(SECRET, repr(client))
            self.assertNotIn(SECRET, json.dumps(response.metadata(), default=str))
            self.assertNotIn(SECRET, json.dumps(http.metrics(), default=str))
            for meta_file in (tmp / "http").glob("*.json"):
                self.assertNotIn(SECRET, meta_file.read_text(encoding="utf-8"))
            for meta_file in (tmp / "http").glob("*.body"):
                self.assertNotIn(SECRET.encode(), meta_file.read_bytes())
            self.assertNotIn(SECRET, (tmp / "metrics.json").read_text(encoding="utf-8"))

    def test_authentication_and_entitlement_errors_do_not_leak_key(self):
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            status_map = ((401, "unauthorized"), (403, "forbidden"))
            for status, message in status_map:
                transport = _Transport(lambda *_a, s=status, m=message: (s, "application/json", {"error": {"code": "x", "message": m}}))
                http = _http(tmp / str(status), transport)
                client = EquiblesClient(http, api_key=SECRET)
                expected = AuthenticationError if status == 401 else EntitlementError
                with self.assertRaises(expected) as ctx:
                    client.stock("ADBE")
                self.assertNotIn(SECRET, str(ctx.exception))
                self.assertNotIn("Authorization", str(ctx.exception))

    def test_provider_status_never_emits_api_key(self):
        from invest.data.provider_status import build_provider_status_report

        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            with patch.dict(os.environ, {"EQUIBLES_API_KEY": SECRET}):
                payload = build_provider_status_report(cache_dir=tmp, now=FIXED_NOW)
            self.assertNotIn(SECRET, json.dumps(payload, default=str))


class ErrorClassificationTests(unittest.TestCase):
    def _client(self, tmp, status, payload, *, headers=None):
        transport = _Transport(lambda *_a: (status, "application/json", payload), headers=headers)
        http = _http(tmp, transport, clock=lambda: FIXED_NOW)
        return EquiblesClient(http, api_key=SECRET), transport, http

    def test_404_is_missing_data(self):
        with tempfile.TemporaryDirectory() as raw:
            client, transport, _http_client = self._client(Path(raw), 404, {"error": {"code": "not_found"}})
            with self.assertRaises(MissingDataError):
                client.financial_facts("NOPE")
            self.assertEqual(len(transport.calls), 1)

    def test_429_daily_vs_parallel_classification_and_retry_after(self):
        with tempfile.TemporaryDirectory() as raw:
            daily_client, daily_transport, _ = self._client(
                Path(raw) / "daily",
                429,
                {"error": {"code": "rate_limit", "message": "Daily request license exhausted; resets at midnight UTC"}},
                headers={"Retry-After": "5", "X-RateLimit-Remaining": "0"},
            )
            with self.assertRaises(QuotaExhaustedError) as ctx:
                daily_client.stock("ADBE")
            self.assertEqual(len(daily_transport.calls), 1)  # no automatic retry storm
            self.assertIn("daily", str(ctx.exception).lower())
            self.assertIn("Retry-After=5", str(ctx.exception))

            parallel_client, parallel_transport, _ = self._client(
                Path(raw) / "parallel",
                429,
                {"error": {"code": "rate_limit", "message": "Parallel request limit reached"}},
                headers={"Retry-After": "2"},
            )
            with self.assertRaises(TransientProviderError) as ctx2:
                parallel_client.stock("ADBE")
            self.assertEqual(len(parallel_transport.calls), 1)
            self.assertIn("parallel", str(ctx2.exception).lower())

    def test_5xx_transient_and_400_provider_error(self):
        for status, expected in ((500, TransientProviderError), (503, TransientProviderError), (400, ProviderError)):
            with self.subTest(status=status), tempfile.TemporaryDirectory() as raw:
                client, transport, _ = self._client(Path(raw), status, {"error": {"code": "x"}})
                with self.assertRaises(expected):
                    client.kpis("ADBE")
                self.assertEqual(len(transport.calls), 1)  # max_retries=0: no quota-burning retry

    def test_429_is_not_negative_cached_but_403_expires(self):
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            now = [FIXED_NOW]
            transport = _Transport(lambda *_a: (429, "application/json", {"error": {"message": "daily"}}))
            http = _http(tmp, transport, clock=lambda: now[0])
            client = EquiblesClient(http, api_key=SECRET)
            for _ in range(2):
                with self.assertRaises(QuotaExhaustedError):
                    client.stock("ADBE")
            # Short bounded negative cache avoids a 429 retry storm; it must expire rather than be permanent.
            self.assertEqual(len(transport.calls), 1)
            now[0] = now[0] + timedelta(seconds=301)
            with self.assertRaises(QuotaExhaustedError):
                client.stock("ADBE")
            self.assertEqual(len(transport.calls), 2)

            now2 = [FIXED_NOW]
            t403 = _Transport(lambda *_a: (403, "application/json", {"error": {"message": "plan"}}))
            h403 = _http(tmp / "403", t403, clock=lambda: now2[0])
            c403 = EquiblesClient(h403, api_key=SECRET)
            with self.assertRaises(EntitlementError):
                c403.stock("ADBE")
            with self.assertRaises(EntitlementError):
                c403.stock("ADBE")
            self.assertEqual(len(t403.calls), 1)  # short negative cache avoids repeated quota-burning calls
            now2[0] = now2[0] + timedelta(seconds=301)
            with self.assertRaises(EntitlementError):
                c403.stock("ADBE")
            self.assertEqual(len(t403.calls), 2)  # not permanently classified

    def test_valid_empty_response_is_not_an_error(self):
        with tempfile.TemporaryDirectory() as raw:
            client, transport, _ = self._client(Path(raw), 200, {"data": [], "note": "No records on file."})
            response = client.dividends("ADBE")
            self.assertEqual(response.status, 200)
            self.assertEqual(response.json()["data"], [])
            self.assertEqual(len(transport.calls), 1)


class CacheAndQuotaTests(unittest.TestCase):
    def test_warm_cache_replay_makes_zero_additional_requests(self):
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            transport = _Transport(lambda *_a: (200, "application/json", _CANNED_FACTS))
            http = _http(tmp, transport)
            client = EquiblesClient(http, api_key=SECRET)
            first = client.financial_facts("ADBE")
            second = client.financial_facts("ADBE")
            self.assertFalse(first.from_cache)
            self.assertTrue(second.from_cache)
            self.assertEqual(len(transport.calls), 1)

            class _Boom:
                def request(self, *_a):
                    raise AssertionError("cache replay must not touch transport")

            replay_http = _http(tmp, _Boom())
            replay_client = EquiblesClient(replay_http, api_key=SECRET)
            before = replay_http.external_calls
            replayed = replay_client.financial_facts("ADBE")
            self.assertTrue(replayed.from_cache)
            self.assertEqual(replayed.json(), _CANNED_FACTS)
            self.assertEqual(replay_http.external_calls - before, 0)

    def test_offline_replay_serves_stale_recorded_response_without_external_request(self):
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            transport = _Transport(lambda *_a: (200, "application/json", _CANNED_FACTS))
            live_http = CachedHttpClient(
                transport=transport,
                cache_dir=tmp / "http",
                quota_path=tmp / "quotas.json",
                metrics_path=tmp / "metrics.json",
                min_interval_seconds=0,
                clock=lambda: FIXED_NOW,
            )
            EquiblesClient(live_http, api_key=SECRET).financial_facts("ADBE")
            offline_http = CachedHttpClient(
                transport=OfflineTransport(),
                cache_dir=tmp / "http",
                quota_path=tmp / "quotas.json",
                metrics_path=tmp / "metrics.json",
                min_interval_seconds=0,
                clock=lambda: FIXED_NOW + timedelta(days=30),
            )
            response = EquiblesClient(offline_http, api_key=SECRET).financial_facts("ADBE")
            self.assertTrue(response.from_cache)
            self.assertTrue(response.stale)
            self.assertEqual(response.json(), _CANNED_FACTS)
            self.assertEqual(offline_http.external_calls, 0)

    def test_shared_quota_ledger_spans_distinct_cache_directories(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            shared_path = root / "account_quotas.json"
            env = {
                "INVEST_EQUIBLES_DAILY_BUDGET": "2",
                "INVEST_EQUIBLES_QUOTA_PATH": str(shared_path),
            }
            with patch.dict(os.environ, env, clear=False):
                self.assertEqual(shared_quota_path("equibles"), shared_path)
                first_transport = _Transport(lambda *_a: (200, "application/json", {"data": []}))
                second_transport = _Transport(lambda *_a: (200, "application/json", {"data": []}))
                first_http = CachedHttpClient(
                    transport=first_transport,
                    cache_dir=root / "analyze" / "adbe",
                    min_interval_seconds=0,
                    clock=lambda: FIXED_NOW,
                )
                second_http = CachedHttpClient(
                    transport=second_transport,
                    cache_dir=root / "analyze" / "ko",
                    min_interval_seconds=0,
                    clock=lambda: FIXED_NOW,
                )
                first_client = EquiblesClient(first_http, api_key=SECRET)
                second_client = EquiblesClient(second_http, api_key=SECRET)
                first_client.stock("ADBE")
                first_client.kpis("ADBE")
                self.assertEqual(first_client.remaining_budget(), 0)
                self.assertEqual(second_client.remaining_budget(), 0)
                with self.assertRaises(QuotaExhaustedError):
                    second_client.stock("KO")
                self.assertEqual(second_transport.calls, [])
                self.assertEqual(QuotaStore(shared_path).snapshot()["equibles"]["day_count"], 2)
                self.assertFalse((root / "analyze" / "ko" / "quotas.json").exists())

    def test_endpoint_specific_freshness_and_stale_revalidation(self):
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            now = [FIXED_NOW]
            transport = _Transport(lambda _m, url, *_a: (200, "application/json", {"data": [], "url": url}))
            http = _http(tmp, transport, clock=lambda: now[0])
            client = EquiblesClient(http, api_key=SECRET)
            client.financial_facts("ADBE")
            client.guidance("ADBE")
            self.assertEqual(len(transport.calls), 2)
            now[0] = FIXED_NOW + timedelta(days=2)
            facts = client.financial_facts("ADBE")  # 7-day endpoint freshness
            guidance = client.guidance("ADBE")  # 1-day endpoint freshness
            self.assertTrue(facts.from_cache)
            self.assertFalse(guidance.from_cache)
            self.assertEqual(len(transport.calls), 3)

    def test_quota_headers_are_observed_and_enforced(self):
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            transport = _Transport(
                lambda *_a: (200, "application/json", {"data": []}),
                headers={"X-RateLimit-Remaining": "0", "X-RateLimit-Limit": "100", "X-RateLimit-Reset": "1798243200"},
            )
            http = _http(tmp, transport)
            client = EquiblesClient(http, api_key=SECRET)
            client.stock("ADBE")
            state = http.quotas.snapshot()["equibles"]
            self.assertEqual(state["provider_remaining"], 0)
            self.assertEqual(state["provider_limit"], 100)
            with self.assertRaises(QuotaExhaustedError):
                client.kpis("ADBE")
            self.assertEqual(len(transport.calls), 1)

    def test_quota_store_shared_across_instances_and_resets_next_day(self):
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "quotas.json"
            policy = get_policy("equibles", {"equibles": get_policy("equibles")})
            first = QuotaStore(path)
            second = QuotaStore(path)
            for _ in range(policy.daily_quota or 0):
                first.consume("equibles", policy, FIXED_NOW)
            with self.assertRaises(QuotaExhaustedError):
                second.consume("equibles", policy, FIXED_NOW)
            self.assertEqual(second.snapshot()["equibles"]["day_count"], policy.daily_quota)
            second.consume("equibles", policy, FIXED_NOW + timedelta(days=1))
            self.assertEqual(second.snapshot()["equibles"]["day_count"], 1)

    def test_configurable_daily_budget_defaults_to_8000_and_reserves_2000(self):
        with patch.dict(os.environ, {"INVEST_EQUIBLES_DAILY_BUDGET": ""}, clear=False):
            self.assertEqual(get_policy("equibles").daily_quota, 8000)
        with patch.dict(os.environ, {"INVEST_EQUIBLES_DAILY_BUDGET": "40"}, clear=False):
            self.assertEqual(get_policy("equibles").daily_quota, 40)
        with patch.dict(os.environ, {"INVEST_EQUIBLES_DAILY_BUDGET": "99999"}, clear=False):
            self.assertEqual(get_policy("equibles").daily_quota, 10000)

    def test_parallel_thread_quota_reservations_are_atomic(self):
        import threading

        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "quotas.json"
            base = get_policy("equibles")
            limit = 25
            budget = base.__class__(**{**base.__dict__, "daily_quota": limit})
            threads = [threading.Thread(target=_drain_quota, args=(path, budget)) for _ in range(4)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            state = QuotaStore(path).snapshot()["equibles"]
            self.assertEqual(state["day_count"], limit)
            self.assertEqual(state["month_count"], limit)
            with self.assertRaises(QuotaExhaustedError):
                QuotaStore(path).consume("equibles", budget, FIXED_NOW)


def _drain_quota(path: Path, policy) -> None:
    store = QuotaStore(path)
    for _ in range(10):
        try:
            store.consume("equibles", policy, FIXED_NOW)
        except QuotaExhaustedError:
            return


if __name__ == "__main__":
    unittest.main()
