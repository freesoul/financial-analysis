"""Accounting-bridge tests (Milestone 7.2G Package I / review #2).

Industry investment must reach the FCFF base where supported, and where it cannot be reconstructed the
valuation reliability must be explicitly limited (never merely warned, never fabricated).
"""

from __future__ import annotations

import unittest
from unittest.mock import patch

from invest.analysis.accounting import apply_accounting_bridge_to_actuals, assess_accounting_bridge, verify_accounting_bridge_effect
from invest.analysis.classification import classify_business
from invest.analysis.orchestrator import _value_company_with_refusal, _verify_or_revert_accounting_bridge
from invest.errors import ModelValidationError, ValidationError
from invest.valuation.forecasting import build_fcff_forecast
from invest.valuation.general import consolidated_fcff_dcf
from invest.valuation.inputs import build_profile


def _bridge_assumptions(*, dep_amort_pct=0.05, fixed_capex_pct=None):
    """Minimal valid forecast bundle (cf. tests/risk/test_reliability_repairs.py).

    Supports both an explicit capex ratio and the actuals-derived fallback.
    """
    rows = [
        {"assumption_id": "g", "metric": "revenue_growth", "values": [0.0], "provenance": "independent_forecast", "rationale": "g"},
        {"assumption_id": "m", "metric": "ebit_margin", "values": [0.2], "provenance": "independent_forecast", "rationale": "m"},
        {"assumption_id": "t", "metric": "cash_tax_rate", "values": [0.24], "provenance": "independent_forecast", "rationale": "t"},
        {"assumption_id": "d", "metric": "dep_amort_pct_revenue", "values": [dep_amort_pct], "provenance": "independent_forecast", "rationale": "d"},
        {"assumption_id": "n", "metric": "nwc_pct_incremental_revenue", "values": [0.0], "provenance": "independent_forecast", "rationale": "n"},
        {"assumption_id": "s", "metric": "sbc_pct_revenue", "values": [0.0], "provenance": "independent_forecast", "rationale": "s"},
        {"assumption_id": "x", "metric": "share_dilution_pct", "values": [0.0], "provenance": "independent_forecast", "rationale": "x"},
    ]
    if fixed_capex_pct is not None:
        rows.append({"assumption_id": "c", "metric": "capex_pct_revenue", "values": [fixed_capex_pct], "provenance": "independent_forecast", "rationale": "c"})
    return rows


