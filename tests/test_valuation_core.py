"""Hand-calculated tests for Milestone 6 valuation framework, cost of capital, consistency and forecasting."""

# pylint: disable=line-too-long,duplicate-code

import copy
import json
import unittest

from invest.config import fixtures_dir
from invest.errors import ModelValidationError
from invest.valuation.consistency import (
    check_balance_claims,
    check_buybacks_financing,
    check_cash_taxes,
    check_currency_inflation,
    check_depreciation_capex,
    check_margin_conditions,
    check_reinvestment_and_roic,
    check_revenue_growth_vs_capacity,
    check_sbc_dilution,
    check_terminal_assumptions,
    check_working_capital,
)
from invest.valuation.cost_of_capital import (
    WaccInputs,
    bottom_up_beta,
    calculate_wacc,
    cost_of_debt_from_interest,
    cost_of_equity,
    relever_beta,
    unlever_beta,
    weighted_country_risk_premium,
)
from invest.valuation.forecasting import (
    build_fcff_forecast,
    dependency_adjustment_schedule,
    validate_ai_forecast_proposal,
    validate_assumption_bundle,
)
from invest.valuation.general import (
    consolidated_fcff_dcf,
    peer_valuation,
    reverse_dcf_fcff,
)
from invest.valuation.library import build_template_registry

FIXTURE_PATH = fixtures_dir().parent / "synthetic" / "valuation" / "general_cases.json"


