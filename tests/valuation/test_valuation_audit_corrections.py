"""Regression tests for the independent M6 valuation audit corrections and preserved frozen results."""

import json
import unittest
from pathlib import Path

from invest.cases.stock_valuation import _fallback_assumptions
from invest.cases.valuation_report import build_valuation_report
from invest.errors import ValidationError
from invest.valuation.consistency import check_balance_claims
from invest.valuation.engine import normalized_terminal_fcff
from invest.valuation.forecasting import build_fcff_forecast
from invest.valuation.general import consolidated_fcff_dcf, reverse_dcf_fcff
from invest.valuation.inputs import build_claims
from invest.valuation.specialized import bank_residual_income

ROOT = Path(__file__).resolve().parents[1] if (Path(__file__).resolve().parents[1] / "src" / "invest").is_dir() else Path(__file__).resolve().parents[2]
FROZEN_REPORT = ROOT / "fixtures" / "real" / "valuation" / "live_valuation_report_frozen_m6.json"


def _forecast_row(fcff=100.0, revenue=1000.0, margin=0.30, tax=0.21):
    return {
        "year": 5,
        "revenue": revenue,
        "adjusted_revenue": revenue,
        "ebit_margin": margin,
        "cash_tax_rate": tax,
        "fcff": fcff,
        "share_dilution_pct": 0.0,
    }