class AccountingBridgeTests(unittest.TestCase):
    def test_currency_translation_covers_all_content_facts_once(self):
        actuals = ContentOverlapEvidenceTests._actuals(content_amortization_included_in_da=True, content_cash_investment_excluded_from_capex=True)
        actuals.update(
            {
                "diluted_shares": 10,
                "cash_and_equivalents": 1,
                "total_debt": 1,
                "content_liabilities": 40,
                "content_liabilities_current": 10,
                "content_liabilities_noncurrent": 30,
                "content_other_cash_adjustments": 0,
                "content_cash_additions": 90,
            }
        )
        company = {"reporting_currency": "EUR", "valuation_currency": "USD", "fx_translation": {"reporting_per_valuation": 2}, "market": {"price": 10}, "actuals": actuals}
        profile = build_profile(company, {}, {})
        for key in (
            "content_production",
            "content_amortization",
            "content_cash_additions",
            "content_cash_payments",
            "content_liability_change",
            "content_liabilities",
            "content_liabilities_current",
            "content_liabilities_noncurrent",
            "content_other_cash_adjustments",
        ):
            self.assertEqual(profile["actuals"][key], actuals[key] / 2)
        bridge = assess_accounting_bridge(profile, canonical_archetype="media_streaming")
        self.assertTrue(bridge["applies_to_forecast"])
        self.assertEqual(bridge["content_investment_m"], 45)
        verification = verify_accounting_bridge_effect(
            unadjusted_actuals=profile["actuals"],
            adjusted_actuals=apply_accounting_bridge_to_actuals(profile["actuals"], bridge),
            bridge=bridge,
            assumptions=_bridge_assumptions(dep_amort_pct=0.2, fixed_capex_pct=0.07),
            horizon=1,
        )
        self.assertEqual(verification["status"], "verified")
        self.assertAlmostEqual(verification["fcff_delta_year1"], -45)
        company.pop("fx_translation")
        with self.assertRaises(ValidationError):
            build_profile(company, {}, {})

    def test_invalid_model_validation_is_not_a_benign_refusal(self):
        with patch("invest.analysis.orchestrator.value_company", side_effect=ModelValidationError("invalid forecast assumptions: non-finite value")), self.assertRaises(ModelValidationError):
            _value_company_with_refusal({}, {}, base_assumptions=[], assumptions_fixture={}, valuation_assumptions_all={}, evidence_by_id={}, peer_metrics={}, ai_validation={}, horizon=1)

    def test_streaming_with_data_adds_reconciled_content_cash_to_capex(self):
        profile = {
            "actuals": {
                "revenue": 40000.0,
                "depreciation_amortization": 18000.0,
                "content_production": 17000.0,
                "content_amortization": 16000.0,
                "content_liability_change": 1000.0,
                "content_cash_payments": 16000.0,
                "capex": 700.0,
                "content_amortization_included_in_da": True,
                "content_cash_investment_excluded_from_capex": True,
            },
            "industry": "streaming content",
        }
        bridge = assess_accounting_bridge(profile, {"classification": "media and content business", "tags": ["media"]})
        self.assertEqual(bridge["archetype"], "streaming")
        self.assertTrue(bridge["reconciled"])
        self.assertTrue(bridge["applies_to_forecast"])
        self.assertTrue(bridge["detail"]["overlap_evidence"]["content_amortization_included_in_da"])
        self.assertTrue(bridge["detail"]["overlap_evidence"]["content_cash_investment_excluded_from_capex"])
        self.assertEqual(bridge["content_investment_m"], 16000.0)  # cash paid, not production - amortization
        augmented = apply_accounting_bridge_to_actuals(profile["actuals"], bridge)
        self.assertEqual(augmented["capex"], 16700.0)  # 700 + 16000
        # Amortization is NOT re-added to D&A (no double count).
        self.assertEqual(augmented["depreciation_amortization"], 18000.0)

    def test_streaming_without_data_limits_reliability_not_fabricates(self):
        profile = {"actuals": {"revenue": 40000.0, "depreciation_amortization": 9000.0, "content_production": None, "content_amortization": None}, "industry": "streaming"}
        bridge = assess_accounting_bridge(profile, {"classification": "media and content business", "tags": ["streaming"]})
        self.assertEqual(bridge["archetype"], "streaming")
        self.assertFalse(bridge["applies_to_forecast"])
        self.assertIsNone(bridge["content_investment_m"])
        self.assertEqual(bridge["reliability_cap"], "partial")
        self.assertIn("content", bridge["limitation"].lower())
        # actuals unchanged (no fabricated number)
        augmented = apply_accounting_bridge_to_actuals(profile["actuals"], bridge)
        self.assertEqual(augmented, profile["actuals"])

    def test_software_reports_intangible_intensity(self):
        profile = {"actuals": {"revenue": 20000.0, "depreciation_amortization": 800.0, "capex_tangible": 480.0, "capex_intangible": 300.0}, "industry": "software"}
        bridge = assess_accounting_bridge(profile, {"classification": "subscription software", "tags": ["software", "subscription"]})
        self.assertEqual(bridge["archetype"], "software")
        self.assertFalse(bridge["applies_to_forecast"])
        self.assertIsNotNone(bridge["detail"]["intangible_intensity"])

    def test_software_rd_expensed_searched_filing_no_incremental_adjustment(self):
        """ADBE shape: inline filing searched, R&D expensed, no capitalized-software concepts."""
        actuals = {
            "revenue": 23769.0,
            "depreciation_amortization": 745.0,
            "capex": 179.0,
            "capex_intangible": None,
            "rd_expense": 4294.0,
            "amortization_intangible_assets": 310.0,
            "deferred_revenue": 7030.0,
            "deferred_revenue_current": 6905.0,
            "rpo": 22520.0,
            "_inline_xbrl_search": {
                "searched": True,
                "form": "10-K",
                "accession": "0000796343-26-000003",
                "accounting_keys": ["rd_expense", "rpo", "deferred_revenue", "amortization_intangible_assets"],
            },
        }
        bridge = assess_accounting_bridge({"actuals": actuals}, canonical_archetype="software_saas")
        self.assertEqual(bridge["archetype"], "software")
        self.assertFalse(bridge["applies_to_forecast"])
        self.assertIsNone(bridge["limitation"])
        self.assertIsNone(bridge["reliability_cap"])
        self.assertEqual(bridge["detail"]["determination"], "no_capitalized_software_reported_rd_expensed")
        self.assertAlmostEqual(bridge["detail"]["rpo_m"], 22520.0)
        self.assertAlmostEqual(bridge["detail"]["deferred_revenue_m"], 7030.0)
        self.assertEqual(bridge["detail"]["non_double_count_proof"]["captured_by"], "rd_expensed_in_operating_income")

    def test_software_justified_incremental_adjustment_verifies(self):
        actuals = {
            "revenue": 10000.0,
            "operating_income": 2000.0,
            "cash_tax_rate": 0.24,
            "depreciation_amortization": 500.0,
            "capex": 200.0,
            "software_additions": 300.0,
            "software_amortization": 100.0,
            "software_additions_excluded_from_capex": True,
            "software_amortization_included_in_da": True,
        }
        bridge = assess_accounting_bridge({"actuals": actuals}, canonical_archetype="software_saas")
        self.assertTrue(bridge["applies_to_forecast"])
        self.assertAlmostEqual(bridge["software_investment_m"], 300.0)
        adjusted = apply_accounting_bridge_to_actuals(actuals, bridge)
        self.assertAlmostEqual(adjusted["capex"], 500.0)
        self.assertAlmostEqual(adjusted["software_investment_in_capex"], 300.0)
        verification = verify_accounting_bridge_effect(
            unadjusted_actuals=actuals,
            adjusted_actuals=adjusted,
            bridge=bridge,
            assumptions=_bridge_assumptions(dep_amort_pct=0.05),
            horizon=2,
        )
        self.assertEqual(verification["status"], "verified")
        self.assertAlmostEqual(verification["fcff_delta_year1"], -300.0, places=6)

    def test_general_business_no_bridge(self):
        profile = {"actuals": {"revenue": 1000.0, "depreciation_amortization": 50.0}, "industry": "container terminals"}
        bridge = assess_accounting_bridge(profile, {"classification": "port logistics", "tags": []})
        self.assertEqual(bridge["archetype"], "general")
        self.assertFalse(bridge["applies_to_forecast"])
        self.assertIsNone(bridge["content_investment_m"])


