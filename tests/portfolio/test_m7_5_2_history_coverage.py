"""Milestone 7.5.2 WP3 — historical market data coverage propagation tests."""

from __future__ import annotations

import unittest

from invest.portfolio.decision_engine import _market_history_by_issuer
from invest.portfolio.security_assessment import _historical_market_data_component

DATES = [f"2024-{m:02d}-28" for m in range(1, 13)] + [f"2025-{m:02d}-28" for m in range(1, 13)] + [f"2026-{m:02d}-28" for m in range(1, 7)]


def _prices():
    return [{"date": d, "close": 100.0 + idx, "currency": "EUR", "adjusted": True} for idx, d in enumerate(DATES)]


def _market_data():
    return {
        "benchmark": {"series": [{"date": d, "close": 100.0 + idx} for idx, d in enumerate(DATES)]},
        "prices": {"ABC": _prices()},
        "fx": {},
    }


def _computed(currency="EUR"):
    return {
        "base_currency": "EUR",
        "totals": {"total_net_assets": 1000.0},
        "cash_positions": [],
        "positions": [
            {
                "listing_id": "ibkr_1_xetr_eur",
                "instrument_id": "ibkr_conid_1",
                "issuer_id": None,
                "symbol": "ABC",
                "name": "ABC",
                "currency": currency,
                "market_value_base": 1000.0,
                "market_value_local": 1000.0,
                "quantity": 1.0,
            }
        ],
    }


class HistoricalCoveragePropagationTests(unittest.TestCase):
    def test_matched_price_history_by_issuer_and_assessment_component_available(self):
        issuer_map = {"ibkr_1_xetr_eur": "ABC"}
        history = _market_history_by_issuer(_computed(), _market_data(), "2026-12-25", issuer_map=issuer_map)
        self.assertIn("ABC", history)
        listing = history["ABC"]["listings"][0]
        self.assertTrue(listing["price_data_present"])
        self.assertTrue(listing["listing_currency_matched"])
        self.assertTrue(listing["sufficient_observations"])
        self.assertTrue(listing["sufficient_duration"])
        self.assertTrue(listing["eligible_for_volatility"])
        self.assertTrue(listing["eligible_for_covariance"])
        self.assertTrue(listing["eligible_for_historical_performance_reconstruction"])
        component = _historical_market_data_component(history["ABC"])
        self.assertEqual(component["state"], "available")
        self.assertTrue(component["eligible_for_covariance"])
        self.assertFalse(component["actual_historical_investor_performance_available"])
        self.assertEqual(component["historical_performance_basis"], "reconstructed_current_holdings_history")
        self.assertIn("reconstructed current holdings", component["note"])

    def test_missing_fx_marks_currency_not_matched_and_blocks_covariance(self):
        issuer_map = {"ibkr_1_xetr_eur": "ABC"}
        history = _market_history_by_issuer(_computed(currency="USD"), _market_data(), "2026-12-25", issuer_map=issuer_map)
        listing = history["ABC"]["listings"][0]
        self.assertTrue(listing["price_data_present"])
        self.assertFalse(listing["listing_currency_matched"])
        self.assertFalse(listing["eligible_for_covariance"])
        self.assertFalse(listing["eligible_for_historical_performance_reconstruction"])
        component = _historical_market_data_component(history["ABC"])
        self.assertEqual(component["state"], "partial")
        self.assertFalse(component["eligible_for_covariance"])

    def test_short_history_is_partial_not_available(self):
        issuer_map = {"ibkr_1_xetr_eur": "ABC"}
        md = _market_data()
        md["prices"]["ABC"] = _prices()[:4]
        history = _market_history_by_issuer(_computed(), md, "2026-12-25", issuer_map=issuer_map)
        listing = history["ABC"]["listings"][0]
        self.assertTrue(listing["price_data_present"])
        self.assertFalse(listing["sufficient_observations"])
        self.assertFalse(listing["eligible_for_covariance"])
        component = _historical_market_data_component(history["ABC"])
        self.assertEqual(component["state"], "partial")
        self.assertIn("insufficient", component["reason"])

    def test_missing_component_is_unavailable_not_unknown_or_available(self):
        component = _historical_market_data_component(None)
        self.assertEqual(component["state"], "unavailable")
        self.assertFalse(component["price_data_present"])
        self.assertFalse(component["eligible_for_covariance"])


if __name__ == "__main__":
    unittest.main()
