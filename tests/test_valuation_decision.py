"""Tests for scenario/decision analysis, sensitivity, break-even, uncertainty and external cross-checks."""

import copy
import json
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from invest.data.http import CachedHttpClient
from invest.errors import ModelValidationError, ProviderError
from invest.valuation.decision import (
    break_even_assumptions,
    combine_independent_methods,
    driver_contribution_analysis,
    freeze_valuation,
    market_implied_expectations,
    methodology_disagreement_reasons,
    scenario_valuation_summary,
    sensitivity_table,
    terminal_value_dependence,
    valuation_uncertainty_confidence,
    verify_frozen_valuation,
)
from invest.valuation.external import acquire_and_compare_crosschecks, compare_frozen_to_external


class DecisionAnalysisTests(unittest.TestCase):
    """Decision analysis functions tested with explicitly hand-calculated inputs."""

    def test_combine_methods_without_mechanical_cross_basis_averaging(self):
        methods = [
            {"template_id": "consolidated_fcff_dcf", "applicable": True, "outputs": {"value_per_share": 100.0}, "confidence": "medium"},
            {"template_id": "segment_fcff_dcf", "applicable": True, "outputs": {"value_per_share": 110.0}, "confidence": "medium"},
            {"template_id": "multi_stage_fade_fcff", "applicable": True, "outputs": {"value_per_share": 120.0}, "confidence": "medium"},
            {"template_id": "sum_of_the_parts", "applicable": False, "refusal_reasons": ["missing segments"]},
        ]
        result = combine_independent_methods(methods)
        self.assertEqual(result["basis_count"], 1)
        self.assertEqual(result["consensus"]["basis"], "enterprise_fcff_dcf")
        self.assertAlmostEqual(result["consensus"]["median"], 110.0)
        self.assertEqual(result["consensus"]["range"], [100.0, 120.0])
        self.assertAlmostEqual(result["compatible_groups"][0]["dispersion_pct"], 20.0 / 110.0 * 100.0)
        self.assertEqual(len(result["rejected_methods"]), 1)
        # Incompatible bases are not averaged.
        mixed = combine_independent_methods(
            [
                {"template_id": "consolidated_fcff_dcf", "applicable": True, "outputs": {"value_per_share": 100.0}},
                {"template_id": "bank_residual_income", "applicable": True, "outputs": {"value_per_share": 30.0}},
                {"template_id": "reit_nav_affo", "applicable": True, "calculations": {"value_per_share": 25.0}},
            ]
        )
        self.assertEqual(mixed["basis_count"], 3)
        self.assertTrue(mixed["consensus"]["not_averaged"])
        self.assertTrue(mixed["mechanical_cross_basis_average_prohibited"])
        self.assertEqual(mixed["consensus"]["basis_groups"], ["enterprise_fcff_dcf", "financials_equity_income", "reit_nav_affo"])

    def test_scenario_summary_unweighted_and_probability_controls(self):
        scenarios = {
            "bear": {"value_per_share": 80.0, "equity_value": 800.0},
            "base": {"value_per_share": 100.0, "equity_value": 1000.0},
            "bull": {"value_per_share": 130.0, "equity_value": 1300.0},
        }
        unweighted = scenario_valuation_summary(scenarios, market_price=95.0)
        self.assertTrue(unweighted["unweighted"])
        self.assertFalse(unweighted["probabilities_used"])
        self.assertEqual(unweighted["valuation_range"], [80.0, 130.0])
        self.assertEqual(unweighted["upside_from_base"], 30.0)
        self.assertEqual(unweighted["downside_from_base"], -20.0)
        self.assertAlmostEqual(unweighted["base_upside_pct"], (100.0 / 95.0 - 1.0) * 100.0)
        # Probabilities ignored unless supported.
        ignored = scenario_valuation_summary(scenarios, probabilities={"bear": 0.2, "base": 0.6, "bull": 0.2}, probability_supported=False)
        self.assertTrue(ignored["unweighted"])
        self.assertIsNone(ignored["weighted_value"])
        supported = scenario_valuation_summary(scenarios, probabilities={"bear": 0.2, "base": 0.6, "bull": 0.2}, probability_supported=True)
        self.assertTrue(supported["probabilities_used"])
        self.assertAlmostEqual(supported["weighted_value"], 16.0 + 60.0 + 26.0)
        with self.assertRaises(ModelValidationError):
            scenario_valuation_summary(scenarios, probabilities={"bear": 0.5, "base": 0.5, "bull": 0.5}, probability_supported=True)

    def test_sensitivity_table_driver_contributions_terminal_dependence_and_break_even(self):
        def value_function(params):
            if params["wacc"] <= params["growth"]:
                raise ModelValidationError("wacc must exceed growth")
            return {"value_per_share": 100.0 * (1.10 - params["wacc"]) / (params["wacc"] - params["growth"])}

        table = sensitivity_table(value_function, "wacc", [0.08, 0.10], "growth", [0.02, 0.03])
        self.assertEqual(len(table["cells"]), 2)
        self.assertAlmostEqual(table["cells"][0]["cells"][0]["value"], 100.0 * (1.10 - 0.08) / (0.08 - 0.02))
        # Invalid cell wacc <= growth returns error not bogus value.
        invalid_table = sensitivity_table(value_function, "wacc", [0.02], "growth", [0.03])
        self.assertIsNone(invalid_table["cells"][0]["cells"][0]["value"])
        self.assertIn("wacc", invalid_table["cells"][0]["cells"][0]["error"])

        contributions = driver_contribution_analysis(100.0, {"price": {"value_per_share": 130.0}, "fx": 90.0, "volume": 115.0})
        self.assertEqual(contributions["drivers"][0]["driver"], "price")
        self.assertAlmostEqual(contributions["drivers"][0]["value_change"], 30.0)
        self.assertAlmostEqual(contributions["sum_of_one_at_a_time_changes"], 35.0)
        self.assertIn("interact", contributions["note"])

        dependence = terminal_value_dependence(1000.0, 850.0)
        self.assertAlmostEqual(dependence["terminal_value_share"], 0.85)
        self.assertTrue(dependence["high_terminal_dependence"])
        self.assertFalse(terminal_value_dependence(1000.0, 600.0)["high_terminal_dependence"])

        solvers = {
            "terminal_growth": lambda target, bounds: {"solved": True, "implied_parameter": 0.035, "solutions": [0.035], "unknown": "terminal_growth"},
            "wacc": lambda target, bounds: {"solved": False, "solutions": [], "no_solution": True},
        }
        break_even = break_even_assumptions(base_value_per_share=100.0, market_price=120.0, base_assumptions={"terminal_growth": 0.03}, solvers=solvers)
        self.assertEqual(break_even["unsolved_drivers"], ["wacc"])
        self.assertAlmostEqual(break_even["break_even_drivers"]["terminal_growth"]["break_even"], 0.035)
        self.assertAlmostEqual(break_even["break_even_drivers"]["terminal_growth"]["required_change_vs_base"], 0.005)

        implied = market_implied_expectations(
            {
                "growth": {"solved": True, "implied_parameter": 0.12, "solutions": [0.12]},
                "margin": {"solved": False, "implied_parameter": None, "solutions": []},
            },
            feasibility={"growth": "above_historical_range"},
        )
        self.assertEqual(implied["unsolved"], ["margin"])
        self.assertEqual(implied["expectations"][0]["feasible"], "above_historical_range")

    def test_uncertainty_confidence_rubric_and_disagreement_reasons(self):
        methods = [
            {"template_id": "consolidated_fcff_dcf", "applicable": True, "outputs": {"value_per_share": 100.0}},
            {"template_id": "peer_valuation", "applicable": True, "calculations": {"implied_value_median": 120.0}},
            {"template_id": "reit_nav_affo", "applicable": True, "calculations": {"value_per_share": 80.0}},
        ]
        confidence = valuation_uncertainty_confidence(
            method_results=methods,
            scenario_range=[80.0, 120.0],
            consistency_checks=[{"name": "check", "passed": False, "severity": "warning"}],
            missing_information=["segment mix"],
            unresolved_dependencies=[{"id": "tariff"}],
            data_completeness=0.65,
        )
        self.assertIn(confidence["confidence_label"], ("low", "medium", "high"))
        self.assertLess(confidence["confidence_score"], 70)
        self.assertGreaterEqual(confidence["method_dispersion_pct"], 30)
        self.assertTrue(any("consistency_checks" in reason for reason in confidence["reasons"]))
        self.assertTrue(any("missing_information" in reason for reason in confidence["reasons"]))
        high = valuation_uncertainty_confidence(
            method_results=[
                {"template_id": "consolidated_fcff_dcf", "applicable": True, "outputs": {"value_per_share": 100.0}},
                {"template_id": "segment_fcff_dcf", "applicable": True, "outputs": {"value_per_share": 104.0}},
            ],
            scenario_range=[95.0, 108.0],
            consistency_checks=[{"name": "ok", "passed": True}],
            data_completeness=0.95,
        )
        self.assertEqual(high["confidence_label"], "high")
        reasons = methodology_disagreement_reasons(methods)
        self.assertTrue(any(item["factor"] == "incompatible_valuation_basis" for item in reasons))
        self.assertGreaterEqual(len(reasons), 1)


