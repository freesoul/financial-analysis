"""Final targeted correctness regression tests for Milestone 7.3.6.1 (Items 1-4).

Offline and deterministic. Uses existing committed live artifacts and recorded REIT intermediate
inputs; no live acquisition or AI calls.
"""

from __future__ import annotations

import copy
import json
import unittest
from datetime import date
from pathlib import Path

from invest.analysis.eligibility import assess_eligibility
from invest.analysis.financials import _extract_6k_row
from invest.analysis.guidance import build_structured_guidance
from invest.analysis.orchestrator import (
    _acquire_specialized_inputs,
    _apply_publication_gate,
    _value_company_with_refusal,
)
from invest.analysis.reporting import render_company_report, render_comparison_table
from invest.portfolio.security_assessment import build_security_assessment
from invest.valuation.inputs import build_profile
from invest.valuation.methods import claims_with_modeled_dilution

ROOT = Path(__file__).resolve().parents[2]
ADBE_ARTIFACT = ROOT / "docs/audit/m7_3_6_1_regression_ADBE.json"
REIT_FIXTURE = Path(__file__).with_name("fixtures") / "m7_3_6_1_reit_recorded_inputs.json"
REIT_CAP = {
    "fx_rates": {},
    "damodaran": {"ctryprem": {"mature_market_erp": 0.045, "country_table": {}}},
    "risk_free_rates": {"USD": {"value_pct": 4.0}},
}


def _withheld_result() -> dict:
    return {
        "ticker": "TEST",
        "identity": {"name": "Test Co"},
        "as_of": "2026-12-20T00:00:00Z",
        "market": {"price": 100.0, "price_currency": "USD"},
        "profile": {"valuation_currency": "USD"},
        "analysis_status": {"status": "complete", "label": "Complete", "reason": "published"},
        "point_estimate_justified": True,
        "point_estimate_refusal_reasons": [],
        "base_value_per_share_published": 149.4,
        "base_value_per_share_conditional": 149.4,
        "valuation": {
            "valuation_currency": "USD",
            "base_value_per_share": 149.4,
            "base_upside_downside_pct": 49.4,
            "methods": [{"template_id": "consolidated_fcff_dcf", "applicable": True, "outputs": {"value_per_share": 149.4}, "warnings": [], "refusal_reasons": []}],
        },
        "valuation_model": {
            "valuation_range": {"low": 120.0, "base": 149.4, "high": 170.0, "basis": "scenarios/methods"},
            "scenarios": {
                "base": {"value_per_share": 149.4, "upside_downside_pct": 49.4, "value_change_vs_base_per_share": 0.0},
                "bear": {"value_per_share": 120.0, "upside_downside_pct": 20.0, "value_change_vs_base_per_share": -29.4},
            },
            "investment_attractiveness": {
                "base_upside_downside_pct": 49.4,
                "bear_upside_downside_pct": 20.0,
                "bull_upside_downside_pct": 70.0,
                "external_target": 140.0,
                "internal_vs_external_pct": 6.7,
                "note": "Attractiveness is reported separately from confidence.",
            },
        },
        "external_analyst_comparison": {
            "comparison": {
                "difference": {
                    "external_target_consensus": 140.0,
                    "internal_value_per_share": 149.4,
                    "internal_vs_external_pct": 6.7,
                    "difference_per_share": 9.4,
                    "direction": "above",
                }
            }
        },
        "eligibility": {
            "point_estimate_publishable": False,
            "valuation_mathematically_computed": True,
            "valuation_financially_defensible": True,
            "forecast_economically_supported": True,
            "conditional_valuation": True,
            "analytical_blockers": [],
            "manual_review_required": True,
        },
    }


