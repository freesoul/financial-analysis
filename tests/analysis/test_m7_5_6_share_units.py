"""Milestone 7.5.6: companyfacts share-count scale normalization."""

from __future__ import annotations

import unittest

from invest.valuation.data import _to_millions


class ShareCountScaleTests(unittest.TestCase):
    def test_raw_share_counts_are_scaled_to_millions(self):
        self.assertAlmostEqual(_to_millions({"val": 716_400_000.0, "unit": "shares"}, "USD", "flow"), 716.4, places=6)
        self.assertEqual(_to_millions({"val": 0.0, "unit": "shares"}, "USD", "instant"), 0.0)

    def test_weighted_average_shares_already_in_millions_are_not_divided_again(self):
        self.assertAlmostEqual(_to_millions({"val": 716.4, "unit": "shares"}, "USD", "flow"), 716.4, places=6)
        self.assertAlmostEqual(_to_millions({"val": 708.3, "unit": "shares"}, "USD", "flow"), 708.3, places=6)

    def test_monetary_and_percent_units_keep_existing_behavior(self):
        self.assertEqual(_to_millions({"val": 27_782_000_000.0, "unit": "USD"}, "USD", "flow"), 27782.0)
        self.assertEqual(_to_millions({"val": 0.237, "unit": "pure"}, "USD", "flow"), 0.237)


if __name__ == "__main__":
    unittest.main()
