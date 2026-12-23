"""Offline tests for the NAV reconciliation bridge (broker accounting vs market revaluation)."""

import unittest
from datetime import date

from invest.brokers.nav_bridge import build_nav_bridge, render_nav_bridge_text


def _position(lot_id, *, currency, price, value_base, source, price_date="2026-12-22", instrument_id=None):
    return {
        "lot_id": lot_id,
        "instrument_id": instrument_id or lot_id,
        "account_id": "acct",
        "symbol": lot_id.upper(),
        "currency": currency,
        "quantity": 1.0,
        "market_price": price,
        "market_value_base": value_base,
        "price_source": source,
        "price_date": price_date,
    }


def _computed(positions, nav, cash=100.0):
    return {"base_currency": "EUR", "totals": {"total_net_assets": nav, "total_cash": cash}, "positions": positions, "cash_positions": [{"cash_id": "c1", "currency": "EUR", "settled_base": cash}]}


class NavBridgeTests(unittest.TestCase):
    def test_bridge_explains_small_price_difference(self):
        broker = _computed([_position("a", currency="EUR", price=100.0, value_base=100.0, source="statement", price_date="2026-12-23")], 200.0)
        market_positions = [_position("a", currency="EUR", price=101.0, value_base=101.0, source="yahoo_chart")]
        market = _computed(market_positions, 201.0)
        bridge = build_nav_bridge(broker, market, {"coverage": {}}, as_of=date(2026, 12, 23))
        self.assertEqual(bridge["bridge"]["positions_revaluation"], 1.0)
        self.assertAlmostEqual(bridge["bridge"]["residual_unexplained"], 0.0, places=6)
        self.assertEqual(bridge["status"], "pass")
        self.assertEqual(bridge["by_mechanism"]["price_difference_valuation_timestamp"]["positions"], 1)

    def test_unresolved_material_holding_fails(self):
        broker = _computed([_position("a", currency="EUR", price=100.0, value_base=1000.0, source="statement")], 1100.0)
        market = _computed([_position("a", currency="EUR", price=100.0, value_base=1000.0, source="statement")], 1100.0)
        coverage = {"missing": [{"instrument_id": "a"}], "converted_cross_listing": [], "unit_certificates": {}}
        bridge = build_nav_bridge(broker, market, {"coverage": coverage}, as_of=date(2026, 12, 23))
        # A holding whose valuation rests entirely on a stale broker mark is measured by its
        # exposure value (not the zero market-vs-broker difference), so it must fail.
        self.assertEqual(bridge["status"], "fail")
        self.assertAlmostEqual(bridge["unresolved_exposure_base"], 1000.0)
        self.assertGreater(bridge["unresolved_nav_fraction"], 0.005)

    def test_immaterial_unresolved_holding_is_warning_not_fail(self):
        broker = _computed([_position("a", currency="EUR", price=10.0, value_base=10.0, source="statement")], 2000.0)
        market = _computed([_position("a", currency="EUR", price=10.0, value_base=10.0, source="statement")], 2000.0)
        coverage = {"missing": [{"instrument_id": "a"}], "converted_cross_listing": [], "unit_certificates": {}}
        bridge = build_nav_bridge(broker, market, {"coverage": coverage}, as_of=date(2026, 12, 23))
        self.assertEqual(bridge["status"], "warning")

    def test_large_nav_gap_with_balancing_attempt_fails(self):
        broker = _computed([_position("a", currency="EUR", price=100.0, value_base=100.0, source="statement")], 100.0)
        market = _computed([_position("a", currency="EUR", price=100.0, value_base=150.0, source="yahoo_chart")], 150.0)
        bridge = build_nav_bridge(broker, market, {"coverage": {}}, as_of=date(2026, 12, 23))
        # Residual is large and unexplained -> the bridge must fail, never hide it in a tolerance.
        self.assertEqual(bridge["status"], "fail")
        self.assertTrue(bridge["notes"])  # the unexplained gap is disclosed explicitly
        self.assertTrue(bridge["not_a_balancing_adjustment"])

    def test_currency_split_and_render(self):
        broker = _computed(
            [
                _position("e", currency="EUR", price=10.0, value_base=10.0, source="statement"),
                _position("u", currency="USD", price=10.0, value_base=9.0, source="statement"),
            ],
            119.0,
        )
        market = _computed(
            [
                _position("e", currency="EUR", price=10.0, value_base=10.0, source="yahoo_chart"),
                _position("u", currency="USD", price=10.0, value_base=9.1, source="yahoo_chart"),
            ],
            119.1,
        )
        bridge = build_nav_bridge(
            broker, market, {"coverage": {}, "fx_evidence": {"USD": {"primary_source": "yahoo_fx", "secondary_source": "eodhd_fx", "rel_diff": 0.0004}}}, as_of=date(2026, 12, 23)
        )
        rows = {row["currency"]: row for row in bridge["currency_reconciliation"]}
        self.assertAlmostEqual(rows["USD"]["difference_base"], 0.1, places=6)
        self.assertEqual(rows["USD"]["fx_primary_source"], "yahoo_fx")
        self.assertIn("NAV reconciliation bridge", render_nav_bridge_text(bridge))

    def test_stale_price_is_flagged(self):
        broker = _computed([_position("a", currency="EUR", price=100.0, value_base=100.0, source="statement")], 200.0)
        market = _computed([_position("a", currency="EUR", price=100.0, value_base=100.0, source="yahoo_chart", price_date="2026-01-01")], 200.0)
        bridge = build_nav_bridge(broker, market, {"coverage": {}}, as_of=date(2026, 12, 23))
        self.assertTrue(bridge["positions"][0]["stale_price"])
        self.assertEqual(bridge["status"], "warning")


