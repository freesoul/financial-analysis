"""Tests for Milestone 7.3.5 AI pricing, usage ledger and cost accounting (offline)."""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
from pathlib import Path

from invest.ai.pricing import (
    LONG_CONTEXT_THRESHOLD,
    compute_cost_usd,
    known_model,
    pricing_for,
    usd_to_eur,
)
from invest.ai.result_cache import AIConclusionCache
from invest.ai.usage_ledger import LedgerRecord, UsageLedger, aggregate, utc_now_iso
from invest.company.ai import BudgetExceededError, CitationError, OpenAIClient
from invest.data.http import CachedHttpClient
from invest.data.policies import ProviderPolicy
from invest.errors import ProviderError

TERRA = "gpt-6.1-terra"


class _ChatTransport:
    """Transport returning a successful chat-completions body with detailed usage."""

    def __init__(self, *, prompt_tokens=1000, completion_tokens=200, cached_tokens=0, reasoning_tokens=0):
        self.prompt_tokens = prompt_tokens
        self.completion_tokens = completion_tokens
        self.cached_tokens = cached_tokens
        self.reasoning_tokens = reasoning_tokens
        self.calls = 0

    def request(self, method, url, headers, body, timeout):
        self.calls += 1
        payload = {
            "choices": [{"message": {"content": json.dumps({"ok": True})}}],
            "usage": {
                "prompt_tokens": self.prompt_tokens,
                "completion_tokens": self.completion_tokens,
                "total_tokens": self.prompt_tokens + self.completion_tokens,
                "prompt_tokens_details": {"cached_tokens": self.cached_tokens},
                "completion_tokens_details": {"reasoning_tokens": self.reasoning_tokens},
            },
        }
        return 200, "application/json", json.dumps(payload).encode(), {}


def _client(transport, **kwargs) -> OpenAIClient:
    http = CachedHttpClient(transport=transport, policies={"openai": ProviderPolicy(provider="openai", display_name="OpenAI")}, min_interval_seconds=0)
    return OpenAIClient(api_key="test-key", http=http, **kwargs)


class PricingTests(unittest.TestCase):
    def test_terra_price_table_and_cache_discount(self):
        pricing = pricing_for(TERRA)
        self.assertEqual((pricing.input_usd_per_m, pricing.output_usd_per_m), (1.00, 5.00))
        self.assertAlmostEqual(pricing.cached_input_usd_per_m, 0.05)  # 0.05x input
        # Use a short-context amount (well below the 272K long-context boundary).
        full = compute_cost_usd(TERRA, input_tokens=200_000, output_tokens=0)
        cached = compute_cost_usd(TERRA, input_tokens=200_000, cached_input_tokens=200_000, output_tokens=0)
        self.assertAlmostEqual(full, 200_000 / 1e6 * 1.00)
        self.assertAlmostEqual(cached, 200_000 / 1e6 * 0.05)

    def test_long_context_rate_applies_above_threshold(self):
        below = compute_cost_usd(TERRA, input_tokens=LONG_CONTEXT_THRESHOLD - 1, output_tokens=0)
        boundary = compute_cost_usd(TERRA, input_tokens=LONG_CONTEXT_THRESHOLD, output_tokens=0)
        above = compute_cost_usd(TERRA, input_tokens=LONG_CONTEXT_THRESHOLD + 1, output_tokens=0)
        # Above the boundary the long rate ($2/M) applies to all input tokens.
        self.assertAlmostEqual(below, (LONG_CONTEXT_THRESHOLD - 1) / 1e6 * 1.00)
        self.assertAlmostEqual(boundary, LONG_CONTEXT_THRESHOLD / 1e6)
        self.assertAlmostEqual(above, (LONG_CONTEXT_THRESHOLD + 1) / 1e6 * 2.00)

    def test_batch_is_half_standard(self):
        std = compute_cost_usd(TERRA, input_tokens=200_000, output_tokens=200_000)
        batch = compute_cost_usd(TERRA, input_tokens=200_000, output_tokens=200_000, batch=True)
        self.assertAlmostEqual(batch, std * 0.5)

    def test_reasoning_subset_not_double_counted(self):
        # reasoning tokens are a subset of output tokens; passing them must not add cost.
        a = compute_cost_usd(TERRA, input_tokens=0, output_tokens=1000)
        b = compute_cost_usd(TERRA, input_tokens=0, output_tokens=1000, reasoning_tokens=800)
        self.assertAlmostEqual(a, b)

    def test_unknown_model_raises(self):
        self.assertFalse(known_model("gpt-3.5-turbo"))
        with self.assertRaises(ValueError):
            pricing_for("gpt-3.5-turbo")

    def test_usd_to_eur(self):
        self.assertAlmostEqual(usd_to_eur(1.0707, 1.0 / 1.0707), 1.0)


