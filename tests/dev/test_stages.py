"""Milestone 7.5.1 — independent offline component stages and revalidation regression tests."""

from __future__ import annotations

import unittest
from pathlib import Path

from invest.dev.stages import run_stage

ROOT = Path(__file__).resolve().parents[2]
CACHED_ASML = ROOT / ".cache" / "reports" / "research" / "asml.json"
CACHED_NFLX = ROOT / ".cache" / "reports" / "research" / "NFLX_72g2.json"


class ComponentStageTests(unittest.TestCase):
    """Direct execution of production components from frozen evidence with zero external calls."""

    def _assert_contract(self, payload: dict):
        self.assertEqual(payload["api_calls"], 0)
        self.assertEqual(payload["ai_calls"], 0)
        self.assertEqual(payload["ai_eur"], 0.0)
        self.assertTrue(payload["offline"])
        self.assertIn("elapsed_seconds", payload)
        self.assertIn("inputs", payload)
        self.assertIn("outputs", payload)
        self.assertIn("validation", payload)
        self.assertIn("validation_failures", payload)
        self.assertIn("source_references", payload)
        self.assertTrue(payload["source"]["path"])
        self.assertTrue(payload["source"]["sha256"])

    def test_asml_geographic_extraction_independently(self):
        payload = run_stage("geography", ticker="ASML", offline=True)
        self._assert_contract(payload)
        output = payload["outputs"]
        self.assertTrue(output["reconciled"])
        self.assertEqual(output["row_count"], 9)
        self.assertAlmostEqual(output["coverage_fraction"], 0.8276, places=3)
        self.assertGreater(output["undisclosed_remainder_fraction"], 0.0)
        self.assertIn("Japan", output["canonical_geographies"])
        self.assertFalse(output["geopolitical_assessment"]["coverage"]["assets_geography_known"])
        self.assertTrue(any(row["reason"] == "assets_geography_unknown" for row in output["geopolitical_assessment"]["refusals"]))
        self.assertTrue(payload["source_references"])
        self.assertLess(payload["elapsed_seconds"], 5.0)

    def test_deere_debt_extraction_independently(self):
        payload = run_stage("debt", ticker="DE", offline=True)
        self._assert_contract(payload)
        output = payload["outputs"]
        self.assertEqual(payload["validation"]["status"], "pass")
        self.assertAlmostEqual(output["recomputed"]["total_debt_m"], 61217.0)
        self.assertTrue(output["matches_frozen"])
        self.assertEqual(output["recomputed"]["claim_status_total_debt"], "verified")
        self.assertEqual(output["recomputed"]["total_debt_components"]["basis"], "sum_of_mutually_exclusive_balance_sheet_debt_components_from_inline_xbrl")
        self.assertGreaterEqual(len(output["inline_xbrl"]["debt_facts"]), 3)
        self.assertLess(payload["elapsed_seconds"], 5.0)

    def test_adobe_guidance_extraction_independently(self):
        payload = run_stage("guidance", ticker="ADBE", offline=True)
        self._assert_contract(payload)
        output = payload["outputs"]
        self.assertTrue(output["available"])
        self.assertGreaterEqual(output["commitment_count"], 20)
        self.assertGreaterEqual(output["forward_guidance_count"], 1)
        self.assertIn("revenue", output["by_metric"])
        self.assertTrue(output["limitations"])
        self.assertTrue(payload["source_references"])
        self.assertLess(payload["elapsed_seconds"], 5.0)

    def test_tsm_reinvestment_validation_independently(self):
        payload = run_stage("reinvestment_validation", ticker="TSM", offline=True)
        self._assert_contract(payload)
        output = payload["outputs"]
        check = next(row for row in output["reinvestment_checks"] if row["name"] == "reinvestment_growth_consistency")
        self.assertEqual(check["status"], "pass")
        self.assertAlmostEqual(check["average_capex_pct_revenue"], 0.31666666666666665)
        self.assertAlmostEqual(check["historical_capex_pct_revenue"], 0.4588063243450955, places=6)
        # The validation must expose the material capex departure as a validation failure.
        self.assertIn("unsubstantiated_capex_pct_revenue_departure", output["material_validation_failures"])
        self.assertEqual(payload["validation"]["status"], "fail")
        self.assertTrue(any(row["check"] == "material_capex_departures" for row in payload["validation_failures"]))
        self.assertLess(payload["elapsed_seconds"], 5.0)

    def test_recorded_valuation_eligibility_assessment_independently(self):
        payload = run_stage("valuation_eligibility", ticker="ASML", evidence=CACHED_ASML, offline=True)
        self._assert_contract(payload)
        output = payload["outputs"]
        self.assertTrue(output["financial_inputs_compatibility"]["compatible"])
        self.assertTrue(output["claim_bounds_validation"]["valid"])
        self.assertEqual(output["claim_bounds_validation"]["blockers"], [])
        self.assertTrue(output["eligibility"]["point_estimate_publishable"])
        self.assertFalse(output["eligibility"]["eligible_for_valuation_driven_allocation"])
        self.assertTrue(output["eligibility"]["manual_review_required"])
        self.assertEqual(output["publication_decision"]["blockers"], [])
        self.assertTrue(any("adversarial_high_challenges" in item for item in output["allocation_decision"]["blockers"]))
        self.assertTrue(any(item == "manual_review_required" for item in output["allocation_decision"]["blockers"]))
        self.assertLess(payload["elapsed_seconds"], 5.0)

    def test_expected_return_derivation_authoritative_for_verified_ordinary_share(self):
        authoritative = run_stage("expected_return", ticker="ASML", evidence=CACHED_ASML, offline=True)
        self._assert_contract(authoritative)
        self.assertTrue(authoritative["outputs"]["company_specific_return_calculable"])
        self.assertTrue(authoritative["outputs"]["bounded_expected_return"]["available"])
        self.assertEqual(authoritative["outputs"]["canonical_return_basis"], "price_only_return")

        # WP2: NFLX is a domestic USD ordinary share. The previous low-confidence ADS fallback is
        # inapplicable and must no longer block publication or authoritative expected return.
        nflx = run_stage("expected_return", ticker="NFLX", evidence=CACHED_NFLX, offline=True)
        self._assert_contract(nflx)
        self.assertTrue(nflx["outputs"]["company_specific_return_calculable"])
        self.assertTrue(nflx["outputs"]["bounded_expected_return"]["available"])
        self.assertEqual(nflx["outputs"]["canonical_return_basis"], "price_only_return")
        self.assertNotIn("low_confidence_fx_ads_translation", nflx["outputs"]["publication_blockers"])

    def test_portfolio_coverage_recalculation_independently(self):
        payload = run_stage("portfolio_coverage", offline=True)
        self._assert_contract(payload)
        output = payload["outputs"]
        self.assertTrue(output["coverage_denominator_reconciliation"]["reconciles"])
        self.assertEqual(output["company_specific_expected_return"]["issuers"], 5)
        self.assertAlmostEqual(output["company_specific_expected_return"]["nav_fraction"], 0.1079, places=3)
        self.assertEqual(output["per_issuer_count"], 67)
        self.assertLess(payload["elapsed_seconds"], 5.0)

    def test_unknown_stage_and_online_mode_are_rejected(self):
        with self.assertRaises(ValueError):
            run_stage("not_a_stage", ticker="ASML")
        with self.assertRaises(ValueError):
            run_stage("geography", ticker="ASML", offline=False)


if __name__ == "__main__":
    unittest.main()
