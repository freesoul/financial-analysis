"""Offline eToro live connector and normalizer checks (synthetic payloads)."""

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from invest.brokers.cli import handle_brokers
from invest.brokers.config import load_etoro_config
from invest.brokers.errors import BrokerAuthenticationError, BrokerConfigurationError, BrokerReportIncompleteError
from invest.brokers.etoro_gateway import EToroClient
from invest.brokers.etoro_normalize import normalize_portfolio
from invest.brokers.etoro_parser import EToroPayloadError, parse_portfolio
from invest.brokers.instruments import resolve_instrument
from invest.brokers.storage import PrivateBrokerStore


def synthetic_payload():
    """Shape mirrors the documented clientPortfolio response."""
    return {
        "clientPortfolio": {
            "positions": [
                {
                    "positionID": 42,
                    "instrumentID": 1002,
                    "isBuy": True,
                    "units": 0.05,
                    "leverage": 1,
                    "amount": 100.0,
                    "initialAmountInDollars": 100.0,
                    "openRate": 2020.0,
                    "settlementTypeID": 1,
                    "openDateTime": "2024-08-01T07:44:26.103Z",
                }
            ],
            "mirrors": [],
            "orders": [],
            "credit": 280.35,
            "bonusCredit": 0,
        }
    }


ROOT = Path(__file__).resolve().parent


class _Store:
    """Minimal budget lease stub for connector tests."""

    def budget_lease(self, *args, **kwargs):
        class _Lease:
            def __enter__(self_inner):
                return self_inner

            def __exit__(self_inner, *exc):
                return False

        return _Lease()


class _Transport:
    def __init__(self, status, payload):
        self.status = status
        self.raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        self.calls = []

    def request(self, method, url, headers, body, connect_timeout, read_timeout):
        self.calls.append((method, url, headers))
        return self.status, {}, self.raw


def etoro_config(*, sync_enabled=True, environment="real"):
    return load_etoro_config(
        env_map={
            "ETORO_API_KEY": "api-key-value",
            "ETORO_USER_KEY": "user-key-value",
            "ETORO_ENVIRONMENT": environment,
            "ETORO_SYNC_ENABLED": "true" if sync_enabled else "false",
        }
    )


def _pnl_payload(positions):
    return {"clientPortfolio": {"credit": 2312.68, "bonusCredit": 0.0, "unrealizedPnL": 100.0, "positions": positions}}


class EToroParserTests(unittest.TestCase):
    """A portfolio response alone never certifies the account NAV."""

    def test_positions_keep_semantics_and_do_not_double_count_mirrors(self):
        position = {"positionID": 42, "instrumentID": 3, "units": 1.5, "isBuy": True, "leverage": 1, "settlementTypeID": 0, "amount": 100}
        payload = {"clientPortfolio": {"positions": [position], "mirrors": [{"mirrorID": 4, "availableAmount": 9, "positions": [position]}], "orders": [], "credit": 10}}
        parsed = parse_portfolio(payload)
        self.assertEqual(len(parsed.positions), 1)
        self.assertEqual(parsed.positions[0]["ownership"], "cfd")
        self.assertEqual(parsed.positions[0]["mirror_references"], [4])
        self.assertNotIn("market_value", parsed.positions[0])
        self.assertFalse(parsed.complete)
        self.assertNotIn("42", repr(parsed))

    def test_missing_sections_and_conflicting_duplicates_are_rejected(self):
        with self.assertRaises(EToroPayloadError):
            parse_portfolio({"clientPortfolio": {}})
        first = {"positionId": 1, "instrumentId": 2, "units": 1}
        second = {"positionId": 1, "instrumentId": 2, "units": 2}
        with self.assertRaises(EToroPayloadError):
            parse_portfolio({"clientPortfolio": {"positions": [first, second], "mirrors": [], "orders": []}})
        with self.assertRaises(EToroPayloadError):
            parse_portfolio({"clientPortfolio": {"positions": [{"positionID": {}, "instrumentID": False}], "mirrors": [], "orders": [42]}})

    def test_derivative_and_real_asset_remain_distinct(self):
        rows = [
            {"positionID": 1, "instrumentID": 8, "settlementTypeID": 0},
            {"positionID": 2, "instrumentID": 8, "settlementTypeID": 1},
        ]
        parsed = parse_portfolio({"clientPortfolio": {"positions": rows, "mirrors": [], "orders": []}})
        ids = [resolve_instrument("etoro", row)["instrument_id"] for row in parsed.positions]
        self.assertNotEqual(ids[0], ids[1])