class GeneralValuationTests(unittest.TestCase):
    """Each general template has an independently hand-calculated positive case and refusal cases."""

    @classmethod
    def setUpClass(cls):
        cls.fixtures = json.loads(FIXTURE_PATH.read_text())
        cls.registry = build_template_registry()

    @staticmethod
    def _payload(inputs, **extra):
        return {"inputs": inputs, "available_inputs": set(inputs.keys()), "as_of": "2026-12-22", **extra}

    def test_consolidated_fcff_dcf_hand_case_and_refusals(self):
        case = self.fixtures["consolidated_fcff"]
        result = self.registry.run("consolidated_fcff_dcf", self._payload(case["inputs"], currency="EUR"))
        self.assertTrue(result["applicable"])
        expected = case["expected"]
        self.assertAlmostEqual(result["calculations"]["discounting"]["pv_explicit_fcff"], expected["pv_explicit"], places=6)
        self.assertAlmostEqual(result["calculations"]["discounting"]["terminal_value"], expected["terminal_value"], places=6)
        self.assertAlmostEqual(result["outputs"]["enterprise_value"], expected["enterprise_value"], places=6)
        self.assertAlmostEqual(result["outputs"]["equity_value"], expected["equity_value"], places=6)
        self.assertAlmostEqual(result["outputs"]["value_per_share"], expected["value_per_share"], places=6)
        # WACC <= growth refuses.
        bad = copy.deepcopy(case["inputs"])
        bad["wacc"] = 0.03
        refused = self.registry.run("consolidated_fcff_dcf", self._payload(bad))
        self.assertFalse(refused["applicable"])
        self.assertTrue(any("validation_refusal" in reason for reason in refused["refusal_reasons"]))
        # Negative terminal FCFF refuses unless normalization provided.
        negative = copy.deepcopy(case["inputs"])
        negative["forecast"]["rows"][-1]["fcff"] = -10.0
        refused2 = self.registry.run("consolidated_fcff_dcf", self._payload(negative))
        self.assertFalse(refused2["applicable"])
        negative_inputs = copy.deepcopy(negative)
        negative_inputs["terminal_fcff_override"] = 96.0
        normalized = self.registry.run("consolidated_fcff_dcf", self._payload(negative_inputs))
        self.assertTrue(normalized["applicable"])
        # Missing required input is refused naming the missing field.
        missing = self.registry.run("consolidated_fcff_dcf", {"inputs": {"wacc": 0.09}, "available_inputs": {"wacc"}, "as_of": "2026-12-22"})
        self.assertFalse(missing["applicable"])
        self.assertTrue(any("missing_required_inputs" in reason for reason in missing["refusal_reasons"]))

    def test_segment_fcff_dcf_hand_case_and_capacity_refusal(self):
        case = self.fixtures["segment_fcff"]
        result = self.registry.run("segment_fcff_dcf", self._payload(case["inputs"], currency="USD"))
        self.assertTrue(result["applicable"], result["refusal_reasons"])
        expected = case["expected"]
        rows = result["calculations"]["consolidated_rows"]
        self.assertAlmostEqual(rows[0]["fcff"], expected["year1_fcff"], places=6)
        self.assertAlmostEqual(rows[1]["fcff"], expected["year2_fcff"], places=6)
        self.assertAlmostEqual(result["outputs"]["enterprise_value"], expected["enterprise_value"], places=6)
        self.assertAlmostEqual(result["outputs"]["equity_value"], expected["equity_value"], places=6)
        self.assertAlmostEqual(result["outputs"]["value_per_share"], expected["value_per_share"], places=6)
        # Growth above capacity headroom is rejected.
        bad = copy.deepcopy(case["inputs"])
        bad["segments"][0]["capacity_growth"] = [0.05, 0.05]
        bad["segments"][0]["utilization"] = [0.95, 0.95]
        refused = self.registry.run("segment_fcff_dcf", self._payload(bad))
        self.assertFalse(refused["applicable"])
        # Missing segment inputs named.
        missing = self.registry.run("segment_fcff_dcf", {"inputs": {}, "available_inputs": set(), "as_of": "2026-12-22"})
        self.assertFalse(missing["applicable"])

    def test_multi_stage_fade_hand_case_and_terminal_roic_refusal(self):
        case = self.fixtures["multi_stage_fade"]
        result = self.registry.run("multi_stage_fade_fcff", self._payload(case["inputs"], currency="USD"))
        self.assertTrue(result["applicable"], result["refusal_reasons"])
        expected = case["expected"]
        self.assertEqual(len(result["calculations"]["fade"]["growth_path"]), 5)
        for actual, target in zip(result["calculations"]["fade"]["growth_path"], expected["growth_path"], strict=True):
            self.assertAlmostEqual(actual, target, places=9)
        for actual, target in zip(result["calculations"]["fade"]["margin_path"], expected["margin_path"], strict=True):
            self.assertAlmostEqual(actual, target, places=9)
        fcffs = [row["fcff"] for row in result["calculations"]["forecast_rows"]]
        for actual, target in zip(fcffs, expected["fcffs"], strict=True):
            self.assertAlmostEqual(actual, target, places=6)
        self.assertAlmostEqual(result["outputs"]["enterprise_value"], expected["enterprise_value"], places=6)
        self.assertAlmostEqual(result["outputs"]["value_per_share"], expected["value_per_share"], places=6)
        # Terminal growth above terminal ROIC refused/warned.
        bad = copy.deepcopy(case["inputs"])
        bad["terminal_roic"] = 0.02
        refused = self.registry.run("multi_stage_fade_fcff", self._payload(bad))
        self.assertTrue(any(check["name"] == "terminal_reinvestment_consistent" and not check["passed"] for check in refused["checks"]))
        # Starting growth below mature growth is invalid.
        bad2 = copy.deepcopy(case["inputs"])
        bad2["starting_growth"] = 0.01
        refused2 = self.registry.run("multi_stage_fade_fcff", self._payload(bad2))
        self.assertFalse(refused2["applicable"])

    def test_reverse_dcf_solves_terminal_growth_and_reports_no_solution(self):
        case = self.fixtures["reverse_dcf"]
        result = self.registry.run("reverse_dcf_fcff", self._payload(case["inputs"], currency="EUR"))
        self.assertAlmostEqual(result["calculations"]["implied_parameter"], case["expected"]["implied_terminal_growth"], places=3)
        self.assertEqual(result["calculations"]["solution_count"], 1)
        self.assertTrue(result["calculations"]["solved"])
        # Target price impossible within bounds -> no solution.
        bad = copy.deepcopy(case["inputs"])
        bad["target_value_per_share"] = 100000.0
        result2 = self.registry.run("reverse_dcf_fcff", self._payload(bad))
        self.assertTrue(result2["calculations"]["no_solution"])
        self.assertEqual(result2["calculations"]["solutions"], [])
        # Growth shift roundtrip.
        growth_forecast = {
            "rows": [
                {
                    "year": 1,
                    "revenue_growth": 0.10,
                    "ebit_margin": 0.2,
                    "revenue": 1100.0,
                    "adjusted_revenue": 1100.0,
                    "previous_revenue": 1000.0,
                    "ebit": 220.0,
                    "cash_tax_rate": 0.25,
                    "depreciation_amortization": 44.0,
                    "capex": 55.0,
                    "nwc_change": 5.0,
                    "fcff": 149.0,
                },
                {
                    "year": 2,
                    "revenue_growth": 0.10,
                    "ebit_margin": 0.2,
                    "revenue": 1210.0,
                    "adjusted_revenue": 1210.0,
                    "previous_revenue": 1100.0,
                    "ebit": 242.0,
                    "cash_tax_rate": 0.25,
                    "depreciation_amortization": 48.4,
                    "capex": 60.5,
                    "nwc_change": 6.05,
                    "fcff": 163.35,
                },
            ]
        }
        claims = {"excess_cash": 0.0, "total_debt": 0.0, "diluted_shares": 100.0}
        base = consolidated_fcff_dcf(growth_forecast, wacc=0.09, terminal_growth=0.02, claims=claims)
        solved = reverse_dcf_fcff(growth_forecast, wacc=0.09, terminal_growth=0.02, claims=claims, target_value_per_share=base["outputs"]["value_per_share"], unknown="growth_shift")
        self.assertAlmostEqual(solved["implied_parameter"], 0.0, places=3)

    def test_relative_forward_peer_and_sotp_hand_cases(self):
        relative = self.registry.run("relative_valuation_historical", self._payload(self.fixtures["relative"]["inputs"], currency="USD"))
        self.assertAlmostEqual(relative["calculations"]["selected_multiple"], 15.0)
        self.assertAlmostEqual(relative["calculations"]["implied_value"], 75.0)
        self.assertAlmostEqual(relative["calculations"]["implied_range"][0], 60.0)
        forward = self.registry.run("forward_relative_valuation", self._payload(self.fixtures["forward_relative"]["inputs"]))
        self.assertAlmostEqual(forward["calculations"]["implied_value"], 90.0)
        self.assertTrue(forward["calculations"]["forward_metric"])
        peer = self.registry.run("peer_valuation", self._payload(self.fixtures["peer"]["inputs"]))
        self.assertAlmostEqual(peer["calculations"]["median_multiple"], 11.0)
        self.assertAlmostEqual(peer["calculations"]["implied_value_median"], 1100.0)
        self.assertAlmostEqual(peer["calculations"]["implied_value_range"][0], 800.0)
        # Fewer than 3 peers warns and still shows individual comparisons.
        small = copy.deepcopy(self.fixtures["peer"]["inputs"])
        small["peers"] = small["peers"][:2]
        small_result = peer_valuation(metric_name=small["metric_name"], subject_metric_value=small["subject_metric_value"], peers=small["peers"])
        self.assertTrue(any("fewer_than_3_credible_peers" in warning for warning in small_result["warnings"]))
        # SOTP hand case and duplicate part refusal.
        sotp = self.registry.run("sum_of_the_parts", self._payload(self.fixtures["sotp"]["inputs"], currency="USD"))
        self.assertAlmostEqual(sotp["calculations"]["equity_value"], 840.0)
        self.assertAlmostEqual(sotp["calculations"]["value_per_share"], 8.4)
        dup = self.registry.run(
            "sum_of_the_parts",
            {
                "inputs": {**self.fixtures["sotp"]["inputs"], "parts": [self.fixtures["sotp"]["inputs"]["parts"][0], self.fixtures["sotp"]["inputs"]["parts"][0]]},
                "available_inputs": set(self.fixtures["sotp"]["inputs"].keys()),
                "as_of": "2026-12-22",
            },
        )
        self.assertFalse(dup["applicable"])
        self.assertIn("duplicate SOTP part", " ".join(dup["refusal_reasons"]))

    def test_template_library_contracts_and_selection(self):
        specs = {spec["template_id"]: spec for spec in self.registry.specs()}
        for template_id in (
            "consolidated_fcff_dcf",
            "segment_fcff_dcf",
            "multi_stage_fade_fcff",
            "reverse_dcf_fcff",
            "relative_valuation_historical",
            "forward_relative_valuation",
            "peer_valuation",
            "sum_of_the_parts",
        ):
            self.assertIn(template_id, specs)
            spec = specs[template_id]
            self.assertTrue(spec["version"])
            self.assertTrue(spec["economic_applicability"])
            self.assertTrue(spec["required_inputs"])
            self.assertTrue(spec["financial_equations"])
            self.assertTrue(spec["validation_rules"])
            self.assertTrue(spec["scenario_behavior"])
            self.assertTrue(spec["sensitivity_analysis"])
            self.assertTrue(spec["refusal_conditions"])
            self.assertTrue(spec["test_fixture_reference"])
        selection = self.registry.select(
            {"archetype": "operating company", "available_inputs": ["forecast", "wacc", "terminal_growth", "claims"]},
        )
        applicable_ids = {item["template_id"] for item in selection["applicable"]}
        self.assertIn("consolidated_fcff_dcf", applicable_ids)
        rejected_ids = {item["template_id"] for item in selection["rejected"]}
        self.assertIn("sum_of_the_parts", rejected_ids)
        reasons = " ".join(str(item["reasons"]) for item in selection["rejected"])
        self.assertIn("missing_required_inputs", reasons)


