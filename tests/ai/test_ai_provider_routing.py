"""Selectable OpenAI/OpenRouter routing tests (offline stubs, no network or live inference)."""

from __future__ import annotations

import http.server
import json
import os
import tempfile
import threading
import unittest
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from invest.ai.benchmark import reconstruct
from invest.ai.pricing import compute_cost_usd, known_model, pricing_for, usd_to_eur
from invest.ai.provider import global_ai_reasoning_effort, match_ai_task_route, parse_ai_task_routes, provider_for_model, resolve_ai_provider, resolve_ai_task_config
from invest.ai.usage_ledger import LedgerRecord, UsageLedger, aggregate, utc_now_iso
from invest.cli import build_parser
from invest.company.ai import OPENAI_URL, OPENROUTER_URL, BudgetExceededError, OpenAIClient
from invest.data.http import CachedHttpClient, OfflineTransport, OfflineViolation, RequestTimeouts, UrllibTransport
from invest.data.policies import ProviderPolicy
from invest.dependencies.research_workflow import _assemble_research_snapshot
from invest.dev.offline import offline_ai_client, replay_provider_env
from invest.dev.role_eval import capture_prompts_in_process, run_role
from invest.errors import AuthenticationError, ProviderError, ResponseTimeoutError
from invest.portfolio.research_orchestration import _settled_cost_calibration

MUSE = "meta/muse-ember-1.1"
TERRA = "gpt-6.1-terra"
OR_KEY = "openrouter-sentinel-key"
OA_KEY = "openai-sentinel-key"


@contextmanager
def ai_env(*, provider=None, model=None, openai_key=None, openrouter_key=None, offline=None, routes=None, reasoning=None):
    """Run a test with a cleared environment containing only the requested AI variables."""
    env: dict[str, str] = {}
    if provider is not None:
        env["INVEST_AI_PROVIDER"] = provider
    if model is not None:
        env["INVEST_AI_MODEL"] = model
    if openai_key is not None:
        env["OPENAI_API_KEY"] = openai_key
    if openrouter_key is not None:
        env["OPENROUTER_API_KEY"] = openrouter_key
    if offline is not None:
        env["INVEST_OFFLINE"] = offline
    if routes is not None:
        env["INVEST_AI_TASK_ROUTES"] = routes
    if reasoning is not None:
        env["INVEST_AI_REASONING_EFFORT"] = reasoning
    with mock.patch.dict(os.environ, env, clear=True):
        yield


class StubTransport:
    """Captures requests and returns a canned chat-completions response (no network)."""

    def __init__(
        self,
        *,
        status=200,
        prompt_tokens=1000,
        completion_tokens=200,
        cached_tokens=0,
        reasoning_tokens=0,
        reported_cost=None,
        content='{"ok": true}',
        error_body=None,
    ):
        self.status = status
        self.prompt_tokens = prompt_tokens
        self.completion_tokens = completion_tokens
        self.cached_tokens = cached_tokens
        self.reasoning_tokens = reasoning_tokens
        self.reported_cost = reported_cost
        self.content = content
        self.error_body = error_body
        self.calls: list[dict] = []

    def request(self, method, url, headers, body, timeout):
        payload = json.loads(body.decode("utf-8")) if body else {}
        self.calls.append({"method": method, "url": url, "headers": dict(headers), "payload": payload})
        if self.status != 200:
            return self.status, "application/json", json.dumps(self.error_body or {"error": "boom"}).encode(), {}
        usage = {
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.prompt_tokens + self.completion_tokens,
            "prompt_tokens_details": {"cached_tokens": self.cached_tokens},
            "completion_tokens_details": {"reasoning_tokens": self.reasoning_tokens},
        }
        if self.reported_cost is not None:
            usage["cost"] = self.reported_cost
        response = {"choices": [{"message": {"content": self.content}, "finish_reason": "stop"}], "usage": usage}
        return 200, "application/json", json.dumps(response).encode(), {}


def _client(transport: StubTransport, policy_provider: str, **kwargs) -> OpenAIClient:
    http = CachedHttpClient(
        transport=transport,
        policies={
            policy_provider: ProviderPolicy(
                provider=policy_provider,
                display_name=policy_provider.title(),
                min_interval_seconds=0,
                max_retries=0,
            )
        },
        min_interval_seconds=0,
    )
    return OpenAIClient(http=http, **kwargs)


class PricingTests(unittest.TestCase):
    def test_muse_pricing_and_provider_mapping(self):
        pricing = pricing_for(MUSE)
        self.assertEqual(pricing.provider, "openrouter")
        self.assertEqual((pricing.input_usd_per_m, pricing.output_usd_per_m, pricing.cached_input_usd_per_m), (0.07, 0.35, 0.002))
        self.assertTrue(known_model(MUSE))
        self.assertEqual(provider_for_model(MUSE), "openrouter")
        self.assertEqual(provider_for_model(TERRA), "openai")
        expected = (600 * 0.07 + 400 * 0.002 + 200 * 0.35) / 1_000_000
        self.assertAlmostEqual(
            compute_cost_usd(MUSE, input_tokens=1000, cached_input_tokens=400, output_tokens=200),
            expected,
            places=12,
        )


class ProviderResolutionTests(unittest.TestCase):
    def test_defaults_to_openrouter_when_absent(self):
        with ai_env():
            self.assertEqual(resolve_ai_provider(), "openrouter")
            client = _client(StubTransport(), "openrouter", api_key="test-key", provider="openrouter")
            self.assertEqual((client.provider, client.model, client.endpoint), ("openrouter", MUSE, OPENROUTER_URL))

    def test_openrouter_env_selects_muse_default_and_matching_key(self):
        with ai_env(provider="openrouter", openai_key=OA_KEY, openrouter_key=OR_KEY):
            client = _client(StubTransport(), "openrouter")
            self.assertEqual((client.provider, client.model, client.endpoint), ("openrouter", MUSE, OPENROUTER_URL))
            self.assertEqual(client.api_key, OR_KEY)

    def test_env_model_override_must_match_provider(self):
        with ai_env(provider="openai", model="gpt-6.1-sol"):
            client = _client(StubTransport(), "openai", api_key="test-key", provider="openai")
            self.assertEqual(client.model, "gpt-6.1-sol")
        with ai_env(provider="openrouter", model=TERRA), self.assertRaises(ValueError):
            _client(StubTransport(), "openrouter", api_key=OR_KEY)

    def test_explicit_model_infers_provider_when_no_provider_configured(self):
        with ai_env(openrouter_key=OR_KEY):
            client = _client(StubTransport(), "openrouter", model=MUSE)
            self.assertEqual(client.provider, "openrouter")
            self.assertEqual(client.api_key, OR_KEY)

    def test_invalid_provider_and_explicit_mismatch_fail_closed(self):
        with ai_env(provider="bogus-provider", openrouter_key=OR_KEY):
            with self.assertRaises(ValueError) as raised:
                _client(StubTransport(), "openrouter", api_key=OR_KEY)
            self.assertIn("openrouter", str(raised.exception))
            self.assertNotIn(OR_KEY, str(raised.exception))
        with ai_env(), self.assertRaises(ValueError):
            _client(StubTransport(), "openrouter", api_key=OR_KEY, provider="openrouter", model=TERRA)


class RoutingTests(unittest.TestCase):
    def test_openrouter_routing_omits_unsupported_fields_and_uses_only_openrouter_key(self):
        transport = StubTransport(prompt_tokens=1000, completion_tokens=200, cached_tokens=400, reasoning_tokens=50)
        with ai_env(provider="openrouter", openai_key=OA_KEY, openrouter_key=OR_KEY):
            client = _client(
                transport,
                "openrouter",
                provider="openrouter",
                prompt_cache_key="must-not-be-sent",
                reasoning_effort="low",
                verbosity="low",
            )
            result = client.chat_json(
                "forecast",
                "system",
                "user",
                max_output_tokens=300,
                prompt_cache_key="also-not-sent",
                reasoning_effort="high",
            )
        self.assertEqual(result, {"ok": True})
        self.assertEqual(len(transport.calls), 1)
        call = transport.calls[0]
        self.assertEqual(call["url"], OPENROUTER_URL)
        self.assertEqual(call["headers"]["Authorization"], f"Bearer {OR_KEY}")
        payload = call["payload"]
        self.assertEqual(payload["model"], MUSE)
        self.assertEqual(payload["response_format"], {"type": "json_object"})
        self.assertEqual(payload["max_completion_tokens"], 300)
        self.assertEqual(payload["reasoning_effort"], "high")
        self.assertNotIn("verbosity", payload)
        self.assertNotIn("prompt_cache_key", payload)
        # Token-priced estimate uses Muse rates when no reported cost is present.
        expected_usd = (600 * 0.07 + 400 * 0.002 + 200 * 0.35) / 1_000_000
        summary = client.usage_summary()
        self.assertEqual(summary["provider"], "openrouter")
        self.assertAlmostEqual(summary["estimated_cost_usd"], round(expected_usd, 6), places=9)
        self.assertAlmostEqual(summary["estimated_cost_eur"], round(usd_to_eur(expected_usd), 6), places=9)
        self.assertEqual(client.calls[0].provider, "openrouter")

    def test_openai_routing_preserved_with_explicit_key_model_and_fields(self):
        transport = StubTransport()
        with ai_env():
            client = _client(
                transport,
                "openai",
                api_key="test-key",
                model=TERRA,
                prompt_cache_key="cache-key",
                reasoning_effort="low",
                verbosity="low",
            )
            client.chat_json("forecast", "system", "user", max_output_tokens=100)
        call = transport.calls[0]
        self.assertEqual(call["url"], OPENAI_URL)
        self.assertEqual(call["headers"]["Authorization"], "Bearer test-key")
        self.assertEqual(call["payload"]["model"], TERRA)
        self.assertEqual(call["payload"]["prompt_cache_key"], "cache-key")
        self.assertEqual(call["payload"]["verbosity"], "low")
        self.assertEqual(call["payload"]["reasoning_effort"], "low")

    def test_openrouter_reported_cost_preferred_when_present(self):
        transport = StubTransport(reported_cost=0.123)
        with ai_env(provider="openrouter", openrouter_key=OR_KEY):
            client = _client(transport, "openrouter")
            client.chat_json("forecast", "system", "user")
        summary = client.usage_summary()
        self.assertAlmostEqual(summary["estimated_cost_usd"], 0.123, places=9)
        self.assertAlmostEqual(summary["estimated_cost_eur"], round(usd_to_eur(0.123), 6), places=9)
        self.assertIn("usage.cost", summary["pricing_note"])

    def test_missing_matching_key_fails_closed_without_cross_provider_call(self):
        openrouter_transport = StubTransport()
        with ai_env(provider="openrouter", openai_key=OA_KEY):
            client = _client(openrouter_transport, "openrouter")
            with self.assertRaises(AuthenticationError) as raised:
                client.chat_json("forecast", "system", "user")
            self.assertIn("OPENROUTER_API_KEY is not configured", str(raised.exception))
            self.assertNotIn(OA_KEY, str(raised.exception))
        self.assertEqual(openrouter_transport.calls, [])

        openai_transport = StubTransport()
        with ai_env(provider="openai", openrouter_key=OR_KEY):
            client = _client(openai_transport, "openai")
            with self.assertRaises(AuthenticationError) as raised:
                client.chat_json("forecast", "system", "user")
            self.assertIn("OPENAI_API_KEY is not configured", str(raised.exception))
            self.assertNotIn(OR_KEY, str(raised.exception))
        self.assertEqual(openai_transport.calls, [])

    def test_provider_errors_do_not_echo_credentials_or_bodies(self):
        for status, error_type, label in ((401, AuthenticationError, "OpenRouter authentication failed"), (400, ProviderError, "OpenRouter HTTP 400")):
            transport = StubTransport(status=status, error_body={"error": f"invalid key {OR_KEY}"})
            with ai_env(provider="openrouter", openrouter_key=OR_KEY):
                client = _client(transport, "openrouter")
                with self.assertRaises(error_type) as raised:
                    client.chat_json("forecast", "system", "user")
            self.assertIn(label, str(raised.exception))
            self.assertNotIn(OR_KEY, str(raised.exception))
            self.assertEqual(transport.calls[0]["url"], OPENROUTER_URL)
            self.assertEqual(client.calls[0].provider, "openrouter")

    def test_budget_guard_uses_muse_pricing_before_any_call(self):
        transport = StubTransport()
        with ai_env(provider="openrouter", openrouter_key=OR_KEY):
            client = _client(transport, "openrouter", budget_eur=1e-9)
            with self.assertRaises(BudgetExceededError):
                client.chat_json("forecast", "system", "x" * 2000, max_output_tokens=4000)
        self.assertEqual(transport.calls, [])


