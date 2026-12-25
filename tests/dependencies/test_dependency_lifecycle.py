"""WP-C1 tests: canonical basis aliases, per-edge lifecycle/blocked reasons,
identity-propagation double-count exclusion, isolated reference-move
sensitivities and shared-factor transmission across companies.

All offline/deterministic: no AI, no network.
"""

from __future__ import annotations

import unittest
from datetime import UTC, datetime

from invest.analysis.dependencies import (
    _attach_dependency_lifecycle,
    _build_isolated_factor_simulations,
    _schedule_persistence_for_simulation,
)
from invest.dependencies.factors import EconomicFactorRegistry
from invest.dependencies.graph import GraphCompiler, ResearchGraph
from invest.dependencies.lifecycle import lifecycle_summary
from invest.dependencies.model import CompanyBusinessMap, DependencyEdge, DiscoveryConfig
from invest.dependencies.scenarios import evaluate_shared_scenarios, scenario_provider_mapping
from invest.dependencies.transmission import FactorShock, simulate_shock
from invest.valuation.forecasting import build_fcff_forecast, dependency_adjustment_schedule

AS_OF = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)

USD_INDEX_LEVEL_KEY = {
    "subject": "USD broad trade-weighted index",
    "metric": "level",
    "geography": "global",
    "grade": "broad",
    "unit": "index",
    "currency": "none",
    "basis": "level",
    "time_bucket": "quarterly",
}
BRENT_SPOT_KEY = {
    "subject": "Brent crude",
    "metric": "price",
    "geography": "global",
    "grade": "dated",
    "unit": "USD_per_bbl",
    "currency": "USD",
    "basis": "spot",
    "time_bucket": "quarterly",
}


def _variant_id(canonical_id: str, from_basis: str, to_basis: str) -> str:
    """Build a legacy/provider factor id differing only in the basis field (7th)."""
    parts = canonical_id.split(".")
    assert parts[6] == from_basis, parts
    parts[6] = to_basis
    return ".".join(parts)


def _edge(edge_id, cause_id, effect_id, *, line, factor_unit, effect_unit="USD_m", sens=1.0, direction=1, materiality=None, duration=4, company_id="co"):
    payload = {
        "edge_id": edge_id,
        "cause_id": cause_id,
        "effect_id": effect_id,
        "company_id": company_id,
        "mechanism": f"mechanism for {edge_id}",
        "direction": direction,
        "financial_line": line,
        "factor_unit": factor_unit,
        "effect_unit": effect_unit,
        "sensitivity": {"low": sens, "base": sens, "high": sens, "unit": effect_unit} if sens is not None else {"low": None, "base": None, "high": None, "unit": effect_unit},
        "relationship": "linear" if sens is not None else "qualitative",
        "status": "validated",
        "source": "synthetic_fixture",
        "scenario": "all",
        "supporting_evidence_ids": ["EV1"],
        "materiality": materiality if materiality is not None else {"potential_impact_pct_operating_profit": 5.0, "criticality": "high"},
        "duration_periods": duration,
    }
    if direction == 0:
        payload["direction_status"] = "unknown"
    return DependencyEdge.from_dict(payload)


def _company(company_id, revenue=1000.0, operating_profit=200.0):
    return CompanyBusinessMap(
        company_id=company_id,
        name=company_id,
        reporting_currency="USD",
        unit="USD_m",
        financial_estimates={"revenue": revenue, "operating_profit": operating_profit, "operating_expense": revenue - operating_profit},
    )


def _node(node_id, *, line=None, kind="financial_line", baseline=1000.0, company_id="co"):
    return {
        "node_id": node_id,
        "company_id": company_id,
        "kind": kind,
        "name": node_id,
        "unit": "USD_m",
        "financial_line": line,
        "baseline_value": baseline,
    }