class ExternalCrossCheckTests(unittest.TestCase):
    """Freeze independent valuation before revealing external analyst conclusions."""

    def test_freeze_integrity_and_compare_external_without_mutation(self):
        frozen = freeze_valuation({"company_id": "x", "base_value_per_share": 110.0, "method": "dcf"}, as_of=datetime(2026, 12, 22, 12, tzinfo=UTC))
        self.assertTrue(verify_frozen_valuation(frozen))
        snapshot = copy.deepcopy(frozen)
        external = {
            "analyst_targets": {"targetConsensus": 100.0, "targetMedian": 98.0},
            "grades_consensus": {"consensus": "Buy"},
            "analyst_estimates": {"rows": [{"revenueAvg": 1000}]},
            "warnings": ["no detailed methodology"],
            "sources": ["https://example.test/target"],
        }
        comparison = compare_frozen_to_external(frozen_valuation=frozen, external=external)
        self.assertTrue(comparison["frozen_verification"])
        self.assertTrue(comparison["internal_value_preserved"])
        self.assertEqual(comparison["frozen_fingerprint"], snapshot["fingerprint"])
        self.assertAlmostEqual(comparison["difference"]["internal_vs_external_pct"], 10.0)
        self.assertEqual(comparison["difference"]["direction"], "internal_above_external")
        self.assertEqual(frozen, snapshot)
        self.assertTrue(any("methodology" in item.lower() for item in comparison["explanation"]["observable_differences"]))
        # Tampered frozen valuation rejected before comparison.
        tampered = json.loads(json.dumps(frozen))
        tampered["payload"]["base_value_per_share"] = 999.0
        with self.assertRaises(ProviderError):
            compare_frozen_to_external(frozen_valuation=tampered, external=external)

    def test_acquire_crosschecks_with_fake_transport_freezes_first(self):
        routes = {
            "price-target-consensus": (200, "application/json", json.dumps([{"targetHigh": 130, "targetLow": 90, "targetConsensus": 110, "targetMedian": 112}]).encode()),
            "grades-consensus": (200, "application/json", json.dumps([{"strongBuy": 5, "buy": 10, "hold": 3, "sell": 0, "strongSell": 0, "consensus": "Buy"}]).encode()),
            "analyst-estimates": (200, "application/json", json.dumps([{"date": "2026-12-31", "revenueAvg": 1000}]).encode()),
            "stock/recommendation": (200, "application/json", json.dumps([{"period": "2026-12-01", "strongBuy": 10, "buy": 12, "hold": 2, "sell": 0, "strongSell": 0}]).encode()),
        }

        def request(method, url, headers, body, timeout):
            del method, headers, body, timeout
            for needle, payload in routes.items():
                if needle in url:
                    return payload
            return 404, "text/plain", b"not found"

        transport = type("Transport", (), {"request": staticmethod(request)})()
        with tempfile.TemporaryDirectory() as tmp:
            http = CachedHttpClient(transport=transport, cache_dir=Path(tmp), user_agent="PersonalResearchInvest/0.1", min_interval_seconds=0)
            internal = {"base_value_per_share": 120.0, "currency": "USD"}
            result = acquire_and_compare_crosschecks(
                internal_valuations={"co": internal},
                tickers={"co": "TEST"},
                http=http,
                fmp_key="testkey",
                finnhub_key="testtoken",
                as_of=datetime(2026, 12, 22, 12, tzinfo=UTC),
            )
            self.assertIn("freeze_order", result)
            self.assertEqual(result["frozen_valuations"]["co"]["payload"], internal)
            self.assertEqual(result["raw_external"]["co"]["analyst_targets"]["targetConsensus"], 110)
            self.assertEqual(result["raw_external"]["co"]["grades_consensus"]["consensus"], "Buy")
            self.assertEqual(len(result["raw_external"]["co"]["analyst_estimates"]["rows"]), 1)
            self.assertEqual(result["raw_external"]["co"]["finnhub_recommendations"]["rows"][0]["strongBuy"], 10)
            comparison = result["comparisons"]["co"]
            self.assertAlmostEqual(comparison["difference"]["internal_vs_external_pct"], (120.0 / 110.0 - 1.0) * 100.0)
            self.assertTrue(comparison["frozen_verification"])
            self.assertTrue(any("api_token=REDACTED" in url or "apikey=REDACTED" in url for url in result["raw_external"]["co"]["sources"]))
