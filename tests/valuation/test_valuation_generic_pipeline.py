"""Tests for generic production valuation helpers and absence of ticker-specific routing."""

import unittest
from pathlib import Path

from invest.cases.stock_valuation import (
    _classify_archetype,
    _country_exposure,
    _fallback_assumptions,
)

ROOT = Path(__file__).resolve().parents[1] if (Path(__file__).resolve().parents[1] / "src" / "invest").is_dir() else Path(__file__).resolve().parents[2]


class GenericPipelineHelperTests(unittest.TestCase):
    """Unit tests for generic cold-cache fallback, archetype and exposure helpers."""

    def test_archetype_classification_uses_economic_characteristics(self):
        self.assertEqual(_classify_archetype({"industry": "Banks - Diversified", "sector": "Financial Services"}), "bank")
        self.assertEqual(_classify_archetype({"industry": "REIT - Specialty", "sector": "Real Estate"}), "equity REIT")
        self.assertEqual(_classify_archetype({"industry": "Oil & Gas Integrated", "sector": "Energy"}), "commodity producer")
        self.assertEqual(_classify_archetype({"industry": "Software - Application", "sector": "Technology"}), "operating company")

    def test_country_exposure_maps_iso_domicile_codes(self):
        cap_data = {
            "damodaran": {
                "ctryprem": {
                    "country_table": {
                        "Switzerland": {"country_risk_premium": 0.0},
                        "United States": {"country_risk_premium": 0.0023},
                    }
                }
            }
        }
        exposures, basis, warning = _country_exposure({"country": "CH"}, cap_data)
        self.assertEqual(exposures, {"Switzerland": 1.0})
        self.assertIsNone(warning)
        self.assertIn("domicile-based", basis)
        exposures, _basis, warning = _country_exposure({"country": "Atlantis"}, cap_data)
        self.assertEqual(exposures, {"United States": 1.0})
        self.assertIn("fallback", warning)

    def test_fallback_assumptions_from_reported_history(self):
        history = [
            {"period_end": "2021-12-31", "metrics": {"revenue": 100.0, "operating_income": 20.0}},
            {"period_end": "2022-12-31", "metrics": {"revenue": 104.0, "operating_income": 22.0}},
            {"period_end": "2023-12-31", "metrics": {"revenue": 108.0, "operating_income": 24.0}},
            {"period_end": "2024-12-31", "metrics": {"revenue": 112.0, "operating_income": 26.0}},
        ]
        actuals = {
            "revenue": 116.0,
            "operating_income": 28.0,
            "cash_tax_rate": 0.20,
            "depreciation_amortization": 6.0,
            "capex": 5.0,
            "receivables": 10.0,
            "inventory": 8.0,
            "payables": 6.0,
            "sbc": 2.0,
            "stockholders_equity": 50.0,
            "total_debt": 20.0,
            "cash_and_equivalents": 10.0,
        }
        fallback = _fallback_assumptions(history, actuals, horizon=5)
        self.assertEqual(fallback["archetype"], "operating company")
        self.assertEqual(len(fallback["assumptions"]["revenue_growth"]), 5)
        self.assertEqual(len(fallback["assumptions"]["ebit_margin"]), 5)
        self.assertGreater(fallback["assumptions"]["revenue_growth"][0], fallback["assumptions"]["revenue_growth"][-1])
        self.assertAlmostEqual(fallback["terminal_growth"], 0.03)
        self.assertGreater(fallback["terminal_roi"], 0.08)
        # No matched historical pairs in this history: balance level is diagnostic only, 0% consumed.
        self.assertEqual(fallback["assumptions"]["nwc_pct_incremental_revenue"][0], 0.0)
        self.assertIn("diagnostic only and not consumed", " ".join(fallback["fallback_notes"]))
        self.assertTrue(fallback["fallback_notes"])


if __name__ == "__main__":
    unittest.main()


class ScenarioTransmissionMaterialityTests(unittest.TestCase):
    """Shared-macro scenario overlays must transmit materially even when a dependency schedule exists (7.2G #10/#11)."""

    def test_generic_overlay_shifts_growth_and_margin(self):
        from invest.valuation.methods import _with_generic_overlay

        rows = [
            {"metric": "revenue_growth", "values": [0.10] * 5},
            {"metric": "ebit_margin", "values": [0.20] * 5},
        ]
        out, applied = _with_generic_overlay(rows, {"revenue_growth_shift_y1": -0.03, "margin_shift_y1": -0.015}, "bear", "contraction", 5)
        by = {r["metric"]: r for r in out}
        self.assertAlmostEqual(by["revenue_growth"]["values"][0], 0.07)
        self.assertAlmostEqual(by["ebit_margin"]["values"][0], 0.185)
        self.assertEqual(len(applied), 2)