class OfflineTests(unittest.TestCase):
    def test_offline_openrouter_client_blocks_miss_without_key(self):
        with ai_env(provider="openrouter", offline="1"), tempfile.TemporaryDirectory() as tmp:
            client = offline_ai_client(Path(tmp))
            self.assertEqual((client.provider, client.model, client.endpoint), ("openrouter", MUSE, OPENROUTER_URL))
            self.assertIsInstance(client.http.transport, OfflineTransport)
            with self.assertRaises(OfflineViolation):
                client.chat_json("forecast", "system", "user")
            self.assertLessEqual(client.spent_eur + client._reserved_eur, client.budget_eur + 1e-9)  # pylint: disable=protected-access

    def test_offline_default_now_openrouter_and_explicit_openai_pin_preserved(self):
        with ai_env(), tempfile.TemporaryDirectory() as tmp:
            client = offline_ai_client(Path(tmp))
            self.assertEqual((client.provider, client.model, client.endpoint), ("openrouter", MUSE, OPENROUTER_URL))
            legacy = offline_ai_client(Path(tmp), provider="openai")
            self.assertEqual((legacy.provider, legacy.model, legacy.endpoint), ("openai", TERRA, OPENAI_URL))


class ArgparseAndEstimateTests(unittest.TestCase):
    def test_argparse_model_defaults_are_provider_aware(self):
        with ai_env(provider="openrouter", openrouter_key=OR_KEY):
            parser = build_parser()
            self.assertEqual(parser.parse_args(["drivers-case"]).model, MUSE)
            self.assertEqual(parser.parse_args(["ai", "estimate", "NFLX"]).model, MUSE)
            # Benchmark prices by stored provenance unless a model/simulate is given explicitly.
            benchmark_args = parser.parse_args(["ai", "benchmark"])
            self.assertIsNone(benchmark_args.model)
            self.assertFalse(benchmark_args.simulate)
        with ai_env():
            parser = build_parser()
            self.assertEqual(parser.parse_args(["drivers-case"]).model, MUSE)
            self.assertEqual(parser.parse_args(["ai", "estimate", "NFLX"]).model, MUSE)
            self.assertIsNone(parser.parse_args(["ai", "benchmark"]).model)

    def test_estimate_ticker_uses_selected_provider_pricing(self):
        from invest.ai.cli import estimate_ticker

        with tempfile.TemporaryDirectory() as tmp:
            with ai_env(provider="openrouter"):
                result = estimate_ticker("NFLX", "standard", usage_root=Path(tmp))
                self.assertEqual((result["provider"], result["model"]), ("openrouter", MUSE))
                expected = usd_to_eur(
                    compute_cost_usd(MUSE, input_tokens=result["input_tokens"], output_tokens=result["output_tokens"])
                )
                self.assertAlmostEqual(result["expected_eur"], round(expected, 6), places=9)
            with ai_env():
                inferred = estimate_ticker("NFLX", "standard", usage_root=Path(tmp), model=MUSE)
                self.assertEqual(inferred["provider"], "openrouter")
                with self.assertRaises(ValueError):
                    estimate_ticker("NFLX", "standard", usage_root=Path(tmp), model="not-a-model")


class LedgerProviderTests(unittest.TestCase):
    def _record(self, *, provider=None, model=TERRA):
        kwargs = dict(
            timestamp=utc_now_iso(),
            role="forecast",
            model=model,
            status="ok",
            ticker="NFLX",
            stage="analysis",
            purpose="forecast",
            input_tokens=100,
            cached_input_tokens=0,
            output_tokens=10,
            reasoning_tokens=0,
            cost_usd=0.01,
            cost_eur=0.01,
            cache_source="none",
            latency_ms=1.0,
            prompt_version="v1",
            repair=False,
            error="",
        )
        if provider is not None:
            kwargs["provider"] = provider
        return LedgerRecord(**kwargs)

    def test_provider_defaults_and_grouping_roundtrip(self):
        legacy = self._record()
        self.assertEqual(legacy.provider, "openai")
        with tempfile.TemporaryDirectory() as tmp:
            ledger = UsageLedger(Path(tmp))
            ledger.append(legacy)
            ledger.append(self._record(provider="openrouter", model=MUSE))
            records = ledger.read()
            self.assertEqual([r.provider for r in records], ["openai", "openrouter"])
            grouped = aggregate(records, group_by="provider")
            self.assertEqual(set(grouped["groups"]), {"openai", "openrouter"})


class CredentialBindingTests(unittest.TestCase):
    def test_explicit_legacy_key_requires_binding_when_env_selects_provider(self):
        transport = StubTransport()
        with ai_env(provider="openrouter", openrouter_key=OR_KEY), self.assertRaises(ValueError) as raised:
            _client(transport, "openrouter", api_key="legacy-openai-key")
        self.assertIn("provider binding", str(raised.exception))
        self.assertNotIn("legacy-openai-key", str(raised.exception))
        self.assertEqual(transport.calls, [])
        # The same explicit key with an explicit provider binding is accepted for that provider.
        with ai_env(provider="openrouter", openrouter_key=OR_KEY):
            bound = _client(transport, "openrouter", api_key=OR_KEY, provider="openrouter")
            bound.chat_json("forecast", "system", "user")
        self.assertEqual(transport.calls[0]["headers"]["Authorization"], f"Bearer {OR_KEY}")
        self.assertEqual(transport.calls[0]["url"], OPENROUTER_URL)

    def test_auth_failure_blocks_result_cache_read(self):
        transport = StubTransport()
        with ai_env(), tempfile.TemporaryDirectory() as tmp:
            client = _client(transport, "openai", api_key="test-key", provider="openai", usage_root=Path(tmp))
            client.chat_json("forecast", "system", "cached-user", validate=lambda p: None)
            transport.status = 401
            with self.assertRaises(AuthenticationError):
                client.chat_json("forecast", "system", "other-user", validate=lambda p: None)
            transport.status = 200
            with self.assertRaises(AuthenticationError):
                client.chat_json("forecast", "system", "cached-user", validate=lambda p: None)
        self.assertEqual(len(transport.calls), 2)


class _SwitchableTransport:
    def __init__(self, status=200):
        self.status = status
        self.calls = 0
        self.error = None

    def request(self, *_args):
        self.calls += 1
        if self.error is not None:
            raise self.error
        body = b'{"choices":[{"message":{"content":"{}"}}],"usage":{"prompt_tokens":1,"completion_tokens":1}}' if self.status == 200 else b'{"error":"x"}'
        return self.status, "application/json", body, {}


def _http_client(transport, provider, cache_dir=None, **policy_kwargs):
    policy_kwargs.setdefault("max_retries", 0)
    policy_kwargs.setdefault("min_interval_seconds", 0)
    policy_kwargs.setdefault("backoff_base_seconds", 0.01)
    policy_kwargs.setdefault("jitter_seconds", 0.0)
    return CachedHttpClient(
        transport=transport,
        cache_dir=cache_dir,
        policies={provider: ProviderPolicy(provider=provider, display_name=provider.title(), **policy_kwargs)},
        min_interval_seconds=0,
        sleep=lambda _seconds: None,
    )


