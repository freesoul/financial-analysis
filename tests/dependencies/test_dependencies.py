"""Tests for Milestone 5 recursive economic dependencies, shared factors and transmission."""

import copy
import json
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from invest.cases.conditions_case import build_conditions_case_report
from invest.cases.dependencies_case import (
    _build_synthetic_companies,
    _build_synthetic_graph,
    _build_synthetic_registry,
    _load_json,
    _synthetic_fixture_path,
    build_dependencies_case_report,
    replay_dependencies_case_report,
)
from invest.config import fixtures_dir
from invest.dependencies.cache import DependencyResultCache
from invest.dependencies.discovery import DependencyDiscoveryEngine
from invest.dependencies.factors import EconomicFactorRegistry
from invest.dependencies.graph import GraphCompiler, ResearchGraph
from invest.dependencies.model import CompanyBusinessMap, DependencyEdge, DiscoveryConfig
from invest.dependencies.transmission import FactorShock, parse_shock, simulate_shock
from invest.errors import CycleError, EvidenceError, ValidationError
from invest.reporting.render import render_dependencies_mermaid, render_dependencies_text, report_to_json

try:
    from tests._helpers import run_cli, run_cli_subprocess
except ImportError:  # pragma: no cover - direct module execution
    from _helpers import run_cli, run_cli_subprocess

ROOT = Path(__file__).resolve().parents[1] if (Path(__file__).resolve().parents[1] / "src" / "invest").is_dir() else Path(__file__).resolve().parents[2]
AS_OF = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)


def _load_fixture():
    return _load_json(_synthetic_fixture_path(fixtures_dir()))


_CONDITIONS_CACHE = None


def _conditions():
    """The (deterministic) conditions case report, built once per process and deep-copied per call."""
    global _CONDITIONS_CACHE  # pylint: disable=global-statement
    if _CONDITIONS_CACHE is None:
        _CONDITIONS_CACHE = build_conditions_case_report(as_of=AS_OF)
    return copy.deepcopy(_CONDITIONS_CACHE)


class FactorRegistryTests(unittest.TestCase):
    """Canonical shared factor identity, aliases, new factors and conditions integration."""

    def test_canonical_identity_alias_reuse_new_factor_and_conflict(self):
        registry = EconomicFactorRegistry()
        key = {"subject": "Brent", "metric": "price", "geography": "global", "grade": "dated", "unit": "USD_per_bbl", "currency": "USD", "basis": "spot", "time_bucket": "quarterly"}
        first, status = registry.propose(key)
        second, status2 = registry.propose({**key, "subject": "Brent crude oil"})
        self.assertEqual(status, "new")
        self.assertEqual(status2, "reused")
        self.assertEqual(first, second)
        self.assertIn("brent_crude.price.global", first)
        # New factor outside any predefined taxonomy is accepted if its key is structurally valid.
        new_id, new_status = registry.propose(
            {"subject": "orbital launch cadence", "metric": "count", "geography": "global", "unit": "count", "currency": "none", "basis": "monthly", "time_bucket": "forward"}
        )
        self.assertEqual(new_status, "new")
        self.assertIn("orbital_launch_cadence", new_id)
        with self.assertRaises(ValidationError):
            registry.propose({"subject": "x", "metric": "price"})
        with self.assertRaises(ValidationError):
            registry.propose({**key, "subject": "Brent crude", "unit": "EUR_per_bbl", "currency": "EUR"})
        log_statuses = [entry["status"] for entry in registry.export()["proposals"]]
        self.assertIn("rejected", log_statuses)

    def test_append_only_observations_and_point_in_time_selection(self):
        registry = EconomicFactorRegistry()
        fid, _ = registry.propose({"subject": "test price", "metric": "price", "geography": "global", "unit": "USD_per_bbl", "currency": "USD", "basis": "spot", "time_bucket": "quarterly"})
        registry.add_observation(fid, version="v1", available_at="2026-12-20T00:00:00Z", value=70.0, evidence_ids=["E1"])
        registry.add_observation(fid, version="v2", available_at="2026-12-23T00:00:00Z", value=85.0, evidence_ids=["E2"])
        self.assertEqual(registry.latest_value(fid), 85.0)
        self.assertEqual(registry.as_of(fid, "2026-12-22T00:00:00Z").value, 70.0)
        self.assertEqual(registry.as_of(fid, "2026-12-24T00:00:00Z").value, 85.0)
        self.assertEqual(len(registry.factor(fid).observations), 2)
        with self.assertRaises(ValidationError):
            registry.add_observation(fid, version="v1", available_at="2026-12-20T00:00:00Z", value=99.0)
        self.assertEqual(registry.latest_value(fid), 85.0)

    def test_milestone_3_conditions_integration_and_event_duration(self):
        conditions = _conditions()
        registry = EconomicFactorRegistry()
        integrated = registry.integrate_conditions(conditions, as_of=AS_OF)
        condition_ids = {item["condition_id"] for item in integrated}
        self.assertIn("us.credit.hy_oas", condition_ids)
        self.assertIn("europe.policy_rate", condition_ids)
        self.assertTrue(any(cid.startswith("event_duration.") for cid in condition_ids))
        self.assertTrue(any(cid.startswith("sector.") for cid in condition_ids))
        credit_id = next(item["factor_id"] for item in integrated if item["condition_id"] == "us.credit.hy_oas")
        obs = registry.latest(credit_id)
        self.assertIsNotNone(obs)
        self.assertEqual(obs.unit, "percent")
        self.assertAlmostEqual(obs.value, conditions["structured_inputs"]["condition_ids"]["us.credit.hy_oas"])
        event_item = next(item for item in integrated if item["condition_id"].startswith("event_duration."))
        event_factor = registry.factor(event_item["factor_id"])
        self.assertEqual(event_factor.unit, "count")
        event_actual = registry.latest(event_item["factor_id"])
        self.assertEqual(event_actual.kind, "estimate")
        self.assertIsNotNone(event_actual.uncertainty.get("low"))
        self.assertGreaterEqual(len(registry.scenario_paths), 4)
        # Scenario paths are attached as explicit scenario observations, never numeric facts.
        self.assertIsNotNone(registry.latest(credit_id, scenario=registry.scenario_paths[0]["path_id"]))
        self.assertIsNone(registry.latest(credit_id, scenario=registry.scenario_paths[0]["path_id"]).value)


