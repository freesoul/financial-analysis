"""Regression tests for dependency direction, deduplication, hedging and valuation reliability repairs."""

import unittest

from invest.analysis.acquisition import _beta_reliability
from invest.analysis.reliability import assess_cost_of_capital_valuation_reliability
from invest.dependencies.direction import accounting_sign, canonical_direction, infer_economic_direction, operating_profit_effect
from invest.dependencies.factors import EconomicFactorRegistry
from invest.dependencies.graph import GraphCompiler, ResearchGraph
from invest.dependencies.model import CompanyBusinessMap, DependencyEdge, DiscoveryConfig
from invest.dependencies.transmission import FactorShock, simulate_shock
from invest.valuation.forecasting import build_fcff_forecast


def _factor(registry, subject="Brent crude", metric="price"):
    factor_id, _ = registry.propose(
        {
            "subject": subject,
            "metric": metric,
            "geography": "global",
            "unit": "USD_per_bbl",
            "currency": "USD",
            "basis": "spot",
            "time_bucket": "quarterly",
        }
    )
    return factor_id


def _edge(
    edge_id,
    factor_id,
    effect_id,
    financial_line,
    direction,
    sensitivity,
    *,
    method="E_explicit_assumption_range",
    status="validated_assumption",
    source="m5_1_estimation",
    evidence=None,
    mechanism="Same economic mechanism",
    **extra,
):
    payload = {
        "edge_id": edge_id,
        "cause_id": factor_id,
        "effect_id": effect_id,
        "company_id": "co",
        "mechanism": mechanism,
        "direction": direction,
        "financial_line": financial_line,
        "factor_unit": "USD_per_bbl",
        "effect_unit": "USD_m",
        "sensitivity": {"low": sensitivity * 0.5 if sensitivity is not None else None, "base": sensitivity, "high": sensitivity * 1.5 if sensitivity is not None else None, "unit": "USD_m"},
        "relationship": "linear" if sensitivity is not None else "qualitative",
        "status": status,
        "source": source,
        "basis_label": "labelled_assumption" if method.startswith("E") else ("qualitative_only" if method == "F" else "recorded"),
        "supporting_evidence_ids": evidence or ["E1"],
        "confidence": "low" if method.startswith("E") else "medium",
        "scenario": "all",
        "estimation_method": method,
        "evidence_class": "explicit_assumption" if method.startswith("E") else "qualitative_hypothesis",
        "causal_status": "validated_assumption" if method.startswith("E") else "not_quantified",
        **extra,
    }
    return DependencyEdge.from_dict(payload)


def _compiled(registry, factor_id, effect_node, edges, *, effect_line="operating_profit", shock=10.0):
    graph = ResearchGraph()
    graph.add_node({"node_id": "co.revenue", "company_id": "co", "name": "Revenue", "unit": "USD_m", "baseline_value": 1000.0, "financial_line": "revenue"})
    graph.add_node({"node_id": "co.operating_expense", "company_id": "co", "name": "Operating expense", "unit": "USD_m", "baseline_value": 300.0, "financial_line": "operating_expense"})
    graph.add_node({"node_id": effect_node, "company_id": "co", "name": effect_line.replace("_", " ").title(), "unit": "USD_m", "baseline_value": 100.0, "financial_line": effect_line})
    graph.add_node({"node_id": "co.operating_profit", "company_id": "co", "name": "Operating profit", "unit": "USD_m", "baseline_value": 100.0, "financial_line": "operating_profit"})
    graph.add_node({"node_id": "co.interest_expense", "company_id": "co", "name": "Interest expense", "unit": "USD_m", "baseline_value": 20.0, "financial_line": "interest_expense"})
    for edge in edges:
        graph.add_edge(edge)
    company = CompanyBusinessMap(
        company_id="co",
        name="Co",
        reporting_currency="USD",
        unit="USD_m",
        financial_estimates={"revenue": 1000.0, "operating_expense": 300.0, "operating_profit": 100.0, "interest_expense": 20.0},
    )
    compiler = GraphCompiler(registry, {"co": company}, DiscoveryConfig())
    compiled = compiler.compile(graph, scenario="baseline", horizon=1)
    simulation = simulate_shock(compiled, registry, {"co": company}, [FactorShock(factor_id, shock, "USD_per_bbl", f"{shock:+.0f} USD/bbl", duration_periods=1)])
    return compiled, simulation