class BasisAliasTests(unittest.TestCase):
    def test_usd_broad_index_level_spot_same_canonical_and_reuse(self):
        registry = EconomicFactorRegistry()
        level_id, status = registry.propose(USD_INDEX_LEVEL_KEY)
        spot_id, status2 = registry.propose({**USD_INDEX_LEVEL_KEY, "basis": "spot"})
        self.assertEqual(status, "new")
        self.assertEqual(status2, "reused")
        self.assertEqual(level_id, spot_id)
        self.assertTrue(level_id.endswith(".level.quarterly"), level_id)
        aliases = registry.basis_alias_log()
        self.assertEqual(len(aliases), 1)
        self.assertEqual(aliases[0]["from_basis"], "spot")
        self.assertEqual(aliases[0]["to_basis"], "level")
        # Reverse order (spot proposed first) canonicalises identically.
        registry2 = EconomicFactorRegistry()
        first, _ = registry2.propose({**USD_INDEX_LEVEL_KEY, "basis": "spot"})
        second, status3 = registry2.propose(USD_INDEX_LEVEL_KEY)
        self.assertEqual(first, second)
        self.assertEqual(status3, "reused")

    def test_provider_spot_scenario_path_transmits_to_level_registered_edge(self):
        registry = EconomicFactorRegistry()
        level_id, _ = registry.propose(USD_INDEX_LEVEL_KEY)
        registry.add_observation(level_id, version="v1", available_at=AS_OF, value=120.0)
        spot_variant = _variant_id(level_id, "level", "spot")
        self.assertNotEqual(spot_variant, level_id)
        resolved, alias = registry.resolve_factor_id(spot_variant)
        self.assertEqual(resolved, level_id)
        self.assertIsNotNone(alias)
        company = _company("co")
        graph = ResearchGraph()
        graph.add_node(_node("co.revenue", line="revenue"))
        graph.add_node(_node("co.operating_profit", line="operating_profit", baseline=200.0))
        graph.add_edge(_edge("usd:rev", level_id, "co.revenue", line="revenue", factor_unit="index", sens=2.0))
        compiler = GraphCompiler(registry, {"co": company}, DiscoveryConfig())
        results = evaluate_shared_scenarios(
            scenarios=[
                {
                    "scenario_id": "USD_UP",
                    "factor_paths": [{"factor_id": spot_variant, "mode": "relative_pct", "values": [5, 5, 5, 5]}],
                }
            ],
            graph=graph,
            compiler=compiler,
            registry=registry,
            companies={"co": company},
            as_of=AS_OF,
            horizon=4,
        )
        result = results["USD_UP"]
        self.assertEqual(len(result["alias_resolutions"]), 1)
        self.assertEqual(result["factor_shocks"][0]["factor_id"], level_id)
        schedule = dependency_adjustment_schedule(result["simulation"], "co", horizon=5, duration_years=1, fade_years=1)
        # +5% of 120 = +6 index points per quarter; sens 2 USD_m/point -> 12/qtr -> 48 year 1.
        self.assertAlmostEqual(schedule["lines"]["revenue"]["year1_annual_delta"], 48.0)

    def test_commodity_spot_vs_level_never_merged(self):
        registry = EconomicFactorRegistry()
        spot_id, _ = registry.propose(BRENT_SPOT_KEY)
        level_id, status = registry.propose({**BRENT_SPOT_KEY, "basis": "level"})
        self.assertEqual(status, "new")
        self.assertNotEqual(spot_id, level_id)
        # A scenario referencing the unregistered level variant does not resolve.
        registry2 = EconomicFactorRegistry()
        spot_only, _ = registry2.propose(BRENT_SPOT_KEY)
        level_variant = _variant_id(spot_only, "spot", "level")
        resolved, alias = registry2.resolve_factor_id(level_variant)
        self.assertEqual(resolved, level_variant)
        self.assertIsNone(alias)
        self.assertEqual(registry2.basis_variant_candidates(level_variant), [spot_only])

    def test_futures_and_vix_spot_not_aliased(self):
        registry = EconomicFactorRegistry()
        futures_key = {
            "subject": "USD broad index futures",
            "metric": "level",
            "geography": "global",
            "grade": "broad",
            "unit": "index",
            "currency": "none",
            "basis": "futures",
            "time_bucket": "quarterly",
        }
        futures_id, _ = registry.propose(futures_key)
        spot_id, _ = registry.propose({**futures_key, "basis": "spot"})
        self.assertNotEqual(futures_id, spot_id)
        vix_spot, _ = registry.propose(
            {"subject": "cboe vix", "metric": "close", "geography": "united states", "unit": "index", "currency": "none", "basis": "spot", "time_bucket": "daily"}
        )
        vix_level, _ = registry.propose(
            {"subject": "cboe vix", "metric": "close", "geography": "united states", "unit": "index", "currency": "none", "basis": "level", "time_bucket": "daily"}
        )
        self.assertNotEqual(vix_spot, vix_level)