class SyntheticGraphAndTransmissionTests(unittest.TestCase):
    """Exact numerical validation on synthetic fixtures."""

    @classmethod
    def setUpClass(cls):
        cls.fixture = _load_fixture()
        cls.conditions = _conditions()
        cls.registry, cls.integrated = _build_synthetic_registry(cls.fixture, cls.conditions, AS_OF)
        cls.companies = _build_synthetic_companies(cls.fixture)
        cls.graph = _build_synthetic_graph(cls.fixture, cls.registry)
        cls.config = DiscoveryConfig()
        cls.compiler = GraphCompiler(cls.registry, cls.companies, cls.config)
        cls.compiled = cls.compiler.compile(cls.graph, scenario="baseline", horizon=4)

    def _simulate(self, shocks):
        return simulate_shock(self.compiled, self.registry, self.companies, shocks)

    def _shock(self, scenario_id):
        scenario = next(item for item in self.fixture["shock_scenarios"] if item["scenario_id"] == scenario_id)
        return [parse_shock(item["factor_id"], item["spec"], self.registry, duration_periods=item.get("duration_periods", 1)) for item in scenario["shocks"]]

    def test_oil_shock_producer_airline_distributor_exact_and_independent(self):
        result = self._simulate(self._shock("oil_supply_disruption"))
        impacts = result["company_impacts"]

        def delta(company_id, line, period):
            return impacts[company_id]["financial_estimate_changes"][line]["periods"][period]["delta"]

        self.assertAlmostEqual(delta("oil_producer", "operating_profit", 0), 15.0, places=6)
        self.assertAlmostEqual(delta("oil_producer", "revenue", 0), 15.0, places=6)
        self.assertAlmostEqual(delta("airline", "operating_profit", 0), -4.5, places=6)
        self.assertAlmostEqual(delta("fuel_distributor", "operating_profit", 0), 0.0, places=6)
        self.assertAlmostEqual(delta("fuel_distributor", "operating_profit", 1), -3.0, places=6)
        # Q2 producer/airline are back to zero for a one-quarter disruption.
        self.assertAlmostEqual(delta("oil_producer", "operating_profit", 1), 0.0, places=6)
        self.assertAlmostEqual(delta("airline", "operating_profit", 1), 0.0, places=6)
        # Airline fuel cost is a separate operating driver change.
        drivers = {item["node_id"]: item for item in impacts["airline"]["operating_driver_changes"]}
        self.assertAlmostEqual(drivers["airline.fuel_cost"]["changes"][0]["delta"], 6.0, places=6)

    def test_change_only_jet_spread_updates_airline_not_producer(self):
        spread_id = next(edge.cause_id for edge in self.graph.edges if edge.edge_id == "global:jetfuel:spread")
        result = self._simulate([parse_shock(spread_id, "+2", self.registry, duration_periods=1)])
        impacts = result["company_impacts"]
        airline_q1 = impacts["airline"]["financial_estimate_changes"]["operating_profit"]["periods"][0]["delta"]
        producer_q1 = impacts["oil_producer"]["financial_estimate_changes"]["operating_profit"]["periods"][0]["delta"]
        distributor_q2 = impacts["fuel_distributor"]["financial_estimate_changes"]["operating_profit"]["periods"][1]["delta"]
        self.assertAlmostEqual(airline_q1, -0.75, places=6)
        self.assertAlmostEqual(producer_q1, 0.0, places=6)
        self.assertAlmostEqual(distributor_q2, 0.0, places=6)

    def test_luxury_fx_and_tariff_and_unseen_utility_lag(self):
        result = self._simulate(self._shock("luxury_fx_tariff"))
        luxury = result["company_impacts"]["luxury_house"]
        op = luxury["financial_estimate_changes"]["operating_profit"]["periods"][0]["delta"]
        self.assertAlmostEqual(op, -53.825, places=6)
        rev = luxury["financial_estimate_changes"]["revenue"]["periods"][0]["delta"]
        self.assertAlmostEqual(rev, -16.5, places=6)
        self.assertAlmostEqual(luxury["financial_estimate_changes"]["cost_of_revenue"]["periods"][0]["delta"], 40.625, places=6)
        # Separate shock: only tariff, to show independent sensitivities.
        tariff_id = next(edge.cause_id for edge in self.graph.edges if edge.edge_id == "lux:tariff:cogs")
        tariff_only = self._simulate([parse_shock(tariff_id, "+5pp", self.registry, duration_periods=1)])
        self.assertAlmostEqual(tariff_only["company_impacts"]["luxury_house"]["financial_estimate_changes"]["operating_profit"]["periods"][0]["delta"], -40.625, places=6)
        # Unseen regulated utility: regulatory lag means Q1 zero, Q2 positive.
        utility = self._simulate(self._shock("unseen_utility"))
        util = utility["company_impacts"]["unseen_utility"]["financial_estimate_changes"]["operating_profit"]["periods"]
        self.assertAlmostEqual(util[0]["delta"], 0.0, places=6)
        self.assertAlmostEqual(util[1]["delta"], 22.5, places=6)
        self.assertTrue(utility["qualitative_impacts"])
        unknown = [row for row in utility["break_even"] if row["coefficient_status"] == "unknown"]
        self.assertTrue(unknown)
        self.assertIn("coefficient unknown", unknown[0]["gap"])

    def test_hedge_basis_protection_only_covers_brent_component(self):
        registry = EconomicFactorRegistry()
        brent_id, _ = registry.propose(
            {"subject": "Brent crude", "metric": "price", "geography": "global", "grade": "dated", "unit": "USD_per_bbl", "currency": "USD", "basis": "spot", "time_bucket": "quarterly"}
        )
        jet_id, _ = registry.propose(
            {"subject": "jet fuel", "metric": "price", "geography": "global", "grade": "jet a1", "unit": "USD_per_bbl", "currency": "USD", "basis": "all_in", "time_bucket": "quarterly"}
        )
        registry.add_observation(brent_id, version="v1", available_at=AS_OF, value=70.0)
        registry.add_observation(jet_id, version="v1", available_at=AS_OF, value=90.0)
        company = CompanyBusinessMap(company_id="airline", name="Airline", reporting_currency="USD", unit="USD_m", financial_estimates={"revenue": 2000.0, "operating_profit": 180.0})
        graph = ResearchGraph()
        graph.add_node({"node_id": "airline.fuel_cost", "company_id": "airline", "kind": "operating_driver", "unit": "USD_m", "baseline_value": 900.0})
        graph.add_node({"node_id": "airline.operating_profit", "company_id": "airline", "kind": "financial_line", "unit": "USD_m", "financial_line": "operating_profit", "baseline_value": 180.0})
        common = {
            "company_id": "airline",
            "mechanism": "Unhedged jet fuel cost",
            "direction": 1,
            "financial_line": "fuel_cost",
            "factor_unit": "USD_per_bbl",
            "effect_unit": "USD_m",
            "status": "validated",
            "source": "synthetic_fixture",
            "scenario": "all",
            "supporting_evidence_ids": ["SYN"],
            "materiality": {"potential_impact_pct_operating_profit": 3.0, "criticality": "high"},
        }
        graph.add_edge(
            DependencyEdge.from_dict(
                {**common, "edge_id": "jet:cost", "cause_id": jet_id, "effect_id": "airline.fuel_cost", "sensitivity": {"low": 1.0, "base": 1.0, "high": 1.0, "unit": "USD_m"}, "hedge_coverage": 0.0}
            )
        )
        graph.add_edge(
            DependencyEdge.from_dict(
                {
                    **common,
                    "edge_id": "brent:hedge",
                    "cause_id": brent_id,
                    "effect_id": "airline.fuel_cost",
                    "direction": -1,
                    "mechanism": "Brent hedge gain offsets fuel cost on half of consumption",
                    "sensitivity": {"low": 0.5, "base": 0.5, "high": 0.5, "unit": "USD_m"},
                    "hedge_coverage": 0.0,
                }
            )
        )
        graph.add_edge(
            DependencyEdge.from_dict(
                {
                    **common,
                    "edge_id": "cost:profit",
                    "cause_id": "airline.fuel_cost",
                    "effect_id": "airline.operating_profit",
                    "direction": -1,
                    "mechanism": "Residual fuel cost reduces operating profit",
                    "financial_line": "operating_profit",
                    "factor_unit": "USD_m",
                    "sensitivity": {"low": 1.0, "base": 1.0, "high": 1.0, "unit": "USD_m"},
                    "pass_through": 0.25,
                }
            )
        )
        compiled = GraphCompiler(registry, {"airline": company}, DiscoveryConfig()).compile(graph, scenario="baseline", horizon=2)
        result = simulate_shock(
            compiled, registry, {"airline": company}, [FactorShock(brent_id, 10.0, "USD_per_bbl", "+10", duration_periods=1), FactorShock(jet_id, 12.0, "USD_per_bbl", "+12", duration_periods=1)]
        )
        op = result["company_impacts"]["airline"]["financial_estimate_changes"]["operating_profit"]["periods"][0]["delta"]
        cost = result["company_impacts"]["airline"]["operating_driver_changes"][0]["changes"][0]["delta"]
        self.assertAlmostEqual(cost, 7.0, places=6)
        self.assertAlmostEqual(op, -5.25, places=6)

    def test_nonlinear_threshold_and_uncertainty_range(self):
        registry = EconomicFactorRegistry()
        util_id, _ = registry.propose(
            {"subject": "foundry utilization", "metric": "utilization", "geography": "taiwan", "unit": "percent", "currency": "none", "basis": "level", "time_bucket": "quarterly"}
        )
        registry.add_observation(util_id, version="v1", available_at=AS_OF, value=92.0)
        company = CompanyBusinessMap(company_id="foundry", name="Foundry", reporting_currency="USD", unit="USD_m", financial_estimates={"revenue": 4000.0, "operating_profit": 500.0})
        graph = ResearchGraph()
        graph.add_node({"node_id": "foundry.operating_profit", "company_id": "foundry", "kind": "financial_line", "unit": "USD_m", "financial_line": "operating_profit", "baseline_value": 500.0})
        edge = DependencyEdge.from_dict(
            {
                "edge_id": "util:profit",
                "cause_id": util_id,
                "effect_id": "foundry.operating_profit",
                "company_id": "foundry",
                "mechanism": "High utilization triggers capacity constraint costs",
                "direction": -1,
                "financial_line": "operating_profit",
                "factor_unit": "percent",
                "effect_unit": "USD_m",
                "sensitivity": {"low": 1.0, "base": 2.0, "high": 3.0, "unit": "USD_m"},
                "thresholds": [{"value": 95.0, "operator": ">=", "effect": "capacity_constraint", "sensitivity_multiplier": 1.5, "additional_impact": 3.0}],
                "status": "validated",
                "source": "synthetic_fixture",
                "scenario": "all",
                "materiality": {"potential_impact_pct_operating_profit": 5.0, "criticality": "high"},
            }
        )
        graph.add_edge(edge)
        compiled = GraphCompiler(registry, {"foundry": company}, DiscoveryConfig()).compile(graph, scenario="baseline", horizon=1)
        result = simulate_shock(compiled, registry, {"foundry": company}, [FactorShock(util_id, 4.0, "percent", "+4pp", duration_periods=1)])
        row = result["company_impacts"]["foundry"]["financial_estimate_changes"]["operating_profit"]["periods"][0]
        self.assertAlmostEqual(row["delta"], -15.0, places=6)
        self.assertEqual(len(result["threshold_events"]), 1)
        self.assertAlmostEqual(row["low"], -4.0 * 1.5 - 3.0, places=6)
        self.assertAlmostEqual(row["high"], -12.0 * 1.5 - 3.0, places=6)

    def test_duplicate_dependency_overlap_resolution_units_and_materiality(self):
        # Duplicate route dropped.
        dropped_ids = {item["dropped_edge_id"] for item in self.compiled.duplicates_removed}
        self.assertIn("oil:brent:revenue:duplicate", dropped_ids)
        # All-in route replaces overlapping component route.
        dropped_overlap = {edge_id for item in self.compiled.overlap_resolutions for edge_id in item["dropped_edge_ids"]}
        self.assertIn("air:brent:fuelcost_component", dropped_overlap)
        kept_overlap = {edge_id for item in self.compiled.overlap_resolutions for edge_id in item["kept_edge_ids"]}
        self.assertIn("air:jetfuel:fuelcost", kept_overlap)
        # Packaging paths aggregated by shared cause then pruned (0.8% < 2%).
        pruned_ids = {item["edge_id"] for item in self.compiled.pruned_edges}
        self.assertEqual(pruned_ids, {"lux:pack:1", "lux:pack:2"})
        # Unknown/critical qualitative edge preserved (never equated with immaterial).
        self.assertIn("util:queue:profit", {edge.edge_id for edge in self.compiled.active_edges})
        # Unit mismatch is rejected with explicit unit_errors.
        graph2 = copy.deepcopy(self.graph)
        bad = copy.deepcopy(next(edge for edge in self.graph.edges if edge.edge_id == "oil:brent:revenue"))
        bad.edge_id = "oil:bad_unit"
        bad.factor_unit = "percent"
        graph2.add_edge(bad)
        compiled2 = self.compiler.compile(graph2, scenario="baseline", horizon=1)
        self.assertIn("oil:bad_unit", {item["edge_id"] for item in compiled2.unit_errors})

    def test_cycle_detection_and_lagged_feedback(self):
        cycles = self.graph.find_cycles()
        self.assertEqual(cycles, [])
        time_graph = ResearchGraph()
        for factor in self.registry.factors():
            time_graph.add_node({"node_id": factor.factor_id, "kind": "shared_factor", "unit": factor.unit})
        for payload in self.fixture["cycle_examples"]["time_lagged"]["edges"]:
            time_graph.add_edge(DependencyEdge.from_dict(payload))
        time_cycles = time_graph.find_cycles()
        self.assertEqual(len(time_cycles), 1)
        self.assertEqual(time_cycles[0]["classification"], "time_lagged_feedback")
        self.assertTrue(time_cycles[0]["representable_with_lags"])
        compiled = self.compiler.compile(time_graph, scenario="baseline", horizon=4)
        self.assertEqual(len(compiled.feedback_loops), 1)
        self.assertGreater(len(compiled.ordered_instances), 0)
        same_graph = ResearchGraph()
        for factor in self.registry.factors():
            same_graph.add_node({"node_id": factor.factor_id, "kind": "shared_factor", "unit": factor.unit})
        for payload in self.fixture["cycle_examples"]["same_period"]["edges"]:
            same_graph.add_edge(DependencyEdge.from_dict(payload))
        self.assertFalse(same_graph.find_cycles()[0]["representable_with_lags"])
        with self.assertRaises(CycleError):
            self.compiler.compile(same_graph, scenario="baseline", horizon=2)