class AIDefenceHttpTests(unittest.TestCase):
    def test_ai_auth_denial_is_not_persisted_or_served_from_old_cache(self):
        transport = _SwitchableTransport(status=401)
        with tempfile.TemporaryDirectory() as tmp:
            client = _http_client(transport, "openrouter", cache_dir=Path(tmp))
            first = client.post_json(OPENROUTER_URL, {"model": MUSE}, headers={"Authorization": f"Bearer {OR_KEY}"}, provider="openrouter")
            second = client.post_json(OPENROUTER_URL, {"model": MUSE}, headers={"Authorization": f"Bearer {OR_KEY}"}, provider="openrouter")
            self.assertEqual((first.status, second.status), (401, 401))
            self.assertEqual(transport.calls, 2)
            self.assertEqual(list(Path(tmp).rglob("*.body")), [])

    def test_ai_auth_denial_evicts_previously_cached_success(self):
        transport = _SwitchableTransport(status=200)
        with tempfile.TemporaryDirectory() as tmp:
            client = _http_client(transport, "openrouter", cache_dir=Path(tmp), freshness_seconds=0, stale_retention_seconds=3600)
            ok = client.post_json(OPENROUTER_URL, {"model": MUSE}, headers={"Authorization": f"Bearer {OR_KEY}"}, provider="openrouter")
            self.assertEqual(ok.status, 200)
            transport.status = 401
            denied = client.post_json(OPENROUTER_URL, {"model": MUSE}, headers={"Authorization": f"Bearer {OR_KEY}"}, provider="openrouter")
            self.assertEqual((denied.status, denied.from_cache), (401, False))
            self.assertEqual(list(Path(tmp).rglob("*.body")), [])
            transport.status = 200
            again = client.post_json(OPENROUTER_URL, {"model": MUSE}, headers={"Authorization": f"Bearer {OR_KEY}"}, provider="openrouter")
            self.assertEqual(again.status, 200)
            self.assertEqual(transport.calls, 3)

    def test_ai_redirect_response_is_not_followed_or_persisted(self):
        transport = _SwitchableTransport(status=302)
        with tempfile.TemporaryDirectory() as tmp:
            client = _http_client(transport, "openrouter", cache_dir=Path(tmp))
            first = client.post_json(OPENROUTER_URL, {"model": MUSE}, headers={"Authorization": f"Bearer {OR_KEY}"}, provider="openrouter")
            second = client.post_json(OPENROUTER_URL, {"model": MUSE}, headers={"Authorization": f"Bearer {OR_KEY}"}, provider="openrouter")
            self.assertEqual((first.status, second.status), (302, 302))
            self.assertEqual(transport.calls, 2)
            self.assertEqual(list(Path(tmp).rglob("*.body")), [])

    def test_paid_ai_post_is_never_retried_but_get_and_other_posts_are(self):
        ai_transport = _SwitchableTransport(status=503)
        ai_client = _http_client(ai_transport, "openrouter", max_retries=3)
        response = ai_client.post_json(OPENROUTER_URL, {"model": MUSE}, headers={"Authorization": f"Bearer {OR_KEY}"}, provider="openrouter")
        self.assertEqual(response.status, 503)
        self.assertEqual(ai_transport.calls, 1)

        timeout_transport = _SwitchableTransport()
        timeout_transport.error = ResponseTimeoutError("timed out")
        timeout_client = _http_client(timeout_transport, "openai", max_retries=3)
        with self.assertRaises(ResponseTimeoutError):
            timeout_client.post_json(OPENAI_URL, {"model": TERRA}, headers={"Authorization": "Bearer test-key"}, provider="openai")
        self.assertEqual(timeout_transport.calls, 1)

        class _FlakyTransport:
            def __init__(self):
                self.calls = 0

            def request(self, *_args):
                self.calls += 1
                if self.calls == 1:
                    return 503, "application/json", b"down", {}
                return 200, "application/json", b'{"ok": true}', {}

        get_transport = _FlakyTransport()
        get_client = _http_client(get_transport, "openrouter", max_retries=2)
        self.assertEqual(get_client.get(OPENROUTER_URL, headers={"Authorization": f"Bearer {OR_KEY}"}, provider="openrouter").status, 200)
        self.assertEqual(get_transport.calls, 2)

        other_transport = _FlakyTransport()
        other_client = _http_client(other_transport, "test", max_retries=2)
        self.assertEqual(other_client.post_json("https://example.test/pay", {"x": 1}, provider="test").status, 200)
        self.assertEqual(other_transport.calls, 2)

    def test_urllib_transport_never_forwards_authorization_cross_origin(self):
        hits: list[tuple[str, str, str | None]] = []

        def make_handler(routes):
            class Handler(http.server.BaseHTTPRequestHandler):
                def log_message(self, *_args):
                    pass

                def do_GET(self):
                    self._handle()

                def do_POST(self):
                    self._handle()

                def _handle(self):
                    hits.append((self.command, self.path, self.headers.get("Authorization")))
                    status, location = routes.get(self.path, (404, None))
                    body = b"target-ok" if status == 200 else b"redirecting"
                    self.send_response(status)
                    if location:
                        self.send_header("Location", location)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)

            return Handler

        target_server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), make_handler({"/target": (200, None)}))
        target_port = target_server.server_address[1]
        origin_server = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0),
            make_handler({"/start": (302, f"http://127.0.0.1:{target_port}/target"), "/same": (302, "/target"), "/target": (200, None)}),
        )
        origin_port = origin_server.server_address[1]
        threads = [threading.Thread(target=server.serve_forever, daemon=True) for server in (target_server, origin_server)]
        for thread in threads:
            thread.start()
        try:
            transport = UrllibTransport()
            status, _ct, _body, _headers = transport.request(
                "POST", f"http://127.0.0.1:{origin_port}/start", {"Authorization": "Bearer secret"}, b"{}", RequestTimeouts(2.0, 2.0)
            )
            self.assertEqual(status, 302)
            self.assertEqual([hit for hit in hits if hit[1] == "/target" and hit[2] == "Bearer secret"], [])
            self.assertFalse(any(hit[2] == "Bearer secret" and "target" in hit[1] for hit in hits))
            # Same-origin authenticated GET redirects keep the historical follow behaviour.
            hits.clear()
            status, _ct, body, _headers = transport.request(
                "GET", f"http://127.0.0.1:{origin_port}/same", {"Authorization": "Bearer secret"}, None, RequestTimeouts(2.0, 2.0)
            )
            self.assertEqual((status, body), (200, b"target-ok"))
        finally:
            for server in (target_server, origin_server):
                server.shutdown()
                server.server_close()


class DevEvalAndReplayPinningTests(unittest.TestCase):
    def test_run_role_live_resolves_omitted_model_after_dotenv(self):
        def fake_load_dotenv():
            os.environ["INVEST_AI_PROVIDER"] = "openrouter"
            os.environ["OPENROUTER_API_KEY"] = OR_KEY

        prompt = {"role": "forecast", "system": "system", "user": "user", "max_output_tokens": 100}
        with ai_env(), mock.patch("invest.dev.role_eval.load_dotenv", side_effect=fake_load_dotenv):
            report = run_role(prompt, live=True, budget_eur=0.0)
        self.assertEqual((report["provider"], report["model"]), ("openrouter", MUSE))
        self.assertEqual(report["cost_standard"]["model"], MUSE)
        self.assertIn("BudgetExceededError", report["live_error"])

    def test_replay_provider_env_pins_legacy_openai_with_overrides(self):
        cleared = {"INVEST_AI_TASK_ROUTES": "", "INVEST_AI_REASONING_EFFORT": ""}
        with ai_env(provider="openrouter", model=MUSE, openrouter_key=OR_KEY, routes='{"forecast": {"provider": "openrouter"}}', reasoning="high"):
            self.assertEqual(replay_provider_env(), {"INVEST_AI_PROVIDER": "openai", "INVEST_AI_MODEL": TERRA, **cleared})
            self.assertEqual(replay_provider_env("openrouter"), {"INVEST_AI_PROVIDER": "openrouter", "INVEST_AI_MODEL": MUSE, **cleared})
            self.assertEqual(replay_provider_env("openai", "gpt-6.1-sol"), {"INVEST_AI_PROVIDER": "openai", "INVEST_AI_MODEL": "gpt-6.1-sol", **cleared})

    def test_capture_prompts_pins_legacy_openai_and_restores_env(self):
        seen: dict[str, str | None] = {}

        def fake_main(_argv):
            keys = ("INVEST_AI_PROVIDER", "INVEST_AI_MODEL", "INVEST_OFFLINE", "INVEST_AI_TASK_ROUTES", "INVEST_AI_REASONING_EFFORT")
            seen.update({key: os.environ.get(key) for key in keys})

        ambient_routes = '{"forecast": {"provider": "openrouter"}}'
        capture_env = ai_env(provider="openrouter", model=MUSE, openrouter_key=OR_KEY, routes=ambient_routes, reasoning="high")
        with capture_env, tempfile.TemporaryDirectory() as tmp, mock.patch("invest.cli.main", side_effect=fake_main):
            artifact = capture_prompts_in_process(tickers=["NFLX"], cache_dir=Path(tmp), as_of="2026-12-20T00:00:00Z", depth="quick")
            self.assertEqual(os.environ.get("INVEST_AI_PROVIDER"), "openrouter")
            self.assertEqual(os.environ.get("INVEST_AI_TASK_ROUTES"), ambient_routes)
        self.assertEqual((artifact["provider"], artifact["model"]), ("openai", TERRA))
        expected_seen = {
            "INVEST_AI_PROVIDER": "openai",
            "INVEST_AI_MODEL": TERRA,
            "INVEST_OFFLINE": "1",
            "INVEST_AI_TASK_ROUTES": "",
            "INVEST_AI_REASONING_EFFORT": "",
        }
        self.assertEqual(seen, expected_seen)