class EToroNormalizeTests(unittest.TestCase):
    def test_pnl_enriches_market_value_and_broker_totals(self):
        payload = {
            "clientPortfolio": {
                "positions": [{"positionID": 42, "instrumentID": 1002, "isBuy": True, "units": 0.05, "leverage": 1, "amount": 100.0, "settlementTypeID": 1}],
                "mirrors": [],
                "orders": [],
                "credit": 2312.68,
                "bonusCredit": 0.0,
            }
        }
        pnl = _pnl_payload(
            [
                {"positionID": 42, "unrealizedPnL": {"pnL": 50.0, "exposureInAccountCurrency": 150.0, "closeRate": 3000.0, "closeConversionRate": 1.0}},
            ]
        )
        result = normalize_portfolio("etoro_real", payload, evidence=b"x", fetched_at="2026-12-23T10:00:00+00:00", imported_at="2026-12-23T10:00:00+00:00", pnl_payload=pnl, broker_equity=2462.68)
        lot = result["lots"][0]
        self.assertEqual(lot["market_value"], 150.0)
        self.assertEqual(lot["metadata"]["unrealized_pnl_usd"], 50.0)
        self.assertFalse(lot["metadata"]["market_value_unavailable"])
        totals = result["broker_totals"][0]
        self.assertEqual(totals["total_net_assets"], 2462.68)
        self.assertEqual(totals["source"], "etoro_balances_total")
        self.assertEqual(totals["positions_market_value"], 150.0)

    def test_closed_trades_become_transactions(self):
        payload = synthetic_payload()
        trades = [
            {
                "positionId": 99,
                "instrumentId": 1002,
                "netProfit": 12.5,
                "closeRate": 70.0,
                "closeTimestamp": "2026-12-14T08:00:00Z",
                "units": 0.1,
                "fees": 1.0,
                "openRate": 65.0,
                "leverage": 1,
                "isBuy": True,
            }
        ]
        result = normalize_portfolio("etoro_real", payload, evidence=b"z", fetched_at="2026-12-23T10:00:00+00:00", imported_at="2026-12-23T10:00:00+00:00", trade_history=trades)
        self.assertEqual(len(result["transactions"]), 1)
        tx = result["transactions"][0]
        self.assertEqual(tx["type"], "close")
        self.assertEqual(tx["account_id"], "etoro_real")
        self.assertEqual(tx["amount"], 12.5)
        self.assertEqual(tx["trade_date"], "2026-12-14")

    def test_positions_and_credit_without_fabricated_market_value(self):
        raw = json.dumps(synthetic_payload()).encode()
        result = normalize_portfolio("etoro_real", synthetic_payload(), evidence=raw, fetched_at="2026-12-23T10:00:00+00:00", imported_at="2026-12-23T10:00:00+00:00")
        self.assertEqual(result["broker"], "etoro")
        self.assertEqual(result["broker_totals"], [])
        self.assertEqual(len(result["lots"]), 1)
        lot = result["lots"][0]
        self.assertIsNone(lot["market_value"])
        self.assertEqual(lot["cost_basis"], 100.0)
        self.assertEqual(len(result["cash_positions"]), 1)
        self.assertEqual(result["cash_positions"][0]["settled_amount"], 280.35)
        self.assertTrue(result["valid_empty"] is False)

    def test_multiple_positions_on_one_instrument_are_separate_lots(self):
        payload = {
            "clientPortfolio": {
                "positions": [
                    {"positionID": 1, "instrumentID": 1002, "isBuy": True, "units": 0.05, "leverage": 1, "amount": 100.0, "settlementTypeID": 1},
                    {"positionID": 2, "instrumentID": 1002, "isBuy": True, "units": 0.02, "leverage": 1, "amount": 40.0, "settlementTypeID": 1},
                ],
                "mirrors": [],
                "orders": [],
                "credit": 10.0,
                "bonusCredit": 0.0,
            }
        }
        result = normalize_portfolio("etoro_real", payload, evidence=b"{}", fetched_at="2026-12-23T10:00:00+00:00", imported_at="2026-12-23T10:00:00+00:00")
        self.assertEqual(len(result["lots"]), 2)
        self.assertEqual(len(result["instruments"]), 1)
        self.assertEqual({lot["lot_id"] for lot in result["lots"]}, {result["lots"][0]["lot_id"], result["lots"][1]["lot_id"]})

    def test_invalid_account_fails(self):
        raw = b"{}"
        with self.assertRaises(BrokerReportIncompleteError):
            normalize_portfolio("bad id!", synthetic_payload(), evidence=raw, fetched_at="2026-12-23T10:00:00+00:00", imported_at="2026-12-23T10:00:00+00:00")