class SelectiveInvalidationTests(unittest.TestCase):
    """Scoped downstream invalidation and point-in-time cache replay."""

    def test_selective_invalidation_and_replay_across_companies_and_conditions(self):
        registry = EconomicFactorRegistry()
        brent_id, _ = registry.propose(
            {"subject": "Brent crude", "metric": "price", "geography": "global", "grade": "dated", "unit": "USD_per_bbl", "currency": "USD", "basis": "spot", "time_bucket": "quarterly"}
        )
        fx_id, _ = registry.propose({"subject": "EUR USD FX", "metric": "spot rate", "geography": "global", "unit": "USD_per_EUR", "currency": "USD", "basis": "spot", "time_bucket": "quarterly"})
        registry.add_observation(brent_id, version="v1", available_at="2026-12-20T00:00:00Z", value=70.0)
        registry.add_observation(fx_id, version="v1", available_at="2026-12-20T00:00:00Z", value=1.10)
        conditions = _conditions()
        integrated = registry.integrate_conditions(conditions, as_of=AS_OF)
        credit_id = next(item["factor_id"] for item in integrated if item["condition_id"] == "us.credit.hy_oas")
        europe_id = next(item["factor_id"] for item in integrated if item["condition_id"] == "europe.policy_rate")
        cache = DependencyResultCache()
        cache.register_consumer("oil_producer", [brent_id], company_id="oil_producer")
        cache.register_consumer("airline", [brent_id], company_id="airline")
        cache.register_consumer("luxury", [fx_id], company_id="luxury")
        cache.register_consumer("us_panel", [credit_id], label="US panel")
        cache.register_consumer("europe_panel", [europe_id], label="Europe panel")
        cache.register_consumer("derived_panel", [], depends_on_consumers=["airline"])
        for key in ("oil_producer", "airline", "luxury", "us_panel", "europe_panel", "derived_panel"):
            cache.put_result(key, {"key": key, "version": 1}, registry, as_of="2026-12-20T00:00:00Z")
        update = cache.record_factor_update(brent_id, registry, version="v2", available_at="2026-12-23T00:00:00Z", value=85.0)
        self.assertEqual(update["invalidated_consumers"], ["airline", "derived_panel", "oil_producer"])
        self.assertIn("luxury", update["unaffected_consumers"])
        self.assertIsNone(cache.get_result("oil_producer"))
        self.assertIsNotNone(cache.get_result("luxury"))
        self.assertIsNone(cache.get_result("derived_panel"))
        cache.put_result("oil_producer", {"key": "oil_producer", "version": 2}, registry, as_of="2026-12-23T00:00:00Z")
        before = cache.replay_result("oil_producer", "2026-12-20T00:00:00Z", registry)
        after = cache.replay_result("oil_producer", "2026-12-23T00:00:00Z", registry)
        self.assertEqual(before["status"], "replayed")
        self.assertEqual(before["result"]["version"], 1)
        self.assertEqual(after["result"]["version"], 2)
        # Milestone 3 condition update invalidates only US consumer, not Europe/luxury.
        condition_update = cache.record_factor_update(credit_id, registry, version="conditions-v2", available_at="2026-12-23T00:00:00Z", value=4.25)
        self.assertIn("us_panel", condition_update["invalidated_consumers"])
        self.assertNotIn("europe_panel", condition_update["invalidated_consumers"])
        self.assertNotIn("luxury", condition_update["invalidated_consumers"])
        self.assertIsNotNone(cache.get_result("europe_panel"))