class ContentOverlapEvidenceTests(unittest.TestCase):
    """Overlap must be affirmatively established; magnitude alone is not proof."""

    @staticmethod
    def _actuals(**overrides):
        actuals = {
            "revenue": 1000.0,
            "operating_income": 200.0,
            "cash_tax_rate": 0.24,
            "depreciation_amortization": 200.0,
            "capex": 70.0,
            "content_production": 100.0,
            "content_amortization": 60.0,
            "content_liability_change": 10.0,
            "content_cash_payments": 90.0,
        }
        actuals.update(overrides)
        return actuals

    def assess(self, actuals):
        return assess_accounting_bridge({"actuals": actuals}, canonical_archetype="media_streaming")

    def test_absent_overlap_evidence_refuses_despite_favourable_magnitudes(self):
        actuals = self._actuals()
        bridge = self.assess(actuals)
        self.assertTrue(bridge["reconciled"])
        self.assertFalse(bridge["applies_to_forecast"])
        self.assertIsNone(bridge["content_investment_m"])
        self.assertIn("affirmative overlap evidence", bridge["limitation"])
        self.assertIn("content_amortization_included_in_da", bridge["limitation"])
        self.assertIn("content_cash_investment_excluded_from_capex", bridge["limitation"])
        self.assertIsNone(bridge["detail"]["overlap_evidence"]["content_amortization_included_in_da"])
        self.assertIsNone(bridge["overlap_evidence"]["content_amortization_included_in_da"])
        self.assertEqual(apply_accounting_bridge_to_actuals(actuals, bridge), actuals)

    def test_explicit_negative_overlap_evidence_refuses_with_reason(self):
        actuals = self._actuals(
            content_amortization_included_in_da=False,
            content_cash_investment_excluded_from_capex=False,
        )
        bridge = self.assess(actuals)
        self.assertFalse(bridge["applies_to_forecast"])
        self.assertIsNone(bridge["content_investment_m"])
        self.assertIn("declared not to be included in the reported D&A base", bridge["limitation"])
        self.assertIn("declared to be included in the reported capex base", bridge["limitation"])

    def test_missing_capex_base_is_not_fabricated_as_zero(self):
        actuals = {"content_amortization": 60.0}
        bridge = {"archetype": "streaming", "applies_to_forecast": True, "content_investment_m": 90.0}
        self.assertEqual(apply_accounting_bridge_to_actuals(actuals, bridge), actuals)

    def test_affirmative_overlap_and_reconciled_cash_applies_and_moves_fcff(self):
        actuals = self._actuals(
            content_amortization_included_in_da=True,
            content_cash_investment_excluded_from_capex=True,
        )
        bridge = self.assess(actuals)
        self.assertTrue(bridge["applies_to_forecast"])
        self.assertEqual(bridge["content_investment_m"], 90.0)
        adjusted = apply_accounting_bridge_to_actuals(actuals, bridge)
        self.assertAlmostEqual(adjusted["capex"], 160.0)
        verification = verify_accounting_bridge_effect(
            unadjusted_actuals=actuals,
            adjusted_actuals=adjusted,
            bridge=bridge,
            assumptions=_bridge_assumptions(dep_amort_pct=0.20, fixed_capex_pct=0.07),
            horizon=2,
        )
        self.assertEqual(verification["status"], "verified")
        self.assertAlmostEqual(verification["fcff_delta_year1"], -90.0)
        self.assertAlmostEqual(verification["fcff_delta_total"], -180.0)
        # The verified FCFF decrement must flow through to intrinsic value, not stop at the forecast.
        assumptions = _bridge_assumptions(dep_amort_pct=0.20, fixed_capex_pct=0.07)
        claims = {"diluted_shares": 100.0}
        base_value = consolidated_fcff_dcf(build_fcff_forecast(dict(actuals), assumptions, horizon=2), wacc=0.10, terminal_growth=0.02, claims=claims)
        bridged_value = consolidated_fcff_dcf(build_fcff_forecast(dict(adjusted), assumptions, horizon=2), wacc=0.10, terminal_growth=0.02, claims=claims)
        self.assertLess(bridged_value["outputs"]["value_per_share"], base_value["outputs"]["value_per_share"])


