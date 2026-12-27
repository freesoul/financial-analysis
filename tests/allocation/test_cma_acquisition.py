"""7.2 reliability: automatic CMA acquisition tests (offline, injected observations)."""

import unittest
from datetime import date

from invest.portfolio.cma_acquisition import acquire_cma_inputs, build_anchored_cmas, compare_default_vs_acquired


def _obs(series_id, value, day="2026-12-22"):
    return {"series_id": series_id, "value": value, "date": day, "title": series_id, "units": "pct"}


class _FakeFred:
    """Returns a single observation per series (no YoY history -> inflation falls back)."""

    def __init__(self, values):
        self.values = values

    def observations(self, series_id, **kwargs):
        value = self.values.get(series_id)
        if value is None:
            return {"series_id": series_id, "observations": []}, {"title": series_id}
        return {"series_id": series_id, "observations": [{"date": "2026-12-22", "value": value, "realtime_start": "2026-12-22", "realtime_end": "2026-12-22"}]}, {"title": series_id, "units": "pct"}


class AcquireInputsTests(unittest.TestCase):
    def test_live_observations_are_classified_observed(self):
        fred = _FakeFred({"ECBDFR": 2.75, "DGS10": 5.02, "BAMLC0A0CM": 1.1, "DFII10": 2.87})
        acq = acquire_cma_inputs(fred, as_of=date(2026, 12, 23))
        self.assertEqual(acq["inputs"]["policy_rate"]["data_class"], "observed")
        self.assertAlmostEqual(acq["anchors"]["policy_rate"], 0.0275, places=6)
        self.assertAlmostEqual(acq["anchors"]["govt_bond_yield"], 0.0502, places=6)  # US 10y fallback (no German)
        self.assertEqual(acq["inputs"]["real_yield_10y"]["data_class"], "observed")

    def test_fallback_defaults_are_labelled(self):
        acq = acquire_cma_inputs(_FakeFred({}), as_of=date(2026, 12, 23))
        self.assertGreaterEqual(acq["data_quality"]["fallback_default_count"], 1)
        self.assertEqual(acq["inputs"]["policy_rate"]["data_class"], "fallback_default")
        self.assertTrue(acq["data_quality"]["all_observed"] is False)
        # The earnings-yield input is an explicit assumption, never a fallback default.
        acq2 = acquire_cma_inputs(_FakeFred({"ECBDFR": 2.75}), as_of=date(2026, 12, 23))
        self.assertEqual(acq2["inputs"]["equity_earnings_yield"]["data_class"], "assumption")

    def test_stale_observation_flagged(self):
        # German 10y observed on an old date is flagged stale (max age 45d).
        fred = _FakeFred({"IRLTLT01DEM156N": 3.30})
        acq = acquire_cma_inputs(fred, as_of=date(2027, 3, 1))
        self.assertEqual(acq["inputs"]["govt_bond_yield"]["freshness"], "stale")

    def test_hy_scaled_to_ig_is_derived_low_confidence(self):
        fred = _FakeFred({"BAMLHE00EHYIOAS": 3.54})
        acq = acquire_cma_inputs(fred, as_of=date(2026, 12, 23))
        entry = acq["inputs"]["credit_spread_ig"]
        self.assertEqual(entry["data_class"], "derived")
        self.assertEqual(entry["confidence"], "low")

    def test_build_and_compare(self):
        fred = _FakeFred({"ECBDFR": 2.75, "DGS10": 5.02, "BAMLC0A0CM": 1.1})
        cmas = build_anchored_cmas(fred, as_of=date(2026, 12, 23))
        self.assertIn("acquisition", cmas)
        self.assertTrue(cmas["current_market_informed"])
        cmp = compare_default_vs_acquired(cmas)
        cash_row = next(r for r in cmp["rows"] if r["asset_class"] == "cash")
        self.assertGreater(cash_row["delta"], 0.0)  # 2.75% > 2.0% default


if __name__ == "__main__":
    unittest.main()