class FakeDependencyAI:
    """Fake dependency AI returning grounded synthetic responses by node ID."""

    def __init__(self, responses, *, invalid_grounding=False, invalid_citation=False, cost_per_call=0.01):
        self.responses = responses
        self.invalid_grounding = invalid_grounding
        self.invalid_citation = invalid_citation
        self.cost_per_call = cost_per_call
        self.calls = []
        self.budget_eur = 1.0

    def usage_summary(self):
        """Return fake usage totals for budget checks."""
        cost = len(self.calls) * self.cost_per_call
        return {
            "model": "fake-dependency",
            "calls": len(self.calls),
            "input_tokens": len(self.calls) * 100,
            "output_tokens": len(self.calls) * 50,
            "estimated_cost_usd": cost,
            "estimated_cost_eur": cost,
            "budget_eur": self.budget_eur,
            "call_records": [{"role": call, "status": "ok"} for call in self.calls],
        }

    def chat_json(self, role, system, user, *, max_output_tokens=700, **kwargs):
        """Return a fake dependency response keyed by the role's node id."""
        del system, user, max_output_tokens
        node_id = role.split(":", 1)[1] if ":" in role else role
        self.calls.append(node_id)
        payload = copy.deepcopy(self.responses.get(node_id, {"role": "dependency_researcher", "upstream_factors": [], "stop_reason": "no_material_upstream"}))
        if self.invalid_citation:
            payload["upstream_factors"] = [
                {
                    "factor_key": {"subject": "bad factor", "metric": "price", "geography": "global", "unit": "index", "currency": "none", "basis": "level", "time_bucket": "quarterly"},
                    "mechanism": "Higher consumer demand increases sales volume and revenue.",
                    "evidence_ids": ["NOT_REAL"],
                    "direction": "positive",
                }
            ]
        if self.invalid_grounding:
            payload["upstream_factors"] = [
                {
                    "factor_key": {"subject": "bad factor", "metric": "price", "geography": "global", "unit": "index", "currency": "none", "basis": "level", "time_bucket": "quarterly"},
                    "mechanism": "Orbital telemetry refracted across Martian dust storms.",
                    "evidence_ids": ["E1"],
                    "direction": "positive",
                }
            ]
        return payload


