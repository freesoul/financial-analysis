"""Milestone 7.5.2B mandatory hand-solvable reconciliation and claim regression tests."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from invest.analysis.financial_reconciliation import (
    assess_capital_claims,
    extract_filing_claim_text_evidence,
    extract_filing_text_numeric_observations,
    reconcile_financial_statements,
)
from invest.analysis.specialized_financials import extract_reit_ffo_affo
from invest.analysis.statement_components import assess_statement_components
from invest.portfolio.expected_returns import valuation_publication
from invest.statements.inline_statements import assess_statement_completeness


def _package(actuals: dict, *, history: list | None = None, currency: str = "USD") -> dict:
    return {
        "company_inputs": {
            "actuals": actuals,
            "history": history
            if history is not None
            else [
                {"period_end": "2024-12-31", "metrics": {"operating_cash_flow": actuals.get("operating_cash_flow", 1.0)}},
                {"period_end": "2025-12-31", "metrics": {"operating_cash_flow": actuals.get("operating_cash_flow", 1.0)}},
            ],
        },
        "reporting_currency": currency,
        "financial_data_quality": {
            "annual_report_date": "2025-12-31",
            "statement_reconciliation": {
                "status": "reconciled",
                "checks": [{"identity": "Assets = Liabilities + Equity", "status": "reconciled"}],
                "material_differences": [],
                "derived_observations": [],
            },
        },
    }


def _industrial_actuals(**overrides) -> dict:
    actuals = {
        "revenue": 100.0,
        "operating_income": 20.0,
        "net_income": 10.0,
        "assets": 500.0,
        "liabilities": 300.0,
        "total_liabilities": 300.0,
        "equity": 200.0,
        "stockholders_equity": 200.0,
        "cash_and_equivalents": 50.0,
        "short_term_investments": 10.0,
        "operating_cash_flow": 30.0,
        "capex": 5.0,
        "depreciation_amortization": 8.0,
        "shares_outstanding": 100.0,
        "total_debt": 20.0,
        "minority_interest": 0.0,
        "preferred_stock": 0.0,
        "lease_liabilities": 0.0,
    }
    actuals.update(overrides)
    return actuals


class ReconciliationHierarchyTests(unittest.TestCase):
    def test_01_direct_disclosed_liabilities_reconcile(self):
        result = reconcile_financial_statements(_industrial_actuals())
        self.assertEqual(result["balance_sheet_grade"], "A")
        self.assertTrue(result["independent_reconciliation_ready"])
        self.assertEqual(result["liability_reconciliation"]["status"], "directly_verified")
        self.assertEqual(result["status"], "reconciled")

    def test_02_independently_reconstructed_liability_subtotals_reconcile(self):
        actuals = _industrial_actuals()
        actuals.pop("total_liabilities")
        actuals.pop("liabilities")
        actuals["total_current_liabilities"] = 100.0
        actuals["total_noncurrent_liabilities"] = 200.0
        result = reconcile_financial_statements(actuals)
        self.assertEqual(result["balance_sheet_grade"], "B")
        self.assertTrue(result["independent_reconciliation_ready"])
        self.assertEqual(result["liability_reconciliation"]["value_m"], 300.0)
        self.assertEqual(result["liability_reconciliation"]["status"], "independently_derived")
        self.assertEqual(result["liability_reconciliation"]["basis"], "independent_component_reconstruction")

    def test_03_identity_derived_liabilities_cannot_verify_their_own_identity(self):
        actuals = _industrial_actuals()
        actuals.pop("total_liabilities")
        actuals.pop("liabilities")
        actuals.pop("total_current_liabilities", None)
        result = reconcile_financial_statements(actuals)
        self.assertEqual(result["balance_sheet_grade"], "D")
        self.assertFalse(result["independent_reconciliation_ready"])
        self.assertTrue(result["liability_reconciliation"]["derived_from_identity"])
        check = next(row for row in result["checks"] if row["check"] == "balance_sheet_identity_only_derivation")
        self.assertEqual(check["status"], "not_independent_circular")
        self.assertTrue(check["circular"])

    def test_04_missing_liability_observation_does_not_become_zero(self):
        actuals = _industrial_actuals()
        for key in ("total_liabilities", "liabilities", "total_current_liabilities", "total_noncurrent_liabilities"):
            actuals.pop(key, None)
        actuals.pop("assets", None)
        actuals.pop("equity", None)
        actuals.pop("stockholders_equity", None)
        result = reconcile_financial_statements(actuals)
        self.assertEqual(result["balance_sheet_grade"], "E")
        self.assertIsNone(result["liability_reconciliation"]["value_m"])
        self.assertEqual(result["liability_reconciliation"]["status"], "missing_and_unresolved")

    def test_14_stale_observation_cannot_override_current_disclosure(self):
        actuals = _industrial_actuals(minority_interest=25.0)
        actuals["claim_evidence"] = {"minority_interest": {"status": "stale", "value_m": 25.0, "basis": "superseded older balance-sheet observation"}}
        actuals["claim_statuses"] = {"minority_interest": "stale"}
        claims = assess_capital_claims(_package(actuals))
        self.assertEqual(claims["claims"]["minority_interest"]["status"], "stale")
        self.assertIn("minority_interest", claims["unresolved_priority_claims"])
        completeness = assess_statement_completeness(_package(actuals))
        self.assertFalse(completeness["conventional_fcff_valuation_ready"])

    def test_18_incorrect_financial_scale_is_rejected(self):
        # Text extractor requires explicit millions scale; bare numbers are not trusted.
        self.assertEqual(extract_filing_text_numeric_observations("Short-term investments 5,070 665").get("short_term_investments"), None)
        okay = extract_filing_text_numeric_observations("(in millions) Short-term investments 5,070 665")
        self.assertEqual(okay["short_term_investments"]["value_m"], 5070.0)
        # A 1000x scale error produces a material difference, never silent acceptance.
        actuals = _industrial_actuals(total_liabilities=300000.0)
        result = reconcile_financial_statements(actuals)
        self.assertEqual(result["balance_sheet_grade"], "E")
        self.assertFalse(result["independent_reconciliation_ready"])
        self.assertTrue(result["material_differences"])


class CapitalClaimsAndBridgeTests(unittest.TestCase):
    def test_05_authorized_but_unissued_preferred_creates_no_deduction(self):
        text = "Stockholders' equity: Preferred stock, $0.001 par value; 100 shares authorized; none issued and outstanding; Common stock"
        evidence = extract_filing_claim_text_evidence(text)
        self.assertEqual(evidence["preferred_stock"]["status"], "explicitly_zero")
        actuals = _industrial_actuals()
        actuals.pop("preferred_stock")
        actuals["claim_evidence"] = {"preferred_stock": evidence["preferred_stock"]}
        actuals["claim_statuses"] = {"preferred_stock": "verified_zero"}
        claims = assess_capital_claims(_package(actuals))
        self.assertEqual(claims["claims"]["preferred_stock"]["status"], "explicitly_zero")
        self.assertEqual(claims["claims"]["preferred_stock"]["value_m"], 0.0)
        self.assertNotIn("preferred_stock_deduction_m", claims["equity_bridge"]["components"])

    def test_06_outstanding_preferred_reduces_common_equity_once(self):
        actuals = _industrial_actuals(preferred_stock=50.0)
        claims = assess_capital_claims(_package(actuals))
        self.assertEqual(claims["claims"]["preferred_stock"]["value_m"], 50.0)
        self.assertEqual(claims["equity_bridge"]["components"]["preferred_stock_deduction_m"], 50.0)
        self.assertEqual(claims["equity_bridge"]["book_conservative_common_equity_m"], 150.0)

    def test_07_minority_interest_deducted_once(self):
        actuals = _industrial_actuals(minority_interest=30.0, equity_including_nci=230.0)
        claims = assess_capital_claims(_package(actuals))
        self.assertEqual(claims["claims"]["minority_interest"]["value_m"], 30.0)
        self.assertEqual(claims["equity_bridge"]["components"]["minority_interest_deduction_m"], 30.0)
        self.assertEqual(claims["equity_bridge"]["book_conservative_common_equity_m"], 200.0)

    def test_08_parent_attributable_and_consolidated_scope_remain_distinct(self):
        actuals = _industrial_actuals(
            stockholders_equity=100.0,
            equity=100.0,
            minority_interest=30.0,
            total_debt=20.0,
        )
        actuals["equity_including_nci"] = 130.0
        actuals["total_liabilities"] = 300.0
        actuals["liabilities"] = 300.0
        actuals["assets"] = 430.0
        result = reconcile_financial_statements(actuals)
        self.assertEqual(result["balance_sheet_grade"], "A")
        check = next(row for row in result["checks"] if row["check"] == "equity_parent_nci_reconciles_to_total_equity")
        self.assertEqual(check["status"], "reconciled")
        self.assertIn(result["equity_basis"], {"reported_total_equity_including_nci", "reported_parent_equity_plus_nci"})

    def test_09_financial_debt_subtotal_not_added_to_own_components(self):
        actuals = _industrial_actuals(
            total_debt=100.0,
            current_financial_debt=40.0,
            long_term_financial_debt=60.0,
        )
        claims = assess_capital_claims(_package(actuals))
        components = claims["equity_bridge"]["components"]
        self.assertEqual(components.get("financial_debt_deduction_m"), 100.0)
        self.assertNotIn("current_debt_deduction_m", components)
        self.assertNotIn("long_term_debt_deduction_m", components)
        result = reconcile_financial_statements(actuals)
        debt_check = next(row for row in result["checks"] if row["check"] == "debt_total_equals_current_plus_long_term")
        self.assertEqual(debt_check["status"], "reconciled")

    def test_10_absent_financial_debt_cannot_be_replaced_by_total_liabilities(self):
        actuals = _industrial_actuals()
        actuals.pop("total_debt")
        claims = assess_capital_claims(_package(actuals))
        self.assertEqual(claims["claims"]["financial_debt"]["status"], "missing_and_unresolved")
        self.assertIsNone(claims["claims"]["financial_debt"]["value_m"])
        self.assertEqual(claims["claims"]["total_liabilities"]["economic_treatment"], "balance_sheet_reconciliation_only_not_valuation_debt")
        completeness = assess_statement_completeness(_package(actuals))
        self.assertFalse(completeness["verified_financial_debt"])
        self.assertFalse(completeness["verified_cash_and_debt"])
        self.assertFalse(completeness["enterprise_valuation_ready"])

    def test_11_combined_cash_and_investments_not_counted_twice(self):
        actuals = _industrial_actuals(
            cash_and_equivalents=100.0,
            short_term_investments=50.0,
            cash_and_investments=150.0,
            cash_and_investments_basis="derived_cash_plus_reported_short_term_investments",
        )
        actuals["derived_metrics"] = {"cash_and_investments": "cash_and_equivalents + short_term_investments"}
        claims = assess_capital_claims(_package(actuals))
        components = claims["equity_bridge"]["components"]
        self.assertEqual(components.get("cash_and_investments_addition_m"), 150.0)
        self.assertNotIn("cash_addition_m", components)
        self.assertNotIn("short_term_investments_addition_m", components)
        self.assertTrue(claims["equity_bridge"]["double_count_controls"]["combined_cash_and_investments_not_added_with_components"])

    def test_12_restricted_cash_not_treated_as_unrestricted_excess_cash(self):
        actuals = _industrial_actuals(cash_and_equivalents=100.0, restricted_cash=30.0)
        claims = assess_capital_claims(_package(actuals))
        self.assertEqual(claims["claims"]["restricted_cash"]["value_m"], 30.0)
        self.assertEqual(claims["equity_bridge"]["components"]["restricted_cash_excluded_m"], 30.0)
        self.assertEqual(claims["claims"]["restricted_cash"]["economic_treatment"], "exclude_restricted_cash_from_unrestricted_excess_cash")

    def test_13_lease_liabilities_not_deducted_twice(self):
        included = _industrial_actuals(
            total_debt=100.0,
            lease_liabilities=30.0,
            debt_includes_finance_leases=True,
        )
        claims_included = assess_capital_claims(_package(included))
        self.assertEqual(claims_included["claims"]["lease_liabilities"]["economic_treatment"], "already_included_in_financial_debt")
        self.assertNotIn("lease_liability_deduction_m", claims_included["equity_bridge"]["components"])

        us_gaap_operating = _industrial_actuals(
            total_debt=100.0,
            lease_liabilities=30.0,
            operating_lease_liabilities=30.0,
            debt_includes_finance_leases=False,
            lease_policy="US_GAAP_operating_expense_finance_lease_debt",
        )
        claims_operating = assess_capital_claims(_package(us_gaap_operating))
        self.assertIn("operating_expense_not_ev_claim", claims_operating["claims"]["lease_liabilities"]["economic_treatment"])
        self.assertNotIn("lease_liability_deduction_m", claims_operating["equity_bridge"]["components"])

    def test_15_multiple_immaterial_claims_can_be_material_in_aggregate(self):
        actuals = _industrial_actuals(total_debt=100.0, minority_interest=100.0, preferred_stock=100.0)
        claims = assess_capital_claims(_package(actuals), valuation={"base_equity_value": 1000.0})
        materiality = claims["materiality"]
        self.assertFalse(materiality["claims"]["financial_debt"]["material_under_legacy_15pct_equity_threshold"])
        self.assertFalse(materiality["claims"]["minority_interest"]["material_under_legacy_15pct_equity_threshold"])
        self.assertFalse(materiality["claims"]["preferred_stock"]["material_under_legacy_15pct_equity_threshold"])
        self.assertTrue(materiality["legacy_aggregate_material"])

    def test_16_increased_unresolved_liabilities_cannot_increase_conservative_common_equity(self):
        low = _industrial_actuals(preferred_stock=10.0)
        high = _industrial_actuals(preferred_stock=30.0)
        floor_low = assess_capital_claims(_package(low))["equity_bridge"]["book_conservative_common_equity_m"]
        floor_high = assess_capital_claims(_package(high))["equity_bridge"]["book_conservative_common_equity_m"]
        self.assertEqual(floor_low, 190.0)
        self.assertEqual(floor_high, 170.0)
        self.assertLessEqual(floor_high, floor_low)
        unresolved = _industrial_actuals()
        unresolved.pop("preferred_stock")
        unresolved["claim_evidence"] = {"preferred_stock": {"status": "missing_and_unresolved", "basis": "not disclosed"}}
        unresolved["claim_statuses"] = {"preferred_stock": "missing_unresolved"}
        floor_unresolved = assess_capital_claims(_package(unresolved))["equity_bridge"]["book_conservative_common_equity_m"]
        self.assertIsNone(floor_unresolved)

    def test_17_consistent_currency_translation_preserves_economic_valuation(self):
        from invest.analysis.translation import assess_translation_treatment

        usd = _industrial_actuals()
        eur = _industrial_actuals()
        doc_usd = {
            "identity": {"ticker": "US", "cik": "1", "exchange": "NYSE"},
            "market": {"price_currency": "USD"},
            "financial_package": _package(usd, currency="EUR"),
        }
        doc_usd["financial_package"]["fx_translation"] = {"status": "verified", "rate": 1.1, "source": "recorded_fx"}
        doc_usd["financial_package"]["financial_data_quality"]["annual_filing"] = {"form": "10-K"}
        treatment = assess_translation_treatment(document=doc_usd, financial_package=doc_usd["financial_package"], valuation={"currency": "USD"})
        self.assertTrue(treatment["fx"]["required"])
        self.assertTrue(treatment["fx"]["verified"])
        self.assertFalse(treatment["blocking"])
        self.assertEqual(treatment["currencies"]["reporting"], "EUR")
        self.assertEqual(treatment["currencies"]["valuation"], "USD")
        # Same accounting ratios after consistent currency conversion.
        claims_usd = assess_capital_claims(_package(usd, currency="USD"))
        claims_eur = assess_capital_claims(_package(eur, currency="EUR"))
        self.assertEqual(claims_usd["equity_bridge"]["ready"], claims_eur["equity_bridge"]["ready"])
        self.assertEqual(claims_usd["equity_bridge"]["book_conservative_common_equity_m"], claims_eur["equity_bridge"]["book_conservative_common_equity_m"])

    def test_19_unbounded_material_claims_prevent_authoritative_publication(self):
        actuals = _industrial_actuals()
        actuals.pop("minority_interest")
        actuals["claim_evidence"] = {"minority_interest": {"status": "missing_and_unresolved", "basis": "undisclosed"}}
        actuals["claim_statuses"] = {"minority_interest": "missing_unresolved"}
        claims = assess_capital_claims(_package(actuals))
        self.assertFalse(claims["equity_bridge"]["ready"])
        self.assertIn("minority_interest", claims["unresolved_priority_claims"])
        completeness = assess_statement_completeness(_package(actuals))
        self.assertFalse(completeness["conventional_fcff_valuation_ready"])
        document = {
            "financial_package": _package(actuals),
            "valuation": {"base_value_per_share": 10.0, "valuation_status": "conditional_on_unresolved_claims"},
            "eligibility": {"point_estimate_publishable": False, "conditional_valuation": True},
        }
        publication = valuation_publication(document)
        self.assertFalse(publication["publishable"])
        self.assertEqual(publication["status"], "withheld")

    def test_20_justified_immaterial_claim_preserves_explicit_disclosure(self):
        embedded = "Other current assets include short-term investments of $25 million."
        evidence = extract_filing_claim_text_evidence(embedded)["short_term_investments"]
        self.assertEqual(evidence["status"], "already_included_elsewhere")
        actuals = _industrial_actuals()
        actuals.pop("short_term_investments")
        actuals["claim_evidence"] = {"short_term_investments": {**evidence, "source": "annual_filing_text"}}
        actuals["claim_statuses"] = {"short_term_investments": "already_included_elsewhere"}
        claims = assess_capital_claims(_package(actuals))
        claim = claims["claims"]["short_term_investments"]
        self.assertEqual(claim["status"], "already_included_elsewhere")
        self.assertIn("other current assets", claim["evidence_basis"].lower())
        self.assertNotIn("short_term_investments", claims["unresolved_priority_claims"])
        self.assertEqual(
            claims["claims"]["short_term_investments"]["economic_treatment"], "include_separately_disclosed_short_term_investments_once; avoid adding if combined cash_and_investments used"
        )

    def test_21_missing_eligibility_status_never_grants_portfolio_authorization(self):
        publication = valuation_publication({"valuation": {"base_value_per_share": 10.0}})
        self.assertFalse(publication["publishable"])
        self.assertEqual(publication["status"], "missing_publication_evidence")
        empty = valuation_publication({})
        self.assertFalse(empty["publishable"])
        self.assertEqual(empty["status"], "no_valuation")


class BusinessModelAndSpecializedTests(unittest.TestCase):
    def test_22_bank_readiness_does_not_depend_on_industrial_capex(self):
        bank = {
            "revenue": 100.0,
            "operating_income": 30.0,
            "net_income": 20.0,
            "assets": 1000.0,
            "liabilities": 900.0,
            "total_liabilities": 900.0,
            "equity": 100.0,
            "stockholders_equity": 100.0,
            "cash_and_equivalents": 200.0,
            "operating_cash_flow": 40.0,
            "total_debt": 150.0,
            "shares_outstanding": 10.0,
            "customer_deposits": 700.0,
            "loans_and_advances_to_customers": 600.0,
            "debt_securities": 120.0,
            "interest_income": 50.0,
            "preferred_stock": 0.0,
            "minority_interest": 0.0,
        }
        completeness = assess_statement_completeness(_package(bank))
        self.assertEqual(completeness["business_model"], "bank")
        self.assertTrue(completeness["cash_flow_complete"])
        self.assertTrue(completeness["historical_cash_flow_analysis_ready"])
        self.assertTrue(completeness["specialized_methodology_ready"])
        self.assertFalse(completeness["conventional_fcff_applicable"])
        self.assertNotIn("capex", completeness["missing_observations"])
        self.assertNotIn("depreciation_amortization", completeness["missing_observations"])

    def test_23_reit_method_readiness_requires_appropriate_evidence(self):
        reit = {
            "revenue": 200.0,
            "operating_income": 80.0,
            "net_income": 50.0,
            "assets": 2000.0,
            "liabilities": 1200.0,
            "total_liabilities": 1200.0,
            "equity": 800.0,
            "stockholders_equity": 800.0,
            "cash_and_equivalents": 100.0,
            "cash_and_investments": 100.0,
            "operating_cash_flow": 120.0,
            "depreciation_amortization": 60.0,
            "total_debt": 900.0,
            "shares_outstanding": 100.0,
            "minority_interest": 0.0,
            "preferred_stock": 0.0,
        }
        without_ffo = assess_statement_completeness(_package(reit))
        self.assertEqual(without_ffo["business_model"], "reit")
        self.assertFalse(without_ffo["specialized_methodology_ready"])
        self.assertIn("ffo", without_ffo["specialized_methodology_missing"])
        reit_with_ffo = dict(reit, ffo=140.0, affo=150.0)
        with_ffo = assess_statement_completeness(_package(reit_with_ffo))
        self.assertTrue(with_ffo["specialized_methodology_ready"])
        ffo_text = (
            "FUNDS FROM OPERATIONS AVAILABLE TO COMMON STOCKHOLDERS (in millions) Years ended December 31, 2025 "
            "FFO available to common stockholders $ 3,860.3 $ 3,467.7 FFO per common share $ 4.25 $ 4.01 "
            "ADJUSTED FUNDS FROM OPERATIONS AVAILABLE TO COMMON STOCKHOLDERS (in millions) Years ended December 31, 2025 "
            "AFFO available to common stockholders $ 3,885.9 $ 3,621.4 AFFO per common share $ 4.28 $ 4.19"
        )
        extracted = extract_reit_ffo_affo(ffo_text)
        self.assertTrue(extracted["found"])
        self.assertEqual(extracted["ffo_available_to_common_m"], 3860.3)
        self.assertEqual(extracted["affo_available_to_common_m"], 3885.9)

    def test_24_production_and_isolated_stage_share_financial_conclusions(self):
        from invest.dev.stages import run_stage

        package = _package(_industrial_actuals())
        direct = assess_statement_components(package)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "frozen.json"
            path.write_text(
                json.dumps(
                    {
                        "results": [
                            {
                                "schema": "m7_5_2b_test",
                                "ticker": "TEST",
                                "mode": "statements_only",
                                "as_of": "2026-12-25",
                                "identity": {"ticker": "TEST"},
                                "market": {"ticker": "TEST"},
                                "research": {},
                                "financial_package": package,
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            isolated = run_stage("financials", ticker="TEST", evidence=path, offline=True, mode="recompute")
        isolated_components = isolated["outputs"]["statement_components"]
        self.assertEqual(isolated_components["completeness"]["status"], direct["completeness"]["status"])
        self.assertEqual(
            isolated_components["completeness"]["balance_sheet_reconciliation_grade"],
            direct["completeness"]["balance_sheet_reconciliation_grade"],
        )
        self.assertEqual(isolated_components["completeness"]["conventional_fcff_valuation_ready"], direct["completeness"]["conventional_fcff_valuation_ready"])
        self.assertFalse(isolated["outputs"]["recomputation"]["executed"] is False)
        self.assertEqual(isolated["api_calls"], 0)
        self.assertEqual(isolated["ai_calls"], 0)


if __name__ == "__main__":
    unittest.main()