class CostOfCapitalTests(unittest.TestCase):
    """Transparent cost of capital with bottom-up beta, country risk and double-counting control."""

    def test_beta_unlever_relever_and_bottom_up(self):
        beta_u = unlever_beta(1.2, 0.25, 0.5)
        self.assertAlmostEqual(beta_u, 1.2 / 1.375, places=9)
        self.assertAlmostEqual(relever_beta(beta_u, 0.25, 0.5), 1.2, places=9)
        peers = [
            {"peer_id": "P1", "levered_beta": 1.0, "tax_rate": 0.25, "debt_to_equity": 0.4},
            {"peer_id": "P2", "levered_beta": 1.1, "tax_rate": 0.25, "debt_to_equity": 0.6},
            {"peer_id": "P3", "levered_beta": 0.9, "tax_rate": 0.25, "debt_to_equity": 0.2},
        ]
        result = bottom_up_beta(peers, target_tax_rate=0.25, target_debt_to_equity=0.5)
        self.assertEqual(result["sample_size"], 3)
        self.assertAlmostEqual(result["unlevered_beta"], 0.7692307692307692, places=9)
        self.assertAlmostEqual(result["relevered_beta"], 1.0576923076923075, places=9)
        self.assertEqual(result["warnings"], [])
        single = bottom_up_beta(peers[:1], target_tax_rate=0.25, target_debt_to_equity=0.5)
        self.assertTrue(any("fewer_than_three_peers" in item for item in single["warnings"]))
        with self.assertRaises(ModelValidationError):
            unlever_beta(1.0, 1.5, 0.5)
        with self.assertRaises(ModelValidationError):
            unlever_beta(1.0, 0.25, -0.5)

    def test_country_risk_wacc_and_double_counting_control(self):
        crp = weighted_country_risk_premium({"US": 0.6, "MX": 0.4}, {"US": 0.0, "MX": 0.03})
        self.assertAlmostEqual(crp["weighted_country_risk_premium"], 0.012)
        with self.assertRaises(ModelValidationError):
            weighted_country_risk_premium({"US": 0.6, "BR": 0.4}, {"US": 0.0})
        case = json.loads(FIXTURE_PATH.read_text())["cost_of_capital"]
        inputs = WaccInputs(**case["inputs"], currency="USD")
        result = calculate_wacc(inputs)
        expected = case["expected"]
        self.assertAlmostEqual(result["cost_of_equity"], expected["cost_of_equity"], places=9)
        self.assertAlmostEqual(result["after_tax_cost_of_debt"], expected["after_tax_cost_of_debt"], places=9)
        self.assertAlmostEqual(result["wacc"], expected["wacc"], places=9)
        self.assertEqual(result["weight_basis"], "market_values")
        # Country risk included once; excluded from discount rate when reflected in cash flows.
        ke_with = cost_of_equity(risk_free_rate=0.04, equity_risk_premium=0.05, beta=1.0, country_exposures={"US": 1.0}, crp_by_country={"US": 0.02}, country_risk_reflected_in_cash_flows=False)
        self.assertAlmostEqual(ke_with["cost_of_equity"], 0.11)
        ke_excluded = cost_of_equity(
            risk_free_rate=0.04,
            equity_risk_premium=0.05,
            beta=1.0,
            country_exposures={"US": 1.0},
            crp_by_country={"US": 0.02},
            include_country_risk_in_discount_rate=False,
            country_risk_reflected_in_cash_flows=True,
        )
        self.assertAlmostEqual(ke_excluded["cost_of_equity"], 0.09)
        with self.assertRaises(ModelValidationError):
            calculate_wacc(WaccInputs(**case["inputs"], country_exposures={"US": 1.0}, crp_by_country={"US": 0.02}, country_risk_reflected_in_cash_flows=True))
        self.assertAlmostEqual(cost_of_debt_from_interest(60.0, 1000.0), 0.06)
        with self.assertRaises(ModelValidationError):
            calculate_wacc(WaccInputs(0.04, 0.05, 1.1, 0.06, 0.25, target_debt_weight=0.8, target_equity_weight=0.8))