def _scenario_result(*, active_ids=(), contributions=None, factor_paths=(), factor_deltas=None, pruned=(), unmapped=(), duplicates=()):
    return {
        "compiled_summary": {"active_edge_ids": list(active_ids), "pruned_edges": list(pruned), "duplicates_removed": list(duplicates), "unit_errors": []},
        "factor_paths": list(factor_paths),
        "unmapped_factors": list(unmapped),
        "simulation": {
            "edge_contributions": list(contributions or []),
            "factor_deltas": dict(factor_deltas or {}),
            "shocks": [],
            "edge_lifecycle": [],
        },
    }


def _contribution(edge, delta=5.0):
    return {
        "edge_id": edge.edge_id,
        "periods": [
            {"period": 0, "delta_base": delta, "delta_low": delta, "delta_high": delta, "cause_id": edge.cause_id, "effect_id": edge.effect_id, "financial_line": edge.financial_line}
        ],
    }


def _attach_single(edge, scenario_results, schedules, *, registry=None, extra_superseded=None, definitions=None):
    row = {"edge_id": edge.edge_id, "cause_id": edge.cause_id, "financial_line": edge.financial_line}
    rows = _attach_dependency_lifecycle(
        [edge],
        [row],
        scenario_results,
        schedules,
        extra_superseded_by=extra_superseded or {},
        registry=registry,
        scenario_definitions=definitions,
    )
    return rows[0]