class PublicationConsistencyTests(unittest.TestCase):
    """Authoritative valuation-derived headline fields are withheld consistently."""

    def test_headline_json_markdown_table_and_downstream_withheld(self):
        result = _withheld_result()
        gated = _apply_publication_gate(result)
        self.assertIsNone(gated["base_value_per_share_published"])
        self.assertIsNone(gated["valuation"]["base_value_per_share"])
        self.assertIsNone(gated["valuation"]["base_upside_downside_pct"])
        self.assertIsNone(gated["valuation_model"]["valuation_range"])
        self.assertTrue(gated["valuation_model"]["investment_attractiveness"]["withheld"])
        self.assertIsNone(gated["valuation_model"]["investment_attractiveness"]["base_upside_downside_pct"])
        for row in gated["valuation_model"]["scenarios"].values():
            self.assertIsNone(row["value_per_share"])
            self.assertIsNone(row["upside_downside_pct"])
            self.assertTrue(row["diagnostic_only"])
        diff = gated["external_analyst_comparison"]["comparison"]["difference"]
        self.assertIsNone(diff["internal_vs_external_pct"])
        self.assertIsNone(diff["internal_value_per_share"])
        self.assertTrue(diff["internal_comparison_withheld"])
        self.assertEqual(diff["external_target_consensus"], 140.0)
        diagnostic = gated["diagnostic_valuation"]
        self.assertEqual(diagnostic["base_value_per_share"], 149.4)
        self.assertEqual(diagnostic["base_upside_downside_pct"], 49.4)
        self.assertFalse(diagnostic["authoritative_publication"])
        self.assertTrue(gated["publication"]["authoritative_valuation_fields_withheld"])

        report = render_company_report(gated)
        self.assertIn("Base intrinsic value:** withheld (diagnostic only)", report)
        self.assertIn("Upside/(downside):** withheld (diagnostic only)", report)
        self.assertIn("Diagnostic valuation calculations — not publishable as authoritative", report)
        self.assertIn("internal-vs-external valuation comparison withheld", report)
        self.assertIn("Attractiveness note: withheld", report)
        self.assertNotIn("Upside/(downside):** +49.4%", report)

        table = render_comparison_table([gated])
        row = next(line for line in table.splitlines() if line.startswith("| TEST"))
        self.assertIn("withheld (diagnostic)", row)
        self.assertIn("diagnostic_only_not_publishable", row)
        self.assertNotIn("49.4%", row)

        assessment = build_security_assessment({"ticker": "TEST", "issuer_id": "test"}, gated)
        intrinsic = assessment["components"]["intrinsic_valuation"]
        self.assertEqual(intrinsic["state"], "unavailable")
        self.assertEqual(intrinsic["reason"], "diagnostic_valuation_only_not_publishable")
        self.assertEqual(intrinsic["diagnostic_value_per_share"], 149.4)

    def test_existing_live_artifacts_have_no_published_upside_when_withheld(self):
        artifacts = [ROOT / f"docs/audit/m7_3_6_1_regression_{ticker}.json" for ticker in ("ADBE", "ASML", "TSM")]
        checked = 0
        for path in artifacts:
            if not path.exists():
                continue
            data = json.loads(path.read_text())
            result = (data.get("results") or [None])[0]
            if not result:
                continue
            eligibility = result.get("eligibility") or {}
            if eligibility.get("point_estimate_publishable") is not False:
                continue
            gated = _apply_publication_gate(copy.deepcopy(result))
            self.assertIsNone(gated.get("base_value_per_share_published"))
            self.assertIsNone((gated.get("valuation") or {}).get("base_upside_downside_pct"))
            report = render_company_report(gated)
            self.assertIn("withheld (diagnostic only)", report)
            header = report.splitlines()[2]
            self.assertNotRegex(header, r"Upside/\(downside\):\*\* [+-]?\d")
            checked += 1
        self.assertGreaterEqual(checked, 1, "expected at least one existing artifact with withheld publication")


