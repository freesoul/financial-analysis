"""International benchmark resolution and currency-consistent regressions."""

import math
import unittest

from invest.analysis.acquisition import _monthly_beta_from_series
from invest.analysis.benchmarks import resolve_benchmark, venue_symbol
from invest.brokers.market_data_acquire import yahoo_symbol


class BenchmarkTests(unittest.TestCase):
    def test_european_adr_exposure_overrides_us_listing(self):
        result = resolve_benchmark(listing_venue="NYSE", trading_currency="USD", return_currency="USD", economic_exposure={"Germany": 0.4, "France": 0.3, "US": 0.3})
        self.assertEqual(result["benchmark_symbol"], "^STOXX50E")
        self.assertIn("independently", result["rationale"])
        self.assertFalse(result["fallback"])

    def test_us_and_insufficient_evidence(self):
        result = resolve_benchmark(listing_venue="NYSE", trading_currency="USD", return_currency="USD", economic_exposure={"US": 1})
        self.assertEqual(result["benchmark_symbol"], "SPY")
        self.assertFalse(result["fallback"])
        result = resolve_benchmark(listing_venue=None, trading_currency=None, return_currency=None, economic_exposure=None)
        self.assertTrue(result["fallback"])
        self.assertEqual(result["benchmark_symbol"], "SPY")
        self.assertTrue(result["warnings"])

    def test_quality_rejects_candidate(self):
        result = resolve_benchmark(listing_venue="NYSE", trading_currency="USD", return_currency="USD", economic_exposure={"Japan": 1}, history_overlap={"^TPX": 0.1})
        self.assertTrue(result["fallback"])
        self.assertIn("history_overlap", result["warnings"][0])

    def test_fx_consistency(self):
        stock, local, fx, converted = {}, {}, {}, {}
        for i in range(40):
            date = f"{2000 + i // 12:04d}-{i % 12 + 1:02d}"
            local[date] = 100 * math.exp(0.01 * i + 0.08 * math.sin(i))
            fx[date] = math.exp(0.13 * math.sin(i * 0.61))
            converted[date] = local[date] * fx[date]
            stock[date] = converted[date] ** 1.4
        same = _monthly_beta_from_series(stock, converted)
        raw = _monthly_beta_from_series(stock, local)
        adjusted = _monthly_beta_from_series(stock, local, stock_currency="USD", benchmark_currency="EUR", return_currency="USD", fx_series=fx)
        self.assertAlmostEqual(adjusted["beta"], same["beta"], places=10)
        self.assertGreater(abs(raw["beta"] - adjusted["beta"]), 0.01)
        # Missing FX for a cross-currency pair must NOT produce a mixed-currency
        # beta; the candidate is marked unusable with a warning.
        missing = _monthly_beta_from_series(stock, local, stock_currency="USD", benchmark_currency="EUR", return_currency="USD")
        self.assertTrue(missing["warnings"])
        self.assertNotIn("beta", missing)

    def test_venue_suffixes(self):
        for venue, suffix in (("TOKYO", ".T"), ("HKEX", ".HK"), ("ASX", ".AX"), ("TSX", ".TO")):
            with self.subTest(venue=venue):
                self.assertEqual(venue_symbol("ABC", venue), "ABC" + suffix)
                self.assertEqual(yahoo_symbol("ABC", exchange=venue), "ABC" + suffix)


if __name__ == "__main__":
    unittest.main()