class ClaimsAndDriversTests(unittest.TestCase):
    """Unit tests for claim bridges, SBC policy, reverse solving and dependency flow semantics."""

    def test_missing_material_claim_refuses_bridge_instead_of_zero(self):
        actuals = {"cash_and_equivalents": 100.0, "claim_statuses": {"cash_and_equivalents": "verified"}}
        with self.assertRaises(ValidationError):
            build_claims(actuals, 10.0)

    def test_us_gaap_operating_lease_is_operating_expense_and_finance_lease_is_debt(self):
        actuals = {
            "cash_and_equivalents": 100.0,
            "short_term_investments": 20.0,
            "total_debt": 40.0,
            "operating_lease_liabilities": 20.0,
            "finance_lease_liabilities": 60.0,
            "debt_includes_finance_leases": False,
            "reporting_standard": "US_GAAP",
            "minority_interest": 0.0,
            "preferred_stock": 0.0,
            "claim_statuses": {
                "cash_and_equivalents": "verified",
                "short_term_investments": "verified",
                "total_debt": "verified",
                "operating_lease_liabilities": "verified",
                "finance_lease_liabilities": "verified",
                "minority_interest": "verified_zero",
                "preferred_stock": "verified_zero",
                "nonoperating_assets": "unavailable_assumed_zero",
                "other_claims": "unavailable_assumed_zero",
            },
        }
        claims = build_claims(actuals, 10.0)
        self.assertAlmostEqual(claims["excess_cash"], 120.0)
        self.assertAlmostEqual(claims["total_debt"], 40.0)
        self.assertAlmostEqual(claims["leases"], 60.0)  # finance lease only; operating lease is not EV debt
        self.assertAlmostEqual(claims["operating_lease_liabilities"], 20.0)

    def test_finance_lease_already_embedded_in_total_debt_not_double_counted(self):
        actuals = {
            "cash_and_equivalents": 100.0,
            "total_debt": 130.0,
            "operating_lease_liabilities": 60.0,
            "finance_lease_liabilities": 8.0,
            "debt_includes_finance_leases": True,
            "claim_statuses": {
                "cash_and_equivalents": "verified",
                "total_debt": "verified",
                "finance_lease_liabilities": "verified",
                "operating_lease_liabilities": "verified",
                "minority_interest": "missing_unresolved",
                "preferred_stock": "missing_unresolved",
                "short_term_investments": "missing_unresolved",
            },
        }
        claims = build_claims(actuals, 10.0)
        self.assertAlmostEqual(claims["total_debt"], 130.0)
        self.assertAlmostEqual(claims["leases"], 0.0)

    def test_ifrs_lease_liability_is_debt_claim(self):
        actuals = {
            "cash_and_equivalents": 100.0,
            "total_debt": 200.0,
            "lease_liabilities": 50.0,
            "reporting_standard": "IFRS",
            "claim_statuses": {
                "cash_and_equivalents": "verified",
                "total_debt": "verified",
                "lease_liabilities": "verified",
                "short_term_investments": "missing_unresolved",
                "minority_interest": "missing_unresolved",
                "preferred_stock": "missing_unresolved",
            },
        }
        claims = build_claims(actuals, 10.0)
        self.assertAlmostEqual(claims["leases"], 50.0)

    def test_preferred_stock_is_deducted_in_equity_bridge(self):
        forecast = {"rows": [_forecast_row(fcff=100.0)]}
        base_claims = {
            "excess_cash": 10.0,
            "nonoperating_assets": 0.0,
            "total_debt": 20.0,
            "leases": 0.0,
            "minority_interest": 0.0,
            "preferred_stock": 0.0,
            "other_claims": 0.0,
            "diluted_shares": 10.0,
        }
        preferred_claims = {**base_claims, "preferred_stock": 50.0}
        base = consolidated_fcff_dcf(forecast, wacc=0.10, terminal_growth=0.03, claims=base_claims)
        prefer = consolidated_fcff_dcf(forecast, wacc=0.10, terminal_growth=0.03, claims=preferred_claims)
        self.assertAlmostEqual(base["outputs"]["equity_value"] - prefer["outputs"]["equity_value"], 50.0)
        self.assertAlmostEqual(base["outputs"]["value_per_share"] - prefer["outputs"]["value_per_share"], 5.0)
        bridge = check_balance_claims(
            enterprise_value=prefer["outputs"]["enterprise_value"],
            excess_cash=10.0,
            nonoperating_assets=0.0,
            total_debt=20.0,
            leases=0.0,
            minority_interest=0.0,
            preferred_stock=50.0,
            other_claims=0.0,
            equity_value=prefer["outputs"]["equity_value"],
        )
        self.assertTrue(bridge[0]["passed"])

    def test_normalized_terminal_fcff_has_single_growth_step(self):
        rows = [_forecast_row(fcff=180.0, revenue=1000.0, margin=0.30, tax=0.21)]
        normalized = normalized_terminal_fcff(rows, 0.03, terminal_margin=0.30, terminal_roi=0.15, tax_rate=0.21)
        expected_normalized = 1000.0 * 0.30 * (1.0 - 0.21) * (1.0 - 0.03 / 0.15)
        self.assertAlmostEqual(normalized, expected_normalized)
        valuation = consolidated_fcff_dcf(
            {"rows": rows},
            wacc=0.10,
            terminal_growth=0.03,
            claims={"excess_cash": 0.0, "total_debt": 0.0, "diluted_shares": 1.0},
            terminal_fcff_override=normalized,
        )
        expected_tv = expected_normalized * 1.03 / (0.10 - 0.03)
        self.assertAlmostEqual(valuation["discounting"]["terminal_value"], expected_tv)
        self.assertAlmostEqual(valuation["discounting"]["terminal_value"], normalized * (1.03 / 0.07))

    def test_transient_revenue_dependency_does_not_permanently_reset_base_revenue(self):
        assumptions = [
            {"assumption_id": "g", "metric": "revenue_growth", "values": [0.0, 0.0], "provenance": "independent_forecast", "rationale": "flat"},
            {"assumption_id": "m", "metric": "ebit_margin", "values": [0.30, 0.30], "provenance": "independent_forecast", "rationale": "constant"},
            {"assumption_id": "t", "metric": "cash_tax_rate", "values": [0.21, 0.21], "provenance": "independent_forecast", "rationale": "tax"},
            {"assumption_id": "d", "metric": "dep_amort_pct_revenue", "values": [0.03, 0.03], "provenance": "independent_forecast", "rationale": "da"},
            {"assumption_id": "c", "metric": "capex_pct_revenue", "values": [0.03, 0.03], "provenance": "independent_forecast", "rationale": "capex"},
            {"assumption_id": "n", "metric": "nwc_pct_incremental_revenue", "values": [0.02, 0.02], "provenance": "independent_forecast", "rationale": "nwc"},
        ]
        actuals = {"revenue": 1000.0, "operating_income": 300.0, "cash_tax_rate": 0.21, "depreciation_amortization": 30.0, "capex": 30.0}
        schedule = {"lines": {"revenue": {"values": [-100.0, 0.0]}}}
        forecast = build_fcff_forecast(actuals, assumptions, horizon=2, dependency_schedule=schedule, scenario="shock")
        first = forecast["rows"][0]
        second = forecast["rows"][1]
        self.assertAlmostEqual(first["revenue"], 1000.0)
        self.assertAlmostEqual(first["adjusted_revenue"], 900.0)
        self.assertAlmostEqual(first["ebit"], 300.0 - 100.0 * 0.30)
        self.assertAlmostEqual(second["revenue"], 1000.0)  # base level not reset permanently
        self.assertAlmostEqual(second["adjusted_revenue"], 1000.0)