class BenchmarkProvenanceTests(unittest.TestCase):
    def _write_body(self, root: Path, name: str, *, model=None, prompt=1000, completion=100, cached=0):
        usage = {
            "prompt_tokens": prompt,
            "completion_tokens": completion,
            "prompt_tokens_details": {"cached_tokens": cached},
            "completion_tokens_details": {"reasoning_tokens": 0},
        }
        payload = {"choices": [{"message": {"content": "{}"}}], "usage": usage}
        if model is not None:
            payload["model"] = model
        (root / f"{name}.body").write_text(json.dumps(payload), encoding="utf-8")

    def test_provenance_pricing_and_refusals(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write_body(root, "a", model=TERRA)
            self._write_body(root, "b", model=TERRA, cached=400)
            report = reconstruct(root)
            self.assertEqual((report["model"], report["repricing"], report["models"]), (TERRA, "provenance", {TERRA: 2}))
            self.assertEqual(reconstruct(root, TERRA)["calls"], 2)
            with self.assertRaises(ValueError):
                reconstruct(root, MUSE)
            simulated = reconstruct(root, MUSE, simulate=True)
            self.assertEqual(simulated["repricing"], "simulated")
            self.assertAlmostEqual(simulated["cost_standard_usd"], round(compute_cost_usd(MUSE, input_tokens=2000, output_tokens=200), 6), places=9)

    def test_mixed_and_unknown_provenance(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write_body(root, "a", model=TERRA)
            self._write_body(root, "b", model=MUSE)
            mixed = reconstruct(root)
            self.assertEqual(mixed["model"], "mixed")
            self.assertEqual(mixed["models"], {MUSE: 1, TERRA: 1})
            with self.assertRaises(ValueError):
                reconstruct(root, TERRA)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write_body(root, "a")
            with self.assertRaises(ValueError):
                reconstruct(root)
            self.assertEqual(reconstruct(root, TERRA, simulate=True)["calls"], 1)
            with self.assertRaises(ValueError):
                reconstruct(root, simulate=True)


class CalibrationAndSnapshotTests(unittest.TestCase):
    def test_calibration_matching_skips_mismatched_provenance(self):
        settled = [
            {"depth": "standard", "actual_cost_eur": 0.5, "model": MUSE, "provider": "openrouter"},
            {"depth": "standard", "actual_cost_eur": 0.2, "model": TERRA, "provider": "openai"},
            {"depth": "deep", "actual_cost_eur": 0.9},
        ]
        calibration = _settled_cost_calibration(settled, model=TERRA, provider="openai")
        self.assertEqual(calibration["standard"]["median_cost_eur"], 0.2)
        self.assertEqual(calibration["deep"]["median_cost_eur"], 0.9)
        self.assertEqual(_settled_cost_calibration([settled[0]], model=TERRA, provider="openai"), {})

    def test_research_snapshot_records_actual_provider_and_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            snapshot = _assemble_research_snapshot(
                as_of=datetime(2026, 12, 20, tzinfo=UTC),
                fixtures=Path(tmp),
                planner_plans={},
                estimator_responses={},
                merged_evidence={},
                model=MUSE,
                provider="openrouter",
            )
        self.assertEqual((snapshot["metadata"]["provider"], snapshot["metadata"]["model"]), ("openrouter", MUSE))


class TaskRouteResolutionTests(unittest.TestCase):
    def test_global_reasoning_env_and_constructor_precedence(self):
        with ai_env(reasoning="HIGH"):
            self.assertEqual(global_ai_reasoning_effort(), "high")
            self.assertEqual(_client(StubTransport(), "openrouter").reasoning_effort, "high")
            self.assertEqual(_client(StubTransport(), "openrouter", reasoning_effort="low").reasoning_effort, "low")
        with ai_env(reasoning="turbo-secret-value"), self.assertRaises(ValueError) as raised:
            _client(StubTransport(), "openrouter")
        self.assertNotIn("turbo-secret-value", str(raised.exception))

    def test_parse_routes_all_fields_and_inference(self):
        routes = parse_ai_task_routes(
            '{"Forecast": {"provider": "OpenAI", "model": "gpt-6.1-sol", "reasoning_effort": "HIGH"},'
            ' "seg": {"model": "meta/muse-ember-1.1"}, "plain": {"reasoning_effort": "low"}}'
        )
        self.assertEqual(routes["forecast"].provider, "openai")
        self.assertEqual(routes["forecast"].model, "gpt-6.1-sol")
        self.assertEqual(routes["forecast"].reasoning_effort, "high")
        self.assertEqual(routes["seg"].provider, "openrouter")
        self.assertIsNone(routes["plain"].provider)
        self.assertEqual(parse_ai_task_routes(""), {})

    def test_invalid_routes_fail_closed_without_echoing_values(self):
        bad_payloads = [
            "not-json",
            '["forecast"]',
            '{"forecast": "openai"}',
            '{"forecast": {"api_key": "SUPERSECRET"}}',
            '{"forecast": {"provider": "evilsecret"}}',
            '{"forecast": {"provider": 3}}',
            '{"forecast": {"model": "unknown-model"}}',
            '{"forecast": {"provider": "openai", "model": "meta/muse-ember-1.1"}}',
            '{"forecast": {"reasoning_effort": "ludicrous"}}',
            '{"forecast": {"reasoning_effort": 5}}',
            '{"": {"provider": "openai"}}',
        ]
        for payload in bad_payloads:
            with self.subTest(payload=payload):
                with self.assertRaises(ValueError) as raised:
                    parse_ai_task_routes(payload)
                self.assertNotIn("SUPERSECRET", str(raised.exception))
                self.assertNotIn("evilsecret", str(raised.exception))

    def test_role_matching_exact_colon_then_repair(self):
        routes = parse_ai_task_routes(
            '{"forecast_planner": {"reasoning_effort": "low"},'
            ' "forecast_planner_repair": {"reasoning_effort": "high"},'
            ' "forecast_planner:adbe": {"reasoning_effort": "xhigh"}}'
        )
        self.assertEqual(match_ai_task_route("Forecast_Planner:ADBE", routes)[0], "forecast_planner:adbe")
        self.assertEqual(match_ai_task_route("forecast_planner:msft", routes)[0], "forecast_planner")
        self.assertEqual(match_ai_task_route("forecast_planner_repair", routes)[0], "forecast_planner_repair")
        self.assertEqual(match_ai_task_route("forecast_planner_repair:adbe", routes)[0], "forecast_planner_repair")
        stripped_only = parse_ai_task_routes('{"forecast_planner": {"reasoning_effort": "low"}}')
        self.assertEqual(match_ai_task_route("forecast_planner_repair:adbe", stripped_only)[0], "forecast_planner")
        self.assertEqual(match_ai_task_route("unknown_role:x", stripped_only), (None, None))

    def test_resolve_inheritance_when_switching_provider(self):
        routes = parse_ai_task_routes('{"forecast": {"provider": "openrouter"}, "seg": {"provider": "openai"}}')
        switched = resolve_ai_task_config("forecast", "openai", "gpt-6.1-sol", routes=routes)
        self.assertEqual((switched.provider, switched.model), ("openrouter", MUSE))
        same = resolve_ai_task_config("seg", "openai", "gpt-6.1-sol", routes=routes)
        self.assertEqual((same.provider, same.model), ("openai", "gpt-6.1-sol"))
        model_only = resolve_ai_task_config("anything", "openrouter", MUSE, routes=parse_ai_task_routes('{"anything": {"model": "gpt-6.1-terra"}}'))
        self.assertEqual((model_only.provider, model_only.model), ("openai", TERRA))
        reasoning = resolve_ai_task_config("forecast", "openai", TERRA, baseline_reasoning_effort="low", call_reasoning_effort="medium", routes=routes)
        self.assertEqual(reasoning.reasoning_effort, "medium")


class MixedProviderClientTests(unittest.TestCase):
    ROUTES = (
        '{"forecast": {"provider": "openrouter"},'
        ' "classification_analyst": {"provider": "openrouter", "model": "meta/muse-ember-1.1", "reasoning_effort": "high"},'
        ' "business_model": {"reasoning_effort": "xhigh"}}'
    )

    def test_mixed_providers_one_client_separate_credentials_and_accounting(self):
        transport = StubTransport()
        with ai_env(provider="openai", openai_key=OA_KEY, openrouter_key=OR_KEY, routes=self.ROUTES, reasoning="low"):
            client = _client(transport, "openai", api_key=OA_KEY, provider="openai", model=TERRA, budget_eur=5.0, verbosity="low")
            self.assertEqual(set(client.http.policies), {"openai", "openrouter"})
            client.chat_json("summary", "system", "baseline-user")
            client.chat_json("forecast:adbe", "system", "routed-user", reasoning_effort="medium")
            client.chat_json("classification_analyst", "system", "class-user", reasoning_effort="low")
            client.chat_json("business_model_repair", "system", "repair-user", reasoning_effort="low")
        urls = [call["url"] for call in transport.calls]
        auths = [call["headers"]["Authorization"] for call in transport.calls]
        models = [call["payload"]["model"] for call in transport.calls]
        efforts = [call["payload"].get("reasoning_effort") for call in transport.calls]
        self.assertEqual(urls, [OPENAI_URL, OPENROUTER_URL, OPENROUTER_URL, OPENAI_URL])
        self.assertEqual(auths, [f"Bearer {OA_KEY}", f"Bearer {OR_KEY}", f"Bearer {OR_KEY}", f"Bearer {OA_KEY}"])
        self.assertEqual(models, [TERRA, MUSE, MUSE, TERRA])
        self.assertEqual(efforts, ["low", "medium", "high", "xhigh"])
        self.assertEqual(transport.calls[0]["payload"].get("verbosity"), "low")
        self.assertNotIn("verbosity", transport.calls[1]["payload"])
        self.assertEqual([(c.provider, c.model) for c in client.calls], [("openai", TERRA), ("openrouter", MUSE), ("openrouter", MUSE), ("openai", TERRA)])
        summary = client.usage_summary()
        self.assertEqual(summary["provider"], "openai")
        self.assertEqual(set(summary["provider_breakdown"]), {"openai", "openrouter"})
        self.assertEqual(summary["provider_breakdown"]["openrouter"]["calls"], 2)

    def test_route_to_unconfigured_provider_fails_before_dispatch(self):
        transport = StubTransport()
        with ai_env(provider="openai", openai_key=OA_KEY, routes='{"forecast": {"provider": "openrouter"}}'):
            client = _client(transport, "openai", api_key=OA_KEY, provider="openai", model=TERRA)
            with self.assertRaises(AuthenticationError) as raised:
                client.chat_json("forecast", "system", "user")
        self.assertIn("OPENROUTER_API_KEY is not configured", str(raised.exception))
        self.assertNotIn(OA_KEY, str(raised.exception))
        self.assertEqual(transport.calls, [])

    def test_auth_failure_isolated_per_provider(self):
        class ProviderSensitiveTransport:
            def __init__(self):
                self.calls = []

            def request(self, _method, url, headers, body, _timeout):
                self.calls.append(url)
                if "openrouter" in url:
                    return 401, "application/json", b'{"error":"denied"}', {}
                payload = {"choices": [{"message": {"content": '{"ok": true}'}}], "usage": {"prompt_tokens": 10, "completion_tokens": 5}}
                return 200, "application/json", json.dumps(payload).encode(), {}

        transport = ProviderSensitiveTransport()
        routes = '{"forecast": {"provider": "openrouter"}}'
        with ai_env(provider="openai", openai_key=OA_KEY, openrouter_key=OR_KEY, routes=routes):
            client = _client(transport, "openai", api_key=OA_KEY, provider="openai", model=TERRA)
            with self.assertRaises(AuthenticationError):
                client.chat_json("forecast", "system", "routed")
            self.assertFalse(client.auth_failed)
            self.assertEqual(client.chat_json("other_role", "system", "baseline"), {"ok": True})
            calls_before = len(transport.calls)
            with self.assertRaises(AuthenticationError):
                client.chat_json("forecast", "system", "routed-again")
            self.assertEqual(len(transport.calls), calls_before)

    def test_offline_result_cache_hit_and_miss_per_routed_provider(self):
        routes = '{"forecast": {"provider": "openai", "model": "gpt-6.1-terra"}}'
        with tempfile.TemporaryDirectory() as tmp:
            with ai_env(provider="openrouter", openrouter_key=OR_KEY, openai_key=OA_KEY, routes=routes):
                online_transport = StubTransport()
                online = _client(
                    online_transport,
                    "openrouter",
                    provider="openrouter",
                    model=MUSE,
                    usage_root=Path(tmp),
                    cache_dir=Path(tmp),
                )
                online.chat_json("forecast", "system", "cached-user", validate=lambda p: None)
                self.assertEqual(online_transport.calls[0]["url"], OPENAI_URL)
            with ai_env(provider="openrouter", openrouter_key=OR_KEY, openai_key=OA_KEY, routes=routes, offline="1"):
                offline = offline_ai_client(Path(tmp), provider="openrouter", usage_root=Path(tmp))
                hit = offline.chat_json("forecast", "system", "cached-user", validate=lambda p: None)
                self.assertEqual(hit, {"ok": True})
                self.assertEqual((offline.calls[-1].provider, offline.calls[-1].model), ("openai", TERRA))
                with self.assertRaises(OfflineViolation):
                    offline.chat_json("forecast", "system", "uncached-user", validate=lambda p: None)
                self.assertEqual((offline.calls[-1].provider, offline.calls[-1].model), ("openai", TERRA))


class RoleEvalRouteTests(unittest.TestCase):
    def test_run_role_inspect_uses_task_route(self):
        routes = '{"forecast": {"provider": "openai", "model": "gpt-6.1-terra", "reasoning_effort": "xhigh"}}'
        prompt = {"role": "forecast:adbe", "system": "system", "user": "user", "max_output_tokens": 100, "reasoning_effort": "low"}
        with ai_env(provider="openrouter", openrouter_key=OR_KEY, routes=routes):
            report = run_role(prompt, live=False)
        self.assertEqual((report["provider"], report["model"], report["reasoning_effort"]), ("openai", TERRA, "xhigh"))
        self.assertEqual(report["task_route"], "forecast")
        self.assertEqual(report["cost_standard"]["model"], TERRA)

    def test_run_role_live_route_key_selection_names_missing_key(self):
        routes = '{"forecast": {"provider": "openai", "model": "gpt-6.1-terra"}}'
        prompt = {"role": "forecast", "system": "system", "user": "user", "max_output_tokens": 100}
        with ai_env(provider="openrouter", openrouter_key=OR_KEY, routes=routes), mock.patch("invest.dev.role_eval.load_dotenv", lambda: None):
            report = run_role(prompt, live=True, budget_eur=1.0)
        self.assertEqual(report["provider"], "openai")
        self.assertIn("OPENAI_API_KEY is not configured", report["live_error"])


class DiagnosticsRouteTests(unittest.TestCase):
    def test_diagnostics_reports_routes_without_secrets(self):
        import io
        from contextlib import redirect_stdout

        from invest.ai.cli import handle_ai_diagnostics

        routes = '{"forecast": {"provider": "openai", "reasoning_effort": "high"}}'
        with ai_env(provider="openrouter", openrouter_key=OR_KEY, openai_key=OA_KEY, routes=routes, reasoning="medium"), tempfile.TemporaryDirectory() as tmp:
            args = SimpleNamespace(usage_root=tmp, output=None, output_format="json")
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                handle_ai_diagnostics(args)
            payload = json.loads(buffer.getvalue())
        self.assertEqual(payload["provider"], "openrouter")
        self.assertEqual(payload["reasoning_effort"], "medium")
        self.assertEqual(payload["task_routes"]["forecast"]["provider"], "openai")
        self.assertEqual(payload["task_routes"]["forecast"]["reasoning_effort"], "high")
        self.assertEqual(payload["provider_keys"], {"openai": True, "openrouter": True})
        self.assertNotIn(OR_KEY, buffer.getvalue())
        self.assertNotIn(OA_KEY, buffer.getvalue())


class ReviewRoundTests(unittest.TestCase):
    def test_unbound_explicit_key_never_goes_to_default_openrouter(self):
        with ai_env(), self.assertRaises(ValueError) as raised:
            _client(StubTransport(), "openrouter", api_key="legacy-key")
        self.assertNotIn("legacy-key", str(raised.exception))
        with ai_env(openrouter_key=OR_KEY), self.assertRaises(ValueError):
            _client(StubTransport(), "openrouter", api_key="legacy-key", model=MUSE)

    def test_duplicate_route_keys_rejected_without_echoing_values(self):
        payloads = [
            '{"forecast": {"provider": "openai"}, "forecast": {"provider": "openrouter"}}',
            '{"Forecast": {"provider": "openai"}, "forecast": {"provider": "openrouter"}}',
            '{" forecast ": {"provider": "openai"}, "forecast": {"provider": "openrouter"}}',
            '{"forecast": {"provider": "openai", "provider": "openrouter"}}',
            '{"forecast": {"provider": "evil-provider-secret"}}',
            '{"forecast": {"model": "evil-model-secret"}}',
            '{"forecast": {"provider": "openai", "model": "evil-model-secret"}}',
        ]
        for payload in payloads:
            with self.subTest(payload=payload):
                with self.assertRaises(ValueError) as raised:
                    parse_ai_task_routes(payload)
                self.assertNotIn("evil-provider-secret", str(raised.exception))
                self.assertNotIn("evil-model-secret", str(raised.exception))

    def test_run_role_inspect_loads_dotenv(self):
        def fake_load_dotenv():
            os.environ["INVEST_AI_PROVIDER"] = "openrouter"
            os.environ["OPENROUTER_API_KEY"] = OR_KEY

        prompt = {"role": "forecast", "system": "system", "user": "user", "max_output_tokens": 100}
        with ai_env(), mock.patch("invest.dev.role_eval.load_dotenv", side_effect=fake_load_dotenv):
            report = run_role(prompt, live=False)
        self.assertEqual((report["provider"], report["model"]), ("openrouter", MUSE))

    def test_replay_and_capture_route_overrides_recorded(self):
        routes = '{"forecast": {"reasoning_effort": "high"}}'
        pinned = replay_provider_env("openrouter", task_routes=routes, reasoning_effort="LOW")
        self.assertEqual(pinned["INVEST_AI_TASK_ROUTES"], routes)
        self.assertEqual(pinned["INVEST_AI_REASONING_EFFORT"], "low")
        with self.assertRaises(ValueError):
            replay_provider_env("openrouter", task_routes='{"forecast": {"bogus": 1}}')
        seen: dict[str, str | None] = {}

        def fake_main(_argv):
            seen.update({key: os.environ.get(key) for key in ("INVEST_AI_TASK_ROUTES", "INVEST_AI_REASONING_EFFORT")})

        with tempfile.TemporaryDirectory() as tmp, mock.patch("invest.cli.main", side_effect=fake_main):
            artifact = capture_prompts_in_process(
                tickers=["NFLX"],
                cache_dir=Path(tmp),
                as_of="2026-12-20T00:00:00Z",
                depth="quick",
                task_routes=routes,
                reasoning_effort="LOW",
            )
        self.assertEqual(seen, {"INVEST_AI_TASK_ROUTES": routes, "INVEST_AI_REASONING_EFFORT": "low"})
        self.assertEqual(artifact["reasoning_effort"], "low")
        self.assertEqual(artifact["task_routes"]["forecast"]["reasoning_effort"], "high")

    def test_offline_cache_ignores_auth_entry_without_deleting(self):
        from datetime import timedelta

        from invest.data.http import HttpResponse, ResponseStore

        payload = {"model": MUSE}
        body = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        key = ResponseStore.cache_key("POST", OPENROUTER_URL, body)
        headers = {"Authorization": f"Bearer {OR_KEY}"}
        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp)
            store = ResponseStore(cache_dir)
            now = datetime.now(UTC)
            store.save(
                key,
                "POST",
                OPENROUTER_URL,
                HttpResponse(
                    url=OPENROUTER_URL, status=401, content_type="application/json", body=b'{"error":"denied"}',
                    retrieved_at=now, sha256="x", from_cache=False, provider="openrouter",
                ),
                fresh_until=now + timedelta(hours=1),
                stale_until=now + timedelta(hours=2),
                negative_cache=True,
            )
            self.assertTrue(list(cache_dir.rglob("*.body")))
            with ai_env(offline="1"):
                offline_client = CachedHttpClient(transport=OfflineTransport(), cache_dir=cache_dir, min_interval_seconds=0)
                with self.assertRaises(OfflineViolation):
                    offline_client.post_json(OPENROUTER_URL, payload, headers=headers, provider="openrouter")
            self.assertTrue(list(cache_dir.rglob("*.body")))
            denied_transport = _SwitchableTransport(status=401)
            online_client = _http_client(denied_transport, "openrouter", cache_dir=cache_dir)
            response = online_client.post_json(OPENROUTER_URL, payload, headers=headers, provider="openrouter")
            self.assertEqual(response.status, 401)
            self.assertEqual(denied_transport.calls, 1)
            self.assertEqual(list(cache_dir.rglob("*.body")), [])

    def test_calibration_reasoning_and_mixed_provenance_matching(self):
        settled = [
            {"depth": "standard", "actual_cost_eur": 0.4, "providers": ["openai", "openrouter"], "models": [TERRA, MUSE], "reasoning_efforts": ["high"]},
            {"depth": "deep", "actual_cost_eur": 0.9, "provider": "mixed", "model": "mixed", "reasoning_effort": "mixed"},
        ]
        calibration = _settled_cost_calibration(settled, model=TERRA, provider="openai", reasoning_effort="high")
        # Mixed-provider samples never qualify by partial overlap.
        self.assertNotIn("standard", calibration)
        self.assertNotIn("deep", calibration)
        single = _settled_cost_calibration(
            [{"depth": "standard", "actual_cost_eur": 0.4, "providers": ["openai"], "models": [TERRA], "reasoning_efforts": ["high"]}],
            model=TERRA, provider="openai", reasoning_effort="high",
        )
        self.assertEqual(single["standard"]["median_cost_eur"], 0.4)
        legacy = _settled_cost_calibration([{"depth": "standard", "actual_cost_eur": 0.3}], model=TERRA, provider="openai", reasoning_effort="high")
        self.assertEqual(legacy["standard"]["median_cost_eur"], 0.3)

    def test_snapshot_mixed_provenance_marked(self):
        with tempfile.TemporaryDirectory() as tmp:
            snapshot = _assemble_research_snapshot(
                as_of=datetime(2026, 12, 20, tzinfo=UTC),
                fixtures=Path(tmp),
                planner_plans={"x": {"call": {"provider": "openai", "model": TERRA, "input_tokens": 1, "output_tokens": 1}}},
                estimator_responses={"y": {"call": {"provider": "openrouter", "model": MUSE, "input_tokens": 1, "output_tokens": 1}}},
                merged_evidence={},
                model=TERRA,
                provider="openai",
            )
        self.assertEqual(snapshot["metadata"]["provider"], "mixed")
        self.assertEqual(snapshot["metadata"]["model"], "mixed")
        self.assertEqual(snapshot["metadata"]["providers"], ["openai", "openrouter"])
        self.assertEqual(snapshot["metadata"]["models"], [TERRA, MUSE])

    def test_portfolio_auth_stop_scoped_per_provider_with_provenance(self):
        from invest.portfolio.research_orchestration import build_research_plan, execute_research_plan

        class FakeClient:
            provider = "openai"

            def __init__(self):
                self.spent = 0.0
                self.calls = []
                self._auth_failed_providers = set()

            @property
            def auth_failed(self):
                return "openai" in self._auth_failed_providers

            @auth_failed.setter
            def auth_failed(self, value):
                if value:
                    self._auth_failed_providers.add("openai")
                else:
                    self._auth_failed_providers.discard("openai")

            def usage_summary(self):
                return {"estimated_cost_eur": self.spent, "provider": "openai", "model": TERRA, "calls": len(self.calls), "call_records": []}

        analysis = {
            "ticker": "B", "as_of": "2026-12-20", "research_depth": "standard",
            "identity": {"ticker": "B", "name": "B Co", "cik": "123"},
            "market": {"ticker": "B", "price": 10.0, "price_currency": "USD"},
            "financial_package": {"company_inputs": {"actuals": {"revenue": 10}, "ticker": "B"}},
            "research": {"business": {"summary": "operating company"}, "management_and_governance": {"ok": True}, "management_guidance_and_accuracy": {"ok": True}},
            "valuation": {"base_value_per_share": 12.0},
            "peers": {"rows": [{"ticker": "P"}]},
            "dependencies": {"dependencies": []},
            "red_flags": {"items": []},
            "eligibility": {"point_estimate_publishable": True, "eligible_for_valuation_driven_allocation": True},
            "publication": {"point_estimate_publishable": True},
        }
        routes = '{"forecast": {"provider": "openrouter"}}'
        with ai_env(routes=routes), tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "analyses").mkdir()
            issuers = [
                {"issuer_id": "A", "ticker": "A", "symbol": "A", "name": "A Co", "issuer_name": "A Co", "asset_class": "equity", "research_eligible": True, "nav_weight": 0.5},
                {"issuer_id": "B", "ticker": "B", "symbol": "B", "name": "B Co", "issuer_name": "B Co", "asset_class": "equity", "research_eligible": True, "nav_weight": 0.5},
            ]
            plan = build_research_plan(issuers, analyses_dir=root / "analyses", cache_root=root / "cache", as_of="2026-12-20", mode="standard", budget_eur=10.0)
            client = FakeClient()
            acquired: list[str] = []

            def acquire(stub):
                issuer_id = stub["issuer_id"]
                acquired.append(issuer_id)
                if issuer_id == "A":
                    client._auth_failed_providers.add("openrouter")
                    client.calls.append(SimpleNamespace(provider="openrouter", model=MUSE, reasoning_effort="high"))
                    return {"analysis": None, "limitation": "auth_failed: invalid API key", "source": None}
                client.calls.append(SimpleNamespace(provider="openai", model=TERRA, reasoning_effort="low"))
                client.spent += 0.01
                return {"analysis": analysis, "limitation": None, "source": "live", "auto_analyzed": True}

            result = execute_research_plan(plan, offline=False, ai_client=client, acquire_fn=acquire, cache_root=root / "cache", analyses_dir=root / "analyses", as_of="2026-12-20", budget_eur=10.0)
        self.assertEqual(acquired, ["A", "B"])
        rows = {row["issuer_id"]: row for row in result["issuers"]}
        self.assertEqual(rows["B"]["provider"], "openai")
        self.assertEqual(rows["B"]["providers"], ["openai"])
        self.assertEqual(rows["B"]["reasoning_efforts"], ["low"])
        self.assertNotEqual(rows["B"]["status"], "deferred_auth")