class VerifyAccountingBridgeEffectTests(unittest.TestCase):
    """Counterfactual verification: a forecast-applied bridge must move FCFF."""

    # Minimal valid bundle is defined by _bridge_assumptions above.
    @staticmethod
    def _assumptions():
        return _bridge_assumptions()

    def _actuals(self, capex=200.0):
        return {
            "revenue": 10000.0,
            "operating_income": 2000.0,
            "cash_tax_rate": 0.24,
            "depreciation_amortization": 500.0,
            "capex": capex,
        }

    def _verify(self, content_investment_m, horizon=2):
        bridge = {"archetype": "streaming", "applies_to_forecast": True, "content_investment_m": content_investment_m}
        unadjusted = self._actuals()
        adjusted = apply_accounting_bridge_to_actuals(unadjusted, bridge)
        return verify_accounting_bridge_effect(
            unadjusted_actuals=unadjusted,
            adjusted_actuals=adjusted,
            bridge=bridge,
            assumptions=self._assumptions(),
            horizon=horizon,
        )

    def test_streaming_bridge_verified_and_lowers_fcff(self):
        result = self._verify(300.0)
        self.assertEqual(result["status"], "verified")
        self.assertTrue(result["applies_to_forecast"])
        self.assertLess(result["fcff_delta_year1"], 0.0)
        self.assertLess(result["fcff_delta_total"], 0.0)
        # Zero growth: -300 capex per year over a 2-year horizon.
        self.assertAlmostEqual(result["fcff_delta_year1"], -300.0, places=6)
        self.assertAlmostEqual(result["fcff_delta_total"], -600.0, places=6)

    def test_bridge_not_applying_is_not_applicable(self):
        bridge = {"archetype": "general", "applies_to_forecast": False, "content_investment_m": None}
        result = verify_accounting_bridge_effect(
            unadjusted_actuals=self._actuals(),
            adjusted_actuals=self._actuals(),
            bridge=bridge,
            assumptions=self._assumptions(),
            horizon=2,
        )
        self.assertEqual(result["status"], "not_applicable")
        self.assertIsNone(result["fcff_delta_year1"])
        self.assertIsNone(result["fcff_delta_total"])

    def test_unbuildable_forecast_is_not_comparable_not_crash(self):
        bridge = {"archetype": "streaming", "applies_to_forecast": True, "content_investment_m": 300.0}
        # Missing required anchors (revenue/operating_income/cash_tax_rate).
        result = verify_accounting_bridge_effect(
            unadjusted_actuals={"capex": 200.0},
            adjusted_actuals={"capex": 500.0},
            bridge=bridge,
            assumptions=self._assumptions(),
            horizon=2,
        )
        self.assertEqual(result["status"], "not_comparable")
        self.assertIsNone(result["fcff_delta_year1"])
        self.assertIsNone(result["fcff_delta_total"])

    def test_larger_content_investment_monotonically_lowers_fcff(self):
        small = self._verify(100.0)
        large = self._verify(300.0)
        self.assertEqual(small["status"], "verified")
        self.assertEqual(large["status"], "verified")
        self.assertLess(large["fcff_delta_year1"], small["fcff_delta_year1"])