class CorrectedRealValuationTests(unittest.TestCase):
    """Integration regressions comparing preserved original M6 values with audited corrections."""

    @classmethod
    def setUpClass(cls):
        cls.report = build_valuation_report()
        cls.frozen = json.loads(FROZEN_REPORT.read_text(encoding="utf-8")) if FROZEN_REPORT.exists() else None

    def test_original_frozen_valuations_preserved_for_comparison(self):
        self.assertIsNotNone(self.frozen)
        expected_old = {
            "microsoft": 297.43,
            "ferrari": 399.11,
            "xom": 126.29,
            "delta": 84.61,
            "tsmc": 128.04,
            "salesforce": 169.25,
            "jpmorgan": 302.91,
            "vici": 28.37,
            "caterpillar": 264.17,
        }
        for cid, value in expected_old.items():
            self.assertAlmostEqual(self.frozen["companies"][cid]["base_value_per_share"], value, delta=0.02)
        # corrected report is a new set of values/fingerprints, original artifact untouched
        self.assertEqual(self.report["manifest"]["fingerprint"], "52476631885fc837df4844ba62cbc4dd87fb42ae9bdb97fc108b51ff6c6ea8bc")

    def test_material_corrections_change_valuations_with_explanations(self):
        old = self.frozen["companies"]
        new = self.report["companies"]
        expected_pairs = {
            "microsoft": (297.43, 284.98),
            "ferrari": (399.11, 294.02),
            "xom": (126.29, 122.59),
            "delta": (84.61, 64.30),
            "tsmc": (128.04, 125.34),
            "salesforce": (169.25, 167.36),
            "jpmorgan": (302.91, 183.53),
            "caterpillar": (264.17, 183.49),
        }
        for cid, (previous, corrected) in expected_pairs.items():
            self.assertAlmostEqual(old[cid]["base_value_per_share"], previous, delta=0.02)
            self.assertAlmostEqual(new[cid]["base_value_per_share"], corrected, delta=0.02)
            self.assertNotAlmostEqual(previous, corrected, places=2)
        self.assertAlmostEqual(old["vici"]["base_value_per_share"], new["vici"]["base_value_per_share"], places=2)
        self.assertAlmostEqual(old["vici"]["base_nav_per_share"], 28.6805, places=3)
        self.assertAlmostEqual(new["vici"]["base_nav_per_share"], 27.4957, places=3)

    def test_stale_facts_removed_and_current_facts_used(self):
        jpm = self.report["companies"]["jpmorgan"]
        self.assertAlmostEqual(jpm["claims"]["total_debt"], 499_982.0)
        self.assertAlmostEqual(jpm["claims"]["preferred_stock"], 20_045.0)
        self.assertAlmostEqual(jpm["profile"]["actuals"]["interest_expense"], 20_192.0)
        self.assertAlmostEqual(jpm["profile"]["actuals"]["cash_and_equivalents"], 343_338.0)
        xom = self.report["companies"]["xom"]
        self.assertAlmostEqual(xom["profile"]["shares"], 4166.763453, places=4)
        self.assertAlmostEqual(xom["claims"]["total_debt"], 37_300.0)
        self.assertAlmostEqual(xom["claims"]["minority_interest"], 7_240.0)
        vici = self.report["companies"]["vici"]
        self.assertIsNone(vici["profile"]["actuals"].get("operating_income"))
        self.assertIsNone(vici["profile"]["actuals"].get("capex"))
        # fixture metadata for non-TSMC cases should have no stale facts recorded
        inputs = json.loads((ROOT / "fixtures" / "real" / "valuation" / "company_inputs.json").read_text())
        self.assertNotIn("diluted_shares", inputs["companies"]["xom"]["facts"])
        self.assertNotIn("operating_income", inputs["companies"]["vici"]["facts"])
        self.assertNotIn("capex", inputs["companies"]["vici"]["facts"])
        for cid in ("microsoft", "ferrari", "xom", "delta", "salesforce", "jpmorgan", "vici", "caterpillar"):
            company = inputs["companies"][cid]
            report_date = company["annual_filing"]["report_date"]
            allowed_years = {report_date[:4], str(int(report_date[:4]) - 1), str(int(report_date[:4]) + 1)}
            for metric, fact in company.get("facts", {}).items():
                self.assertIn(
                    fact["period_end"][:4],
                    allowed_years,
                    f"{cid}:{metric} period {fact['period_end']} inconsistent with report {report_date}",
                )

    def test_ferrari_total_capex_and_ai_accounting_correction(self):
        ferrari = self.report["companies"]["ferrari"]
        actuals = ferrari["profile"]["actuals"]
        self.assertAlmostEqual(actuals["capex_tangible"], 485.21, places=2)
        self.assertAlmostEqual(actuals["capex_intangible"], 457.976, places=2)
        self.assertAlmostEqual(actuals["capex"], 943.186, places=2)
        capex_assumption = next(row for row in ferrari["assumptions"] if row["metric"] == "capex_pct_revenue")
        self.assertAlmostEqual(capex_assumption["values"][0], 0.1361, places=3)
        self.assertIn("accounting_correction", capex_assumption)
        self.assertAlmostEqual(capex_assumption["accounting_correction"]["scale"], 1.9439, places=3)
        self.assertTrue(
            any("capex_accounting_correction" in warning for warning in (ferrari.get("ai_validation") or {}).get("warnings", []))
            or any("accounting_correction" in row for row in ferrari.get("assumptions", []))
        )

    def test_us_gaap_lease_and_claim_bridge_corrections(self):
        ms = self.report["companies"]["microsoft"]["claims"]
        self.assertAlmostEqual(ms["total_debt"], 40_294.0)
        self.assertAlmostEqual(ms["leases"], 66_594.0)
        self.assertAlmostEqual(ms["operating_lease_liabilities"], 21_925.0)
        delta = self.report["companies"]["delta"]["claims"]
        self.assertAlmostEqual(delta["total_debt"], 13_308.0)
        self.assertAlmostEqual(delta["leases"], 0.0)
        self.assertAlmostEqual(delta["operating_lease_liabilities"], 6_162.0)
        xom = self.report["companies"]["xom"]["claims"]
        self.assertAlmostEqual(xom["leases"], 0.0)  # embedded finance lease in total debt
        self.assertAlmostEqual(xom["total_debt"], 37_300.0)
        salesforce = self.report["companies"]["salesforce"]["claims"]
        self.assertAlmostEqual(salesforce["leases"], 535.0)
        self.assertAlmostEqual(salesforce["operating_lease_liabilities"], 2_737.0)
        vici = self.report["companies"]["vici"]["claims"]
        self.assertAlmostEqual(vici["minority_interest"], 424.947)
        self.assertAlmostEqual(vici["leases"], 862.845)

    def test_missing_claim_statuses_are_explicit_and_not_silent_zero(self):
        for cid in ("microsoft", "ferrari", "xom", "delta", "salesforce", "caterpillar"):
            claims = self.report["companies"][cid]["claims"]
            self.assertIn("claim_statuses", claims)
            self.assertTrue(any("claim_status:" in warning for warning in claims["warnings"]))
            self.assertEqual(claims["claim_statuses"]["nonoperating_assets"], "unavailable_assumed_zero")
            self.assertEqual(claims["claim_statuses"]["other_claims"], "unavailable_assumed_zero")
            self.assertIn(claims["claim_statuses"]["minority_interest"], {"verified", "verified_zero", "missing_unresolved", "missing_immaterial", "unavailable_assumed_zero"})
        # JPM has verified preferred and minority zero; cash is current
        jpm = self.report["companies"]["jpmorgan"]["claims"]
        self.assertEqual(jpm["claim_statuses"]["preferred_stock"], "verified")
        self.assertEqual(jpm["claim_statuses"]["minority_interest"], "verified_zero")

    def test_peer_valuation_refuses_fewer_than_three_credible_peers(self):
        for cid in ("microsoft", "ferrari", "xom", "delta", "tsmc", "salesforce"):
            methods = [m for m in self.report["companies"][cid]["methods"] if m["template_id"] == "peer_valuation"]
            for method in methods:
                self.assertFalse(method.get("applicable", True))
                self.assertEqual(method.get("outputs"), {})
                self.assertTrue(any("fewer_than_3" in reason for reason in method.get("refusal_reasons", [])))

    def test_financial_institution_beta_policy_and_preferred_equity(self):
        jpm = self.report["companies"]["jpmorgan"]
        cc = jpm["cost_of_capital"]
        self.assertAlmostEqual(cc["company_beta"], 1.042920, places=5)
        self.assertAlmostEqual(cc["selected_beta"], cc["company_beta"], places=6)
        self.assertIn("financial_institution_company_equity_beta", cc["beta_choice_basis"])
        self.assertLess(cc["bottom_up_beta"]["relevered_beta"], 0.65)
        self.assertTrue(any("financial_institution_beta_policy" in warning for warning in cc["warnings"]))
        method = next(item for item in jpm["methods"] if item["template_id"] == "bank_residual_income")
        calc = method["calculations"]
        self.assertIn("book_value_common_equity", calc.get("inputs", calc))
        self.assertAlmostEqual(calc["book_value_common_equity"], 362_438.0 - 20_045.0, places=1)

    def test_beta_policy_blends_divergent_noisy_peer_beta(self):
        ferrari = self.report["companies"]["ferrari"]["cost_of_capital"]
        self.assertGreater(ferrari["selected_beta"], ferrari["bottom_up_beta"]["relevered_beta"])
        self.assertLess(ferrari["selected_beta"], ferrari["company_beta"])
        self.assertIn("credibility-weighted beta", ferrari["beta_choice_basis"])
        delta = self.report["companies"]["delta"]["cost_of_capital"]
        self.assertIn("credibility-weighted beta", delta["beta_choice_basis"])
        self.assertIn("250bp", delta["cost_of_debt"]["basis"])
        self.assertTrue(any("interest_expense_missing" in warning for warning in delta["warnings"]))

    def test_real_dcf_terminal_value_has_single_growth_application(self):
        for cid in ("microsoft", "ferrari", "xom", "delta", "tsmc", "salesforce", "caterpillar"):
            company = self.report["companies"][cid]
            method = next(item for item in company["methods"] if item["template_id"] == "consolidated_fcff_dcf")
            self.assertGreater(method["calculations"]["discounting"]["terminal_value"], 0.0)
        # explicit numeric check for Microsoft from report stored inputs
        ms = self.report["companies"]["microsoft"]
        last = ms["base_forecast"]["rows"][-1]
        fixture = json.loads((ROOT / "fixtures" / "real" / "valuation" / "valuation_assumptions.json").read_text())["companies"]["microsoft"]
        normalized_ms = normalized_terminal_fcff(
            ms["base_forecast"]["rows"],
            fixture["terminal_growth"],
            terminal_margin=fixture.get("terminal_margin"),
            terminal_roi=fixture["terminal_roi"],
            tax_rate=last["cash_tax_rate"],
        )
        method = next(item for item in ms["methods"] if item["template_id"] == "consolidated_fcff_dcf")
        expected_tv = normalized_ms * (1.0 + fixture["terminal_growth"]) / (ms["cost_of_capital"]["wacc"] - fixture["terminal_growth"])
        self.assertAlmostEqual(method["calculations"]["discounting"]["terminal_value"], expected_tv, places=2)

    def test_high_growth_valuation_has_no_hardcoded_gross_margin_branch(self):
        salesforce = self.report["companies"]["salesforce"]
        self.assertFalse(any(method["template_id"] == "high_growth_valuation" for method in salesforce["methods"]))
        source = (ROOT / "src" / "invest" / "valuation" / "engine.py").read_text(encoding="utf-8")
        self.assertNotIn('if cid == "salesforce"', source)
        self.assertNotIn("gross_margin_path = [0.85]", source)

    def test_sbc_cash_expense_policy_is_consistent(self):
        assumptions = [
            {"assumption_id": "g", "metric": "revenue_growth", "values": [0.1], "provenance": "independent_forecast", "rationale": "g"},
            {"assumption_id": "m", "metric": "ebit_margin", "values": [0.2], "provenance": "independent_forecast", "rationale": "m"},
            {"assumption_id": "t", "metric": "cash_tax_rate", "values": [0.24], "provenance": "independent_forecast", "rationale": "t"},
            {"assumption_id": "d", "metric": "dep_amort_pct_revenue", "values": [0.05], "provenance": "independent_forecast", "rationale": "d"},
            {"assumption_id": "c", "metric": "capex_pct_revenue", "values": [0.06], "provenance": "independent_forecast", "rationale": "c"},
            {"assumption_id": "n", "metric": "nwc_pct_incremental_revenue", "values": [0.05], "provenance": "independent_forecast", "rationale": "n"},
            {"assumption_id": "s", "metric": "sbc_pct_revenue", "values": [0.02], "provenance": "independent_forecast", "rationale": "s"},
            {"assumption_id": "x", "metric": "share_dilution_pct", "values": [0.01], "provenance": "independent_forecast", "rationale": "x"},
        ]
        actuals = {"revenue": 1000.0, "operating_income": 200.0, "cash_tax_rate": 0.24, "depreciation_amortization": 50.0, "capex": 60.0, "sbc": 20.0}
        forecast = build_fcff_forecast(actuals, assumptions, horizon=1)
        self.assertFalse(forecast["sbc_treatment"]["sbc_added_back_to_fcff"])
        self.assertEqual(forecast["sbc_treatment"]["policy"], "sbc_as_expense_no_addback")
        self.assertFalse(forecast["sbc_treatment"]["share_dilution_applied_to_denominator"])
        self.assertEqual(forecast["rows"][0]["sbc_addback"], 0.0)
        # report companies hold current share denominator and disclose the policy
        for cid in ("microsoft", "ferrari", "delta", "tsmc", "salesforce"):
            company = self.report["companies"][cid]
            self.assertEqual(company["base_forecast"]["sbc_treatment"]["policy"], "sbc_as_expense_no_addback")
            self.assertAlmostEqual(company["claims"]["diluted_shares"], company["profile"]["shares"])

    def test_reverse_dcf_margin_and_growth_reprices_full_model(self):
        for cid in ("microsoft", "ferrari", "delta"):
            company = self.report["companies"][cid]
            fixture = json.loads((ROOT / "fixtures" / "real" / "valuation" / "valuation_assumptions.json").read_text())["companies"][cid]
            base_rows = json.loads(json.dumps(company["assumptions"]))
            claims = company["claims"]
            for unknown, metric in (("growth_shift", "revenue_growth"), ("margin_shift", "ebit_margin")):
                solution = (company.get("reverse_dcf") or {}).get(unknown, {})
                self.assertTrue(solution.get("solved"), f"{cid}:{unknown} should solve")
                param = float(solution["implied_parameter"])
                rows = json.loads(json.dumps(base_rows))
                for row in rows:
                    row["evidence_ids"] = []
                    row["provenance"] = "independent_forecast"
                    if row["metric"] == metric:
                        row["values"] = [float(v) + param for v in row["values"]]
                forecast = build_fcff_forecast(company["profile"]["actuals"], rows, horizon=5)
                terminal_margin = fixture.get("terminal_margin")
                if unknown == "margin_shift" and terminal_margin is not None:
                    terminal_margin = min(0.95, max(0.001, float(terminal_margin) + param))
                override = normalized_terminal_fcff(
                    forecast["rows"],
                    fixture["terminal_growth"],
                    terminal_margin=terminal_margin,
                    terminal_roi=fixture["terminal_roi"],
                    tax_rate=next(row["values"][0] for row in rows if row["metric"] == "cash_tax_rate"),
                )
                dcf = consolidated_fcff_dcf(
                    forecast,
                    wacc=company["cost_of_capital"]["wacc"],
                    terminal_growth=fixture["terminal_growth"],
                    claims=claims,
                    terminal_fcff_override=override,
                )
                self.assertAlmostEqual(dcf["outputs"]["value_per_share"], company["market_price"], delta=max(0.05, company["market_price"] * 0.002))

    def test_reverse_dcf_callback_contract(self):
        row = {"year": 1, "revenue": 1000.0, "adjusted_revenue": 1000.0, "ebit_margin": 0.2, "cash_tax_rate": 0.21, "fcff": 100.0}
        result = reverse_dcf_fcff(
            {"rows": [row]},
            wacc=0.10,
            terminal_growth=0.03,
            claims={"excess_cash": 0.0, "total_debt": 0.0, "diluted_shares": 1.0},
            target_value_per_share=110.0,
            unknown="growth_shift",
            bounds=(-0.5, 0.5),
            valuation_callback=lambda param: 100.0 + 50.0 * param,
        )
        self.assertTrue(result["solved"])
        self.assertAlmostEqual(result["implied_parameter"], 0.2, places=6)

    def test_corrected_report_is_post_reveal_and_preserves_original_freeze(self):
        external = json.loads((ROOT / "fixtures" / "real" / "valuation" / "external_crosschecks.json").read_text())
        frozen = json.loads(FROZEN_REPORT.read_text())
        for cid in ("microsoft", "ferrari", "jpmorgan"):
            self.assertEqual(
                external["frozen_valuations"][cid]["fingerprint"],
                frozen["companies"][cid]["frozen_valuation"]["fingerprint"],
            )
            ext = self.report["companies"][cid]["external_crosscheck"]
            self.assertFalse(ext["frozen_before_external_verified"])
            self.assertEqual(ext["comparison_stage"], "post_reveal_corrected_valuation_vs_external")
            self.assertTrue(ext["correction_after_external_reveal"])
        check_names = {check["name"]: check["passed"] for check in self.report["validation_checks"]}
        self.assertTrue(check_names["original_frozen_valuations_preserved_and_pre_reveal"])
        self.assertTrue(check_names["corrected_valuations_disclosed_as_post_reveal"])

    def test_reit_nav_sensitivity_and_affo_warning(self):
        vici = self.report["companies"]["vici"]
        sens = vici["sensitivity"]
        self.assertIn("nav_cap_rate", sens)
        self.assertIn("affo_multiple", sens)
        self.assertNotIn("cap_rate_vs_affo_multiple", sens)
        nav_values = [row["cells"][0]["value"] for row in sens["nav_cap_rate"]["cells"]]
        self.assertGreater(nav_values[0], nav_values[1])
        self.assertGreater(nav_values[1], nav_values[2])
        affo_check = next(check for check in vici["consistency_checks"] if check["name"] == "affo_vs_reported_input")
        self.assertEqual(affo_check["status"], "warning")
        self.assertFalse(affo_check["passed"])
        self.assertTrue(vici["methods"][0]["calculations"]["ffo_affo"]["affo_override_applied"])

    def test_bank_break_even_roe_solves_five_year_model(self):
        jpm = self.report["companies"]["jpmorgan"]
        break_even = jpm["market_implied"]["break_even_roe"]
        shortcut = jpm["market_implied"]["implied_roe_constant_growth_shortcut"]
        self.assertIsNotNone(break_even)
        self.assertNotAlmostEqual(break_even, shortcut, places=4)
        assumptions = jpm["assumptions"]
        result = bank_residual_income(
            book_value_common_equity=362_438.0 - 20_045.0,
            shares=jpm["shares"],
            cost_of_equity=jpm["cost_of_capital"]["cost_of_equity"],
            roe_path=assumptions["roe_path"],
            terminal_roe=break_even,
            terminal_growth=assumptions["terminal_growth"],
            payout_ratio=assumptions["payout_ratio"],
            currency="USD",
        )
        self.assertAlmostEqual(result["value_per_share"], jpm["market_price"], delta=0.02)
        self.assertIn("Solved by bisection on the same five-year residual-income model", jpm["market_implied"]["break_even_roe_model"])

    def test_conditional_claim_bridges_are_flagged(self):
        ms = self.report["companies"]["microsoft"]
        self.assertTrue(ms["claims"]["bridge_conditional"])
        self.assertTrue(ms["claims"]["unresolved_claims"])
        self.assertEqual(ms["valuation_status"], "conditional_on_unresolved_claims")
        self.assertIn("conditional_claim_bridge", " ".join(ms["confidence"]["reasons"]))
        vici = self.report["companies"]["vici"]
        self.assertFalse(vici["claims"]["bridge_conditional"])
        self.assertEqual(vici["claims"]["valuation_status"], "complete_claims_observed")

    def test_loss_making_fallback_does_not_invent_positive_margin(self):
        history = [{"period_end": "2024-12-31", "metrics": {"revenue": 100.0, "operating_income": -10.0}}]
        actuals = {
            "revenue": 100.0,
            "operating_income": -10.0,
            "cash_tax_rate": 0.21,
            "depreciation_amortization": 5.0,
            "capex": 5.0,
            "stockholders_equity": 50.0,
            "total_debt": 10.0,
            "cash_and_equivalents": 5.0,
        }
        fallback = _fallback_assumptions(history, actuals, horizon=3)
        self.assertLessEqual(fallback["assumptions"]["ebit_margin"][0], 0.0)


class GenericPipelineTests(unittest.TestCase):
    """Tests ensuring the production engine has no company-specific model routing."""

    def test_generic_engine_has_no_company_specific_model_routing(self):
        source = (ROOT / "src" / "invest" / "valuation" / "engine.py").read_text(encoding="utf-8")
        for company_id in ("microsoft", "ferrari", "xom", "delta", "tsmc", "salesforce", "jpmorgan", "vici", "caterpillar"):
            self.assertNotIn(f'cid == "{company_id}"', source)
            self.assertNotIn(f'cid in ("{company_id}"', source)
        self.assertNotIn("DEPENDENCY_COMPANIES", source)


if __name__ == "__main__":
    unittest.main()