class FinalReviewTests(unittest.TestCase):
    def test_preblocked_routed_auth_error_does_not_block_baseline(self):
        from invest.portfolio.research_orchestration import _client_auth_providers, _new_auth_providers

        class FakeClient:
            provider = "openai"

            def __init__(self):
                self._auth_failed_providers = {"openrouter"}

            @property
            def auth_failed(self):
                return "openai" in self._auth_failed_providers

        client = FakeClient()
        before = _client_auth_providers(client)
        newly = _new_auth_providers(client, {"limitation": "AuthenticationError: OpenRouter authentication failed"}, before)
        self.assertEqual(newly, set())
        self.assertEqual(_client_auth_providers(client), {"openrouter"})

    def test_changing_task_route_invalidates_calibration(self):
        settled = [{"depth": "standard", "actual_cost_eur": 0.4, "provider": "openai", "model": TERRA, "reasoning_effort": "low"}]
        routes = parse_ai_task_routes('{"forecast": {"provider": "openrouter", "reasoning_effort": "high"}}')
        routed = resolve_ai_task_config("forecast", "openai", TERRA, routes=routes)
        self.assertEqual((routed.provider, routed.model, routed.reasoning_effort), ("openrouter", MUSE, "high"))
        self.assertEqual(_settled_cost_calibration(settled, model=routed.model, provider=routed.provider, reasoning_effort=routed.reasoning_effort), {})
        self.assertIn("standard", _settled_cost_calibration(settled, model=TERRA, provider="openai", reasoning_effort="low"))

    def test_parallel_acquisition_carries_issuer_provenance(self):
        from invest.portfolio.research_orchestration import build_research_plan, execute_research_plan

        class FakeClient:
            provider = "openai"

            def __init__(self):
                self.spent = 0.0
                self.calls = []
                self._auth_failed_providers = set()

            @property
            def auth_failed(self):
                return bool(self._auth_failed_providers)

            @auth_failed.setter
            def auth_failed(self, value):
                if value:
                    self._auth_failed_providers.add(self.provider)
                else:
                    self._auth_failed_providers.discard(self.provider)

            def usage_summary(self):
                return {"estimated_cost_eur": self.spent, "provider": "openai", "model": TERRA, "calls": len(self.calls), "call_records": []}

        analysis = {
            "ticker": "B", "as_of": "2026-12-20", "research_depth": "standard",
            "identity": {"ticker": "B", "name": "B Co", "cik": "123"},
            "market": {"ticker": "B", "price": 10.0, "price_currency": "USD"},
            "financial_package": {"company_inputs": {"actuals": {"revenue": 10}, "ticker": "B"}},
            "research": {"business": {"summary": "operating company"}, "management_and_governance": {"ok": True}, "management_guidance_and_accuracy": {"ok": True}},
            "valuation": {"base_value_per_share": 12.0},
            "peers": {"rows": [{"ticker": "P"}]},
            "dependencies": {"dependencies": []},
            "red_flags": {"items": []},
            "eligibility": {"point_estimate_publishable": True, "eligible_for_valuation_driven_allocation": True},
            "publication": {"point_estimate_publishable": True},
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "analyses").mkdir()
            issuers = [
                {"issuer_id": "A", "ticker": "A", "symbol": "A", "name": "A Co", "issuer_name": "A Co", "asset_class": "equity", "research_eligible": True, "nav_weight": 0.5},
                {"issuer_id": "B", "ticker": "B", "symbol": "B", "name": "B Co", "issuer_name": "B Co", "asset_class": "equity", "research_eligible": True, "nav_weight": 0.5},
            ]
            plan = build_research_plan(issuers, analyses_dir=root / "analyses", cache_root=root / "cache", as_of="2026-12-20", mode="standard", budget_eur=10.0)
            client = FakeClient()

            def acquire(stub):
                ticker = str(stub.get("ticker") or stub["issuer_id"])
                client.calls.append(SimpleNamespace(provider="openrouter", model=MUSE, reasoning_effort="high", ticker=ticker))
                client.spent += 0.01
                doc = dict(analysis)
                doc["ticker"] = ticker
                return {"analysis": doc, "limitation": None, "source": "live", "auto_analyzed": True}

            result = execute_research_plan(
                plan, offline=False, ai_client=client, acquire_fn=acquire, cache_root=root / "cache",
                analyses_dir=root / "analyses", as_of="2026-12-20", budget_eur=10.0, max_workers=2,
            )
        rows = {row["issuer_id"]: row for row in result["issuers"]}
        for issuer_id in ("A", "B"):
            self.assertEqual(rows[issuer_id]["provider"], "openrouter")
            self.assertEqual(rows[issuer_id]["model"], MUSE)
            self.assertEqual(rows[issuer_id]["reasoning_efforts"], ["high"])

    def test_dependency_agent_records_effective_routed_provenance(self):
        from invest.dependencies.agent import plan_research
        from invest.dependencies.research import ResearchConfig

        transport = StubTransport(content='{"assessment": {}, "research_requests": [], "stop_conditions": []}')
        routes = '{"research_planner": {"provider": "openai", "model": "gpt-6.1-terra", "reasoning_effort": "xhigh"}}'
        with ai_env(provider="openrouter", openrouter_key=OR_KEY, openai_key=OA_KEY, routes=routes):
            client = _client(transport, "openrouter", provider="openrouter", model=MUSE)
            result = plan_research(
                client,
                company={"name": "Acme"},
                company_id="acme",
                catalog={"companies": {}, "routes": {}},
                initial_evidence=[],
                config=ResearchConfig(),
            )
        call = result["call"]
        self.assertEqual((call["provider"], call["model"], call["reasoning_effort"]), ("openai", TERRA, "xhigh"))
        self.assertEqual(transport.calls[0]["url"], OPENAI_URL)
        self.assertEqual(transport.calls[0]["payload"]["reasoning_effort"], "xhigh")

    def test_route_export_omits_none_and_round_trips(self):
        routes = parse_ai_task_routes('{"forecast": {"reasoning_effort": "high"}, "seg": {"provider": "openai", "model": "gpt-6.1-terra", "reasoning_effort": "low"}}')
        exported = {key: route.to_dict() for key, route in routes.items()}
        self.assertEqual(exported["forecast"], {"reasoning_effort": "high"})
        self.assertNotIn(None, exported["seg"].values())
        reparsed = parse_ai_task_routes(json.dumps(exported))
        self.assertEqual(reparsed, routes)