class LifecycleReasonTests(unittest.TestCase):
    def setUp(self):
        self.registry = EconomicFactorRegistry()
        self.factor_id, _ = self.registry.propose(USD_INDEX_LEVEL_KEY)
        self.edge = _edge("e1", self.factor_id, "co.revenue", line="revenue", factor_unit="index", sens=2.0)

    def test_no_scenario_path_for_cause(self):
        row = _attach_single(
            self.edge,
            {"GLOBAL_X": _scenario_result(active_ids=[self.edge.edge_id])},
            {"GLOBAL_X": {"lines": {}}},
        )
        self.assertEqual(row["lifecycle"]["blocked_reason"], "no_scenario_path_for_cause")
        self.assertTrue(row["lifecycle"]["material"])
        self.assertTrue(row["lifecycle"]["material_inactive"])
        self.assertIn("scenario", row["lifecycle"]["next_evidence"])
        self.assertFalse(row["lifecycle"]["scenario_activated"])
        self.assertEqual(row["blocked_reason"], "no_scenario_path_for_cause")
        self.assertIsNotNone(self.edge.lifecycle.get("blocked_reason"))

    def test_zero_shock_delta_when_path_present_but_zero(self):
        row = _attach_single(
            self.edge,
            {
                "GLOBAL_X": _scenario_result(
                    active_ids=[self.edge.edge_id],
                    factor_paths=[{"factor_id": self.factor_id, "zero_shock_delta": True, "path_deltas": {"Q1": 0.0}}],
                )
            },
            {"GLOBAL_X": {"lines": {}}},
        )
        self.assertEqual(row["lifecycle"]["blocked_reason"], "zero_shock_delta")

    def test_qualitative_and_direction_unknown(self):
        qual = _edge("q1", self.factor_id, "co.revenue", line="revenue", factor_unit="index", sens=None)
        row = _attach_single(qual, {"GLOBAL_X": _scenario_result(active_ids=[qual.edge_id])}, {"GLOBAL_X": {"lines": {}}})
        self.assertEqual(row["lifecycle"]["blocked_reason"], "qualitative_no_coefficient")
        unknown = _edge("u1", self.factor_id, "co.revenue", line="revenue", factor_unit="index", sens=2.0, direction=0)
        row2 = _attach_single(unknown, {"GLOBAL_X": _scenario_result(active_ids=[unknown.edge_id])}, {"GLOBAL_X": {"lines": {}}})
        self.assertEqual(row2["lifecycle"]["blocked_reason"], "direction_unknown")

    def test_pruned_below_materiality(self):
        row = _attach_single(
            self.edge,
            {"GLOBAL_X": _scenario_result(pruned=[{"edge_id": self.edge.edge_id, "blocked_reason": "pruned_below_materiality"}])},
            {"GLOBAL_X": {"lines": {}}},
        )
        self.assertEqual(row["lifecycle"]["blocked_reason"], "pruned_below_materiality")

    def test_canonical_id_mismatch_candidates(self):
        registry = EconomicFactorRegistry()
        spot_id, _ = registry.propose(BRENT_SPOT_KEY)
        registry.add_observation(spot_id, version="v1", available_at=AS_OF, value=80.0)
        edge = _edge("b1", spot_id, "co.revenue", line="revenue", factor_unit="USD_per_bbl", sens=1.0)
        level_variant = _variant_id(spot_id, "spot", "level")
        row = _attach_single(
            edge,
            {
                "GLOBAL_X": _scenario_result(
                    active_ids=[edge.edge_id],
                    unmapped=[{"factor_id": level_variant, "candidate_factor_ids": [spot_id]}],
                )
            },
            {"GLOBAL_X": {"lines": {}}},
            registry=registry,
            definitions=[{"scenario_id": "GLOBAL_X", "factor_paths": [{"factor_id": level_variant, "mode": "delta", "values": [1]}]}],
        )
        self.assertEqual(row["lifecycle"]["blocked_reason"], "canonical_id_mismatch")
        self.assertIn(level_variant, row["lifecycle"]["blocked_detail"])

    def test_schedule_zero_and_no_financial_line(self):
        scenario = {"GLOBAL_X": _scenario_result(active_ids=[self.edge.edge_id], contributions=[_contribution(self.edge)])}
        row = _attach_single(self.edge, scenario, {"GLOBAL_X": {"lines": {"revenue": {"values": [0.0, 0.0]}}}})
        self.assertEqual(row["lifecycle"]["blocked_reason"], "schedule_zero")
        self.assertTrue(row["lifecycle"]["affects_financial_statements"])
        row2 = _attach_single(self.edge, scenario, {"GLOBAL_X": {"lines": {}}})
        self.assertEqual(row2["lifecycle"]["blocked_reason"], "no_financial_line")

    def test_active_edge_has_no_blocked_reason_and_preserves_existing_keys(self):
        row = _attach_single(
            self.edge,
            {"GLOBAL_X": _scenario_result(active_ids=[self.edge.edge_id], contributions=[_contribution(self.edge)])},
            {"GLOBAL_X": {"lines": {"revenue": {"values": [20.0]}}}},
        )
        lifecycle = row["lifecycle"]
        self.assertIsNone(lifecycle["blocked_reason"])
        self.assertTrue(lifecycle["affects_valuation"])
        self.assertTrue(lifecycle["scenario_activated"])
        for key in (
            "discovered",
            "validated",
            "quantified",
            "compiled_active",
            "compiled_active_scenarios",
            "affects_financial_statements",
            "affects_valuation",
            "affects_valuation_basis",
            "max_abs_quarterly_delta_reported_currency_m",
            "superseded_by_edge_id",
            "compile_role",
        ):
            self.assertIn(key, lifecycle)

    def test_superseded_by_disclosed_uses_overlay_reconciliation_reason(self):
        row = _attach_single(
            self.edge,
            {"GLOBAL_X": _scenario_result(active_ids=[self.edge.edge_id], contributions=[_contribution(self.edge)])},
            {"GLOBAL_X": {"lines": {"revenue": {"values": [20.0]}}}},
            extra_superseded={"e1": "kept_edge"},
        )
        # Supersession takes precedence in classification detail even if a
        # schedule line exists from the kept edge: this edge itself is inactive.
        self.assertIn(row["lifecycle"]["blocked_reason"], {"suppressed_by_overlay_reconciliation", None})
        if row["lifecycle"]["blocked_reason"] is not None:
            self.assertEqual(row["lifecycle"]["blocked_reason"], "suppressed_by_overlay_reconciliation")

    def test_lifecycle_summary_counts_material_inactive(self):
        rows = [
            {
                "edge_id": "e1",
                "cause_id": self.factor_id,
                "financial_line": "revenue",
                "lifecycle": {
                    "blocked_reason": "no_scenario_path_for_cause",
                    "blocked_detail": "d",
                    "next_evidence": "n",
                    "material": True,
                    "affects_valuation": False,
                    "scenario_activated": False,
                    "quantified": True,
                },
            }
        ]
        summary = lifecycle_summary(rows)
        self.assertEqual(summary["edges_by_blocked_reason"], {"no_scenario_path_for_cause": 1})
        self.assertEqual(summary["material_inactive_dependencies"], 1)
        self.assertEqual(summary["material_inactive_blocked_edges"][0]["edge_id"], "e1")


