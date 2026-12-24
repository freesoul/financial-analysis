"""Offline FX acquisition tests (synthetic ECB CSV only)."""

import unittest
from datetime import date

from invest.brokers.fx_acquire import (
    acquire_rates,
    compute_rates,
    latest_on_or_before,
    parse_ecb_csv,
    required_currencies,
    to_portfolio_payload,
)

CSV_USD = """KEY,FREQ,CURRENCY,CURRENCY_DENOM,EXR_TYPE,EXR_SUFFIX,TIME_PERIOD,OBS_VALUE
EXR.D.USD.EUR.SP00.A,D,USD,EUR,SP00,A,2026-12-21,1.10
EXR.D.USD.EUR.SP00.A,D,USD,EUR,SP00,A,2026-12-22,1.20
"""
CSV_DKK = """KEY,FREQ,CURRENCY,CURRENCY_DENOM,EXR_TYPE,EXR_SUFFIX,TIME_PERIOD,OBS_VALUE
EXR.D.DKK.EUR.SP00.A,D,DKK,EUR,SP00,A,2026-12-22,7.5
"""


class FxAcquireTests(unittest.TestCase):
    def test_required_currencies(self):
        portfolio = {
            "base_currency": "EUR",
            "lots": [{"market_value_currency": "USD"}, {"currency": "DKK"}, {"currency": "EUR"}],
            "cash_positions": [{"currency": "GBP"}],
        }
        self.assertEqual(required_currencies(portfolio), ["DKK", "GBP", "USD"])

    def test_parse_and_inverse(self):
        usd = parse_ecb_csv(CSV_USD, "USD")
        dkk = parse_ecb_csv(CSV_DKK, "DKK")
        rates = compute_rates({"USD": usd, "DKK": dkk}, "EUR", date(2026, 12, 23))
        self.assertAlmostEqual(rates["USD"]["rate"], 1 / 1.20)
        self.assertAlmostEqual(rates["DKK"]["rate"], 1 / 7.5)
        self.assertEqual(rates["USD"]["method"], "inverse_ecb")

    def test_as_of_skips_future(self):
        usd = parse_ecb_csv(CSV_USD, "USD")
        self.assertEqual(latest_on_or_before(usd, date(2026, 12, 21))["per_eur"], 1.10)
        self.assertEqual(latest_on_or_before(usd, date(2026, 12, 20)), None)

    def test_triangulation_non_eur_base(self):
        usd = parse_ecb_csv(CSV_USD, "USD")
        dkk = parse_ecb_csv(CSV_DKK, "DKK")
        # Base USD: 1 DKK in USD = (EUR/DKK?) -> usd_per_dkk = (1/usd_per_eur)/(1/dkk_per_eur) = dkk_per_eur/usd_per_eur
        rates = compute_rates({"USD": usd, "DKK": dkk}, "USD", date(2026, 12, 23))
        self.assertAlmostEqual(rates["DKK"]["rate"], 1.20 / 7.5)
        self.assertEqual(rates["DKK"]["method"], "triangulated_via_eur")

    def test_stale_flag(self):
        old = [{"date": "2026-12-01", "per_eur": 1.0}]
        rates = compute_rates({"USD": old}, "EUR", date(2026, 12, 23))
        self.assertTrue(rates["USD"]["stale"])

    def test_acquire_via_fake_http_and_payload(self):
        def fake_get(url):
            return CSV_USD if "USD" in url else CSV_DKK

        portfolio = {"base_currency": "EUR", "lots": [{"market_value_currency": "USD"}, {"currency": "DKK"}]}
        rates = acquire_rates(portfolio, fake_get, date(2026, 12, 23))
        self.assertIn("USD", rates)
        self.assertIn("DKK", rates)
        payload = to_portfolio_payload(rates)
        self.assertTrue(all(row["source"] == "market_ecb" for row in payload))


if __name__ == "__main__":
    unittest.main()