class LatestReviewTests(unittest.TestCase):
    def _analysis(self, ticker):
        return {
            "ticker": ticker, "as_of": "2026-12-20", "research_depth": "standard",
            "identity": {"ticker": ticker, "name": "Co", "cik": "123"},
            "market": {"ticker": ticker, "price": 10.0, "price_currency": "USD"},
            "financial_package": {"company_inputs": {"actuals": {"revenue": 10}, "ticker": ticker}},
            "research": {"business": {"summary": "operating company"}, "management_and_governance": {"ok": True}, "management_guidance_and_accuracy": {"ok": True}},
            "valuation": {"base_value_per_share": 12.0},
            "peers": {"rows": [{"ticker": "P"}]},
            "dependencies": {"dependencies": []},
            "red_flags": {"items": []},
            "eligibility": {"point_estimate_publishable": True, "eligible_for_valuation_driven_allocation": True},
            "publication": {"point_estimate_publishable": True},
        }

    def _issuers(self):
        return [
            {"issuer_id": "A", "ticker": "A", "symbol": "A", "name": "A Co", "issuer_name": "A Co", "asset_class": "equity", "research_eligible": True, "nav_weight": 0.5},
            {"issuer_id": "B", "ticker": "B", "symbol": "B", "name": "B Co", "issuer_name": "B Co", "asset_class": "equity", "research_eligible": True, "nav_weight": 0.5},
        ]

    def test_parallel_provenance_without_tickers_via_job_context(self):
        from invest.portfolio.research_orchestration import build_research_plan, execute_research_plan

        transport = StubTransport()
        with ai_env(provider="openrouter", openrouter_key=OR_KEY), tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "analyses").mkdir()
            plan = build_research_plan(self._issuers(), analyses_dir=root / "analyses", cache_root=root / "cache", as_of="2026-12-20", mode="standard", budget_eur=10.0)
            client = _client(transport, "openrouter", provider="openrouter", model=MUSE, budget_eur=10.0)

            def acquire(stub):
                issuer_id = stub["issuer_id"]
                client.chat_json("forecast", "system", f"user-{issuer_id}")
                return {"analysis": self._analysis(issuer_id), "limitation": None, "source": "live", "auto_analyzed": True}

            result = execute_research_plan(
                plan, offline=False, ai_client=client, acquire_fn=acquire, cache_root=root / "cache",
                analyses_dir=root / "analyses", as_of="2026-12-20", budget_eur=10.0, max_workers=2,
            )
        rows = {row["issuer_id"]: row for row in result["issuers"]}
        for issuer_id in ("A", "B"):
            self.assertEqual(rows[issuer_id]["provider"], "openrouter")
            self.assertEqual(rows[issuer_id]["model"], MUSE)
            self.assertEqual(rows[issuer_id]["providers"], ["openrouter"])
        tags = {call.context_tag for call in client.calls}
        self.assertEqual(len(tags), 2)
        self.assertNotIn(None, tags)

    def test_routing_profile_calibration_and_route_change_invalidation(self):
        from invest.ai.provider import ai_routing_fingerprint, ai_routing_profile
        from invest.portfolio.research_orchestration import build_research_plan

        profile_a = ai_routing_profile(baseline_provider="openai", baseline_model=TERRA, baseline_reasoning_effort=None, routes={})
        sample = {
            "depth": "standard", "actual_cost_eur": 0.4, "provider": "openai", "model": TERRA,
            "routing_profile": profile_a, "routing_fingerprint": ai_routing_fingerprint(profile_a),
        }
        included = _settled_cost_calibration([sample], model=TERRA, provider="openai", routing_profile=profile_a, routing_fingerprint=ai_routing_fingerprint(profile_a))
        self.assertEqual(included["standard"]["median_cost_eur"], 0.4)
        routes_b = parse_ai_task_routes('{"forecast": {"provider": "openrouter"}}')
        profile_b = ai_routing_profile(baseline_provider="openai", baseline_model=TERRA, baseline_reasoning_effort=None, routes=routes_b)
        excluded = _settled_cost_calibration([sample], model=TERRA, provider="openai", routing_profile=profile_b, routing_fingerprint=ai_routing_fingerprint(profile_b))
        self.assertEqual(excluded, {})
        legacy = {"depth": "standard", "actual_cost_eur": 0.3, "provider": "openai", "model": TERRA}
        self.assertIn("standard", _settled_cost_calibration([legacy], model=TERRA, provider="openai", routing_profile=profile_a, routing_fingerprint=ai_routing_fingerprint(profile_a)))
        self.assertEqual(_settled_cost_calibration([legacy], model=TERRA, provider="openai", routing_profile=profile_b, routing_fingerprint=ai_routing_fingerprint(profile_b)), {})
        with ai_env(provider="openai", routes='{"forecast": {"provider": "openrouter"}}'), tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "analyses").mkdir()
            plan = build_research_plan(
                self._issuers()[:1], analyses_dir=root / "analyses", cache_root=root / "cache", as_of="2026-12-20",
                mode="standard", budget_eur=10.0, model=TERRA, settled_costs=[sample, legacy],
            )
        self.assertNotIn("standard", plan["summary"].get("cost_calibration") or {})

    def test_agent_failed_call_without_record_leaves_provenance_unset(self):
        from invest.dependencies.agent import plan_research
        from invest.dependencies.research import ResearchConfig

        class FailingClient:
            budget_eur = 5.0

            def usage_summary(self):
                return {
                    "provider": "openrouter", "model": MUSE, "calls": 0, "input_tokens": 0, "output_tokens": 0,
                    "estimated_cost_usd": 0.0, "estimated_cost_eur": 0.0, "call_records": [],
                }

            def chat_json(self, *_args, **_kwargs):
                raise ProviderError("boom")

        result = plan_research(
            FailingClient(), company={"name": "Acme"}, company_id="acme",
            catalog={"companies": {}, "routes": {}}, initial_evidence=[], config=ResearchConfig(),
        )
        self.assertIsNone(result["call"]["provider"])
        self.assertIsNone(result["call"]["model"])
        self.assertIsNone(result["call"]["reasoning_effort"])

    def test_preblocked_client_defers_immediately_without_attempts(self):
        from invest.portfolio.research_orchestration import build_research_plan, execute_research_plan

        class BlockedClient:
            provider = "openai"

            def __init__(self):
                self._auth_failed_providers = {"openai"}

            @property
            def auth_failed(self):
                return "openai" in self._auth_failed_providers

            @auth_failed.setter
            def auth_failed(self, value):
                if value:
                    self._auth_failed_providers.add("openai")
                else:
                    self._auth_failed_providers.discard("openai")

            def usage_summary(self):
                return {"estimated_cost_eur": 0.0, "provider": "openai", "model": TERRA, "calls": 0, "call_records": []}

        with ai_env(provider="openai"), tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "analyses").mkdir()
            plan = build_research_plan(self._issuers(), analyses_dir=root / "analyses", cache_root=root / "cache", as_of="2026-12-20", mode="standard", budget_eur=10.0)
            acquired: list[str] = []

            def acquire(stub):
                acquired.append(stub["issuer_id"])
                return {"analysis": self._analysis(stub["issuer_id"]), "limitation": None, "source": "live"}

            result = execute_research_plan(
                plan, offline=False, ai_client=BlockedClient(), acquire_fn=acquire, cache_root=root / "cache",
                analyses_dir=root / "analyses", as_of="2026-12-20", budget_eur=10.0,
            )
        self.assertEqual(acquired, [])
        self.assertEqual([row["status"] for row in result["issuers"]], ["deferred_auth", "deferred_auth"])
        self.assertEqual(result["stop_reason"], "authentication_failure")