class EligibilityInvariantTests(unittest.TestCase):
    """Allocation eligibility must imply a publishable defensible point estimate."""

    def _inputs(self, **overrides):
        base = {
            "evidence_count": 8,
            "research": {"business_model": {"name": "x"}, "financial_position": {"facts": {"revenue": 1}}},
            "financial_data_quality": {"annual_filing": {"form": "10-K"}},
            "valuation": {"base_value_per_share": 100.0, "methods": [{"template_id": "x"}], "refused": False},
            "claims_bounds": {},
            "economic_validation": {},
            "adversarial": {},
            "peers": {"baskets": {"x": {"adequate": True}}},
            "confidence": {},
            "stability": None,
            "provenance": {"actuals": {key: 1 for key in ("revenue", "operating_income", "cash_and_equivalents", "total_debt", "diluted_shares")}},
        }
        base.update(overrides)
        return base

    def test_conditional_valuation_blocks_allocation_but_preserves_risk_eligibility(self):
        inputs = self._inputs()
        inputs["provenance"] = {**inputs["provenance"], "claims": {"bridge_conditional": True}}
        result = assess_eligibility(**inputs)
        self.assertTrue(result["valuation_financially_defensible"])
        self.assertTrue(result["eligible_for_portfolio_risk_analysis"])
        self.assertFalse(result["point_estimate_publishable"])
        self.assertFalse(result["eligible_for_valuation_driven_allocation"])
        self.assertTrue(result["eligibility_invariants"]["allocation_implies_point_estimate_publishable"])

    def test_refused_valuation_and_material_failures_cannot_be_allocation_eligible(self):
        cases = [
            {"valuation": {"base_value_per_share": 100.0, "methods": [{"template_id": "x"}], "refused": True}},
            {"economic_validation": {"material_validation_failures": ["unsubstantiated_capex_pct_revenue_departure"]}},
            {"economic_validation": {"forecast_checks": [{"status": "material_failure", "name": "test"}]}},
            {"claims_bounds": {"point_estimate_refused": True}},
        ]
        for overrides in cases:
            result = assess_eligibility(**self._inputs(**overrides))
            self.assertFalse(result["point_estimate_publishable"])
            self.assertFalse(result["eligible_for_valuation_driven_allocation"])
            self.assertFalse(result["eligible_for_portfolio_risk_analysis"])

    def test_allocation_implies_publishable_in_result(self):
        result = assess_eligibility(**self._inputs())
        self.assertTrue(result["eligible_for_valuation_driven_allocation"])
        self.assertTrue(result["point_estimate_publishable"])


