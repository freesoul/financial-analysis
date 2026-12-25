"""Valuation refusal robustness: missing material inputs refuse valuation, not the analysis.

Reproduces the live DE (Deere) failure mode: an unresolved total-debt claim makes the EV-to-equity
bridge refuse. The refusal is correct and must be preserved, but it must degrade the valuation to an
explicit refusal while the rest of the research pipeline completes.
"""

from __future__ import annotations

import unittest
from unittest.mock import patch

from invest.analysis.orchestrator import (
    _analysis_status,
    _build_profile_with_deferred_claim_refusal,
    _ensure_valuation_refusal,
    _run_isolated_factor_valuations,
    _value_company_with_refusal,
)
from invest.errors import ModelValidationError, ValidationError

DEBT_REFUSAL = "total_debt is missing/unresolved; refusing an EV-to-equity bridge rather than defaulting to zero"
RESEARCH = {
    "business_model": {"summary": "Equipment manufacturer."},
    "financial_position": {"facts": {"revenue": 1000.0}},
    "red_flags": {"assessment": {"status": "assessed"}},
}


def _company(**actuals_overrides):
    actuals = {
        "cash_and_equivalents": 500.0,
        "total_debt": 200.0,
        "diluted_shares": 100.0,
        "revenue": 1000.0,
        "operating_income": 120.0,
        "claim_statuses": {"cash_and_equivalents": "verified", "total_debt": "verified"},
    }
    actuals.update(actuals_overrides)
    return {
        "company_id": "de",
        "ticker": "DE",
        "entity_name": "Deere & Company",
        "reporting_currency": "USD",
        "valuation_currency": "USD",
        "share_ratio": 1.0,
        "actuals": actuals,
        "market": {"price": 100.0, "price_currency": "USD"},
    }


def _build_profile(company):
    return _build_profile_with_deferred_claim_refusal(
        company,
        {"archetype": "operating company"},
        {},
        company_id="de",
        ticker="DE",
    )


class ValuationEngineRefusalTests(unittest.TestCase):
    def _value(self):
        return _value_company_with_refusal(
            {"company_id": "de"},
            {"wacc": 0.08},
            base_assumptions=[],
            assumptions_fixture={},
            valuation_assumptions_all={},
            evidence_by_id={},
            peer_metrics={},
            ai_validation={},
            horizon=5,
        )

    def test_validation_error_becomes_refused_valuation_with_reason(self):
        with patch("invest.analysis.orchestrator.value_company", side_effect=ValidationError(DEBT_REFUSAL)):
            valuation = self._value()
        self.assertTrue(valuation["refused"])
        self.assertEqual(valuation["status"], "refused")
        self.assertEqual(valuation["refusal_reason"], DEBT_REFUSAL)
        self.assertEqual(valuation["refusal_reasons"], [DEBT_REFUSAL])
        self.assertIsNone(valuation["base_value_per_share"])
        self.assertEqual(valuation["methods"], [])

    def test_model_validation_error_is_also_a_refusal(self):
        with patch("invest.analysis.orchestrator.value_company", side_effect=ModelValidationError("missing forecast assumptions: revenue_growth")):
            valuation = self._value()
        self.assertTrue(valuation["refused"])
        self.assertIn("missing forecast assumptions", valuation["refusal_reason"])

    def test_satisfied_valuation_is_unaffected(self):
        expected = {"base_value_per_share": 123.0, "methods": [{"template_id": "consolidated_fcff_dcf"}]}
        with patch("invest.analysis.orchestrator.value_company", return_value=expected):
            valuation = self._value()
        self.assertIs(valuation, expected)
        self.assertNotIn("refused", valuation)

    def test_specialized_archetype_refusal_reason_is_preserved(self):
        message = "bank archetype requires common equity and an explicit ROE path; refusing generic DCF fallback"
        with patch("invest.analysis.orchestrator.value_company", side_effect=ValidationError(message)):
            valuation = self._value()
        self.assertTrue(valuation["refused"])
        self.assertEqual(valuation["refusal_reason"], f"specialized_archetype_inputs_missing:{message}")

    def test_non_validation_errors_still_propagate(self):
        with patch("invest.analysis.orchestrator.value_company", side_effect=TypeError("programming defect")), self.assertRaises(TypeError):
            self._value()

    def test_isolated_factor_refusal_is_recorded_without_aborting(self):
        dependencies = {
            "isolated_factor_simulations": {
                "oil_price": {
                    "scenario_id": "S1",
                    "description": "Oil price shock",
                    "factor_shocks": {"oil_price": 0.1},
                    "schedule_reporting_currency": {"lines": {"revenue": {"values": [0.01]}}},
                    "simulation": {"edge_contributions": []},
                }
            }
        }
        profile = {"reporting_to_valuation_rate": 1.0, "reporting_currency": "USD", "valuation_currency": "USD"}
        with patch("invest.analysis.orchestrator.value_company", side_effect=ValidationError(DEBT_REFUSAL)):
            impacts = _run_isolated_factor_valuations(
                profile=profile,
                cost_cap={"wacc": 0.08},
                base_assumptions=[],
                assumptions_fixture={},
                evidence_by_id={},
                peer_metrics={},
                ai_validation={},
                horizon=5,
                dependencies=dependencies,
                base_valuation={"base_value_per_share": 10.0, "base_forecast": {"rows": [{"fcff": 1.0}]}},
            )
        self.assertEqual(impacts["oil_price"]["status"], "valuation_refused")
        self.assertEqual(impacts["oil_price"]["refusal_reason"], DEBT_REFUSAL)
        self.assertFalse(impacts["oil_price"]["affects_valuation"])


