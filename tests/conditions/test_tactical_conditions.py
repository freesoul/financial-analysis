"""7.2 audit 2: conditions -> tactical signal transformation tests (offline)."""

import unittest

from invest.portfolio.tactical import conditions_to_signals, tactical_allocation


def _conditions(hy=3.5, slope=0.6, real=1.5, core=2.5, rec_band="moderate", stress="normal"):
    return {
        "macro_conditions": {
            "us": {
                "inflation": {"core_cpi_yoy": core, "headline_cpi_yoy": core + 0.3},
                "credit_and_lending": {"hy_oas": hy, "ig_oas": 1.0},
                "yield_curve_and_real_rates": {"slope_10y_2y": slope, "ten_year_real_yield": real},
            }
        },
        "risk_panels": {"recession_risk_6m": {"band": rec_band}, "financial_system_stress": {"band": stress}},
    }


class ConditionsToSignalsTests(unittest.TestCase):
    def test_missing_data_is_unavailable_not_neutral(self):
        result = conditions_to_signals({})
        self.assertEqual(result["summary"]["available_signals"], [])
        self.assertIn("credit_stress", result["summary"]["unavailable_signals"])
        self.assertEqual(result["signals"]["credit_stress"]["status"], "unavailable")

    def test_elevated_recession_reduces_risk_appetite(self):
        result = conditions_to_signals(_conditions(rec_band="elevated", stress="high"), persistence=1.0, hysteresis=0.0)
        self.assertLess(result["signals"]["equity_risk_appetite"]["score"], 0)
        self.assertEqual(result["signals"]["equity_risk_appetite"]["status"], "active")

    def test_wide_credit_spreads_raise_credit_stress(self):
        result = conditions_to_signals(_conditions(hy=7.0), persistence=1.0, hysteresis=0.0)
        self.assertGreater(result["signals"]["credit_stress"]["score"], 0.4)

    def test_high_inflation_signal_positive(self):
        result = conditions_to_signals(_conditions(core=4.0), persistence=1.0, hysteresis=0.0)
        self.assertGreater(result["signals"]["inflation_regime"]["score"], 0.4)

    def test_neutral_conditions_are_available_and_neutral(self):
        result = conditions_to_signals(_conditions(hy=3.5, core=2.0, rec_band="normal", stress="normal"), persistence=1.0, hysteresis=0.1)
        # Data present -> available, and small signals classified neutral (not unavailable).
        self.assertIn("credit_stress", result["summary"]["available_signals"])
        self.assertIn(result["signals"]["inflation_regime"]["status"], {"neutral", "active"})

    def test_hysteresis_suppresses_small_change(self):
        prev = {"credit_stress": {"score": 0.05, "available": True}}
        result = conditions_to_signals(_conditions(hy=3.5), previous_signals=prev, hysteresis=0.2, persistence=1.0)
        # Raw ~0.0 vs prev 0.05: change 0.05 < hysteresis 0.2 -> suppressed back to 0.05.
        self.assertAlmostEqual(result["signals"]["credit_stress"]["score"], 0.05, places=2)

    def test_persistence_blends_with_previous(self):
        prev = {"credit_stress": {"score": 0.0, "available": True}}
        result = conditions_to_signals(_conditions(hy=7.0), previous_signals=prev, hysteresis=0.0, persistence=0.5)
        # score is halfway between 0 and the raw (~0.875) -> roughly 0.44
        self.assertGreater(result["signals"]["credit_stress"]["score"], 0.2)
        self.assertLess(result["signals"]["credit_stress"]["score"], 0.875)

    def test_condition_signals_drive_real_tilts(self):
        strategic = {"equities": 0.6, "government_bonds": 0.15, "corporate_bonds": 0.08, "cash": 0.05, "gold": 0.07, "commodities": 0.0, "crypto": 0.0, "real_estate": 0.05}
        signals = conditions_to_signals(_conditions(hy=8.0, rec_band="high", stress="severe"), persistence=1.0, hysteresis=0.0)["signals"]
        result = tactical_allocation(strategic, signals)
        self.assertGreater(len(result["adjustments"]), 0)
        self.assertGreater(result["tracking_error_vs_strategic"], 0.0)


if __name__ == "__main__":
    unittest.main()