class ShareCountAndGuidanceFreshnessTests(unittest.TestCase):
    """Current shares replace stale weighted average; ended guidance is superseded or hidden."""

    def test_diluted_share_row_extracted_from_release_columns(self):
        text = (
            "Three Months Ended\nNovember 27, 2026\nNovember 28, 2025\nTwelve Months Ended\nNovember 27, 2026\nNovember 28, 2025\nShares used to compute diluted net income per share 388 417 399 427\n"
        )
        row = _extract_6k_row(
            text,
            [r"Shares used to compute diluted net income per share"],
            annual_end=date(2025, 11, 28),
            filing_date=date(2026, 12, 9),
        )
        self.assertIsNotNone(row)
        self.assertTrue(row["is_annual_full_year"])
        self.assertAlmostEqual(row["current_q"], 388.0)
        self.assertAlmostEqual(row["current_ytd"], 399.0)
        self.assertAlmostEqual(row["prior_ytd"], 427.0)

    def test_profile_uses_current_share_count_and_does_not_apply_buybacks_twice(self):
        actuals = {
            "revenue": 1000.0,
            "operating_income": 200.0,
            "net_income": 150.0,
            "cash_and_equivalents": 100.0,
            "total_debt": 50.0,
            "diluted_shares": 399.0,
            "shares_outstanding": 410.5,
            "share_basis": "diluted_weighted_average_from_earnings_release",
            "share_count_bridge": {"prior_diluted_shares": 427.0},
            "claim_statuses": {
                "cash_and_equivalents": "verified",
                "total_debt": "verified",
                "diluted_shares": "verified",
                "finance_lease_liabilities": "verified",
                "minority_interest": "verified",
                "preferred_stock": "verified",
                "operating_lease_liabilities": "verified",
                "short_term_investments": "verified",
            },
        }
        company = {
            "company_id": "x",
            "ticker": "X",
            "reporting_currency": "USD",
            "valuation_currency": "USD",
            "actuals": actuals,
            "market": {"price": 100.0, "price_currency": "USD"},
        }
        profile = build_profile(company, {"archetype": "operating company"}, REIT_CAP, company_id="x", ticker="X")
        self.assertAlmostEqual(profile["shares"], 399.0)
        bridge = profile["share_count_bridge"]
        self.assertEqual(bridge["valuation_denominator_shares"], 399.0)
        self.assertEqual(bridge["prior_diluted_shares"], 427.0)
        self.assertIn("buyback", bridge["buyback_double_count_policy"].lower())
        claims = {"diluted_shares": 399.0}
        forecast = {"sbc_treatment": {"sbc_added_back_to_fcff": False}, "rows": [{"share_dilution_pct": -0.02}]}
        self.assertEqual(claims_with_modeled_dilution(claims, forecast)["diluted_shares"], 399.0)
        forecast_sbc = {"sbc_treatment": {"sbc_added_back_to_fcff": True}, "rows": [{"share_dilution_pct": -0.02}]}
        # Negative net share change (buyback) is not applied to the denominator under this policy.
        self.assertEqual(claims_with_modeled_dilution(claims, forecast_sbc)["diluted_shares"], 399.0)

    def test_expired_q4_fy2026_guidance_superseded_by_recorded_actuals(self):
        if not ADBE_ARTIFACT.exists():
            self.skipTest("existing ADBE artifact unavailable")
        artifact = json.loads(ADBE_ARTIFACT.read_text())
        result = artifact["results"][0]
        financial_package = copy.deepcopy(result["financial_package"])
        prelim = financial_package["financial_data_quality"].setdefault("earnings_release_preliminary", {})
        prelim["latest_quarter"] = {
            "date": "2026-11-27",
            "revenue_m": 6866.0,
            "operating_income_m": 2418.0,
            "diluted_shares_m": 388.0,
        }
        prelim["ttm"] = {
            "period_end": "2026-11-27",
            "revenue_m": 26642.0,
            "operating_income_m": 9428.0,
            "diluted_shares_m": 399.0,
        }
        guidance = build_structured_guidance(
            {"evidence": result.get("evidence") or [], "financial_package": financial_package},
            as_of="2026-12-20T23:59:59+00:00",
            currency="USD",
            subject_id="ADBE",
        )
        forward_periods = {row.get("period") for row in (guidance.get("by_metric") or {}).values()}
        self.assertNotIn("Q42026", forward_periods)
        self.assertNotIn("FY2026", forward_periods)
        self.assertTrue(forward_periods)
        superseded = [c for c in guidance["commitments"] if c.get("superseded_by_actual")]
        by_key = {(c.get("metric"), c.get("period")): c for c in superseded}
        self.assertEqual(by_key[("revenue", "Q42026")]["actual"], 6866.0)
        self.assertEqual(by_key[("revenue", "Q42026")]["status"], "missed")
        self.assertEqual(by_key[("diluted_share_count", "Q42026")]["actual"], 388.0)
        self.assertEqual(by_key[("diluted_share_count", "FY2026")]["actual"], 399.0)
        self.assertEqual(by_key[("diluted_share_count", "FY2026")]["status"], "met")
        self.assertEqual(by_key[("revenue", "FY2026")]["actual"], 26642.0)
        self.assertGreaterEqual(guidance["historical_accuracy"]["evaluated"], 4)

    def test_prior_weighted_average_not_used_when_current_diluted_actual_present(self):
        # Guard test: share bridge records prior weighted average separately and current numerator 399.
        actuals = {"diluted_shares": 399.0, "shares_outstanding": 410.5, "share_basis": "diluted_weighted_average_from_earnings_release"}
        company = {
            "company_id": "x",
            "ticker": "X",
            "reporting_currency": "USD",
            "valuation_currency": "USD",
            "actuals": {**actuals, "revenue": 1000.0, "operating_income": 200.0, "cash_and_equivalents": 100.0, "total_debt": 0.0},
            "market": {"price": 10.0, "price_currency": "USD"},
        }
        profile = build_profile(company, {"archetype": "operating company"}, REIT_CAP, company_id="x", ticker="X")
        self.assertEqual(profile["shares"], 399.0)
        self.assertNotEqual(profile["shares"], 427.0)