if __name__ == "__main__":
    unittest.main()


class NavBridgeStatusTests(unittest.TestCase):
    def test_zero_market_nav_does_not_raise(self):
        # market NAV zero/absent must not raise on None-percent formatting and reports unknown.
        broker = _computed([_position("a", currency="EUR", price=100.0, value_base=100.0, source="statement")], 100.0)
        market = {"base_currency": "EUR", "totals": {"total_net_assets": 0.0, "total_cash": 0.0}, "positions": [], "cash_positions": []}
        bridge = build_nav_bridge(broker, market, {"coverage": {}}, as_of=date(2026, 12, 23))
        self.assertEqual(bridge["statuses"]["accounting_reconciliation"], "unknown")
        self.assertIsNone(bridge["difference_fraction_of_nav"])
        self.assertIn("zero/absent", " ".join(bridge["notes"]))

    def test_separate_statuses_present_and_overall_is_worst(self):
        broker = _computed([_position("a", currency="EUR", price=100.0, value_base=1000.0, source="statement")], 1000.0)
        market = _computed([_position("a", currency="EUR", price=100.0, value_base=1000.0, source="statement")], 1000.0)
        coverage = {"missing": [{"instrument_id": "a"}], "converted_cross_listing": [], "unit_certificates": {}}
        bridge = build_nav_bridge(broker, market, {"coverage": coverage}, as_of=date(2026, 12, 23))
        self.assertEqual(set(bridge["statuses"]), {"accounting_reconciliation", "independent_pricing_coverage", "unexplained_residual", "price_freshness", "liquidation_value_verification"})
        self.assertEqual(bridge["status"], "fail")  # unresolved exposure fails overall
        self.assertEqual(bridge["statuses"]["liquidation_value_verification"], "fail")
        self.assertEqual(bridge["downstream_hint"]["accounting_discrepancy"], 0.0)
        self.assertGreater(bridge["downstream_hint"]["unavailable_capital"], 0.0)


class AcknowledgedRestrictedTests(unittest.TestCase):
    def test_restricted_is_acknowledged_not_acquisition_failure(self):
        broker = _computed([_position("n", currency="USD", price=0.64, value_base=1.0, source="statement", instrument_id="etoro_novatek")], 1000.0)
        market = _computed([_position("n", currency="USD", price=0.64, value_base=1.0, source="statement", instrument_id="etoro_novatek")], 1000.0)
        coverage = {"missing": [{"instrument_id": "etoro_novatek"}], "converted_cross_listing": [], "unit_certificates": {}}
        bridge = build_nav_bridge(broker, market, {"coverage": coverage}, as_of=date(2026, 12, 23), restricted_instrument_ids={"etoro_novatek"})
        self.assertEqual(bridge["positions"][0]["mechanism"], "acknowledged_restricted")
        self.assertAlmostEqual(bridge["acknowledged_restricted_exposure_base"], 1.0)
        self.assertAlmostEqual(bridge["unresolved_exposure_base"], 0.0)
        # Acknowledged restricted exposure does not drive the pricing-coverage failure.
        self.assertEqual(bridge["statuses"]["independent_pricing_coverage"], "pass")