class DeferredClaimProfileTests(unittest.TestCase):
    def test_missing_total_debt_builds_profile_with_explicit_claim_refusal(self):
        profile, refusal = _build_profile(_company(total_debt=None, claim_statuses={"cash_and_equivalents": "verified", "total_debt": "missing_unresolved"}))
        self.assertEqual(refusal, DEBT_REFUSAL)
        # The observation stays missing: it is never rewritten as a zero.
        self.assertIsNone(profile["actuals"]["total_debt"])
        self.assertIsNone(profile["claims"]["total_debt"])
        self.assertAlmostEqual(profile["claims"]["excess_cash"], 500.0)
        self.assertTrue(profile["claims"]["refused"])
        self.assertTrue(profile["claims"]["bridge_conditional"])
        self.assertIn("total_debt", profile["claims"]["unresolved_claims"])
        self.assertEqual(profile["claims"]["claim_statuses"]["total_debt"], "missing_unresolved")
        self.assertEqual(profile["claims"]["refusal_reason"], DEBT_REFUSAL)
        self.assertEqual(profile["claims"]["valuation_status"], "refused_unresolved_claims")

    def test_missing_cash_builds_profile_with_excess_cash_unresolved(self):
        profile, refusal = _build_profile(_company(cash_and_equivalents=None, claim_statuses={"cash_and_equivalents": "missing_unresolved", "total_debt": "verified"}))
        self.assertIn("cash_and_equivalents is missing/unresolved", refusal)
        self.assertIsNone(profile["actuals"]["cash_and_equivalents"])
        self.assertIsNone(profile["claims"]["cash_and_equivalents"])
        self.assertIsNone(profile["claims"]["excess_cash"])

    def test_satisfied_claim_bridge_is_unaffected(self):
        profile, refusal = _build_profile(_company())
        self.assertIsNone(refusal)
        self.assertFalse(profile["claims"].get("refused", False))
        self.assertAlmostEqual(profile["claims"]["total_debt"], 200.0)
        self.assertAlmostEqual(profile["claims"]["excess_cash"], 500.0)

    def test_other_profile_validation_errors_still_propagate(self):
        company = _company(diluted_shares=None)
        with self.assertRaises(ValidationError):
            _build_profile(company)


class AnalysisStatusTests(unittest.TestCase):
    def test_price_and_research_present_with_refused_valuation_is_partial(self):
        status = _analysis_status(
            price_available=True,
            valuation_refused=True,
            point_estimate_justified=False,
            research=RESEARCH,
            financial_package={"company_inputs": {"actuals": {"revenue": 1000.0, "operating_income": 120.0}}},
            market={},
            valuation_refusal_reason=DEBT_REFUSAL,
        )
        self.assertEqual(status["status"], "partial")
        self.assertEqual(status["reason"], DEBT_REFUSAL)
        self.assertEqual(sorted(status["sections_present"]), sorted(RESEARCH))

    def test_refused_without_reason_gets_consistent_refusal_reason(self):
        valuation = {"refused": True, "base_value_per_share": 10.0}
        _ensure_valuation_refusal(valuation)
        self.assertTrue(valuation["refused"])
        self.assertEqual(valuation["refusal_reason"], "valuation_refused_without_reason")

    def test_empty_valuation_gets_no_base_value_reason(self):
        valuation = {"base_value_per_share": None}
        _ensure_valuation_refusal(valuation)
        self.assertTrue(valuation["refused"])
        self.assertEqual(valuation["refusal_reason"], "valuation_produced_no_base_value")


if __name__ == "__main__":
    unittest.main()
