"""Offline broker status/setup CLI contract."""

import argparse
import json
import unittest
from unittest.mock import patch

from invest import cli
from invest.brokers.cli import handle_brokers, render_setup_text


class BrokerCliTests(unittest.TestCase):
    """Broker CLI uses only explicit test credentials and makes no requests."""

    def test_setup_explains_offline_scope(self):
        for broker in ("ibkr", "etoro"):
            text = render_setup_text(broker)
            self.assertIn("offline", text)
            self.assertIn("docs/07_2_broker_integration.md", text)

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