class CanonicalDirectionTests(unittest.TestCase):
    """Canonical direction representation and economic monotonicity rules."""

    def test_numeric_and_string_direction_are_equivalent_and_missing_is_unknown(self):
        self.assertEqual(canonical_direction(-1), canonical_direction("negative"))
        self.assertEqual(canonical_direction(1), canonical_direction("positive"))
        self.assertEqual(canonical_direction(None), (0, "unknown"))
        self.assertEqual(canonical_direction(""), (0, "unknown"))
        self.assertEqual(canonical_direction("sideways-ish"), (0, "ambiguous"))
        self.assertEqual(canonical_direction(True), (0, "ambiguous"))

    def test_accounting_sign_distinguishes_affected_variable_from_profit_impact(self):
        self.assertEqual(accounting_sign("co.revenue", "revenue"), 1)
        self.assertEqual(accounting_sign("co.operating_expense", "operating_expense"), -1)
        self.assertEqual(accounting_sign("co.interest_expense", "interest_expense"), -1)
        self.assertEqual(accounting_sign("co.capex", "capex"), -1)
        # Higher fuel price increases expense (+1) but reduces operating profit (-1).
        self.assertEqual(operating_profit_effect(1, "co.operating_expense", "operating_expense"), -1)
        # Numeric -1 on an expense variable is negative expense response, so positive profit impact.
        self.assertEqual(operating_profit_effect(-1, "co.operating_expense", "operating_expense"), 1)

    def test_economic_direction_rules_avoid_favorable_defaults(self):
        fuel = {
            "cause_factor_key": {"subject": "Brent crude", "metric": "price"},
            "factor_name": "Brent crude",
            "mechanism": "Crude prices affect the cost of fuel used by aircraft.",
            "direction": "negative",
        }
        fuel_info = infer_economic_direction(fuel, effect_node="co.operating_expense", financial_line="operating_expense")
        self.assertEqual((fuel_info["direction"], fuel_info["direction_status"]), (1, "positive"))
        self.assertTrue(fuel_info["direction_corrected"])
        unknown = infer_economic_direction(
            {"cause_factor_key": {"subject": "mystery", "metric": "level"}, "mechanism": "unclear", "direction": None}, effect_node="co.operating_profit", financial_line="operating_profit"
        )
        self.assertEqual((unknown["direction"], unknown["direction_status"]), (0, "unknown"))
        ambiguous = infer_economic_direction(
            {"cause_factor_key": {"subject": "TWD USD FX", "metric": "spot rate"}, "mechanism": "The excerpt does not establish net direction.", "direction": "negative"},
            effect_node="co.operating_profit",
            financial_line="operating_profit",
        )
        self.assertEqual((ambiguous["direction"], ambiguous["direction_status"]), (0, "ambiguous"))
        producer = infer_economic_direction(
            {"cause_factor_key": {"subject": "Brent crude", "metric": "price"}, "mechanism": "A crude-price effect on production earnings is plausible.", "direction": "negative"},
            effect_node="co.operating_profit",
            financial_line="operating_profit",
        )
        self.assertEqual((producer["direction"], producer["direction_status"]), (1, "positive"))