class DiscoveryEngineTests(unittest.TestCase):
    """Recursive frontier control, validation, grounding and coefficient rejection."""

    def setUp(self):
        self.company = CompanyBusinessMap(
            company_id="testco",
            name="Test Co",
            reporting_currency="USD",
            unit="USD_m",
            financial_estimates={"revenue": 1000.0, "operating_profit": 120.0},
            segments=[{"segment_id": "core", "name": "Core", "share": 1.0}],
        )
        self.evidence = [
            {
                "evidence_id": "E1",
                "company_id": "testco",
                "text": "Higher consumer demand increases sales volume and revenue. Disposable income raises consumer demand. Input costs reduce margin.",
            }
        ]
        self.seed = [{"node_id": "testco.revenue", "name": "Revenue", "unit": "USD_m", "baseline_value": 1000.0, "financial_line": "revenue", "priority": 10.0}]

    def _factor_payload(self, subject, metric="volume"):
        return {
            "factor_key": {"subject": subject, "metric": metric, "geography": "united states", "grade": "standard", "unit": "index", "currency": "none", "basis": "level", "time_bucket": "quarterly"},
            "name": subject,
            "mechanism": "Higher consumer demand increases sales volume and revenue.",
            "effect_node": "testco.revenue",
            "financial_line": "revenue",
            "direction": "positive",
            "sensitivity": {"low": None, "base": None, "high": None, "unit": "USD_m"},
            "evidence_ids": ["E1"],
            "category": "hypothesis",
            "confidence": "medium",
        }

    def _run(self, responses, client=None, config=None, registry=None):
        config = config or DiscoveryConfig(max_depth=3, max_model_calls=6, max_new_nodes=10)
        client = client or FakeDependencyAI(responses)
        registry = registry or EconomicFactorRegistry()
        engine = DependencyDiscoveryEngine(
            registry,
            {"testco": self.company},
            config,
            ai_client=client,
            evidence_by_company={"testco": self.evidence},
        )
        engine.graph = ResearchGraph()
        result = engine.discover_company(self.company, copy.deepcopy(self.seed))
        return result, engine, registry, client

    def test_multi_level_recursion_new_factors_and_stop_reasons(self):
        responses = {
            "testco.revenue": {
                "role": "dependency_researcher",
                "upstream_factors": [self._factor_payload("consumer demand")],
                "stop_reason": "needs upstream research",
            },
        }
        # Find the canonical ID of the first proposed factor to add a depth-1 response.
        tmp_registry = EconomicFactorRegistry()
        first_id, _ = tmp_registry.propose(self._factor_payload("consumer demand")["factor_key"])
        second_payload = self._factor_payload("disposable income")
        second_payload["effect_node"] = first_id
        second_payload["mechanism"] = "Disposable income raises consumer demand."
        second_id, _ = tmp_registry.propose(second_payload["factor_key"])
        responses[first_id] = {
            "role": "dependency_researcher",
            "upstream_factors": [second_payload],
            "unresolved_material_dependencies": [{"description": "Interest burden channel", "why_stopped": "no evidence", "next_test": "extract debt maturity"}],
            "stop_reason": "depth stop",
        }
        responses[second_id] = {"role": "dependency_researcher", "upstream_factors": [], "stop_reason": "no_material_upstream"}
        config = DiscoveryConfig(max_depth=3, max_model_calls=6, max_new_nodes=10)
        result, engine, _, _ = self._run(responses, config=config)
        researched = [node for node in result.visited_nodes if node["status"] == "researched"]
        self.assertEqual([node["depth"] for node in researched], [0, 1, 2])
        self.assertEqual(len(result.factor_proposals), 2)
        self.assertTrue(all(edge.status == "validated_ai" for edge in engine.graph.edges))
        self.assertTrue(any(item["description"] == "Interest burden channel" for item in result.unresolved))
        self.assertEqual(len(engine.graph.edges), 2)

    def test_call_budget_and_depth_limit_preserve_unresolved(self):
        responses = {
            "testco.revenue": {
                "role": "dependency_researcher",
                "upstream_factors": [self._factor_payload("consumer demand")],
                "stop_reason": "next",
            }
        }
        config = DiscoveryConfig(max_depth=3, max_model_calls=1, max_new_nodes=10)
        result, _, _, client = self._run(responses, config=config)
        self.assertEqual(len(client.calls), 1)
        self.assertTrue(any(item["reason"] == "call_budget_exhausted" for item in result.stop_reasons))
        self.assertTrue(any(item["reason"] == "call_budget_exhausted" for item in result.unresolved))
        # Depth limit path
        config2 = DiscoveryConfig(max_depth=1, max_model_calls=6, max_new_nodes=10)
        result2, _, _, client2 = self._run(responses, config=config2)
        self.assertEqual(len(client2.calls), 1)
        self.assertTrue(any(item["reason"] == "depth_limit_reached_for_upstream_factor" for item in result2.stop_reasons))
        # Cost budget path
        client3 = FakeDependencyAI(responses, cost_per_call=0.5)
        config3 = DiscoveryConfig(max_depth=3, max_model_calls=6, max_cost_eur=0.2)
        result3, _, _, _ = self._run(responses, client=client3, config=config3)
        self.assertTrue(any(item["reason"] == "cost_budget_exhausted" for item in result3.stop_reasons))

    def test_citation_and_grounding_rejection(self):
        result, engine, _, _ = self._run({}, client=FakeDependencyAI({}, invalid_citation=True))
        self.assertFalse(engine.graph.edges)
        self.assertTrue(any("unknown evidence_ids" in item["reason"] for item in result.rejected_edges))
        result2, engine2, _, _ = self._run({}, client=FakeDependencyAI({}, invalid_grounding=True))
        self.assertFalse(engine2.graph.edges)
        self.assertTrue(any("does not support mechanism" in item["reason"] for item in result2.rejected_edges))

    def test_unsupported_coefficient_is_rejected_not_invented(self):
        payload = self._factor_payload("consumer demand")
        payload["sensitivity"] = {"low": 42.5, "base": 50.0, "high": 60.0, "unit": "USD_m"}
        result, engine, _, _ = self._run({"testco.revenue": {"role": "dependency_researcher", "upstream_factors": [payload]}})
        self.assertEqual(len(result.coefficient_rejections), 1)
        self.assertEqual(len(engine.graph.edges), 1)
        edge = engine.graph.edges[0]
        self.assertIsNone(edge.sensitivity["base"])
        self.assertEqual(edge.relationship, "qualitative")
        self.assertIn("coefficients_unverified_qualitative", edge.route_note)

    def test_forecast_latest_does_not_stop_upstream_research(self):
        from types import SimpleNamespace

        from invest.dependencies.discovery import _reusable_observed_series, reusable_observed_series

        class Registry:
            def __init__(self, observation):
                self.observation = observation

            def latest(self, _factor_id):
                return self.observation

        self.assertIs(_reusable_observed_series, reusable_observed_series)
        self.assertFalse(reusable_observed_series(Registry(SimpleNamespace(kind="forecast", value=10.0)), "f"))
        self.assertFalse(reusable_observed_series(Registry(SimpleNamespace(kind="actual", value=None)), "f"))
        self.assertTrue(reusable_observed_series(Registry(SimpleNamespace(kind="actual", value=10.0)), "f"))
        self.assertFalse(reusable_observed_series(Registry(None), "f"))

    def test_would_create_cycle_matches_legacy_reachability(self):
        from types import SimpleNamespace

        from invest.dependencies.graph import would_create_cycle

        existing = [
            SimpleNamespace(cause_id="A", effect_id="B"),
            SimpleNamespace(cause_id="B", effect_id="C"),
        ]
        self.assertTrue(would_create_cycle(existing, "C", "A"))
        self.assertFalse(would_create_cycle(existing, "D", "C"))
        self.assertTrue(would_create_cycle(existing, "A", "A"))
        self.assertFalse(would_create_cycle([], "A", "B"))
        self.assertTrue(would_create_cycle([{"cause_id": "A", "effect_id": "B"}], "B", "A"))

    def test_normalize_deep_scope_defaults_and_invalid_values(self):
        from invest.analysis.dependencies import _normalize_deep_scope

        defaults = {"max_depth": 2, "max_seeds": 4, "max_cost_eur": 0.5, "max_new_nodes": 6, "max_model_calls": 6}
        self.assertEqual(_normalize_deep_scope(), defaults)
        self.assertEqual(_normalize_deep_scope(None), defaults)
        self.assertEqual(_normalize_deep_scope({"max_depth": "3", "max_cost_eur": "bad", "max_seeds": -1, "max_model_calls": True}), {**defaults, "max_depth": 3})

    def test_deep_scope_max_depth_propagated_to_discovery_config(self):
        import inspect
        from types import SimpleNamespace
        from unittest.mock import patch

        from invest.analysis.dependencies import _expand_deep_dependency_chain, run_generic_dependency_research

        self.assertNotIn("graph", inspect.signature(_expand_deep_dependency_chain).parameters)
        self.assertIn("deep_scope", inspect.signature(_expand_deep_dependency_chain).parameters)
        self.assertIn("deep_scope", inspect.signature(run_generic_dependency_research).parameters)

        class FakeClient:
            budget_eur = 1.0

            def usage_summary(self):
                return {"estimated_cost_eur": 0.1}

        class FakeRegistry:
            def factor_ids(self):
                return ["F1"]

            def latest(self, _factor_id):
                return SimpleNamespace(kind="forecast", value=5.0)

            def factor(self, factor_id):
                return SimpleNamespace(name=factor_id, unit="index")

        class FakeEstimator:
            def estimate_many(self, _company, _proposals):
                edge = SimpleNamespace(
                    edge_id="deep_discovered",
                    cause_id="F2",
                    effect_id="F1",
                    financial_line="operating_profit",
                    estimation_method="E_explicit_assumption_range",
                    evidence_class="assumption_range",
                    basis_label="deep_discovery_assumption_range",
                    source="ai_discovery",
                    supporting_evidence_ids=["E1"],
                    estimation_limitations=["bounded range"],
                )
                return {"accepted": [SimpleNamespace(edge=edge)], "rejected": []}

        legacy_edge = SimpleNamespace(edge_id="base_edge", cause_id="F1", effect_id="testco.revenue", financial_line="revenue", sensitivity={"base": 10.0})
        company = SimpleNamespace(company_id="testco", name="Test Co", unit="USD_m", evidence=[{"evidence_id": "E1", "text": "Higher demand raises sales."}], financial_estimates={})
        discovered_edge = SimpleNamespace(
            status="validated_ai",
            edge_id="disc_1",
            cause_id="F2",
            effect_id="F1",
            supporting_evidence_ids=["E1"],
            sensitivity={"base": 2.0, "low": 1.0, "high": 3.0, "unit": "index"},
            effect_unit="index",
            factor_unit="index",
            financial_line="operating_profit",
            mechanism="Higher upstream price increases operating cost.",
            direction=-1,
            confidence="medium",
        )
        discovery = SimpleNamespace(
            graph=SimpleNamespace(edges=[discovered_edge]),
            stop_reasons=[{"reason": "depth_limit", "node_id": "F2"}],
            unresolved=[],
            ai_mode="live",
            ai_calls=2,
            usage={"calls": 2},
            factor_proposals=[],
        )
        fake_engine = SimpleNamespace(discover_company=lambda _company, _seeds: discovery)
        accepted_result = {"accepted": [SimpleNamespace(edge=legacy_edge)]}
        with patch("invest.analysis.dependencies.DependencyDiscoveryEngine", return_value=fake_engine) as engine_cls:
            review = _expand_deep_dependency_chain(
                company=company,
                company_id="testco",
                registry=FakeRegistry(),
                estimator=FakeEstimator(),
                accepted_result=accepted_result,
                ai_client=FakeClient(),
                evidence_by_id={"E1": {"evidence_id": "E1"}},
                depth="deep",
                deep_scope={"max_depth": 3},
            )
        config = engine_cls.call_args.kwargs["config"]
        self.assertEqual(config.max_depth, 3)
        self.assertEqual(review["config"]["max_depth"], 3)
        self.assertEqual(review["max_upstream_edges_per_seed"], 3)
        self.assertEqual(review["deep_scope"]["max_depth"], 3)
        self.assertEqual(review["validated_live_edges"], 1)

    def test_discovery_cost_budget_uses_run_delta_not_prior_cumulative_usage(self):
        responses = {"testco.revenue": {"role": "dependency_researcher", "upstream_factors": [], "stop_reason": "no_material_upstream"}}
        client = FakeDependencyAI(responses, cost_per_call=0.01)
        client.calls = ["prior:0", "prior:1", "prior:2", "prior:3", "prior:4"]
        config = DiscoveryConfig(max_depth=2, max_model_calls=4, max_new_nodes=4, max_cost_eur=0.02)
        result, _engine, _registry, _client = self._run(responses, client=client, config=config)
        self.assertGreaterEqual(result.ai_calls, 1)
        self.assertNotIn("cost_budget_exhausted", {row.get("reason") for row in result.stop_reasons})
        self.assertEqual(
            next(row for row in result.visited_nodes if row.get("status") == "researched")["mode"],
            "live",
        )

    def test_existing_shared_observation_reused_without_new_call(self):
        registry = EconomicFactorRegistry()
        factor_id, _ = registry.propose(self._factor_payload("consumer demand")["factor_key"])
        registry.add_observation(factor_id, version="v1", available_at=AS_OF, value=100.0, evidence_ids=["E1"])
        responses = {"testco.revenue": {"role": "dependency_researcher", "upstream_factors": [self._factor_payload("consumer demand")]}}
        result, engine, registry, client = self._run(responses, registry=registry)
        self.assertEqual(len(client.calls), 1)
        self.assertTrue(any(item["factor_id"] == factor_id for item in result.factor_reuse))
        self.assertTrue(any(edge.cause_id == factor_id for edge in engine.graph.edges))