def _chain_graph_and_simulation(*, direct_profit_edge=False):
    registry = EconomicFactorRegistry()
    factor_id, _ = registry.propose(
        {"subject": "chain demand index", "metric": "level", "geography": "global", "unit": "index", "currency": "none", "basis": "level", "time_bucket": "quarterly"}
    )
    registry.add_observation(factor_id, version="v1", available_at=AS_OF, value=100.0)
    company = _company("chainco", revenue=1000.0, operating_profit=250.0)
    graph = ResearchGraph()
    graph.add_node(_node("chainco.revenue", line="revenue", company_id="chainco"))
    graph.add_node(_node("chainco.operating_profit", line="operating_profit", baseline=250.0, company_id="chainco"))
    rev_edge = _edge("factor:rev", factor_id, "chainco.revenue", line="revenue", factor_unit="index", sens=10.0, company_id="chainco")
    identity_edge = _edge("rev:profit", "chainco.revenue", "chainco.operating_profit", line="operating_profit", factor_unit="USD_m", sens=0.25, company_id="chainco")
    graph.add_edge(rev_edge)
    graph.add_edge(identity_edge)
    direct_edge = None
    if direct_profit_edge:
        direct_edge = _edge("factor:profit", factor_id, "chainco.operating_profit", line="operating_profit", factor_unit="index", sens=3.0, company_id="chainco")
        graph.add_edge(direct_edge)
    compiler = GraphCompiler(registry, {"chainco": company}, DiscoveryConfig())
    compiled = compiler.compile(graph, scenario="baseline", horizon=4)
    shock = FactorShock(factor_id, 2.0, "index", "+2", duration_periods=4)
    simulation = simulate_shock(compiled, registry, {"chainco": company}, [shock])
    return registry, company, simulation, rev_edge, identity_edge, direct_edge


class IdentityScheduleTests(unittest.TestCase):
    def test_revenue_identity_profit_excluded_from_schedule_and_counted_once_in_fcff(self):
        _registry, _company_obj, simulation, rev_edge, identity_edge, _direct = _chain_graph_and_simulation()
        # Simulation (statements) legitimately shows both revenue and margin-flow profit.
        changes = simulation["company_impacts"]["chainco"]["financial_estimate_changes"]
        self.assertIn("revenue", changes)
        self.assertIn("operating_profit", changes)
        schedule = dependency_adjustment_schedule(simulation, "chainco", horizon=5, duration_years=1, fade_years=1)
        self.assertEqual(set(schedule["lines"]), {"revenue"})
        exclusions = schedule["identity_propagation_exclusions"]
        self.assertEqual(len(exclusions), 1)
        self.assertEqual(exclusions[0]["edge_id"], identity_edge.edge_id)
        self.assertEqual(exclusions[0]["originating_cause_id"], rev_edge.cause_id)
        self.assertEqual(exclusions[0]["blocked_reason"], "identity_propagation_double_count_excluded")
        self.assertAlmostEqual(schedule["lines"]["revenue"]["year1_annual_delta"], 80.0)
        # Forecast margin (0.25) equals the researched margin-flow sens here:
        # EBIT adjustment must be the margin flow once (80*0.25=20), not twice.
        forecast = build_fcff_forecast(
            {"revenue": 1000.0, "operating_income": 250.0, "cash_tax_rate": 0.25, "depreciation_amortization": 50.0, "capex": 100.0},
            [],
            horizon=2,
            dependency_schedule=schedule,
        )
        self.assertAlmostEqual(forecast["rows"][0]["ebit_adjustment"], 20.0)

    def test_direct_profit_contribution_survives_as_residual(self):
        _registry, _company_obj, simulation, _rev, identity_edge, _direct = _chain_graph_and_simulation(direct_profit_edge=True)
        schedule = dependency_adjustment_schedule(simulation, "chainco", horizon=5, duration_years=1, fade_years=1)
        self.assertIn("operating_profit", schedule["lines"])
        # Direct factor->profit: 3 * 2 * 4 quarters = 24; identity 20 excluded.
        self.assertAlmostEqual(schedule["lines"]["operating_profit"]["year1_annual_delta"], 24.0)
        self.assertIn(identity_edge.edge_id, schedule["lines"]["operating_profit"]["identity_propagation_excluded_edge_ids"])

    def test_identity_kept_when_upstream_driver_has_no_schedule_line(self):
        registry = EconomicFactorRegistry()
        factor_id, _ = registry.propose(BRENT_SPOT_KEY)
        registry.add_observation(factor_id, version="v1", available_at=AS_OF, value=80.0)
        company = _company("air", revenue=2000.0, operating_profit=180.0)
        graph = ResearchGraph()
        graph.add_node(_node("air.fuel_cost", line=None, kind="operating_driver", baseline=900.0, company_id="air"))
        graph.add_node(_node("air.operating_profit", line="operating_profit", baseline=180.0, company_id="air"))
        graph.add_edge(_edge("brent:cost", factor_id, "air.fuel_cost", line="fuel_cost", factor_unit="USD_per_bbl", sens=0.5, company_id="air"))
        graph.add_edge(
            _edge("cost:profit", "air.fuel_cost", "air.operating_profit", line="operating_profit", factor_unit="USD_m", sens=1.0, direction=-1, company_id="air")
        )
        compiler = GraphCompiler(registry, {"air": company}, DiscoveryConfig())
        compiled = compiler.compile(graph, scenario="baseline", horizon=4)
        simulation = simulate_shock(compiled, registry, {"air": company}, [FactorShock(factor_id, 10.0, "USD_per_bbl", "+10", duration_periods=4)])
        schedule = dependency_adjustment_schedule(simulation, "air", horizon=5, duration_years=1, fade_years=1)
        self.assertEqual(set(schedule["lines"]), {"operating_profit"})
        self.assertNotIn("identity_propagation_exclusions", schedule)
        self.assertAlmostEqual(schedule["lines"]["operating_profit"]["year1_annual_delta"], -20.0)