class LatestReview2Tests(unittest.TestCase):
    def _analysis(self, ticker):
        return {
            "ticker": ticker, "as_of": "2026-12-20", "research_depth": "standard",
            "identity": {"ticker": ticker, "name": "Co", "cik": "123"},
            "market": {"ticker": ticker, "price": 10.0, "price_currency": "USD"},
            "financial_package": {"company_inputs": {"actuals": {"revenue": 10}, "ticker": ticker}},
            "research": {"business": {"summary": "operating company"}, "management_and_governance": {"ok": True}, "management_guidance_and_accuracy": {"ok": True}},
            "valuation": {"base_value_per_share": 12.0},
            "peers": {"rows": [{"ticker": "P"}]},
            "dependencies": {"dependencies": []},
            "red_flags": {"items": []},
            "eligibility": {"point_estimate_publishable": True, "eligible_for_valuation_driven_allocation": True},
            "publication": {"point_estimate_publishable": True},
        }

    def test_reused_client_second_execution_provenance_only_own_calls(self):
        from invest.portfolio.research_orchestration import build_research_plan, execute_research_plan

        transport = StubTransport()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "analyses").mkdir()
            issuers = [
                {"issuer_id": "A", "ticker": "A", "symbol": "A", "name": "A Co", "issuer_name": "A Co", "asset_class": "equity", "research_eligible": True, "nav_weight": 1.0}
            ]

            def run_once(routes):
                with ai_env(provider="openrouter", openrouter_key=OR_KEY, openai_key=OA_KEY, routes=routes):
                    plan = build_research_plan(issuers, analyses_dir=root / "analyses", cache_root=root / "cache", as_of="2026-12-20", mode="standard", budget_eur=10.0)
                    client = _client(transport, "openrouter", provider="openrouter", model=MUSE, budget_eur=10.0) if routes is None else run_once.client
                    if routes is not None:
                        client = run_once.client
                    else:
                        run_once.client = client

                    def acquire(stub):
                        client.chat_json("forecast", "system", f"user-{stub['issuer_id']}")
                        return {"analysis": self._analysis("A"), "limitation": None, "source": "live", "auto_analyzed": True}

                    result = execute_research_plan(
                        plan, offline=False, ai_client=client, acquire_fn=acquire, cache_root=root / "cache",
                        analyses_dir=root / "analyses", as_of="2026-12-20", budget_eur=10.0,
                    )
                    return result["issuers"][0], client

            first_row, client = run_once(None)
            second_row, _same_client = run_once('{"forecast": {"provider": "openai", "model": "gpt-6.1-terra"}}')
        self.assertEqual((first_row["provider"], first_row["model"]), ("openrouter", MUSE))
        self.assertEqual((second_row["provider"], second_row["model"]), ("openai", TERRA))
        self.assertEqual(second_row["providers"], ["openai"])
        self.assertAlmostEqual(second_row["actual_cost_eur"], client.calls[-1].cost_eur, places=6)
        tags = [call.context_tag for call in client.calls]
        self.assertEqual(len(set(tags)), 2)
        self.assertNotIn(None, tags)

    def test_parallel_spend_from_job_scoped_calls_not_shared_delta(self):
        import contextlib
        import threading

        from invest.portfolio.research_orchestration import build_research_plan, execute_research_plan

        class FakeClient:
            provider = "openai"

            def __init__(self):
                self.calls = []
                self.spent = 0.0
                self._auth_failed_providers = set()
                self._local = threading.local()

            @contextlib.contextmanager
            def job_context(self, tag):
                previous = getattr(self._local, "tag", None)
                self._local.tag = tag
                try:
                    yield
                finally:
                    self._local.tag = previous

            @property
            def auth_failed(self):
                return bool(self._auth_failed_providers)

            @auth_failed.setter
            def auth_failed(self, value):
                if value:
                    self._auth_failed_providers.add(self.provider)
                else:
                    self._auth_failed_providers.discard(self.provider)

            def record(self, provider, model, cost):
                self.calls.append(SimpleNamespace(provider=provider, model=model, reasoning_effort=None, ticker=None, cost_eur=cost, context_tag=getattr(self._local, "tag", None)))
                self.spent += cost

            def usage_summary(self):
                return {"estimated_cost_eur": self.spent, "provider": self.provider, "model": TERRA, "calls": len(self.calls), "call_records": []}

        issuers = [
            {"issuer_id": "A", "ticker": "A", "symbol": "A", "name": "A Co", "issuer_name": "A Co", "asset_class": "equity", "research_eligible": True, "nav_weight": 0.5},
            {"issuer_id": "B", "ticker": "B", "symbol": "B", "name": "B Co", "issuer_name": "B Co", "asset_class": "equity", "research_eligible": True, "nav_weight": 0.5},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "analyses").mkdir()
            plan = build_research_plan(issuers, analyses_dir=root / "analyses", cache_root=root / "cache", as_of="2026-12-20", mode="standard", budget_eur=10.0)
            client = FakeClient()

            def acquire(stub):
                if stub["issuer_id"] == "A":
                    client.record("openrouter", MUSE, 0.11)
                else:
                    client.record("openai", TERRA, 0.22)
                return {"analysis": self._analysis(stub["issuer_id"]), "limitation": None, "source": "live", "auto_analyzed": True}

            result = execute_research_plan(
                plan, offline=False, ai_client=client, acquire_fn=acquire, cache_root=root / "cache",
                analyses_dir=root / "analyses", as_of="2026-12-20", budget_eur=10.0, max_workers=2,
            )
        rows = {row["issuer_id"]: row for row in result["issuers"]}
        self.assertAlmostEqual(rows["A"]["actual_cost_eur"], 0.11, places=6)
        self.assertAlmostEqual(rows["B"]["actual_cost_eur"], 0.22, places=6)
        self.assertEqual((rows["A"]["provider"], rows["B"]["provider"]), ("openrouter", "openai"))

    def test_ledger_line_has_no_context_tag(self):
        transport = StubTransport()
        with ai_env(provider="openrouter", openrouter_key=OR_KEY), tempfile.TemporaryDirectory() as tmp:
            client = _client(transport, "openrouter", provider="openrouter", model=MUSE, usage_root=Path(tmp))
            with client.job_context("portfolio:A:0:secret-token"):
                client.chat_json("forecast", "system", "user")
            self.assertEqual(client.calls[-1].context_tag, "portfolio:A:0:secret-token")
            ledger_files = list(Path(tmp).rglob("*.jsonl"))
            self.assertTrue(ledger_files)
            text = "\n".join(path.read_text(encoding="utf-8") for path in ledger_files)
        self.assertNotIn("context_tag", text)
        self.assertNotIn("secret-token", text)
        self.assertNotIn("portfolio:A:0", text)