class DependencyCaseReportTests(unittest.TestCase):
    """End-to-end Milestone 5 report, real AI snapshot replay, CLI and outputs."""

    @classmethod
    def setUpClass(cls):
        cls.report = build_dependencies_case_report()

    def test_all_validation_checks_pass_exact_matrix(self):
        failed = [check for check in self.report["checks"] if not check["passed"]]
        self.assertEqual(failed, [])
        checks = {check["name"]: check for check in self.report["checks"]}
        self.assertIn("producer op profit delta 15.0", checks["independent_company_sensitivities"]["detail"])
        self.assertIn("airline -4.5", checks["independent_company_sensitivities"]["detail"])
        self.assertIn("Manufacturer Q1 60.0", checks["semiconductor_shared_factor_opposite_signs"]["detail"])
        self.assertIn("Luxury Q1 operating profit delta -53.825", checks["luxury_fx_and_tariff"]["detail"])
        self.assertIn("Unseen regulated utility", checks["unseen_company_generic_discovery"]["detail"])
        self.assertIn("Brent/jet-fuel", checks["shared_factor_reuse"]["detail"])
        # Recorded AI usage/cost is reported and replay is external-call-free.
        cost = self.report["cost_summary"]
        metadata = self.report["separation"]["ai_usage"]["snapshot_metadata"]
        self.assertEqual(metadata["calls"], 4)
        self.assertEqual(metadata["input_tokens"], 20200)
        self.assertEqual(metadata["output_tokens"], 8390)
        self.assertAlmostEqual(metadata["estimated_cost_usd"], 0.06215, places=5)
        self.assertAlmostEqual(metadata["estimated_cost_eur"], 0.058046, places=4)
        self.assertEqual(cost["recorded_ai_calls"], 4)
        self.assertEqual(cost["recorded_ai_input_tokens"], 20200)
        self.assertEqual(cost["recorded_ai_output_tokens"], 8390)
        self.assertTrue(cost["replay"])
        self.assertEqual(cost["external_calls"], 0)

    def test_real_ai_discovery_is_real_evidence_linked_and_grounded(self):
        evidence_ids = {item["evidence_id"] for item in self.report["evidence_register"]}
        for company_id in ("ferrari", "salesforce"):
            company = self.report["companies"][company_id]
            self.assertEqual(company["source"], "real_ai_evidence")
            discovery = company["discovery"]
            self.assertGreaterEqual(len(discovery["factor_proposals"]), 1)
            self.assertTrue(discovery["factor_proposals"])
            self.assertFalse(discovery["rejected_edges"])
            for exposure in company["strongest_exposures"]:
                self.assertTrue(exposure["supporting_evidence_ids"])
                self.assertTrue(set(exposure["supporting_evidence_ids"]) <= evidence_ids)
                # Real evidence does not quantify company-specific coefficients; none should be invented.
                self.assertTrue(exposure["qualitative"])
                self.assertIsNone(exposure["sensitivity"]["base"])
            self.assertTrue(any(item["reused"] for item in discovery["factor_reuse"]))
        # Salesforce recursive depth-1 response proves multi-level AI discovery on real evidence.
        salesforce_nodes = self.report["companies"]["salesforce"]["discovery"]["visited_nodes"]
        self.assertTrue(any(node["depth"] == 1 and node["status"] == "researched" for node in salesforce_nodes))
        self.assertGreaterEqual(self.report["graph_compilation"]["real_graph"]["compiled"]["edge_count"], 10)
        self.assertEqual(self.report["graph_compilation"]["real_graph"]["compiled"]["unit_errors"], [])

    def test_company_inspection_view_exposures_unresolved_sources_and_mermaid(self):
        ferrari = self.report["companies"]["ferrari"]
        self.assertTrue(ferrari["strongest_exposures"])
        self.assertTrue(ferrari["unresolved_risks"]["unresolved_dependencies"])
        self.assertTrue(ferrari["sources"])
        self.assertIn("flowchart LR", ferrari["mermaid"])
        self.assertIn("eur_usd_fx.spot_rate", ferrari["mermaid"])
        mermaid = render_dependencies_mermaid(self.report, "airline")
        self.assertIn("flowchart LR", mermaid)
        self.assertNotIn("air:brent:fuelcost_component", mermaid)
        oil = self.report["companies"]["oil_producer"]
        self.assertEqual([item["edge_id"] for item in oil["strongest_exposures"]], ["oil:brent:revenue", "oil:rev:profit"])
        luxury = self.report["companies"]["luxury_house"]
        self.assertTrue(any(item["reason"] == "pruned_below_materiality_after_shared_cause_aggregation" for item in luxury["unresolved_risks"]["unresolved_dependencies"]))
        utility = self.report["companies"]["unseen_utility"]
        self.assertTrue(any(item["coefficient_status"] == "unknown" for item in utility["shock_summary"]["unseen_utility"]["break_even"]))

    def test_cache_cycle_materiality_and_structured_m6_outputs(self):
        cache = self.report["cache_and_invalidation"]
        self.assertEqual(cache["brent_update"]["invalidated_consumers"], ["airline_jet_fuel_exposure", "fuel_distributor_brent_exposure", "oil_producer_brent_exposure"])
        self.assertIn("luxury_fx_tariff_exposure", cache["brent_update"]["unaffected_consumers"])
        self.assertEqual(cache["replay_before_update"]["status"], "replayed")
        self.assertEqual(cache["replay_after_update"]["status"], "replayed")
        condition = cache["condition_update"]
        self.assertIn("us_financial_sector_panel", condition["invalidated_consumers"])
        self.assertIn("europe_macro_panel", condition["unaffected_consumers"])
        cycles = self.report["graph_compilation"]["cycle_validation"]
        self.assertTrue(cycles["time_lagged_feedback"]["representable_with_lags"])
        self.assertTrue(cycles["same_period_cycle"]["prohibited_cycle_rejection"]["rejected"])
        self.assertEqual(cycles["same_period_cycle"]["prohibited_cycle_rejection"]["path"][-1], cycles["same_period_cycle"]["prohibited_cycle_rejection"]["path"][0])
        materiality = self.report["materiality_and_recursion"]
        self.assertEqual({item["edge_id"] for item in materiality["pruned_edges"]}, {"lux:pack:1", "lux:pack:2"})
        self.assertIn("oil:brent:revenue:duplicate", {item["dropped_edge_id"] for item in materiality["duplicates_removed"]})
        self.assertTrue(any("air:brent:fuelcost_component" in item["dropped_edge_ids"] for item in materiality["overlap_resolutions"]))
        structured = self.report["structured_outputs_for_valuation_m6"]
        self.assertEqual(structured["valuation_interface_version"], "m6-dependency-inputs-v1")
        self.assertIn("oil_producer", structured["companies"])
        self.assertTrue(structured["companies"]["oil_producer"]["factor_exposures"])
        self.assertIn("GLOBAL_INFLATION_SHOCK", structured["companies"]["oil_producer"]["scenario_paths"])

    def test_report_replay_tamper_rejection_text_and_json(self):
        serialized = report_to_json(self.report)
        round_trip = json.loads(serialized)
        replayed = replay_dependencies_case_report(round_trip)
        self.assertEqual(replayed["manifest"]["fingerprint"], self.report["manifest"]["fingerprint"])
        self.assertTrue(replayed["manifest"]["replay_verification"]["verified"])
        text = render_dependencies_text(self.report)
        self.assertIn("strongest exposures", text)
        self.assertIn("unresolved risks", text)
        self.assertIn("mermaid: invest drivers-case", text)
        self.assertIn("Ferrari N.V.", text)
        tampered = json.loads(serialized)
        tampered["manifest"]["input_digests"]["synthetic/dependencies/cases.json"] = "0" * 64
        with self.assertRaises(EvidenceError):
            replay_dependencies_case_report(tampered)
        # Real AI snapshot digest is also protected.
        tampered2 = json.loads(serialized)
        tampered2["manifest"]["input_digests"]["dependencies/ai_snapshot.json"] = "1" * 64
        with self.assertRaises(EvidenceError):
            replay_dependencies_case_report(tampered2)