class AccountingBridgeRollbackTests(unittest.TestCase):
    """Only an applied-and-verified bridge may affect the forecast/valuation."""

    @staticmethod
    def _actuals():
        return {
            "revenue": 1000.0,
            "operating_income": 200.0,
            "cash_tax_rate": 0.24,
            "depreciation_amortization": 200.0,
            "capex": 70.0,
            "content_production": 100.0,
            "content_amortization": 60.0,
            "content_liability_change": 10.0,
            "content_cash_payments": 90.0,
            "content_amortization_included_in_da": True,
            "content_cash_investment_excluded_from_capex": True,
        }

    def _applied(self):
        actuals = self._actuals()
        bridge = assess_accounting_bridge({"actuals": actuals}, canonical_archetype="media_streaming")
        self.assertTrue(bridge["applies_to_forecast"])
        profile = {"actuals": apply_accounting_bridge_to_actuals(actuals, bridge)}
        self.assertEqual(profile["actuals"]["capex"], 160.0)
        return actuals, bridge, profile

    def test_fixed_capex_assumption_still_propagates_bridge(self):
        actuals, bridge, profile = self._applied()
        interventions = []
        effective, verification = _verify_or_revert_accounting_bridge(
            profile,
            bridge,
            unadjusted_actuals=dict(actuals),
            assumptions=_bridge_assumptions(dep_amort_pct=0.20, fixed_capex_pct=0.07),
            horizon=2,
            interventions=interventions,
        )
        self.assertEqual(verification["status"], "verified")
        self.assertAlmostEqual(verification["fcff_delta_year1"], -90)
        self.assertTrue(effective["applies_to_forecast"])
        self.assertEqual(interventions, [])

    def test_misspecified_da_assumption_excludes_content_amort_and_reverts(self):
        actuals, bridge, profile = self._applied()
        interventions = []
        effective, verification = _verify_or_revert_accounting_bridge(
            profile,
            bridge,
            unadjusted_actuals=dict(actuals),
            assumptions=_bridge_assumptions(dep_amort_pct=0.05),
            horizon=2,
            interventions=interventions,
        )
        self.assertEqual(verification["status"], "verification_failed")
        self.assertFalse(verification["d_and_a_overlap_established"])
        self.assertIn("below content amortization", verification["note"])
        self.assertEqual(profile["actuals"], actuals)
        self.assertFalse(effective["applies_to_forecast"])
        self.assertTrue(effective["reverted"])
        self.assertEqual(interventions, ["accounting_bridge_reverted_verification_failed"])

    def test_final_revised_assumptions_fail_and_published_value_is_unadjusted(self):
        actuals, bridge, profile = self._applied()
        initial = _bridge_assumptions(dep_amort_pct=0.20, fixed_capex_pct=0.07)
        initial_verification = verify_accounting_bridge_effect(unadjusted_actuals=actuals, adjusted_actuals=profile["actuals"], bridge=bridge, assumptions=initial, horizon=2)
        self.assertEqual(initial_verification["status"], "verified")
        final = _bridge_assumptions(dep_amort_pct=0.05, fixed_capex_pct=0.07)
        effective, verification = _verify_or_revert_accounting_bridge(profile, bridge, unadjusted_actuals=actuals, assumptions=final, horizon=2, interventions=[])
        self.assertEqual(verification["status"], "verification_failed")
        self.assertFalse(effective["applies_to_forecast"])
        claims = {"diluted_shares": 100.0}
        baseline = consolidated_fcff_dcf(build_fcff_forecast(actuals, final, horizon=2), wacc=0.10, terminal_growth=0.02, claims=claims)
        effective_value = consolidated_fcff_dcf(build_fcff_forecast(profile["actuals"], final, horizon=2), wacc=0.10, terminal_growth=0.02, claims=claims)
        self.assertEqual(effective_value["outputs"]["value_per_share"], baseline["outputs"]["value_per_share"])

    def test_verification_uses_valuation_evidence(self):
        actuals, bridge, profile = self._applied()
        assumptions = _bridge_assumptions(dep_amort_pct=0.20, fixed_capex_pct=0.07)
        assumptions[0]["evidence_ids"] = ["e1"]
        _, verification = _verify_or_revert_accounting_bridge(
            profile, bridge, unadjusted_actuals=actuals, assumptions=assumptions, horizon=2, interventions=[], evidence_by_id={"e1": {"text": "source"}}
        )
        self.assertEqual(verification["status"], "verified")

    def test_unverifiable_bridge_also_reverts_because_only_verified_may_apply(self):
        bridge = {"archetype": "streaming", "applies_to_forecast": True, "content_investment_m": 90.0}
        unadjusted = {"capex": 70.0}
        profile = {"actuals": {"capex": 160.0}}
        interventions = []
        effective, verification = _verify_or_revert_accounting_bridge(
            profile,
            bridge,
            unadjusted_actuals=dict(unadjusted),
            assumptions=_bridge_assumptions(),
            horizon=2,
            interventions=interventions,
        )
        self.assertEqual(verification["status"], "not_comparable")
        self.assertEqual(profile["actuals"], unadjusted)
        self.assertFalse(effective["applies_to_forecast"])
        self.assertEqual(effective["revert_reason"], "not_comparable")
        self.assertEqual(interventions, ["accounting_bridge_reverted_not_comparable"])

    def test_verified_bridge_keeps_adjusted_actuals(self):
        actuals, bridge, profile = self._applied()
        interventions = []
        effective, verification = _verify_or_revert_accounting_bridge(
            profile,
            bridge,
            unadjusted_actuals=dict(actuals),
            assumptions=_bridge_assumptions(dep_amort_pct=0.20),
            horizon=2,
            interventions=interventions,
        )
        self.assertEqual(verification["status"], "verified")
        self.assertLess(verification["fcff_delta_year1"], 0.0)
        self.assertEqual(profile["actuals"]["capex"], 160.0)
        self.assertEqual(profile["actuals"]["content_investment_in_capex"], 90.0)
        self.assertTrue(effective["applies_to_forecast"])
        self.assertNotIn("reverted", effective)
        self.assertEqual(interventions, [])