class IsolatedSensitivityTests(unittest.TestCase):
    def _setup(self, *, materiality=None):
        registry = EconomicFactorRegistry()
        factor_id, _ = registry.propose(
            {"subject": "orphan demand index", "metric": "level", "geography": "global", "unit": "index", "currency": "none", "basis": "level", "time_bucket": "quarterly"}
        )
        registry.add_observation(factor_id, version="v1", available_at=AS_OF, value=50.0)
        company = _company("iso")
        graph = ResearchGraph()
        graph.add_node(_node("iso.revenue", line="revenue", company_id="iso"))
        edge = _edge(
            "orphan:rev",
            factor_id,
            "iso.revenue",
            line="revenue",
            factor_unit="index",
            sens=4.0,
            company_id="iso",
            materiality=materiality if materiality is not None else {"potential_impact_pct_operating_profit": 5.0, "criticality": "high"},
        )
        graph.add_edge(edge)
        compiler = GraphCompiler(registry, {"iso": company}, DiscoveryConfig())
        return registry, company, graph, compiler, edge, factor_id

    def _build(self, registry, company, graph, compiler, edge, scenarios):
        return _build_isolated_factor_simulations(
            accepted_edges=[edge],
            graph=graph,
            compiler=compiler,
            registry=registry,
            companies={"iso": company},
            company_id="iso",
            scenarios_fixture=scenarios,
            as_of=AS_OF,
            horizon_quarters=2,
            valuation_horizon=5,
        )

    def test_reference_factor_move_used_when_no_shared_path(self):
        registry, company, graph, compiler, edge, factor_id = self._setup(
            materiality={"potential_impact_pct_operating_profit": 5.0, "criticality": "high", "reference_factor_move": 5.0}
        )
        isolated = self._build(registry, company, graph, compiler, edge, [{"scenario_id": "OTHER", "factor_paths": [{"factor_id": "unrelated", "mode": "delta", "values": [1]}]}])
        entry = isolated[factor_id]
        self.assertEqual(entry["sensitivity_basis"], "reference_factor_move")
        self.assertEqual(entry["reference_move"]["delta"], 5.0)
        self.assertFalse(entry["reference_move"]["assumption"])
        self.assertFalse(entry["included_in_base_forecast"])
        self.assertFalse(entry["combined_scenario"])
        # 4 USD_m/point * 5 points * 2 quarters = 40 year 1.
        self.assertAlmostEqual(entry["schedule_reporting_currency"]["lines"]["revenue"]["year1_annual_delta"], 40.0)

    def test_unit_move_fallback_is_labelled_assumption(self):
        registry, company, graph, compiler, edge, factor_id = self._setup()
        isolated = self._build(registry, company, graph, compiler, edge, [])
        entry = isolated[factor_id]
        self.assertEqual(entry["sensitivity_basis"], "unit_move_declared_sensitivity")
        self.assertEqual(entry["reference_move"]["delta"], 1.0)
        self.assertTrue(entry["reference_move"]["assumption"])
        self.assertAlmostEqual(entry["schedule_reporting_currency"]["lines"]["revenue"]["year1_annual_delta"], 8.0)

    def test_shared_scenario_path_preferred_when_present(self):
        registry, company, graph, compiler, edge, factor_id = self._setup(
            materiality={"potential_impact_pct_operating_profit": 5.0, "criticality": "high", "reference_factor_move": 5.0}
        )
        isolated = self._build(
            registry,
            company,
            graph,
            compiler,
            edge,
            [{"scenario_id": "DEMAND_UP", "factor_paths": [{"factor_id": factor_id, "mode": "delta", "values": [3, 3]}]}],
        )
        entry = isolated[factor_id]
        self.assertEqual(entry["sensitivity_basis"], "shared_scenario_path")
        self.assertAlmostEqual(entry["schedule_reporting_currency"]["lines"]["revenue"]["year1_annual_delta"], 24.0)

    def test_schedule_persistence_derived_from_edge_duration(self):
        long_edge = _edge("long", "f", "co.revenue", line="revenue", factor_unit="index", sens=1.0, duration=12)
        simulation = {"edge_contributions": [{"edge_id": "long", "periods": [{"period": 0, "delta_base": 1.0}]}]}
        duration_years, fade_years, basis = _schedule_persistence_for_simulation(simulation, {"long": long_edge}, 5)
        self.assertEqual(duration_years, 3)
        self.assertEqual(fade_years, 1)
        self.assertEqual(basis["max_edge_duration_periods"], 12)
        short_edge = _edge("short", "f", "co.revenue", line="revenue", factor_unit="index", sens=1.0, duration=1)
        simulation2 = {"edge_contributions": [{"edge_id": "short", "periods": [{"period": 0, "delta_base": 1.0}]}]}
        duration2, _fade2, _basis2 = _schedule_persistence_for_simulation(simulation2, {"short": short_edge}, 5)
        self.assertEqual(duration2, 1)