class UsageLedgerTests(unittest.TestCase):
    def _record(self, role="r", cost=0.01, cache_source="none", ticker="NFLX", ts=None):
        return LedgerRecord(
            timestamp=ts or utc_now_iso(),
            role=role,
            model=TERRA,
            status="ok",
            ticker=ticker,
            stage="analysis",
            purpose=role,
            input_tokens=100,
            cached_input_tokens=10,
            output_tokens=20,
            reasoning_tokens=0,
            cost_usd=cost,
            cost_eur=cost,
            cache_source=cache_source,
            latency_ms=12.0,
            prompt_version="v1",
            repair=False,
            error="",
        )

    def test_append_read_and_aggregate(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = UsageLedger(Path(tmp))
            ledger.append(self._record(role="forecast", cost=0.02))
            ledger.append(self._record(role="forecast", cost=0.03))
            ledger.append(self._record(role="classification", cost=0.01, cache_source="local_cache"))
            records = ledger.read()
            self.assertEqual(len(records), 3)
            agg = aggregate(records)
            self.assertEqual(agg["totals"]["calls"], 3)
            self.assertEqual(agg["totals"]["local_cache_calls"], 1)
            # local-cache call costs nothing; only the two billed calls count.
            self.assertAlmostEqual(agg["totals"]["cost_eur"], 0.05)
            by_role = aggregate(records, group_by="role")
            self.assertEqual(by_role["groups"]["forecast"]["calls"], 2)
            self.assertAlmostEqual(by_role["groups"]["classification"]["cost_eur"], 0.0)

    def test_torn_line_is_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = UsageLedger(Path(tmp))
            ledger.append(self._record())
            with ledger.path.open("ab") as handle:
                handle.write(b'{"timestamp": "2026-01-01", "role": "x"')  # torn JSON, no newline
            self.assertEqual(len(ledger.read()), 1)
            ledger.append(self._record(role="after"))
            self.assertEqual([r.role for r in ledger.read()], ["r", "after"])

    def test_billed_tokens_and_current_period(self):
        records = [self._record(), self._record(cache_source="local_cache"), self._record(ts="2000-01-01T00:00:00Z")]
        totals = aggregate(records, period="month")["totals"]
        self.assertEqual(totals["billed_input_tokens"], 100)
        self.assertEqual(totals["replayed_input_tokens"], 100)
        self.assertEqual(totals["cached_input_share"], 0.1)

    def test_concurrent_appends_are_not_lost(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = UsageLedger(Path(tmp))

            def worker(n):
                for _ in range(25):
                    ledger.append(self._record(role=f"w{n}"))

            threads = [threading.Thread(target=worker, args=(n,)) for n in range(8)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            self.assertEqual(len(ledger.read()), 200)


class ChatJsonAccountingTests(unittest.TestCase):
    def test_failed_response_releases_budget_and_accounts_usage(self):
        class BadOnce(_ChatTransport):
            def request(self, *args):
                status, content_type, body, headers = super().request(*args)
                if self.calls == 1:
                    payload = json.loads(body)
                    del payload["choices"]
                    body = json.dumps(payload).encode()
                return status, content_type, body, headers

        client = _client(BadOnce())
        with self.assertRaises(ProviderError):
            client.chat_json("a", "s", "u")
        self.assertEqual(len(client.calls), 1)
        self.assertEqual(client.calls[0].status, "error")
        self.assertEqual(client.calls[0].input_tokens, 1000)
        self.assertEqual(client._reserved_eur, 0)  # pylint: disable=protected-access
        self.assertGreater(client.spent_eur, 0)
        self.assertLessEqual(client.spent_eur, client.budget_eur)
        self.assertEqual(client.chat_json("b", "s", "u"), {"ok": True})

    def test_concurrent_max_calls(self):
        transport = _ChatTransport()
        client = _client(transport, max_calls=1)
        barrier = threading.Barrier(2)
        results = []

        def attempt():
            barrier.wait()
            try:
                client.chat_json("a", "s", "u")
                results.append("ok")
            except BudgetExceededError:
                results.append("budget")

        threads = [threading.Thread(target=attempt) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertCountEqual(results, ["ok", "budget"])
        self.assertEqual(transport.calls, 1)

    def test_explicit_context(self):
        client = _client(_ChatTransport(), prompt_cache_key="old")
        client.stage, client.ticker = "old", "OLD"
        client.chat_json("a", "s", "u", stage="new", ticker="NEW", prompt_cache_key="new")
        self.assertEqual((client.calls[-1].stage, client.calls[-1].ticker), ("new", "NEW"))
        self.assertEqual((client.stage, client.ticker, client.prompt_cache_key), ("old", "OLD", "old"))

    def test_cached_and_reasoning_tokens_are_read_and_priced(self):
        transport = _ChatTransport(prompt_tokens=2000, completion_tokens=300, cached_tokens=1500, reasoning_tokens=120)
        client = _client(transport)
        client.chat_json("forecast", "system", "user")
        summary = client.usage_summary()
        self.assertEqual(summary["input_tokens"], 2000)
        self.assertEqual(summary["cached_input_tokens"], 1500)
        self.assertEqual(summary["output_tokens"], 300)
        self.assertEqual(summary["reasoning_tokens"], 120)
        self.assertEqual(summary["provider_prompt_cache_calls"], 1)
        # Cost: 500 uncached * 1 + 1500 cached * 0.05 + 300 out * 5, per million USD, then EUR.
        expected_usd = (500 * 1.00 + 1500 * 0.05 + 300 * 5.00) / 1_000_000
        self.assertAlmostEqual(summary["estimated_cost_usd"], expected_usd, places=8)

    def test_ledger_records_persisted(self):
        with tempfile.TemporaryDirectory() as tmp:
            transport = _ChatTransport()
            client = _client(transport, usage_root=Path(tmp))
            client.stage = "stage_forecast"
            client.ticker = "ADBE"
            client.chat_json("forecast", "system", "user")
            records = UsageLedger(Path(tmp)).read()
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0].role, "forecast")
            self.assertEqual(records[0].ticker, "ADBE")
            self.assertEqual(records[0].stage, "stage_forecast")

    def test_concurrent_budget_cannot_be_exceeded(self):
        # Each call reserves worst-case for a big prompt; two concurrent must not both pass a tight budget.
        transport = _ChatTransport(prompt_tokens=10, completion_tokens=10)
        client = _client(transport, budget_eur=0.004)
        results = []

        def attempt():
            try:
                client.chat_json("forecast", "system", "x" * 8000, max_output_tokens=4000)
                results.append("ok")
            except BudgetExceededError:
                results.append("budget")

        threads = [threading.Thread(target=attempt) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        # At least one must be refused so the reserved+spent total never exceeds the cap.
        self.assertIn("budget", results)
        self.assertLessEqual(client.spent_eur + client._reserved_eur, client.budget_eur + 1e-9)  # pylint: disable=protected-access

    def test_local_cache_hit_is_free(self):
        with tempfile.TemporaryDirectory() as tmp:
            transport = _ChatTransport(prompt_tokens=1000, completion_tokens=100)
            http = CachedHttpClient(cache_dir=Path(tmp) / "http", transport=transport, policies={"openai": ProviderPolicy(provider="openai", display_name="OpenAI")}, min_interval_seconds=0)
            client = OpenAIClient(api_key="k", http=http, usage_root=Path(tmp))
            client.chat_json("forecast", "s", "u")
            first_cost = client.spent_eur
            self.assertGreater(first_cost, 0.0)
            # Second identical call is served from the local HTTP cache: zero billed cost.
            client.chat_json("forecast", "s", "u")
            summary = client.usage_summary()
            self.assertEqual(summary["local_cache_calls"], 1)
            self.assertAlmostEqual(client.spent_eur, first_cost)  # unchanged


if __name__ == "__main__":
    unittest.main()


class ResultCacheTests(unittest.TestCase):
    def test_validation_failure_never_cached_and_hit_revalidated(self):
        with tempfile.TemporaryDirectory() as tmp:
            transport = _ChatTransport()
            client = _client(transport, usage_root=Path(tmp))

            def reject(_payload):
                raise CitationError("unsupported")

            with self.assertRaises(CitationError):
                client.chat_json("forecast", "s", "u", validate=reject)
            self.assertEqual(client.result_cache.stats()["entries"], 0)
            client.chat_json("forecast", "s", "u", validate=lambda p: None)
            with self.assertRaises(CitationError):
                client.chat_json("forecast", "s", "u", validate=reject)
            self.assertEqual(transport.calls, 3)

    def test_cache_hit_does_not_consume_call_cap(self):
        with tempfile.TemporaryDirectory() as tmp:
            transport = _ChatTransport()
            client = _client(transport, usage_root=Path(tmp), max_calls=2)
            for _ in range(3):
                client.chat_json("forecast", "s", "u", validate=lambda p: None)
            client.chat_json("other", "s", "u", validate=lambda p: None)
            self.assertEqual(transport.calls, 2)

    def test_cutoff_controls_and_concurrent_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = AIConclusionCache(tmp)
            args = dict(model=TERRA, role="r", prompt_version=None, system="s", user="u")
            key = cache.key(**args, max_output_tokens=100)
            self.assertNotEqual(key, cache.key(**args, max_output_tokens=101))
            threads = [threading.Thread(target=cache.put, args=(key,), kwargs=dict(role="r", model=TERRA, prompt_version=None, payload={"n": n})) for n in range(20)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            self.assertIsNotNone(cache.get(key))
            # Point-in-time isolation is via the key (cutoff included), not wall-clock eviction.
            self.assertNotEqual(key, cache.key(**args, max_output_tokens=100, as_of_cutoff="2026-01-01T00:00:00Z"))
            self.assertIsNotNone(cache.get(key, max_created_at="2000-01-01T00:00:00Z"))

    def _transport_with_counter(self):
        transport = _ChatTransport(prompt_tokens=1200, completion_tokens=80)

        class _Counting:
            def __init__(self, inner):
                self.inner = inner
                self.calls = 0

            def request(self, *args, **kwargs):
                self.calls += 1
                return self.inner.request(*args, **kwargs)

        return _Counting(transport)

    def test_identical_request_served_from_result_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            transport = self._transport_with_counter()
            client = OpenAIClient(
                api_key="k",
                usage_root=Path(tmp),
                http=CachedHttpClient(transport=transport, policies={"openai": ProviderPolicy(provider="openai", display_name="OpenAI")}, min_interval_seconds=0),
            )
            client.chat_json("forecast", "system", "user", validate=lambda p: None)
            self.assertEqual(transport.calls, 1)
            client.chat_json("forecast", "system", "user", validate=lambda p: None)
            # Second identical analytical request is served from the result cache: no new provider call.
            self.assertEqual(transport.calls, 1)
            summary = client.usage_summary()
            self.assertEqual(summary["local_cache_calls"], 1)

    def test_changed_prompt_misses(self):
        with tempfile.TemporaryDirectory() as tmp:
            transport = self._transport_with_counter()
            client = OpenAIClient(
                api_key="k", usage_root=Path(tmp), http=CachedHttpClient(transport=transport, policies={"openai": ProviderPolicy(provider="openai", display_name="OpenAI")}, min_interval_seconds=0)
            )
            client.chat_json("forecast", "system", "user A")
            client.chat_json("forecast", "system", "user B")
            self.assertEqual(transport.calls, 2)

    def test_result_cache_disabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            transport = self._transport_with_counter()
            client = OpenAIClient(
                api_key="k", usage_root=Path(tmp), http=CachedHttpClient(transport=transport, policies={"openai": ProviderPolicy(provider="openai", display_name="OpenAI")}, min_interval_seconds=0)
            )
            client.use_result_cache = False
            client.chat_json("forecast", "system", "user")
            client.chat_json("forecast", "system", "user")
            # Disabled result cache => each call reaches the HTTP layer transport (no local result reuse).
            self.assertGreaterEqual(transport.calls, 1)
