"""7.2A regression tests: instrument currency model and the OM3G case.

OM3G (iShares $ Ultrashort Bond UCITS ETF USD (Acc), IE00BGCSB447) trades in EUR,
has a USD share class, holds USD ultra-short credit and is unhedged. The tests
lock down the five distinct currency/classification dimensions and, critically,
that its EUR price returns already embed USD/EUR FX so downstream FX attribution
must not count that move a second time.
"""

import unittest

from invest.portfolio.currency_model import (
    asset_risk_class_from,
    currency_exposure_bridge,
    resolve_instrument_currency,
)

OM3G = {"isin": "IE00BGCSB447", "symbol": "OM3G", "name": "OM3G"}


class Om3gCurrencyRegressionTests(unittest.TestCase):
    def test_om3g_five_currency_dimensions(self):
        model = resolve_instrument_currency({"currency": "EUR"}, OM3G, {})
        self.assertEqual(model["trading_currency"], "EUR")  # Munich/Gettex listing
        self.assertEqual(model["share_class_currency"], "USD")  # USD (Acc) share class
        self.assertEqual(model["economic_exposure_currency"], "USD")  # USD ultra-short credit
        self.assertFalse(model["fx_hedged"])  # unhedged
        self.assertEqual(model["hedge_ratio"], 0.0)
        self.assertEqual(model["asset_risk_class"], "corporate_bond")
        self.assertFalse(model["price_currency_equals_economic"])

    def test_om3g_double_counting_guard_flags_embedded_fx(self):
        model = resolve_instrument_currency({"currency": "EUR"}, OM3G, {})
        self.assertTrue(model["price_embeds_economic_fx_move"])
        self.assertTrue(model["double_counting_guard"]["economic_fx_already_in_price"])

    def test_hedged_variant_suppresses_embedded_fx(self):
        # A EUR-hedged USD credit fund: price is EUR, exposure USD but hedged, so the FX move
        # is isolated from the price and must NOT be treated as already embedded.
        hedged = {"currency": "EUR", "isin": "IE000HEDGED01", "symbol": "CEMF", "name": "iShares $ Treasury Bond EUR Hedged UCITS ETF"}
        model = resolve_instrument_currency(hedged, {"isin": "IE000HEDGED01", "symbol": "CEMF", "name": hedged["name"]}, {})
        self.assertTrue(model["fx_hedged"])
        self.assertEqual(model["hedge_ratio"], 1.0)
        self.assertFalse(model["price_embeds_economic_fx_move"])
        self.assertFalse(model["double_counting_guard"]["economic_fx_already_in_price"])

    def test_plain_equity_all_currencies_equal(self):
        model = resolve_instrument_currency({"currency": "USD"}, {"symbol": "NVDA", "name": "NVIDIA", "currency": "USD"}, {"asset_class": "equity", "sector": "Technology"})
        self.assertEqual(model["trading_currency"], "USD")
        self.assertEqual(model["share_class_currency"], "USD")
        self.assertEqual(model["economic_exposure_currency"], "USD")
        self.assertTrue(model["price_currency_equals_economic"])
        self.assertFalse(model["price_embeds_economic_fx_move"])
        self.assertEqual(model["asset_risk_class"], "equity")

    def test_fixed_income_classification_regression(self):
        self.assertEqual(asset_risk_class_from({"asset_class": "government_bond"}), "government_bond")
        self.assertEqual(asset_risk_class_from({"asset_class": "corporate_bond"}), "corporate_bond")
        self.assertEqual(asset_risk_class_from({}, "iShares $ Treasury Bond 0-1yr UCITS ETF"), "government_bond")
        self.assertEqual(asset_risk_class_from({}, "iShares $ Ultrashort Bond UCITS ETF"), "corporate_bond")
        self.assertEqual(asset_risk_class_from({"asset_class": "overnight_rate_etf"}), "cash")
        self.assertEqual(asset_risk_class_from({"asset_class": "listed_precious_metal"}), "listed_precious_metal")

    def test_currency_exposure_bridge_separates_trading_and_economic(self):
        portfolio = {
            "base_currency": "EUR",
            "instruments": {
                "om3g": {"instrument_id": "om3g", "isin": "IE00BGCSB447", "symbol": "OM3G", "name": "OM3G", "classification": {}},
                "nvda": {"instrument_id": "nvda", "symbol": "NVDA", "name": "NVIDIA", "currency": "USD", "classification": {"asset_class": "equity", "sector": "Technology"}},
            },
        }
        positions = [
            {"instrument_id": "om3g", "symbol": "OM3G", "currency": "EUR", "market_value_base": 1000.0},
            {"instrument_id": "nvda", "symbol": "NVDA", "currency": "USD", "market_value_base": 3000.0},
        ]
        bridge = currency_exposure_bridge(positions, portfolio)
        # Trading-currency exposure: EUR 1000 + USD 3000 of 4000.
        self.assertAlmostEqual(bridge["trading_currency_exposure"]["EUR"], 0.25)
        self.assertAlmostEqual(bridge["trading_currency_exposure"]["USD"], 0.75)
        # Economic exposure: OM3G underlying is USD, so USD economic exposure is higher than USD trading.
        self.assertAlmostEqual(bridge["economic_currency_exposure"]["USD"], 1.0)
        # OM3G's EUR price embeds USD FX (unhedged) -> embedded-FX value equals its 1000.
        self.assertAlmostEqual(bridge["embedded_fx_in_price_value_base"], 1000.0)
        self.assertAlmostEqual(bridge["embedded_fx_in_price_fraction"], 0.25)


if __name__ == "__main__":
    unittest.main()