class DependencyDeduplicationAndMonotonicityTests(unittest.TestCase):
    """Deduplication, refinement preservation, hedging and shock monotonicity."""

    def test_quantitative_refinement_is_preserved_not_dropped_as_duplicate(self):
        registry = EconomicFactorRegistry()
        factor_id = _factor(registry)
        qualitative = _edge(
            "brent_qual",
            factor_id,
            "co.operating_profit",
            "operating_profit",
            "positive",
            None,
            method="F_qualitative_only",
            status="validated_qualitative",
            source="ai_discovery",
            evidence=["E_QUAL"],
            mechanism="Brent affects operating profit",
        )
        quantitative = _edge(
            "brent_quant_deterministic_method_e",
            factor_id,
            "co.operating_profit",
            "operating_profit",
            1,
            2.0,
            method="E_explicit_assumption_range",
            evidence=["E_QUANT"],
            mechanism="Brent affects operating profit",
        )
        compiled, simulation = _compiled(registry, factor_id, "co.operating_profit", [qualitative, quantitative])
        active_ids = [edge.edge_id for edge in compiled.active_edges]
        self.assertIn("brent_quant_deterministic_method_e", active_ids)
        self.assertNotIn("brent_qual", active_ids)
        record = next(item for item in compiled.duplicates_removed if item["dropped_edge_id"] == "brent_qual")
        self.assertEqual(record["classification"], "quantitative_refinement")
        self.assertEqual(record["kept_edge_id"], "brent_quant_deterministic_method_e")
        kept = compiled.active_edges[0]
        self.assertEqual(set(kept.supporting_evidence_ids), {"E_QUAL", "E_QUANT"})
        self.assertIn("brent_qual", kept.calculation_audit["reconciliation"]["superseded_edge_ids"])
        delta = simulation["company_impacts"]["co"]["financial_estimate_changes"]["operating_profit"]["periods"][0]["delta"]
        self.assertAlmostEqual(delta, 20.0, places=6)

    def test_alternative_quantitative_estimates_are_classified_and_evidence_preserved(self):
        registry = EconomicFactorRegistry()
        factor_id = _factor(registry)
        first = _edge("brent_quant_1", factor_id, "co.operating_profit", "operating_profit", 1, 2.0, method="B_recorded_sensitivity", evidence=["E_A"], source="analyst_assumption")
        second = _edge("brent_quant_2", factor_id, "co.operating_profit", "operating_profit", 1, 4.0, method="E_explicit_assumption_range", evidence=["E_B"], source="m5_1_estimation")
        compiled, _ = _compiled(registry, factor_id, "co.operating_profit", [first, second])
        record = compiled.duplicates_removed[0]
        self.assertEqual(record["classification"], "alternative_estimate")
        self.assertEqual(record["kept_edge_id"], "brent_quant_1")
        self.assertEqual(set(compiled.active_edges[0].supporting_evidence_ids), {"E_A", "E_B"})
        self.assertIn("brent_quant_2", record["dropped_edge_summary"]["edge_id"])

    def test_monotonicity_for_cost_demand_revenue_expense_interest_and_zero_shock(self):
        registry = EconomicFactorRegistry()
        fuel_id = _factor(registry, "jet fuel price", "price")
        # Higher fuel cost reduces airline operating profit; positive, negative and zero shocks.
        fuel_edge = _edge("fuel_profit", fuel_id, "co.operating_profit", "operating_profit", -1, 2.0, mechanism="Higher fuel cost reduces airline operating profit")
        for shock, expected in ((10.0, -20.0), (-5.0, 10.0), (0.0, 0.0)):
            _, sim = _compiled(registry, fuel_id, "co.operating_profit", [fuel_edge], shock=shock)
            changes = sim["company_impacts"]["co"]["financial_estimate_changes"]
            delta = changes.get("operating_profit", {}).get("periods", [{}])[0].get("delta", 0.0)
            self.assertAlmostEqual(delta, expected, places=6)
        # Higher realized selling price increases producer revenue.
        brent_id = _factor(registry, "Brent realized selling price", "price")
        rev_edge = _edge("price_revenue", brent_id, "co.revenue", "revenue", 1, 3.0, mechanism="Higher realized selling price increases producer revenue")
        _, sim = _compiled(registry, brent_id, "co.revenue", [rev_edge], effect_line="revenue", shock=10.0)
        self.assertAlmostEqual(sim["company_impacts"]["co"]["financial_estimate_changes"]["revenue"]["periods"][0]["delta"], 30.0, places=6)
        # Higher customer demand increases revenue.
        demand_id = _factor(registry, "customer demand", "volume")
        demand_edge = _edge("demand_revenue", demand_id, "co.revenue", "revenue", 1, 3.0, mechanism="Higher demand increases revenue capacity permitting")
        _, sim = _compiled(registry, demand_id, "co.revenue", [demand_edge], effect_line="revenue", shock=10.0)
        self.assertAlmostEqual(sim["company_impacts"]["co"]["financial_estimate_changes"]["revenue"]["periods"][0]["delta"], 30.0, places=6)
        # Higher operating expenses reduce EBIT.
        opex_id = _factor(registry, "operating wage cost index", "price")
        opex_edge = _edge("opex_profit", opex_id, "co.operating_profit", "operating_profit", -1, 2.0, mechanism="Higher operating expense reduces EBIT")
        _, sim = _compiled(registry, opex_id, "co.operating_profit", [opex_edge], shock=10.0)
        self.assertAlmostEqual(sim["company_impacts"]["co"]["financial_estimate_changes"]["operating_profit"]["periods"][0]["delta"], -20.0, places=6)
        # Higher borrowing costs increase interest expense (accounting sign makes profit impact negative).
        rate_id, _ = registry.propose(
            {"subject": "borrowing interest rate", "metric": "rate", "geography": "global", "unit": "percent", "currency": "none", "basis": "spot", "time_bucket": "quarterly"}
        )
        interest_edge = _edge("rate_interest", rate_id, "co.interest_expense", "interest_expense", 1, 1.0, mechanism="Higher interest rate increases interest expense", factor_unit="percent")
        self.assertEqual(operating_profit_effect(1, "co.interest_expense", "interest_expense"), -1)
        _, sim = _compiled(registry, rate_id, "co.interest_expense", [interest_edge], effect_line="interest_expense", shock=5.0)
        self.assertAlmostEqual(sim["company_impacts"]["co"]["financial_estimate_changes"]["interest_expense"]["periods"][0]["delta"], 5.0, places=6)

    def test_full_hedging_removes_covered_direct_exposure(self):
        registry = EconomicFactorRegistry()
        factor_id = _factor(registry)
        unhedged = _edge("fuel_unhedged", factor_id, "co.operating_profit", "operating_profit", -1, 2.0, hedge_coverage=0.0)
        hedged = _edge("fuel_hedged", factor_id, "co.operating_profit", "operating_profit", -1, 2.0, hedge_coverage=1.0, overlap_group="fuel_route", reconciliation_role="all_in")
        _, sim = _compiled(registry, factor_id, "co.operating_profit", [hedged], shock=10.0)
        changes = sim["company_impacts"]["co"]["financial_estimate_changes"]
        delta = changes.get("operating_profit", {}).get("periods", [{}])[0].get("delta", 0.0)
        self.assertAlmostEqual(delta, 0.0, places=6)
        _, sim_partial = _compiled(registry, factor_id, "co.operating_profit", [_edge("fuel_half", factor_id, "co.operating_profit", "operating_profit", -1, 2.0, hedge_coverage=0.5)], shock=10.0)
        self.assertAlmostEqual(sim_partial["company_impacts"]["co"]["financial_estimate_changes"]["operating_profit"]["periods"][0]["delta"], -10.0, places=6)
        self.assertIsNotNone(unhedged)

    def test_unknown_direction_does_not_produce_favorable_quantitative_delta(self):
        registry = EconomicFactorRegistry()
        factor_id = _factor(registry)
        unknown = _edge("unknown_dir", factor_id, "co.operating_profit", "operating_profit", None, 2.0, mechanism="Direction not established")
        compiled, sim = _compiled(registry, factor_id, "co.operating_profit", [unknown], shock=10.0)
        self.assertEqual(compiled.active_edges[0].direction, 0)
        self.assertEqual(compiled.active_edges[0].direction_status, "unknown")
        changes = sim["company_impacts"]["co"]["financial_estimate_changes"]
        self.assertNotIn("operating_profit", changes)
        qualitative = sim["company_impacts"]["co"]["qualitative_dependencies"]
        self.assertTrue(any(row["edge_id"] == "unknown_dir" for row in qualitative))

    def test_capex_increase_reduces_immediate_fcff(self):
        assumptions = [
            {"assumption_id": "g", "metric": "revenue_growth", "values": [0.0], "provenance": "independent_forecast", "rationale": "g"},
            {"assumption_id": "m", "metric": "ebit_margin", "values": [0.2], "provenance": "independent_forecast", "rationale": "m"},
            {"assumption_id": "t", "metric": "cash_tax_rate", "values": [0.24], "provenance": "independent_forecast", "rationale": "t"},
            {"assumption_id": "d", "metric": "dep_amort_pct_revenue", "values": [0.05], "provenance": "independent_forecast", "rationale": "d"},
            {"assumption_id": "c", "metric": "capex_pct_revenue", "values": [0.06], "provenance": "independent_forecast", "rationale": "c"},
            {"assumption_id": "n", "metric": "nwc_pct_incremental_revenue", "values": [0.0], "provenance": "independent_forecast", "rationale": "n"},
            {"assumption_id": "s", "metric": "sbc_pct_revenue", "values": [0.0], "provenance": "independent_forecast", "rationale": "s"},
            {"assumption_id": "x", "metric": "share_dilution_pct", "values": [0.0], "provenance": "independent_forecast", "rationale": "x"},
        ]
        actuals = {"revenue": 1000.0, "operating_income": 200.0, "cash_tax_rate": 0.24, "depreciation_amortization": 50.0, "capex": 60.0}
        base = build_fcff_forecast(actuals, assumptions, horizon=1)
        schedule = {"lines": {"capex": {"values": [100.0], "low_values": [100.0], "high_values": [100.0]}}}
        shocked = build_fcff_forecast(actuals, assumptions, horizon=1, dependency_schedule=schedule)
        self.assertAlmostEqual(shocked["rows"][0]["fcff"] - base["rows"][0]["fcff"], -100.0, places=6)
        self.assertEqual(accounting_sign("co.capex", "capex"), -1)


