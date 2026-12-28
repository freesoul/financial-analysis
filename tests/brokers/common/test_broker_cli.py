"""Offline broker status/setup CLI contract."""

import argparse
import json
import unittest
from unittest.mock import MagicMock, patch

from invest.brokers.cli import handle_brokers


class BrokerCliTests(unittest.TestCase):
    """Broker CLI uses only explicit test credentials and makes no requests."""

    def test_login_command_reports_safe_state_without_secrets(self):
        args = argparse.Namespace(brokers_command="login", broker="ibkr", profile="default", wait=0, output_format="json", output=None)
        state = {"authenticated": True, "established": True, "account_count": 1, "cached_for_utc_date": "2026-12-23", "reauthentication": "daily"}
        store = MagicMock()
        with patch("invest.brokers.cli.prepare_session", return_value=dict(state)):
            output = handle_brokers(args, env_map={"IBKR_FLEX_TOKEN": "SYNTHETIC-secret", "IBKR_GATEWAY_ENABLED": "true"}, store=store)
        payload = json.loads(output)
        self.assertTrue(payload["authenticated"])
        self.assertNotIn("SYNTHETIC-secret", output)
        self.assertNotIn("accountId", output)

    def test_gateway_starts_configured_clientportal_and_opens_browser(self):
        import tempfile
        from pathlib import Path

        args = argparse.Namespace(brokers_command="gateway", profile="default", output_format="json", output=None)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "clientportal.gw"
            root.mkdir()
            (root / "bin").mkdir()
            (root / "root").mkdir()
            script = root / "bin" / "run.sh"
            script.write_text("#!/bin/sh\n", encoding="utf-8")
            script.chmod(0o700)
            (root / "root" / "conf.yaml").write_text("", encoding="utf-8")
            with (
                patch("invest.brokers.ibkr_gateway_launcher.gateway_listening", side_effect=[False, True]),
                patch("invest.brokers.ibkr_gateway_launcher.ensure_gateway_installed", return_value=(root, str(root / "ca.crt"))),
                patch("invest.brokers.ibkr_gateway_launcher.subprocess.Popen") as popen,
                patch("invest.brokers.cli.open_browser", return_value={"opened": True, "reused": False, "message": "x"}),
            ):
                output = handle_brokers(args, env_map={"IBKR_GATEWAY_ENABLED": "true", "IBKR_GATEWAY_DIR": str(root)}, store=MagicMock())
        payload = json.loads(output)
        self.assertTrue(payload["gateway_started"])
        self.assertTrue(payload["browser_opened"])
        self.assertEqual(popen.call_args.args[0], [str(script), "root/conf.yaml"])
        self.assertEqual(popen.call_args.kwargs["cwd"], root)
        self.assertTrue(popen.call_args.kwargs["start_new_session"])

    def test_gateway_auto_installs_and_starts_without_configured_dir(self):
        import tempfile
        from pathlib import Path

        args = argparse.Namespace(brokers_command="gateway", profile="default", output_format="json", output=None)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "clientportal.gw"
            (root / "bin").mkdir(parents=True)
            (root / "root").mkdir()
            script = root / "bin" / "run.sh"
            script.write_text("#!/bin/sh\n", encoding="utf-8")
            script.chmod(0o700)
            (root / "root" / "conf.yaml").write_text("", encoding="utf-8")
            with (
                patch("invest.brokers.ibkr_gateway_launcher.gateway_listening", side_effect=[False, True]),
                patch("invest.brokers.ibkr_gateway_launcher.ensure_gateway_installed", return_value=(root, str(root / "ca.crt"))) as installer,
                patch("invest.brokers.ibkr_gateway_launcher.subprocess.Popen") as popen,
                patch("invest.brokers.cli.open_browser", return_value={"opened": True, "reused": False, "message": "x"}),
            ):
                output = handle_brokers(args, env_map={"IBKR_GATEWAY_ENABLED": "true"}, store=MagicMock())
        self.assertTrue(json.loads(output)["gateway_started"])
        installer.assert_called_once()
        self.assertEqual(popen.call_args.kwargs["cwd"], root)

    def test_gateway_setup_failure_reports_actionable_error(self):
        from invest.brokers.errors import BrokerConfigurationError
        from invest.brokers.ibkr_gateway_setup import GatewaySetupError

        args = argparse.Namespace(brokers_command="gateway", profile="default", output_format="json", output=None)
        with (
            patch("invest.brokers.ibkr_gateway_launcher.gateway_listening", return_value=False),
            patch("invest.brokers.ibkr_gateway_launcher.ensure_gateway_installed", side_effect=GatewaySetupError("Java with keytool is required")),
        ):
            with self.assertRaises(BrokerConfigurationError) as caught:
                handle_brokers(args, env_map={"IBKR_GATEWAY_ENABLED": "true"}, store=MagicMock())
        self.assertIn("Java", str(caught.exception))

    def test_status_never_shows_secret_values(self):
        args = argparse.Namespace(brokers_command="status", profile="default", output_format="json")
        environment = {
            "IBKR_FLEX_TOKEN": "SYNTHETIC-token-unsafe-to-display",
            "IBKR_FLEX_ACTIVITY_QUERY_ID": "SYNTHETIC-query-id",
            "ETORO_API_KEY": "SYNTHETIC-api-key-unsafe-to-display",
            "ETORO_USER_KEY": "SYNTHETIC-user-key-unsafe-to-display",
        }
        output = handle_brokers(args, env_map=environment)
        json.loads(output)
        for secret in environment.values():
            self.assertNotIn(secret, output)

    def test_prepare_session_reuses_today_and_gates_other_days(self):
        from datetime import UTC, datetime

        from invest.brokers.ibkr_gateway_launcher import prepare_session

        store = MagicMock()
        config = {"gateway_url": "https://localhost:5000/v1/api"}
        with (
            patch("invest.brokers.ibkr_gateway_launcher.gateway_listening", return_value=True),
            patch("invest.brokers.ibkr_gateway_launcher.verify_session", return_value={"authenticated": True, "account_count": 1}) as verify,
            patch("invest.brokers.ibkr_gateway_launcher.open_browser", return_value={"opened": True, "reused": False, "message": "x"}) as browser,
        ):
            state = prepare_session(config, store)
        self.assertTrue(state["authenticated"])
        self.assertFalse(state["gateway_started"])
        browser.assert_not_called()
        verify.assert_called_once()

        from invest.brokers.ibkr_gateway_launcher import GatewayLauncherError

        with (
            patch("invest.brokers.ibkr_gateway_launcher.gateway_listening", return_value=True),
            patch("invest.brokers.ibkr_gateway_launcher.verify_session", side_effect=[GatewayLauncherError("expired"), {"authenticated": True, "account_count": 1}]),
            patch("invest.brokers.ibkr_gateway_launcher.open_browser", return_value={"opened": True, "reused": False, "message": "x"}) as browser,
        ):
            state = prepare_session(config, store, wait_seconds=0)
        browser.assert_called_once()
        self.assertTrue(state["authenticated"])
        self.assertEqual(state["cached_for_utc_date"], datetime.now(UTC).date().isoformat())

    def test_prepare_session_starts_gateway_in_background_when_not_listening(self):
        import tempfile
        from pathlib import Path

        from invest.brokers.ibkr_gateway_launcher import prepare_session

        store = MagicMock()
        config = {"gateway_url": "https://localhost:5000/v1/api"}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "clientportal.gw"
            (root / "bin").mkdir(parents=True)
            (root / "root").mkdir()
            script = root / "bin" / "run.sh"
            script.write_text("#!/bin/sh\n", encoding="utf-8")
            script.chmod(0o700)
            (root / "root" / "conf.yaml").write_text('sslPwd: "mywebapi"\n', encoding="utf-8")
            with (
                patch("invest.brokers.ibkr_gateway_launcher.gateway_listening", side_effect=[False, True]),
                patch("invest.brokers.ibkr_gateway_launcher.ensure_gateway_installed", return_value=(root, str(root / "ca.crt"))),
                patch("invest.brokers.ibkr_gateway_launcher.subprocess.Popen") as popen,
                patch("invest.brokers.ibkr_gateway_launcher.verify_session", return_value={"authenticated": True, "established": True, "account_count": 1}),
                patch("invest.brokers.ibkr_gateway_launcher.open_browser") as browser,
            ):
                state = prepare_session(config, store)
        self.assertTrue(state["authenticated"])
        self.assertTrue(state["gateway_started"])
        self.assertEqual(config["gateway_ca_bundle"], str(root / "ca.crt"))
        self.assertTrue(popen.call_args.kwargs["start_new_session"])
        browser.assert_not_called()

    def test_prepare_session_closes_login_browser_after_verification(self):
        from invest.brokers.ibkr_gateway_launcher import GatewayLauncherError, prepare_session

        store = MagicMock()
        config = {"gateway_url": "https://localhost:5000/v1/api"}
        with (
            patch("invest.brokers.ibkr_gateway_launcher.gateway_listening", return_value=True),
            patch("invest.brokers.ibkr_gateway_launcher.verify_session", side_effect=[GatewayLauncherError("expired"), {"authenticated": True, "established": True, "account_count": 1}]) as verify,
            patch("invest.brokers.ibkr_gateway_launcher.open_browser", return_value={"opened": True, "reused": False, "pid": 4321, "message": "x"}),
            patch("invest.brokers.ibkr_gateway_launcher.close_browser") as closer,
        ):
            state = prepare_session(config, store, wait_seconds=0)
        self.assertTrue(state["authenticated"])
        self.assertEqual(state["status"], "success")
        self.assertIn("IBKR login successful", state["message"])
        self.assertTrue(state["browser_opened"])
        self.assertEqual(verify.call_args.kwargs["browser_pid"], 4321)
        closer.assert_called_once_with(4321)

    def test_verify_session_stops_after_login_window_closes_without_session(self):
        from invest.brokers.ibkr_gateway_launcher import GatewayLauncherError, verify_session

        class Clock:
            def __init__(self):
                self.value = 100.0
                self.sleeps = []

            def now(self):
                return self.value

            def sleep(self, seconds):
                self.sleeps.append(seconds)
                self.value += seconds

        clock = Clock()
        client = MagicMock()
        client.session_state.return_value = {"session": True, "authenticated": False, "established": False, "account_count": 0}
        with (
            patch("invest.brokers.ibkr_gateway_launcher.IbkrGatewayClient", return_value=client),
            patch("invest.brokers.ibkr_gateway_launcher.browser_running", return_value=False),
            patch("invest.brokers.ibkr_gateway_launcher.time.monotonic", side_effect=clock.now),
            patch("invest.brokers.ibkr_gateway_launcher.time.sleep", side_effect=clock.sleep),
        ):
            with self.assertRaises(GatewayLauncherError) as caught:
                verify_session(MagicMock(), {"gateway_url": "https://localhost:5000/v1/api"}, wait_seconds=600, browser_pid=4321)
        self.assertIn("Login window was closed", str(caught.exception))
        self.assertEqual(clock.value, 115.0)
        self.assertEqual(clock.sleeps, [6.0, 6.0, 3.0])

    def test_verify_session_accepts_success_after_login_window_closes(self):
        from invest.brokers.ibkr_gateway_launcher import verify_session

        class Clock:
            def __init__(self):
                self.value = 100.0

            def now(self):
                return self.value

            def sleep(self, seconds):
                self.value += seconds

        clock = Clock()
        store = MagicMock()
        client = MagicMock()
        client.session_state.side_effect = [
            {"session": True, "authenticated": False, "established": False, "account_count": 0},
            {"session": True, "authenticated": True, "established": True, "account_count": 1},
        ]
        with (
            patch("invest.brokers.ibkr_gateway_launcher.IbkrGatewayClient", return_value=client),
            patch("invest.brokers.ibkr_gateway_launcher.browser_running", return_value=False),
            patch("invest.brokers.ibkr_gateway_launcher.time.monotonic", side_effect=clock.now),
            patch("invest.brokers.ibkr_gateway_launcher.time.sleep", side_effect=clock.sleep),
        ):
            state = verify_session(store, {"gateway_url": "https://localhost:5000/v1/api"}, wait_seconds=600, browser_pid=4321)
        self.assertTrue(state["authenticated"])
        self.assertTrue(state["established"])
        self.assertEqual(state["account_count"], 1)
        self.assertEqual(clock.value, 106.0)
        store.write_state.assert_called_once()

    def test_prepare_session_closes_login_browser_after_timeout(self):
        from invest.brokers.ibkr_gateway_launcher import GatewayLauncherError, prepare_session

        store = MagicMock()
        config = {"gateway_url": "https://localhost:5000/v1/api"}
        with (
            patch("invest.brokers.ibkr_gateway_launcher.gateway_listening", return_value=True),
            patch("invest.brokers.ibkr_gateway_launcher.verify_session", side_effect=GatewayLauncherError("not complete")),
            patch("invest.brokers.ibkr_gateway_launcher.open_browser", return_value={"opened": True, "reused": False, "pid": 4321, "message": "x"}),
            patch("invest.brokers.ibkr_gateway_launcher.close_browser") as closer,
        ):
            with self.assertRaises(GatewayLauncherError):
                prepare_session(config, store, wait_seconds=0)
        closer.assert_called_once_with(4321)