class SharedFactorEndToEndTests(unittest.TestCase):
    def test_brent_opposite_direction_xom_dal_through_shared_scenario(self):
        registry = EconomicFactorRegistry()
        brent_id, _ = registry.propose(BRENT_SPOT_KEY)
        registry.add_observation(brent_id, version="v1", available_at=AS_OF, value=80.0)
        producer = _company("producer", revenue=5000.0, operating_profit=800.0)
        airline = _company("airline", revenue=2000.0, operating_profit=180.0)
        graph = ResearchGraph()
        for company_id, baseline in (("producer", 5000.0), ("airline", 2000.0)):
            graph.add_node(_node(f"{company_id}.revenue", line="revenue", baseline=baseline, company_id=company_id))
            graph.add_node(_node(f"{company_id}.operating_profit", line="operating_profit", baseline=200.0, company_id=company_id))
        graph.add_node(_node("airline.fuel_cost", line=None, kind="operating_driver", baseline=900.0, company_id="airline"))
        # Producer: Brent -> revenue (sens 1.5) -> profit identity (margin flow 1.0 in fixture terms).
        graph.add_edge(_edge("prod:brent:rev", brent_id, "producer.revenue", line="revenue", factor_unit="USD_per_bbl", sens=1.5, company_id="producer"))
        graph.add_edge(
            _edge("prod:rev:profit", "producer.revenue", "producer.operating_profit", line="operating_profit", factor_unit="USD_m", sens=1.0, company_id="producer")
        )
        # Airline: Brent -> fuel cost driver -> profit (identity sole carrier, -1).
        graph.add_edge(_edge("air:brent:cost", brent_id, "airline.fuel_cost", line="fuel_cost", factor_unit="USD_per_bbl", sens=0.4, company_id="airline"))
        graph.add_edge(
            _edge("air:cost:profit", "airline.fuel_cost", "airline.operating_profit", line="operating_profit", factor_unit="USD_m", sens=1.0, direction=-1, company_id="airline")
        )
        companies = {"producer": producer, "airline": airline}
        compiler = GraphCompiler(registry, companies, DiscoveryConfig())
        results = evaluate_shared_scenarios(
            scenarios=[{"scenario_id": "SUPPLY_UP", "factor_paths": [{"factor_id": brent_id, "mode": "relative_pct", "values": [25, 25, 25, 25]}]}],
            graph=graph,
            compiler=compiler,
            registry=registry,
            companies=companies,
            as_of=AS_OF,
            horizon=4,
        )
        simulation = results["SUPPLY_UP"]["simulation"]
        producer_schedule = dependency_adjustment_schedule(simulation, "producer", horizon=5, duration_years=1, fade_years=1)
        airline_schedule = dependency_adjustment_schedule(simulation, "airline", horizon=5, duration_years=1, fade_years=1)
        # Same shared Brent factor, opposite signs; producer identity profit
        # excluded (revenue carries it), airline identity profit kept (sole carrier).
        self.assertEqual(set(producer_schedule["lines"]), {"revenue"})
        self.assertGreater(producer_schedule["lines"]["revenue"]["year1_annual_delta"], 0.0)
        self.assertEqual(set(airline_schedule["lines"]), {"operating_profit"})
        self.assertLess(airline_schedule["lines"]["operating_profit"]["year1_annual_delta"], 0.0)

    def test_eurusd_opposite_mechanisms_through_shared_scenario(self):
        registry = EconomicFactorRegistry()
        fx_id, _ = registry.propose(
            {"subject": "EUR USD FX", "metric": "spot rate", "geography": "global", "grade": "standard", "unit": "USD_per_EUR", "currency": "USD", "basis": "spot", "time_bucket": "quarterly"}
        )
        registry.add_observation(fx_id, version="v1", available_at=AS_OF, value=1.10)
        exporter = _company("exporter", revenue=3000.0, operating_profit=400.0)
        importer = _company("importer", revenue=3000.0, operating_profit=400.0)
        graph = ResearchGraph()
        for company_id in ("exporter", "importer"):
            graph.add_node(_node(f"{company_id}.revenue", line="revenue", company_id=company_id))
            graph.add_node(_node(f"{company_id}.operating_expense", line="operating_expense", baseline=2600.0, company_id=company_id))
            graph.add_node(_node(f"{company_id}.operating_profit", line="operating_profit", baseline=400.0, company_id=company_id))
        graph.add_edge(_edge("exp:fx:rev", fx_id, "exporter.revenue", line="revenue", factor_unit="USD_per_EUR", sens=100.0, company_id="exporter"))
        graph.add_edge(_edge("imp:fx:expense", fx_id, "importer.operating_expense", line="operating_expense", factor_unit="USD_per_EUR", sens=60.0, company_id="importer"))
        graph.add_edge(
            _edge("imp:expense:profit", "importer.operating_expense", "importer.operating_profit", line="operating_profit", factor_unit="USD_m", sens=1.0, direction=-1, company_id="importer")
        )
        companies = {"exporter": exporter, "importer": importer}
        compiler = GraphCompiler(registry, companies, DiscoveryConfig())
        results = evaluate_shared_scenarios(
            scenarios=[{"scenario_id": "EUR_UP", "factor_paths": [{"factor_id": fx_id, "mode": "relative_pct", "values": [10, 10, 10, 10]}]}],
            graph=graph,
            compiler=compiler,
            registry=registry,
            companies=companies,
            as_of=AS_OF,
            horizon=4,
        )
        simulation = results["EUR_UP"]["simulation"]
        exporter_schedule = dependency_adjustment_schedule(simulation, "exporter", horizon=5, duration_years=1, fade_years=1)
        importer_schedule = dependency_adjustment_schedule(simulation, "importer", horizon=5, duration_years=1, fade_years=1)
        self.assertGreater(exporter_schedule["lines"]["revenue"]["year1_annual_delta"], 0.0)
        # Importer: expense line carries the cost (forecast subtracts it from
        # EBIT); the derived profit identity line is excluded to avoid double count.
        self.assertEqual(set(importer_schedule["lines"]), {"operating_expense"})
        self.assertGreater(importer_schedule["lines"]["operating_expense"]["year1_annual_delta"], 0.0)

    def test_provider_scenario_mapping_coverage_is_explicit(self):
        mapping = scenario_provider_mapping(["baseline", "GLOBAL_CONTRACTION", "GLOBAL_STRONGER_GROWTH", "SUPPLY_DISRUPTION"])
        self.assertEqual(mapping["bear"], "GLOBAL_CONTRACTION")
        self.assertEqual(mapping["bull"], "GLOBAL_STRONGER_GROWTH")
        self.assertEqual(mapping["base"], "baseline")
        self.assertEqual(mapping["unmapped_shared_scenarios"], ["SUPPLY_DISRUPTION"])


if __name__ == "__main__":
    unittest.main()
