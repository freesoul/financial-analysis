"""Synthetic Gateway transport, allowlist and session regression tests."""

import json
import socket
import ssl
import unittest
from contextlib import contextmanager
from unittest.mock import patch
from urllib.parse import urlsplit

from invest.brokers.errors import BrokerAuthenticationError, BrokerConfigurationError
from invest.brokers.ibkr_gateway import GatewayAllowlist, IbkrGatewayClient, VerifiedGatewayTransport


class FakeStore:
    """Capture budget use without sleeping or writing files."""

    def __init__(self):
        self.keys = []
        self.cooldowns = []

    @contextmanager
    def budget_lease(self, provider, credential, **_kwargs):
        """Record a pacing reservation."""
        self.keys.append((provider, credential))
        yield self

    def set_cooldown(self, delay):
        """Record an endpoint cooldown."""
        self.cooldowns.append(delay)


class FakeTransport:
    """Synthetic endpoint map; all requests are recorded privately in the test."""

    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def request(self, method, url, headers, body, connect_timeout, read_timeout):
        """Return the configured synthetic response."""
        self.calls.append((method, url, headers.copy(), body, connect_timeout, read_timeout))
        value = self.routes[(method, urlsplit(url).path)]
        return value() if callable(value) else value


def response(payload, *, status=200, headers=None):
    """Construct a synthetic JSON response."""
    return status, headers or {}, json.dumps(payload).encode()


def make_client(routes, *, enabled=True):
    """Build a client with non-network test doubles."""
    store = FakeStore()
    transport = FakeTransport(routes)
    client = IbkrGatewayClient({"gateway_enabled": enabled, "gateway_url": "https://localhost:5000/v1/api", "profile": "default"}, store=store, transport=transport)
    return client, store, transport