class ConsistencyAndForecastTests(unittest.TestCase):
    """Accounting/economic consistency guards and deterministic forecast integration."""

    @classmethod
    def setUpClass(cls):
        cls.fixtures = json.loads(FIXTURE_PATH.read_text())

    def test_consistency_checks_cover_growth_margins_reinvestment_and_claims(self):
        checks = check_revenue_growth_vs_capacity([0.10, 0.10], capacity_growth=[0.02, 0.03], utilization=[0.95, 0.95])
        self.assertTrue(any(not item["passed"] for item in checks if "revenue_growth_vs_capacity" in item["name"]))
        margin_checks = check_margin_conditions([0.30, 0.35], historical_margins=[0.15, 0.16], competitive_pressure=True, rationale_provided=False)
        self.assertTrue(any(not item["passed"] for item in margin_checks if "margin" in item["name"]))
        rows = [{"year": 1, "nopat": 100.0, "capex": 60.0, "depreciation_amortization": 40.0, "nwc_change": 5.0, "revenue": 1100.0, "previous_revenue": 1000.0}]
        reinvest = check_reinvestment_and_roic(rows, terminal_growth=0.03, terminal_roic=0.10, incremental_roic=0.40)
        self.assertAlmostEqual(rows[0]["reinvestment_rate"], 0.25)
        self.assertTrue(any(item["name"] == "terminal_growth_vs_terminal_roic" and item["passed"] for item in reinvest))
        self.assertTrue(any(not item["passed"] for item in check_depreciation_capex([{"year": 1, "depreciation_amortization": 10.0, "capex": 100.0, "revenue": 100.0}])))
        self.assertTrue(all(item["passed"] for item in check_working_capital([{"year": 1, "revenue": 1100.0, "previous_revenue": 1000.0, "nwc_change": 10.0}], nwc_pct_incremental_revenue=0.10)))
        self.assertTrue(any(not item["passed"] for item in check_cash_taxes([{"year": 1, "ebit": -10.0, "cash_taxes": -2.5, "cash_tax_rate": 0.25}])))
        self.assertTrue(any(not item["passed"] for item in check_sbc_dilution(sbc_amount=20.0, diluted_shares_path=[100.0, 100.0], starting_diluted_shares=100.0, sbc_added_back_to_fcff=True)))
        self.assertTrue(check_sbc_dilution(sbc_amount=20.0, diluted_shares_path=[100.0, 102.0], starting_diluted_shares=100.0, sbc_added_back_to_fcff=True)[0]["passed"])
        self.assertTrue(
            check_buybacks_financing(
                beginning_cash=100.0, operating_cash_flow=80.0, capex=30.0, dividends=10.0, buybacks=20.0, debt_issuance=5.0, debt_repayment=0.0, ending_cash_reported_or_forecast=125.0
            )[0]["passed"]
        )
        claims = check_balance_claims(
            enterprise_value=1000.0, excess_cash=100.0, nonoperating_assets=50.0, total_debt=300.0, leases=50.0, minority_interest=20.0, other_claims=10.0, equity_value=770.0
        )
        self.assertTrue(claims[0]["passed"])
        self.assertTrue(any(item["name"] == "wacc_above_growth" and not item["passed"] for item in check_terminal_assumptions(wacc=0.05, terminal_growth=0.05)))
        self.assertTrue(any(not item["passed"] for item in check_currency_inflation(cashflow_currency="USD", discount_currency="EUR", nominally_consistent=True)))
        self.assertTrue(any(not item["passed"] for item in check_currency_inflation(cashflow_currency="USD", discount_currency="USD", nominally_consistent=False)))

    def test_assumption_provenance_validation(self):
        evidence = self.fixtures["forecast_case"]["evidence"]
        bundle = validate_assumption_bundle(self.fixtures["forecast_case"]["assumptions"], horizon=2, evidence_by_id=evidence)
        self.assertEqual(bundle["rejected"], [])
        self.assertEqual(len(bundle["accepted"]), 8)
        self.assertEqual(bundle["accepted"][3]["provenance"], "historical_observation")
        bad = [
            {"assumption_id": "bad_guidance", "metric": "revenue_growth", "values": [0.5, 0.5], "provenance": "management_guidance", "evidence_ids": ["FIXTURE_DA"], "rationale": "guidance"},
            {"assumption_id": "unsupported", "metric": "ebit_margin", "values": [0.5, 0.5], "provenance": "unsupported_hypothesis", "rationale": "wish"},
            {"assumption_id": "bad_margin", "metric": "ebit_margin", "values": [1.5, 1.5], "provenance": "independent_forecast", "rationale": "invalid"},
            {"assumption_id": "future_growth", "metric": "revenue_growth", "values": [2.5, 2.5], "provenance": "independent_forecast", "rationale": "outside bounds"},
        ]
        result = validate_assumption_bundle(bad, horizon=2, evidence_by_id=evidence)
        self.assertEqual(len(result["accepted"]), 0)
        self.assertEqual(len(result["rejected"]), 4)
        self.assertTrue(any("management_guidance_numbers_not_grounded" in item["reason"] for item in result["rejected"]))
        self.assertTrue(any("invalid_or_unsupported_provenance" in item["reason"] for item in result["rejected"]))

    def test_build_fcff_forecast_and_dependency_metric_safety(self):
        case = self.fixtures["forecast_case"]
        forecast = build_fcff_forecast(case["actuals"], case["assumptions"], horizon=2, scenario="base", evidence_by_id=case["evidence"])
        self.assertEqual(forecast["metric_safeguards"]["double_tax_guard_violations"], 0)
        self.assertFalse(forecast["sbc_treatment"]["sbc_added_back_to_fcff"])
        self.assertEqual(forecast["sbc_treatment"]["policy"], "sbc_as_expense_no_addback")
        self.assertFalse(forecast["sbc_treatment"]["share_dilution_applied_to_denominator"])
        # Year1 hand check:
        revenue = 1100.0
        ebit = 1100.0 * 0.20
        taxes = ebit * 0.25
        nopat = ebit - taxes
        da = revenue * 0.05
        capex = revenue * 0.08
        nwc = (1100.0 - 1000.0) * 0.10
        expected_fcff = nopat + da - capex - nwc
        self.assertAlmostEqual(forecast["rows"][0]["fcff"], expected_fcff, places=9)
        self.assertEqual(forecast["provenance_counts"]["historical_observation"], 1)
        # After-tax earnings adjustment applies once after tax and never enters EBIT.
        after_tax_schedule = {
            "lines": {
                "upstream_earnings_after_tax": {
                    "financial_line": "upstream_earnings_after_tax",
                    "metric_class": "after_tax_income",
                    "tax_basis": "after_tax",
                    "values": [100.0, 100.0],
                    "low_values": [80.0, 80.0],
                    "high_values": [120.0, 120.0],
                    "evidence_ids": ["EV"],
                }
            },
            "qualitative": [],
            "break_even": [],
            "extrapolation_events": [],
            "empirical_model_usage": [],
        }
        forecast_after_tax = build_fcff_forecast(case["actuals"], case["assumptions"], horizon=2, dependency_schedule=after_tax_schedule, evidence_by_id=case["evidence"])
        self.assertAlmostEqual(forecast_after_tax["rows"][0]["ebit"], ebit, places=9)
        self.assertAlmostEqual(forecast_after_tax["rows"][0]["fcff"], expected_fcff + 100.0, places=9)
        self.assertEqual(forecast_after_tax["rows"][0]["double_tax_guard_violation"], 0)
        # Pre-tax cost adjustment reduces EBIT and tax once.
        pretax_schedule = {
            "lines": {
                "fuel_expense": {
                    "financial_line": "fuel_expense",
                    "metric_class": "operating_expense",
                    "tax_basis": "pre_tax",
                    "values": [50.0, 50.0],
                    "low_values": [40.0, 40.0],
                    "high_values": [60.0, 60.0],
                    "evidence_ids": ["EV"],
                }
            },
            "qualitative": [],
            "break_even": [],
            "extrapolation_events": [],
            "empirical_model_usage": [],
        }
        forecast_pre = build_fcff_forecast(case["actuals"], case["assumptions"], horizon=2, dependency_schedule=pretax_schedule, evidence_by_id=case["evidence"])
        ebit_adjusted = ebit - 50.0
        nopat_adjusted = ebit_adjusted - ebit_adjusted * 0.25
        expected_adjusted_fcff = nopat_adjusted + da - capex - nwc
        self.assertAlmostEqual(forecast_pre["rows"][0]["ebit"], ebit_adjusted, places=9)
        self.assertAlmostEqual(forecast_pre["rows"][0]["fcff"], expected_adjusted_fcff, places=9)
        # Dependency schedule from M5.1 simulation converts four quarters to annual and fades.
        simulation = {
            "company_impacts": {
                "xom": {
                    "financial_estimate_changes": {
                        "upstream_earnings_after_tax": {
                            "periods": [
                                {"period": 0, "delta": 175.0, "low": 140.0, "high": 210.0},
                                {"period": 1, "delta": 175.0, "low": 140.0, "high": 210.0},
                                {"period": 2, "delta": 175.0, "low": 140.0, "high": 210.0},
                                {"period": 3, "delta": 175.0, "low": 140.0, "high": 210.0},
                            ]
                        }
                    },
                    "qualitative_dependencies": [{"edge_id": "tariff", "cause_id": "tariff", "effect_id": "ebit", "mechanism": "qual"}],
                }
            },
            "break_even": [],
            "extrapolation_events": [],
            "empirical_model_usage": [],
        }
        schedule = dependency_adjustment_schedule(simulation, "xom", horizon=3, duration_years=1, fade_years=1)
        self.assertAlmostEqual(schedule["lines"]["upstream_earnings_after_tax"]["values"][0], 700.0)
        self.assertAlmostEqual(schedule["lines"]["upstream_earnings_after_tax"]["values"][1], 350.0)
        self.assertAlmostEqual(schedule["lines"]["upstream_earnings_after_tax"]["values"][2], 0.0)
        self.assertEqual(schedule["lines"]["upstream_earnings_after_tax"]["metric_class"], "after_tax_income")
        self.assertEqual(len(schedule["qualitative"]), 1)

    def test_ai_forecast_proposal_validation_distinguishes_provenance(self):
        evidence = self.fixtures["forecast_case"]["evidence"]
        proposal = {
            "forecasting_requirements": [{"metric": "revenue_growth", "evidence_gap": "segment demand"}],
            "missing_information": ["geographic mix"],
            "scenario_differences": {"bear": {"revenue_growth": -0.05}},
            "assumptions": [
                {"assumption_id": "hist", "metric": "revenue_growth", "values": [0.08], "provenance": "historical_observation", "evidence_ids": ["FIXTURE_DA"], "rationale": "historical observation"},
                {"assumption_id": "assumption", "metric": "ebit_margin", "values": [0.22], "provenance": "scenario_assumption", "rationale": "stress assumption", "scenario": "bear"},
                {"assumption_id": "bad", "metric": "ebit_margin", "values": [0.8], "provenance": "unsupported_hypothesis", "rationale": "wish"},
            ],
        }
        validated = validate_ai_forecast_proposal(proposal, horizon=1, evidence_by_id=evidence)
        self.assertEqual(len(validated["accepted"]), 2)
        self.assertEqual(len(validated["rejected"]), 1)
        self.assertEqual(validated["provenance_counts"]["historical_observation"], 1)
        self.assertEqual(validated["provenance_counts"]["scenario_assumption"], 1)
        self.assertEqual(validated["missing_information"], ["geographic mix"])
        self.assertEqual(validated["requirements"][0]["metric"], "revenue_growth")
