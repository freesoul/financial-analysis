"""Synthetic, offline regression tests for the broker security boundary."""

import json
import os
import socket
import stat
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

from invest.brokers.config import _expiration_diagnostic, configuration_status, load_etoro_config, load_ibkr_config
from invest.brokers.errors import BrokerConfigurationError, BrokerUnavailableError
from invest.brokers.http import BrokerHttpClient
from invest.brokers.security import EndpointAllowlist, redact_mapping, redact_url, safe_error_payload
from invest.brokers.storage import PrivateBrokerStore

HOST = "ndcdyn.interactivebrokers.com"
PATH = "/AccountManagement/FlexWebService/SendRequest"
URL = f"https://{HOST}{PATH}"


def _allowlist():
    return EndpointAllowlist({"GET": [PATH]}, host=HOST, query={PATH: {"t", "q", "v"}})


class BrokerSecurityTests(unittest.TestCase):
    """All data and transport are synthetic and network access is prohibited."""

    def setUp(self):
        self.connect = patch.object(socket.socket, "connect", side_effect=AssertionError("network forbidden"))
        self.connect.start()
        self.addCleanup(self.connect.stop)
        self.tmp = tempfile.TemporaryDirectory()  # pylint: disable=consider-using-with
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_allowlist_rejects_bad_requests(self):
        cases = [
            ("POST", URL),
            ("get", URL),
            ("GET", URL.replace(HOST, "evil.invalid")),
            ("GET", URL.replace("https:", "http:")),
            ("GET", URL.replace(HOST, f"{HOST}.evil.invalid")),
            ("GET", URL.replace(HOST, f"user:password@{HOST}")),
            ("GET", URL + "/secret"),
            ("GET", URL + "#secret"),
            ("GET", URL.replace("SendRequest", "%53endRequest")),
            ("GET", URL.replace(HOST, HOST + ":444")),
            ("GET", URL.replace(HOST, HOST + ":0")),
            ("GET", URL + "?account=synthetic"),
            ("GET", URL + "?q=1&q=2"),
            ("GET", URL + "?q=1&%71=2"),
            ("GET", URL + "?v=2"),
            ("GET", URL + "?q="),
            ("GET", URL + "?q=1;account=2"),
            ("GET", URL + "?q=1%26account%3D2"),
        ]
        for method, url in cases:
            with self.subTest(method=method, url=url):
                self.assertFalse(_allowlist().is_allowed(method, url))
                with self.assertRaises(PermissionError):
                    _allowlist().require_allowed(method, url)

    def test_transport_is_offline_and_allowlist_required(self):
        client = BrokerHttpClient()
        with self.assertRaises(PermissionError):
            client.request("GET", URL)
        with self.assertRaises(BrokerUnavailableError):
            client.request("GET", URL, allowlist=_allowlist())
        with self.assertRaises(PermissionError):
            client.request("GET", URL, allowlist=_allowlist(), provider="etoro")
        with self.assertRaises(PermissionError):
            client.request("GET", URL, allowlist=_allowlist(), headers={"Cookie": "secret"})

    def test_fixed_query_allowlist_rejects_wider_caller_policy_and_duplicates(self):
        client = BrokerHttpClient()
        wider = EndpointAllowlist({"GET": [PATH]}, host=HOST, query={PATH: {"t", "q", "v", "account"}})
        for url, params in [(URL + "?account=synthetic", None), (URL + "?q=1", {"q": "2"}), (URL + "?q=1&bad", {"t": "test"})]:
            with self.subTest(url=url), self.assertRaises(PermissionError):
                client.request("GET", url, params=params, allowlist=wider)

    def test_injected_transport_redacts_and_does_not_inspect_headers(self):
        class Headers:
            """Reject attempts to extract response headers."""

            def __iter__(self):
                raise AssertionError("response headers must not be extracted")

        class Transport:
            """A synthetic response and no network."""

            def request(self, *args):
                """Return a synthetic payload."""
                assert args[1].endswith("?t=synthetic-secret&q=synthetic-query&v=3")
                return 200, Headers(), b'{"private":"acct-123"}'

        client = BrokerHttpClient(Transport())
        response = client.request("GET", URL, params={"t": "synthetic-secret", "q": "synthetic-query", "v": "3"}, headers={"Authorization": "synthetic-secret"}, allowlist=_allowlist())
        diagnostic = repr(response) + repr(response.metadata()) + repr(client.request_log)
        self.assertNotIn("synthetic-secret", diagnostic)
        self.assertNotIn("acct-123", diagnostic)
        self.assertNotIn("synthetic-query", diagnostic)
        self.assertEqual(response.headers, {})
        self.assertEqual(response.json()["private"], "acct-123")

    def test_redaction_does_not_leak_paths_query_or_exception(self):
        url = "https://user:secret@example.test/accounts/acct-123?unexpected=synthetic-secret#fragment"
        self.assertEqual(redact_url(url), "<redacted-url>")
        self.assertEqual(safe_error_payload(ValueError(url))["message"], "<redacted>")
        clean = str(redact_mapping({"accounts": {"acct-123": "a"}, "other": [url], "apiKey": "synthetic-secret"}))
        for value in ("acct-123", "synthetic-secret", "example.test"):
            self.assertNotIn(value, clean)
        self.assertNotIn("123456", str(redact_mapping({"q": 123456, "123456": 1})))

    def test_profiles_demo_real_isolation_and_repr(self):
        env = {
            "ETORO_API_KEY": "real-secret",
            "ETORO_USER_KEY": "real-user",
            "ETORO_ENVIRONMENT__WORK": "demo",
            "ETORO_DEMO_API_KEY__WORK": "demo-secret",
            "ETORO_DEMO_USER_KEY__WORK": "demo-user",
            "IBKR_FLEX_TOKEN": "ibkr-secret",
            "IBKR_FLEX_ACTIVITY_QUERY_ID": "query-secret",
        }
        result = load_etoro_config("work", env)
        self.assertEqual(result["environment"], "demo")
        self.assertEqual(result["etoro"].get("api_key"), "demo-secret")
        self.assertFalse(load_etoro_config("missing", env)["etoro"].configured)
        self.assertFalse(load_ibkr_config("work", env)["ibkr_flex"].configured)
        output = repr(result) + repr(load_ibkr_config("default", env)) + json.dumps(configuration_status(env_map=env))
        for secret in ("real-secret", "real-user", "demo-secret", "demo-user", "ibkr-secret", "query-secret"):
            self.assertNotIn(secret, output)

    def test_invalid_environment_gateway_and_expiration(self):
        with self.assertRaises(BrokerConfigurationError):
            load_etoro_config(env_map={"ETORO_ENVIRONMENT": "unexpected"})
        with self.assertRaises(BrokerConfigurationError):
            load_ibkr_config(env_map={"IBKR_GATEWAY_URL": "https://localhost.evil.test/v1/api"})
        with self.assertRaises(BrokerConfigurationError):
            load_ibkr_config(env_map={"IBKR_GATEWAY_URL": "https://localhost:0/v1/api"})
        self.assertFalse(load_ibkr_config(env_map={"IBKR_GATEWAY_ENABLED": "false"})["ibkr_gateway"].configured)
        self.assertTrue(load_ibkr_config(env_map={"IBKR_GATEWAY_ENABLED": "TRUE"})["ibkr_gateway"].configured)
        now = datetime(2026, 12, 23, tzinfo=UTC)
        for expiry, created, expected in [("2026-12-22", None, "expired"), ("2026-12-23", None, "expiring_soon"), ("2026-12-23garbage", None, "invalid"), (None, "2027-01-01", "invalid")]:
            self.assertEqual(_expiration_diagnostic(expiry, created, label="key", now=now).status, expected)

    def test_private_storage_modes_atomic_and_scopes(self):
        root = self.root / "private"
        original_replace = os.replace
        observed = []

        def replace(src, dst, *, src_dir_fd, dst_dir_fd):
            observed.append(stat.S_IMODE(os.stat(src, dir_fd=src_dir_fd, follow_symlinks=False).st_mode))
            return original_replace(src, dst, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd)

        with patch("os.replace", side_effect=replace):
            store = PrivateBrokerStore(root)
            store.write_state("check", {"status": "success", "account": "acct-123", "token": "secret"}, profile="work", environment="demo")
        path = store.state_path("check", profile="work", environment="demo")
        self.assertEqual(observed, [0o600])
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode), 0o700)
        self.assertEqual(store.read_state("check", profile="work", environment="demo")["status"], "success")
        self.assertEqual(store.read_state("check", profile="work", environment="real"), {})
        self.assertEqual(store.read_state("check", profile="default", environment="demo"), {})
        self.assertNotIn("acct-123", path.read_text(encoding="utf-8"))
        self.assertNotIn("secret", path.read_text(encoding="utf-8"))
        with self.assertRaises(ValueError):
            store.state_path("../x")

    def test_git_and_insecure_existing_roots_rejected(self):
        repo = self.root / "repo"
        repo.mkdir()
        (repo / ".git").mkdir()
        with self.assertRaises(ValueError):
            PrivateBrokerStore(repo / "private")
        insecure = self.root / "insecure"
        insecure.mkdir(mode=0o755)
        insecure.chmod(0o755)
        with self.assertRaises(PermissionError):
            PrivateBrokerStore(insecure)
        shared = self.root / "shared"
        shared.mkdir(mode=0o777)
        shared.chmod(0o777)
        with self.assertRaises(PermissionError):
            PrivateBrokerStore(shared / "private")

    def test_read_only_store_does_not_create_directories(self):
        root = self.root / "not-created"
        store = PrivateBrokerStore(root, read_only=True)
        self.assertEqual(store.read_state("check"), {})
        self.assertFalse(root.exists())
        with self.assertRaises(PermissionError):
            store.write_state("check", {})
        self.assertFalse(root.exists())

    def test_existing_symlinked_profile_is_rejected(self):
        store = PrivateBrokerStore(self.root / "private")
        outside = self.root / "outside"
        outside.mkdir(mode=0o700)
        (store.state_root / "work").symlink_to(outside, target_is_directory=True)
        with self.assertRaises(PermissionError):
            store.write_state("check", {"count": 1}, profile="work")

    def test_diagnostics_drop_unrecognized_keys_and_identifiers(self):
        store = PrivateBrokerStore(self.root / "private")
        payload = {"status": "success", "q": 123456, "123456": 1, "data": {"account": 123456}, "verified_at": "2026-12-23T12:00:00+00:00"}
        clean = store.write_state("last_verification_ibkr", payload)
        self.assertEqual(clean["status"], "success")
        self.assertNotIn("123456", repr(clean))
        self.assertNotIn("123456", repr(store.read_state("last_verification_ibkr")))
        self.assertNotIn("123456", json.dumps(configuration_status(env_map={}, store=store)))
        self.assertEqual(configuration_status(env_map={}, store=store)["last_verification"]["ibkr"]["status"], "success")

    def test_checkpoint_round_trip_and_isolation(self):
        store = PrivateBrokerStore(self.root / "private")
        checkpoint = {"cursor": "synthetic-cursor-42"}
        store.write_checkpoint("ibkr", "real", "work", "test-account", checkpoint)
        self.assertEqual(store.read_checkpoint("ibkr", "real", "work", "test-account"), checkpoint)
        self.assertEqual(store.read_checkpoint("ibkr", "demo", "work", "test-account"), {})
        self.assertEqual(store.read_checkpoint("ibkr", "real", "default", "test-account"), {})

    def test_replaced_root_never_redirects_report_into_git(self):
        root = self.root / "private"
        store = PrivateBrokerStore(root)
        repo = self.root / "repo"
        repo.mkdir()
        (repo / ".git").mkdir()
        (repo / "reports").mkdir(mode=0o700)
        root.rename(self.root / "old-private")
        root.symlink_to(repo, target_is_directory=True)
        with self.assertRaises(PermissionError):
            store.write_private_report("report", "synthetic-private-data")
        self.assertFalse((repo / "reports" / "report.json").exists())

    def test_root_swap_between_temp_open_and_write_fails_closed(self):
        root = self.root / "private"
        store = PrivateBrokerStore(root)
        repo = self.root / "repo"
        repo.mkdir()
        (repo / ".git").mkdir()
        (repo / "reports").mkdir(mode=0o700)
        original_open = os.open
        swapped = []

        def open_and_swap(path, flags, mode=0o777, *, dir_fd=None):
            fd = original_open(path, flags, mode, dir_fd=dir_fd)
            if isinstance(path, str) and path.startswith(".broker-"):
                root.rename(self.root / "old-private")
                root.symlink_to(repo, target_is_directory=True)
                swapped.append(True)
            return fd

        with patch("os.open", side_effect=open_and_swap), self.assertRaises(PermissionError):
            store.write_private_report("report", "synthetic-private-data")
        self.assertEqual(swapped, [True])
        self.assertFalse((repo / "reports" / "report.json").exists())
        self.assertEqual(list((self.root / "old-private" / "reports").iterdir()), [])

    def test_subdirectory_swap_before_write_fails_closed(self):
        root = self.root / "private"
        store = PrivateBrokerStore(root)
        repo = self.root / "repo"
        repo.mkdir()
        (repo / ".git").mkdir()
        original_open = os.open

        def open_and_swap(path, flags, mode=0o777, *, dir_fd=None):
            fd = original_open(path, flags, mode, dir_fd=dir_fd)
            if isinstance(path, str) and path.startswith(".broker-"):
                (root / "reports").rename(repo / "reports")
                (root / "reports").symlink_to(repo / "reports", target_is_directory=True)
            return fd

        with patch("os.open", side_effect=open_and_swap), self.assertRaises(PermissionError):
            store.write_private_report("report", "synthetic-private-data")
        self.assertEqual(list((repo / "reports").iterdir()), [])

    def test_private_paths_never_contain_account_ref(self):
        store = PrivateBrokerStore(self.root / "private")
        meta = store.save_raw_evidence(broker="ibkr", environment="real", profile="default", account_ref="acct-123", name="report", content="synthetic")
        self.assertNotIn("acct-123", meta["relative_path"])
        self.assertNotIn("acct-123", str(store.checkpoint_path("ibkr", "real", "default", "acct-123")))
        self.assertEqual((store.root / meta["relative_path"]).read_text(encoding="utf-8"), "synthetic")