class LatestReview3Tests(unittest.TestCase):
    @staticmethod
    def _healthy_memory_sample():
        """Deterministic healthy sampler: pins memory admission off the ambient host."""
        from invest.portfolio.memory_probe import MemorySample

        gib = 1 << 30
        return MemorySample(
            mem_total_bytes=16 * gib,
            mem_available_bytes=12 * gib,
            effective_available_bytes=12 * gib,
            reference_total_bytes=16 * gib,
            source="test",
        )

    def _analysis(self, ticker):
        return {
            "ticker": ticker, "as_of": "2026-12-20", "research_depth": "standard",
            "identity": {"ticker": ticker, "name": "Co", "cik": "123"},
            "market": {"ticker": ticker, "price": 10.0, "price_currency": "USD"},
            "financial_package": {"company_inputs": {"actuals": {"revenue": 10}, "ticker": ticker}},
            "research": {"business": {"summary": "operating company"}, "management_and_governance": {"ok": True}, "management_guidance_and_accuracy": {"ok": True}},
            "valuation": {"base_value_per_share": 12.0},
            "peers": {"rows": [{"ticker": "P"}]},
            "dependencies": {"dependencies": []},
            "red_flags": {"items": []},
            "eligibility": {"point_estimate_publishable": True, "eligible_for_valuation_driven_allocation": True},
            "publication": {"point_estimate_publishable": True},
        }

    def _fake_client(self):
        import contextlib
        import threading

        test_case = self

        class FakeClient:
            provider = "openai"
            # Explicit baseline model: without it, routing-profile resolution falls
            # back to ambient INVEST_AI_MODEL, which may have been loaded into the
            # environment by an earlier test and be unsupported for "openai".
            model = TERRA

            def __init__(self):
                self.calls = []
                self.spent = 0.0
                self._auth_failed_providers = set()
                self._local = threading.local()

            @contextlib.contextmanager
            def job_context(self, tag):
                previous = getattr(self._local, "tag", None)
                self._local.tag = tag
                try:
                    yield
                finally:
                    self._local.tag = previous

            @property
            def auth_failed(self):
                return bool(self._auth_failed_providers)

            @auth_failed.setter
            def auth_failed(self, value):
                if value:
                    self._auth_failed_providers.add(self.provider)
                else:
                    self._auth_failed_providers.discard(self.provider)

            def record(self, provider, model, cost, reasoning="high"):
                self.calls.append(
                    SimpleNamespace(
                        provider=provider, model=model, reasoning_effort=reasoning, ticker=None,
                        cost_eur=cost, context_tag=getattr(self._local, "tag", None),
                    )
                )
                self.spent += cost
                test_case.assertIsNotNone(getattr(self._local, "tag", None))

            def usage_summary(self):
                return {"estimated_cost_eur": self.spent, "provider": self.provider, "model": TERRA, "calls": len(self.calls), "call_records": []}

        return FakeClient()

    def _plan(self, root):
        from invest.portfolio.research_orchestration import build_research_plan

        (root / "analyses").mkdir(exist_ok=True)
        issuers = [
            {"issuer_id": "A", "ticker": "A", "symbol": "A", "name": "A Co", "issuer_name": "A Co", "asset_class": "equity", "research_eligible": True, "nav_weight": 0.5},
            {"issuer_id": "B", "ticker": "B", "symbol": "B", "name": "B Co", "issuer_name": "B Co", "asset_class": "equity", "research_eligible": True, "nav_weight": 0.5},
        ]
        return build_research_plan(issuers, analyses_dir=root / "analyses", cache_root=root / "cache", as_of="2026-12-20", mode="standard", budget_eur=10.0)

    def test_empty_authoritative_scope_means_zero_spend(self):
        from invest.portfolio.research_orchestration import execute_research_plan

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plan = self._plan(root)
            client = self._fake_client()

            def acquire(stub):
                if stub["issuer_id"] == "B":
                    client.record("openai", TERRA, 0.22)
                return {"analysis": self._analysis(stub["issuer_id"]), "limitation": None, "source": "live", "auto_analyzed": True, "actual_cost_eur": 9.99}

            result = execute_research_plan(
                plan, offline=False, ai_client=client, acquire_fn=acquire, cache_root=root / "cache",
                analyses_dir=root / "analyses", as_of="2026-12-20", budget_eur=10.0, max_workers=2,
            )
        rows = {row["issuer_id"]: row for row in result["issuers"]}
        self.assertEqual(rows["A"]["actual_cost_eur"], 0.0)
        self.assertEqual(rows["A"]["cost_basis"], "actual_ai_settled")
        self.assertAlmostEqual(rows["B"]["actual_cost_eur"], 0.22, places=6)

    def test_paid_then_auth_deferred_retry_retains_cost_and_provenance(self):
        from invest.portfolio.research_orchestration import execute_research_plan

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plan = self._plan(root)
            client = self._fake_client()
            attempts: dict[str, int] = {}

            def acquire(stub):
                issuer_id = stub["issuer_id"]
                attempts[issuer_id] = attempts.get(issuer_id, 0) + 1
                if issuer_id == "A":
                    client.record("openrouter", MUSE, 0.11)
                    raise RuntimeError("provider rate limit 429")
                client._auth_failed_providers.add("openai")
                return {"analysis": None, "limitation": "auth_failed: invalid API key", "source": None}

            # Scenario requires both initial attempts admitted together (B's auth
            # failure lands while A's retry is pending): pin the startup cap to
            # the requested bound and admission to a deterministic healthy sample.
            with mock.patch("invest.portfolio.research_orchestration._MEMORY_STARTUP_CAP", 2):
                result = execute_research_plan(
                    plan, offline=False, ai_client=client, acquire_fn=acquire, cache_root=root / "cache",
                    analyses_dir=root / "analyses", as_of="2026-12-20", budget_eur=10.0, max_workers=2,
                    memory_sampler=self._healthy_memory_sample,
                )
        rows = {row["issuer_id"]: row for row in result["issuers"]}
        self.assertEqual(attempts.get("A"), 1)
        self.assertEqual(rows["A"]["status"], "deferred_auth")
        self.assertAlmostEqual(rows["A"]["actual_cost_eur"], 0.11, places=6)
        self.assertEqual((rows["A"]["cost_basis"], rows["A"]["spend_type"]), ("actual_ai_settled", "actual"))
        self.assertEqual((rows["A"]["provider"], rows["A"]["model"]), ("openrouter", MUSE))
        self.assertEqual(rows["A"]["reasoning_efforts"], ["high"])
        self.assertTrue(rows["A"]["routing_fingerprint"])

    def test_paid_then_budget_deferred_retry_retains_cost_and_provenance(self):
        from invest.portfolio.research_orchestration import execute_research_plan

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plan = self._plan(root)
            estimated = min(float(row.get("estimated_cost_eur") or 0) for row in plan["issuers"])
            budget = 0.11 + estimated * 0.5
            client = self._fake_client()
            attempts: dict[str, int] = {}

            def acquire(stub):
                issuer_id = stub["issuer_id"]
                attempts[issuer_id] = attempts.get(issuer_id, 0) + 1
                if issuer_id == "A" and attempts[issuer_id] == 1:
                    client.record("openrouter", MUSE, 0.11)
                    raise RuntimeError("provider rate limit 429")
                client.record("openai", TERRA, 0.01)
                return {"analysis": self._analysis(issuer_id), "limitation": None, "source": "live", "auto_analyzed": True}

            # Both initial attempts admitted together (see auth scenario above).
            with mock.patch("invest.portfolio.research_orchestration._MEMORY_STARTUP_CAP", 2):
                result = execute_research_plan(
                    plan, offline=False, ai_client=client, acquire_fn=acquire, cache_root=root / "cache",
                    analyses_dir=root / "analyses", as_of="2026-12-20", budget_eur=budget, max_workers=2,
                    memory_sampler=self._healthy_memory_sample,
                )
        rows = {row["issuer_id"]: row for row in result["issuers"]}
        self.assertEqual(attempts.get("A"), 1)
        self.assertEqual(rows["A"]["status"], "deferred_budget")
        self.assertAlmostEqual(rows["A"]["actual_cost_eur"], 0.11, places=6)
        self.assertEqual((rows["A"]["cost_basis"], rows["A"]["spend_type"]), ("actual_ai_settled", "actual"))
        self.assertEqual((rows["A"]["provider"], rows["A"]["model"]), ("openrouter", MUSE))
        self.assertTrue(rows["A"]["routing_fingerprint"])

    def test_unbilled_prior_call_provenance_survives_budget_deferral(self):
        from invest.portfolio.research_orchestration import execute_research_plan

        # Pin provider/model/routing env so plan estimates and execution profile are
        # independent of any ambient INVEST_AI_* configuration.
        pinned_env = ai_env(provider="openrouter", model=MUSE, openrouter_key=OR_KEY, openai_key=OA_KEY)
        with pinned_env, tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plan = self._plan(root)
            estimated_max = max(float(row.get("estimated_cost_eur") or 0) for row in plan["issuers"])
            # Allows both initial attempts (reserved estimates fit); B then spends the whole
            # remaining cap derived from the planned estimates, so A's retry is deterministically
            # unaffordable regardless of ambient pricing.
            budget = estimated_max * 2 + 0.05
            competing_charge = budget
            client = self._fake_client()
            client.provider = "openrouter"
            client.model = MUSE
            attempts: dict[str, int] = {}

            def acquire(stub):
                issuer_id = stub["issuer_id"]
                attempts[issuer_id] = attempts.get(issuer_id, 0) + 1
                if issuer_id == "A" and attempts[issuer_id] == 1:
                    # Unbilled routed call: provenance exists but prior spend stays zero.
                    client.record("openrouter", MUSE, 0.0)
                    raise RuntimeError("provider rate limit 429 retry-after: 2")
                client.record("openai", TERRA, competing_charge)
                return {"analysis": self._analysis(issuer_id), "limitation": None, "source": "live", "auto_analyzed": True}

            # Both initial attempts admitted together: B spends the cap in
            # parallel while A's rate-limit retry cools down (see auth scenario).
            with mock.patch("invest.portfolio.research_orchestration._MEMORY_STARTUP_CAP", 2):
                result = execute_research_plan(
                    plan, offline=False, ai_client=client, acquire_fn=acquire, cache_root=root / "cache",
                    analyses_dir=root / "analyses", as_of="2026-12-20", budget_eur=budget, max_workers=2,
                    memory_sampler=self._healthy_memory_sample,
                )
        rows = {row["issuer_id"]: row for row in result["issuers"]}
        self.assertEqual(attempts.get("A"), 1)
        self.assertEqual(rows["A"]["status"], "deferred_budget")
        self.assertEqual(rows["A"]["actual_cost_eur"], 0.0)
        self.assertEqual((rows["A"]["cost_basis"], rows["A"]["spend_type"]), ("actual_ai_settled", "actual"))
        self.assertEqual((rows["A"]["provider"], rows["A"]["model"], rows["A"]["reasoning_effort"]), ("openrouter", MUSE, "high"))
        self.assertEqual(rows["A"]["reasoning_efforts"], ["high"])
        self.assertTrue(rows["A"]["routing_fingerprint"])


if __name__ == "__main__":
    unittest.main()