class ValuationReliabilityTests(unittest.TestCase):
    """WACC/terminal reliability checks and beta reliability flags."""

    def _valuation(self, wacc, terminal_growth, terminal_share, wacc_plus, growth_plus, base=100.0):
        assumption = {"metric": "terminal_growth", "values": [terminal_growth]}
        sensitivity = {
            "wacc_terminal_growth": {
                "row_values": [wacc, wacc + 0.01],
                "column_values": [terminal_growth, terminal_growth + 0.005],
                "cells": [
                    {"row_value": wacc, "cells": [{"value": base}, {"value": growth_plus}]},
                    {"row_value": wacc + 0.01, "cells": [{"value": wacc_plus}, {"value": wacc_plus * 0.9}]},
                ],
            }
        }
        return {
            "base_value_per_share": base,
            "assumptions": [assumption],
            "terminal_value_dependence": {"terminal_value_share": terminal_share},
            "sensitivity": sensitivity,
        }

    def test_narrow_spread_and_excessive_terminal_sensitivity_refuse_central_estimate(self):
        cost_cap = {"wacc": 0.0366, "beta_reliability": {"status": "low", "uncertainty_range": {"low": -0.2, "high": 0.8}}}
        valuation = self._valuation(0.0366, 0.03, 0.91, 51.0, 161.0)
        result = assess_cost_of_capital_valuation_reliability(cost_cap, valuation)
        self.assertTrue(result["central_estimate_refused"])
        self.assertIn("narrow_wacc_minus_terminal_growth_spread", result["refusal_reasons"])
        self.assertEqual(result["status"], "conditional_scenarios_only_wacc_terminal_unreliable")

    def test_wide_spread_allows_central_estimate_with_checks(self):
        cost_cap = {"wacc": 0.075, "beta_reliability": {"status": "medium"}}
        valuation = self._valuation(0.075, 0.03, 0.65, 88.0, 108.0)
        result = assess_cost_of_capital_valuation_reliability(cost_cap, valuation)
        self.assertFalse(result["central_estimate_refused"])
        self.assertEqual(result["refusal_reasons"], [])

    def test_negative_or_noisy_beta_is_flagged_unreliable_not_silently_accepted(self):
        status, weight = _beta_reliability({"beta": -0.374, "correlation": 0.4, "observations": 60})
        self.assertEqual(status, "unreliable")
        self.assertLess(weight, 0.25)
        status_high, _ = _beta_reliability({"beta": 0.9, "correlation": 0.55, "observations": 60})
        self.assertEqual(status_high, "high")


if __name__ == "__main__":
    unittest.main()