class CanonicalArchetypeBridgeTests(unittest.TestCase):
    """The bridge is keyed on the canonical archetype, not depth-dependent free text."""

    @staticmethod
    def _profile(**overrides):
        actuals = {
            "revenue": 10000.0,
            "depreciation_amortization": 2200.0,
            "content_production": 2500.0,
            "content_amortization": 2000.0,
            "content_liability_change": 2000.0,
            "content_cash_payments": 500.0,
            "capex": 300.0,
            "capex_tangible": 300.0,
            "capex_intangible": 100.0,
            "content_amortization_included_in_da": True,
            "content_cash_investment_excluded_from_capex": True,
        }
        actuals.update(overrides)
        return {"actuals": actuals}

    def test_media_streaming_canonical_maps_to_streaming_regardless_of_free_text(self):
        classification = {"classification": "consumer goods business", "tags": ["consumer_goods"], "canonical_archetype": "media_streaming"}
        bridge = assess_accounting_bridge(self._profile(), classification)
        self.assertEqual(bridge["canonical_archetype"], "media_streaming")
        self.assertEqual(bridge["archetype"], "streaming")
        self.assertTrue(bridge["applies_to_forecast"])
        self.assertEqual(bridge["content_investment_m"], 500.0)

    def test_explicit_canonical_archetype_argument_wins(self):
        bridge = assess_accounting_bridge(self._profile(), {"classification": "port logistics", "tags": []}, canonical_archetype="media_streaming")
        self.assertEqual(bridge["archetype"], "streaming")
        self.assertEqual(bridge["canonical_archetype"], "media_streaming")

    def test_software_and_industrial_canonical_mappings(self):
        software = assess_accounting_bridge(self._profile(), {"classification": "subscription software", "tags": ["software"], "canonical_archetype": "software_saas"})
        self.assertEqual(software["archetype"], "software")
        self.assertEqual(software["canonical_archetype"], "software_saas")
        industrial = assess_accounting_bridge(self._profile(), {"classification": "industrial equipment", "tags": ["manufacturing"], "canonical_archetype": "industrial_equipment"})
        self.assertEqual(industrial["archetype"], "general")
        self.assertEqual(industrial["canonical_archetype"], "industrial_equipment")

    def test_fallback_computation_from_deterministic_label_and_tags(self):
        streaming = assess_accounting_bridge(self._profile(), {"classification": "media and content business", "tags": ["media"]})
        self.assertEqual(streaming["archetype"], "streaming")
        software = assess_accounting_bridge({"actuals": {}}, {"classification": "subscription software", "tags": ["software", "subscription"]})
        self.assertEqual(software["archetype"], "software")
        general = assess_accounting_bridge({"actuals": {}}, {"classification": "port logistics", "tags": []})
        self.assertEqual(general["archetype"], "general")

    def test_profile_classification_canonical_is_used_before_free_text(self):
        # Production wiring: research.business_model carries the descriptive label, while the
        # company classification stored on the profile carries the canonical archetype.
        profile = self._profile()
        profile["classification"] = {"archetype": "operating company", "canonical_archetype": "software_saas", "canonical_evidence": {}}
        bridge = assess_accounting_bridge(profile, {"classification": "subscription-based recurring revenue business", "tags": ["subscription"]})
        self.assertEqual(bridge["canonical_archetype"], "software_saas")
        self.assertEqual(bridge["archetype"], "software")
        profile["classification"]["canonical_archetype"] = "media_streaming"
        bridge = assess_accounting_bridge(profile, {"classification": "consumer goods business", "tags": ["consumer_goods"]})
        self.assertEqual(bridge["canonical_archetype"], "media_streaming")
        self.assertEqual(bridge["archetype"], "streaming")

    def test_ambiguous_subscription_label_without_profile_classification_is_software(self):
        bridge = assess_accounting_bridge(self._profile(), {"classification": "subscription-based recurring revenue business", "tags": ["subscription"]})
        self.assertEqual(bridge["archetype"], "software")
        self.assertEqual(bridge["canonical_archetype"], "software_saas")

    def test_classification_to_bridge_end_to_end_is_stable(self):
        streaming_evidence = [
            {
                "kind": "filing_excerpt",
                "evidence_id": "E1",
                "text": "BUSINESS Our revenues are primarily derived from monthly membership fees for streaming content to our members.",
            }
        ]
        streaming_ai = {"claims": [{"statement": "The company is a consumer goods business.", "evidence_ids": ["E1"]}]}
        streaming = classify_business(streaming_evidence, ai_business_payload=streaming_ai)
        self.assertEqual(streaming.canonical_archetype, "media_streaming")
        self.assertEqual(assess_accounting_bridge(self._profile(), streaming.as_dict())["archetype"], "streaming")

        software_evidence = [
            {
                "kind": "filing_excerpt",
                "evidence_id": "E2",
                "text": "OPERATIONS We license our products to customers and subscription revenue is recurring.",
            }
        ]
        software = classify_business(software_evidence)
        self.assertEqual(software.canonical_archetype, "software_saas")
        self.assertEqual(assess_accounting_bridge(self._profile(), software.as_dict())["archetype"], "software")

    def test_bridge_is_stable_across_repeated_calls_and_labels(self):
        profile = self._profile()
        variants = (
            {"classification": "media and content business", "tags": ["media"], "canonical_archetype": "media_streaming"},
            {"classification": "streaming entertainment", "tags": ["streaming"], "canonical_archetype": "media_streaming"},
            {"classification": "consumer goods business", "tags": ["consumer_goods"], "canonical_archetype": "media_streaming"},
        )
        results = [assess_accounting_bridge(profile, variant) for variant in variants]
        self.assertEqual({result["canonical_archetype"] for result in results}, {"media_streaming"})
        self.assertEqual({result["archetype"] for result in results}, {"streaming"})
        self.assertEqual({result["applies_to_forecast"] for result in results}, {True})
        self.assertEqual({result["content_investment_m"] for result in results}, {500.0})
        self.assertEqual(assess_accounting_bridge(profile, variants[0]), results[0])


if __name__ == "__main__":
    unittest.main()