class ReitProductionPathTests(unittest.TestCase):
    """Exercise production REIT valuation/scenario/sensitivity/report paths with recorded inputs."""

    @classmethod
    def setUpClass(cls):
        cls.fixture = json.loads(REIT_FIXTURE.read_text())

    def _profile(self, name: str):
        row = self.fixture[name]
        company = {
            "company_id": row["company_id"],
            "ticker": row["ticker"],
            "reporting_currency": row.get("reporting_currency", "USD"),
            "valuation_currency": "USD",
            "actuals": row["actuals"],
            "market": row["market"],
        }
        if "reit_inputs" in row:
            company["reit_inputs"] = row["reit_inputs"]
        profile = build_profile(company, {"archetype": "equity REIT"}, REIT_CAP, company_id=row["company_id"], ticker=row["ticker"])
        financial_package = {"company_inputs": {"actuals": row["actuals"], "history": []}, "financial_data_quality": {}}
        _acquire_specialized_inputs("equity REIT", profile, financial_package)
        return profile

    def _value(self, profile: dict, assumptions: dict):
        return _value_company_with_refusal(
            profile,
            {"wacc": 0.08, "cost_of_equity": 0.09},
            base_assumptions=[{"metric": "revenue_growth", "values": [0.02] * 5}, {"metric": "ebit_margin", "values": [0.2] * 5}],
            assumptions_fixture={"assumptions": assumptions, "scenarios": {"base": {}}},
            valuation_assumptions_all={"scenarios": {"base": {}}},
            evidence_by_id={},
            peer_metrics={},
            ai_validation={},
            horizon=5,
        )

    def test_o_missing_affo_inputs_become_named_refusal_and_render(self):
        profile = self._profile("O")
        result = self._value(profile, {"affo_multiple": [12.0], "noi_cap_rate": [0.07]})
        self.assertTrue(result.get("refused"))
        self.assertIsNone(result.get("base_value_per_share"))
        reason = str(result.get("refusal_reason") or result.get("refusal_reasons"))
        self.assertIn("requires", reason.lower())
        self.assertTrue(result.get("methodology_audit"))
        report = render_company_report(
            {
                "ticker": "O",
                "identity": {"name": "Realty Income"},
                "market": profile,
                "profile": profile,
                "valuation": result,
                "valuation_model": {},
                "point_estimate_justified": False,
                "point_estimate_refusal_reasons": result.get("refusal_reasons") or [reason],
                "eligibility": {"point_estimate_publishable": False, "valuation_available": False},
                "market_price_reference": profile.get("price"),
            }
        )
        self.assertIn("withheld", report.lower())
        self.assertIn("point estimate", report.lower())

    def test_o_missing_reit_assumptions_named_refusal(self):
        profile = self._profile("O")
        result = self._value(profile, {})
        self.assertTrue(result.get("refused"))
        reason = str(result.get("refusal_reason") or "")
        self.assertIn("affo_multiple", reason)
        self.assertIn("noi_cap_rate", reason)
        self.assertTrue(result.get("methodology_audit"))
        self.assertNotIn("KeyError", reason)

    def test_vici_success_path_has_scenarios_sensitivity_and_renders(self):
        profile = self._profile("VICI")
        result = self._value(profile, {"affo_multiple": [12.0], "noi_cap_rate": [0.07]})
        self.assertFalse(result.get("refused"))
        self.assertIsNotNone(result.get("base_value_per_share"))
        self.assertTrue(result.get("methods"))
        self.assertIn("base", result.get("scenarios") or {})
        self.assertIn("affo_multiple", result.get("sensitivity") or {})
        self.assertIn("nav_cap_rate", result.get("sensitivity") or {})
        self.assertTrue(result.get("methodology_audit"))
        report = render_company_report(
            {
                "ticker": "VICI",
                "identity": {"name": "VICI Properties"},
                "market": {"price": profile.get("price"), "price_currency": "USD"},
                "profile": profile,
                "valuation": result,
                "valuation_model": {"scenarios": result.get("scenarios") or {}},
                "eligibility": {"point_estimate_publishable": True, "valuation_available": True},
            }
        )
        self.assertIn("Investment Research Report", report)
        self.assertIn("VICI", report)


if __name__ == "__main__":
    unittest.main()
