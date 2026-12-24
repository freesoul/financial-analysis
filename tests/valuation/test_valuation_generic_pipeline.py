"""Tests for generic production valuation helpers and absence of ticker-specific routing."""

import unittest
from pathlib import Path

from invest.cases.stock_valuation import (
    GENERIC_SCENARIOS,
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
        self.assertIn("incremental NWC ratio anchored", " ".join(fallback["fallback_notes"]))
        self.assertTrue(fallback["fallback_notes"])

    def test_generic_scenarios_are_explicit_and_unweighted(self):
        self.assertIn("base", GENERIC_SCENARIOS)
        self.assertEqual(set(GENERIC_SCENARIOS["base"]["generic_overlay"]), set())
        for scenario_id in ("bear", "bull", "GLOBAL_INFLATION_SHOCK", "SUPPLY_DISRUPTION"):
            self.assertIn("generic_overlay", GENERIC_SCENARIOS[scenario_id])
            self.assertIn("description", GENERIC_SCENARIOS[scenario_id])

    def test_generic_pipeline_source_has_no_company_specific_routing(self):
        source = (ROOT / "src" / "invest" / "cases" / "stock_valuation.py").read_text(encoding="utf-8")
        for identifier in ("microsoft", "ferrari", "xom", "delta", "tsmc", "salesforce", "jpmorgan", "vici", "caterpillar", "adbe", "nvs"):
            self.assertNotIn(f'"{identifier}"', source.lower())
        engine_source = (ROOT / "src" / "invest" / "valuation" / "engine.py").read_text(encoding="utf-8")
        self.assertNotIn("if cid", engine_source)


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

    def test_overlay_reconciled_with_schedule_not_skipped(self):
        # The engine must reconcile the generic overlay with a dependency schedule (not skip it when a
        # schedule exists, which flattened scenarios to ~$41.31), producing explicit channel decompositions.
        import inspect

        from invest.valuation import engine

        src = inspect.getsource(engine.run_operating_valuation)
        self.assertNotIn("if schedule is None and scenario.get", src)  # old skip guard gone
        for key in (
            "method",
            "overlay_only_value_per_share",
            "dependency_only_value_per_share",
            "combined_naive_value_per_share",
            "reconciled_value_per_share",
            "double_count_eliminated_per_share",
            "overlap_resolution",
            "overlay_revenue_overlap",
            "overlay_margin_overlap",
        ):
            self.assertIn(key, src, f"reconciliation must expose {key}")
