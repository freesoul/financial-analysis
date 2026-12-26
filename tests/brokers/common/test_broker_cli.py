"""Offline broker status/setup CLI contract."""

import argparse
import json
import unittest
from unittest.mock import MagicMock, patch

from invest import cli
from invest.brokers.cli import handle_brokers, render_setup_text


class BrokerCliTests(unittest.TestCase):
    """Broker CLI uses only explicit test credentials and makes no requests."""

    def test_login_command_reports_safe_state_without_secrets(self):
        args = argparse.Namespace(brokers_command="login", broker="ibkr", profile="default", wait=0, output_format="json", output=None)
        state = {"authenticated": True, "established": True, "account_count": 1, "cached_for_utc_date": "2026-12-23", "reauthentication": "daily"}
        store = MagicMock()
        with (
            patch("invest.brokers.cli.gateway_listening", return_value=True),
            patch("invest.brokers.cli.open_browser", return_value={"opened": True, "reused": False, "message": "x"}),
            patch("invest.brokers.cli.prepare_session", return_value=dict(state)),
        ):
            output = handle_brokers(args, env_map={"IBKR_FLEX_TOKEN": "SYNTHETIC-secret", "IBKR_GATEWAY_ENABLED": "true"}, store=store)
        payload = json.loads(output)
        self.assertTrue(payload["authenticated"])
        self.assertNotIn("SYNTHETIC-secret", output)
        self.assertNotIn("accountId", output)

    def test_setup_explains_offline_scope(self):
        for broker in ("ibkr", "etoro"):
            text = render_setup_text(broker)
            self.assertIn("offline", text)
            self.assertIn("docs/milestones/m7.1.2_broker_integration.md", text)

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

    def test_status_uses_read_only_store(self):
        args = argparse.Namespace(brokers_command="status", output=None)
        with patch.object(cli, "PrivateBrokerStore") as store, patch.object(cli, "handle_brokers", return_value="status"), patch.object(cli, "_write_output"):
            cli._handle_brokers(args)  # pylint: disable=protected-access
        store.assert_called_once_with(read_only=True)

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