class GatewayTransportTests(unittest.TestCase):
    """No test in this module makes a network request."""

    def setUp(self):
        guard = patch.object(socket, "create_connection", side_effect=AssertionError("network forbidden"))
        guard.start()
        self.addCleanup(guard.stop)

    def test_fixed_allowlist_rejects_all_other_methods_and_paths(self):
        allowed = GatewayAllowlist("https://localhost:5000/v1/api")
        for method, path in (("POST", "/v1/api/tickle"), ("GET", "/v1/api/portfolio/accounts"), ("GET", "/v1/api/portfolio/U123/meta"), ("GET", "/v1/api/portfolio/U123/positions/0")):
            self.assertTrue(allowed.is_allowed(method, "https://localhost:5000" + path))
        for method, url in (
            ("GET", "https://localhost:5000/v1/api/tickle"),
            ("POST", "https://localhost:5000/v1/api/portfolio/accounts"),
            ("GET", "https://localhost:5000/v1/api/iserver/accounts"),
            ("GET", "https://localhost:5000/v1/api/portfolio/U123/positions/0?x=1"),
            ("GET", "https://localhost:5000/v1/api/portfolio/U123%2F..%2Fbad/meta"),
            ("GET", "https://localhost.evil.test:5000/v1/api/portfolio/accounts"),
            ("GET", "http://localhost:5000/v1/api/portfolio/accounts"),
        ):
            self.assertFalse(allowed.is_allowed(method, url))

    def test_tls_is_verified_and_opt_in_is_mandatory(self):
        transport = VerifiedGatewayTransport(GatewayAllowlist("https://localhost:5000/v1/api"))
        self.assertEqual(transport._context.verify_mode, ssl.CERT_REQUIRED)  # pylint: disable=protected-access
        with self.assertRaises(BrokerConfigurationError):
            make_client({}, enabled=False)

    def test_tickle_json_and_cookie_are_only_in_memory(self):
        for tickle in (response({"success": {"value": {"session": "synthetic-secret"}}}), response({}, headers={"Set-Cookie": "api=synthetic-secret; Path=/; Secure"})):
            routes = {("POST", "/v1/api/tickle"): tickle, ("GET", "/v1/api/portfolio/accounts"): response([{"accountId": "U123456"}])}
            client, store, transport = make_client(routes)
            result = client.test_connection()
            self.assertEqual(result["account_count"], 1)
            self.assertTrue(result["read_only"])
            self.assertEqual(transport.calls[1][2]["Cookie"], "api=synthetic-secret")
            self.assertNotIn("synthetic-secret", repr(client) + repr(result) + repr(store.keys))
            self.assertNotIn("U123456", repr(result) + repr(store.keys))
            self.assertIn(5.0, store.cooldowns)

    def test_session_state_skips_accounts_until_session_is_established(self):
        routes = {("POST", "/v1/api/tickle"): response({"session": "synthetic-secret", "iserver": {"authStatus": {"authenticated": False, "established": False, "connected": False}}})}
        client, store, transport = make_client(routes)
        state = client.session_state()
        self.assertFalse(state["authenticated"])
        self.assertEqual(state["account_count"], 0)
        self.assertEqual([call[1].rsplit("/v1/api", 1)[-1] for call in transport.calls], ["/tickle"])
        self.assertEqual(store.keys, [("ibkr_gateway", "local-gateway")])

        routes[("POST", "/v1/api/tickle")] = response({"session": "synthetic-secret", "iserver": {"authStatus": {"authenticated": True, "established": True, "connected": True}}})
        routes[("GET", "/v1/api/portfolio/accounts")] = response([{"accountId": "U123456"}])
        client, _, transport = make_client(routes)
        state = client.session_state()
        self.assertTrue(state["authenticated"])
        self.assertEqual(state["account_count"], 1)

    def test_expired_session_message_is_redacted(self):
        routes = {
            ("POST", "/v1/api/tickle"): response({"session": "synthetic-secret"}),
            ("GET", "/v1/api/portfolio/accounts"): response({"message": "U123456 synthetic-secret"}, status=401),
        }
        client, _, _ = make_client(routes)
        with self.assertRaises(BrokerAuthenticationError) as context:
            client.test_connection()
        self.assertIn("log in manually", str(context.exception))
        self.assertNotIn("synthetic-secret", str(context.exception))
        self.assertNotIn("U123456", str(context.exception))

    def test_token_echo_in_account_response_is_not_saved_as_evidence(self):
        routes = {
            ("POST", "/v1/api/tickle"): response({"session": "synthetic-secret"}),
            ("GET", "/v1/api/portfolio/accounts"): response([{"accountId": "U123"}]),
            ("GET", "/v1/api/portfolio/U123/meta"): response({"unexpected": "synthetic-secret"}),
            ("GET", "/v1/api/portfolio/U123/summary"): response({}),
            ("GET", "/v1/api/portfolio/U123/ledger"): response({}),
            ("GET", "/v1/api/portfolio/U123/positions/0"): response([]),
        }
        client, _, _ = make_client(routes)
        acquisition = client.fetch()
        self.assertEqual(acquisition.batches, [])
        self.assertEqual(acquisition.evidence, [])
        self.assertEqual(len(acquisition.warnings), 1)

    def test_pagination_and_partial_account_are_independent(self):
        routes = {
            ("POST", "/v1/api/tickle"): response({"session": "synthetic-secret"}),
            ("GET", "/v1/api/portfolio/accounts"): response([{"accountId": "U123"}, {"accountId": "U456"}]),
        }
        for name in ("meta", "summary", "ledger"):
            routes[("GET", f"/v1/api/portfolio/U123/{name}")] = response({})
        routes[("GET", "/v1/api/portfolio/U123/positions/0")] = response([{"conid": n} for n in range(100)])
        routes[("GET", "/v1/api/portfolio/U123/positions/1")] = response([{"conid": 101}])
        routes[("GET", "/v1/api/portfolio/U456/meta")] = response({}, status=404)
        client, _, transport = make_client(routes)
        with patch("invest.brokers.ibkr_gateway.normalize_account", return_value={"synthetic": True}) as normalizer:
            acquisition = client.fetch()
        self.assertEqual(len(acquisition.batches), 1)
        self.assertEqual(len(acquisition.warnings), 1)
        self.assertEqual(len(normalizer.call_args.args[4]), 101)
        self.assertTrue(any(urlsplit(call[1]).path.endswith("/positions/1") for call in transport.calls))
        self.assertNotIn("synthetic-secret", repr(acquisition) + repr(acquisition.warnings))


if __name__ == "__main__":
    unittest.main()