class EToroClientTests(unittest.TestCase):
    def test_disabled_opt_in_fails_closed(self):
        with self.assertRaises(BrokerConfigurationError):
            EToroClient(etoro_config(sync_enabled=False), store=_Store())
        # Missing credentials also fail closed.
        config = load_etoro_config(env_map={"ETORO_SYNC_ENABLED": "true"})
        with self.assertRaises(BrokerConfigurationError):
            EToroClient(config, store=_Store())

    def test_real_endpoint_headers_and_counts(self):
        transport = _Transport(200, synthetic_payload())
        client = EToroClient(etoro_config(), store=_Store(), transport=transport)
        result = client.test_connection()
        self.assertEqual(result["status"], "connected")
        self.assertEqual(result["position_count"], 1)
        self.assertNotIn("42", json.dumps(result))
        _method, url, headers = transport.calls[0]
        self.assertEqual(url, "https://public-api.etoro.com/api/v1/trading/info/portfolio")
        self.assertEqual(headers["x-api-key"], "api-key-value")
        self.assertIn("x-request-id", headers)
        # Demo environment selects the demo endpoint.
        demo_transport = _Transport(200, synthetic_payload())
        demo_config = load_etoro_config(env_map={"ETORO_DEMO_API_KEY": "k", "ETORO_DEMO_USER_KEY": "u", "ETORO_ENVIRONMENT": "demo", "ETORO_SYNC_ENABLED": "true"})
        EToroClient(demo_config, store=_Store(), transport=demo_transport).test_connection()
        self.assertEqual(demo_transport.calls[0][1], "https://public-api.etoro.com/api/v1/trading/info/demo/portfolio")

    def test_auth_rejection_is_not_leaked(self):
        transport = _Transport(401, {"error": "nope"})
        client = EToroClient(etoro_config(), store=_Store(), transport=transport)
        with self.assertRaises(BrokerAuthenticationError) as ctx:
            client.test_connection()
        self.assertNotIn("nope", str(ctx.exception))

    def test_fetch_builds_acquisition_and_evidence(self):
        transport = _Transport(200, synthetic_payload())
        client = EToroClient(etoro_config(), store=_Store(), transport=transport)
        acquisition = client.fetch()
        self.assertEqual(len(acquisition.batches), 1)
        self.assertEqual(len(acquisition.evidence), 1)
        batch = acquisition.batches[0]
        self.assertEqual(batch["source_sha256"], hashlib.sha256(acquisition.evidence[0][1]).hexdigest())
        self.assertEqual(batch["environment"], "real")


class EToroSyncCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()  # pylint: disable=consider-using-with
        self.addCleanup(self.tmp.cleanup)
        self.portfolio = Path(self.tmp.name) / "portfolio.json"
        self.store = PrivateBrokerStore(Path(self.tmp.name) / "private")

    def _args(self, **overrides):
        import argparse

        base = dict(brokers_command="sync", broker="etoro", profile="default", output_format="json", portfolio=str(self.portfolio), base_currency="EUR", dry_run=True)
        base.update(overrides)
        return argparse.Namespace(**base)

    def test_sync_then_idempotent(self):
        env = {"ETORO_API_KEY": "k", "ETORO_USER_KEY": "u", "ETORO_SYNC_ENABLED": "true"}
        with patch("invest.brokers.cli.EToroClient") as connector:
            connector.side_effect = lambda config, store: EToroClient(config, store=_Store(), transport=_Transport(200, synthetic_payload()))
            first = json.loads(handle_brokers(self._args(), env_map=env, store=self.store))
            self.assertEqual(first["accepted"], 1)
            self.assertFalse(self.portfolio.exists())
            committed = json.loads(handle_brokers(self._args(dry_run=False), env_map=env, store=self.store))
            self.assertEqual(committed["accepted"], 1)
            self.assertTrue(self.portfolio.exists())
            again = json.loads(handle_brokers(self._args(dry_run=False), env_map=env, store=self.store))
            self.assertEqual((again["accepted"], again["duplicates"]), (0, 1))
        self.assertNotIn("42", json.dumps(first))


if __name__ == "__main__":
    unittest.main()
