"""Milestone 7.5.1 — independent offline component stages and revalidation regression tests."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from invest.dev.stages import run_stage, stage_expected_return

ROOT = Path(__file__).resolve().parents[2]
# Versioned frozen evidence, not the mutable .cache/reports/research/asml.json
# (which a failed run can overwrite with an empty-results report).
FROZEN_ASML = ROOT / "fixtures" / "real" / "research" / "m7_3_6_1_regression_ASML.json"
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
        payload = run_stage("valuation_eligibility", ticker="ASML", evidence=FROZEN_ASML, offline=True)
        self._assert_contract(payload)
        output = payload["outputs"]
        self.assertTrue(output["financial_inputs_compatibility"]["compatible"])
        # WP1 (7.5.3): ASML's frozen unresolved minority/preferred claims were bounded only by
        # peer zero percentiles. Peer estimates are conditional sensitivity only and cannot make
        # the document publishable without issuer-specific corroboration.
        self.assertFalse(output["claim_bounds_validation"]["valid"])
        self.assertTrue(any(item == "unbounded_claims_present" for item in output["claim_bounds_validation"]["blockers"]))
        self.assertFalse(output["eligibility"]["point_estimate_publishable"])
        self.assertFalse(output["eligibility"]["eligible_for_valuation_driven_allocation"])
        self.assertTrue(output["eligibility"]["manual_review_required"])
        self.assertTrue(any("unbounded_senior_claims_point_estimate_refused" in item for item in output["eligibility"]["analytical_blockers"]))
        self.assertIn("claim_bounds_validation_incomplete", output["eligibility"]["flags"])
        sensitivity = output["claims_bounds"]["peer_estimate_sensitivity"]
        self.assertFalse(sensitivity["publishable_bound"])
        self.assertEqual([row["item"] for row in output["claims_bounds"]["unbounded_items"]], ["minority_interest", "preferred_stock"])
        self.assertLess(payload["elapsed_seconds"], 5.0)

    def test_expected_return_derivation_authoritative_for_verified_ordinary_share(self):
        authoritative = run_stage("expected_return", ticker="ASML", evidence=FROZEN_ASML, offline=True)
        self._assert_contract(authoritative)
        # ASML's authoritative return is withheld after peer-only claim bounds were corrected;
        # diagnostic expected return remains available and clearly excluded from coverage.
        self.assertFalse(authoritative["outputs"]["company_specific_return_calculable"])
        self.assertFalse(authoritative["outputs"]["bounded_expected_return"]["available"])
        self.assertTrue(authoritative["outputs"]["diagnostic_expected_return"]["diagnostic_only"])
        self.assertEqual(authoritative["outputs"]["diagnostic_expected_return"]["status"], "available")
        self.assertIn("valuation_withheld_not_publishable", authoritative["outputs"]["refusal_reason"])

        # WP2: NFLX is a domestic USD ordinary share. The previous low-confidence ADS fallback is
        # inapplicable and must no longer block publication or authoritative expected return.
        # The cached production portfolio path first recovers issuer-specific claim evidence and
        # applies resolved claims before eligibility revalidation.
        from invest.redflags.portfolio_service import _revalidated_cached_analysis

        raw = json.loads(CACHED_NFLX.read_text(encoding="utf-8"))
        if isinstance(raw.get("results"), list) and raw["results"]:
            raw = raw["results"][0]
        recovered = _revalidated_cached_analysis(raw, cache_root=ROOT / ".cache" / "invest" / "analyze")
        nflx = stage_expected_return(recovered)
        self.assertTrue(nflx["outputs"]["company_specific_return_calculable"])
        self.assertTrue(nflx["outputs"]["bounded_expected_return"]["available"])
        # Milestone 7.5.6 WP4: NFLX is a verified non-payer (complete recent statements with no
        # dividend policy/tag), so an available zero distribution is distinguished from a
        # price-only return driven by missing distribution evidence.
        self.assertEqual(nflx["outputs"]["canonical_return_basis"], "verified_total_return")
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