def _run_cli(args):
    return run_cli(args)


class DependencyCliTests(unittest.TestCase):
    """CLI inspection, shocks, Mermaid and replay."""

    def test_cli_drivers_case_json_shock_and_replay(self):
        # One real subprocess smoke for the ``python -m invest`` entry point.
        # (Mermaid CLI output is covered by the direct render assertions in
        # DependencyCaseReportTests; replay below reuses this run's JSON instead
        # of paying for another full case-report build via --output.)
        json_run = run_cli_subprocess(["drivers-case", "--company", "airline,ferrari", "--format", "json"])
        self.assertEqual(json_run.returncode, 0, json_run.stderr)
        report = json.loads(json_run.stdout)
        self.assertEqual(report["milestone"], "5")
        self.assertEqual(set(report["companies"]), {"airline", "ferrari"})
        self.assertTrue(all(check["passed"] for check in report["checks"]))
        brent_id = "brent_crude.price.global.dated.usd_per_bbl.usd.spot.quarterly"
        shock_run = _run_cli(["drivers-case", "--company", "oil_producer,airline,fuel_distributor", "--format", "text", "--shock", f"{brent_id}=+10", "--shock-duration", "1"])
        self.assertEqual(shock_run.returncode, 0, shock_run.stderr)
        self.assertIn("scenario custom_shock", shock_run.stdout)
        self.assertIn("Q1 +15.000", shock_run.stdout)
        self.assertIn("Q1 -3.750", shock_run.stdout)
        self.assertIn("Q2 -3.000", shock_run.stdout)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "m5.json"
            path.write_text(json_run.stdout, encoding="utf-8")
            replay_run = _run_cli(["replay", str(path), "--format", "json"])
            self.assertEqual(replay_run.returncode, 0, replay_run.stderr)
            replayed = json.loads(replay_run.stdout)
            self.assertTrue(replayed["manifest"]["replay_verification"]["verified"])
            self.assertEqual(replayed["manifest"]["fingerprint"], report["manifest"]["fingerprint"])
            self.assertEqual(replayed["cost_summary"]["external_calls"], 0)
