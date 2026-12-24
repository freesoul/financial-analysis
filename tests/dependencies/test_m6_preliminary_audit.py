"""Preliminary Milestone 6 audits: dimensional correctness, metric taxonomy, empirical ranges and cold-cache discovery."""

import copy
import json
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from invest.cases.dependencies_research_case import build_dependencies_research_report
from invest.config import fixtures_dir
from invest.data.http import CachedHttpClient
from invest.dependencies.cold_start import resolve_unseen_company
from invest.dependencies.factors import EconomicFactorRegistry
from invest.dependencies.graph import GraphCompiler, ResearchGraph
from invest.dependencies.model import CompanyBusinessMap, DependencyEdge, DiscoveryConfig
from invest.dependencies.transmission import FactorShock, simulate_shock
from invest.errors import ValidationError
from invest.valuation.metrics import classify_metric, tax_basis, validate_metric_propagation

ROOT = Path(__file__).resolve().parents[1] if (Path(__file__).resolve().parents[1] / "src" / "invest").is_dir() else Path(__file__).resolve().parents[2]


class FerrariDimensionalAuditTests(unittest.TestCase):
    """Audit Ferrari's €0.1101m/quarter legacy coefficient and spare-parts contamination."""

    @classmethod
    def setUpClass(cls):
        cls.report = build_dependencies_research_report()
        cls.ferrari = cls.report["companies"]["ferrari"]
        cls.exposure = next(e for e in cls.ferrari["material_dependencies"] if e["edge_id"] == "ferrari_shipment_volume_to_revenue")
        cls.ship_factor_id = cls.report["framework"]["factor_ids"]["ferrari_shipments"]

    def test_quarterly_factor_is_flow_and_formula_has_no_double_quarter_normalization(self):
        formula = self.exposure["calculation_audit"]["formula"]
        self.assertNotIn("quarters_per_year", formula)
        self.assertAlmostEqual(self.exposure["sensitivity"]["base"], 6005.0 * 0.75 / 13640.0, places=9)
        self.assertAlmostEqual(self.exposure["sensitivity"]["low"], 6005.0 * 0.50 / 13640.0, places=9)
        self.assertAlmostEqual(self.exposure["sensitivity"]["high"], 6005.0 * 1.00 / 13640.0, places=9)
        # Factor baseline is quarterly flow (13,640 annual / 4 = 3,410), not annual shipments with /4 edge trick.
        factor_obs = self.report["framework"]["entity_factor_observations"]["ferrari_shipments"]
        self.assertAlmostEqual(factor_obs["value"], 13640.0 / 4.0)
        self.assertIn("13,640 / 4", factor_obs["note"])
        # Old erroneous sensitivity was 0.44025/4 = 0.11006; new high bound is 0.44025 and base lower due spare parts.
        self.assertGreater(self.exposure["sensitivity"]["base"], 0.11)
        self.assertNotAlmostEqual(self.exposure["sensitivity"]["base"], 6005.0 / 13640.0 / 4.0, places=4)

    def test_annual_shipment_change_maps_to_four_quarter_total_without_double_count(self):
        inflation = self.ferrari["scenario_impacts"]["GLOBAL_INFLATION_SHOCK"]
        paths = [p for p in inflation["applicable_factor_paths"] if p["factor_id"] == self.ship_factor_id]
        self.assertEqual(len(paths), 1)
        path = paths[0]
        # -3% of quarterly baseline 3410 = -102.3 quarterly shipments; four quarters = -409.2 annual shipments (-3% of 13,640).
        self.assertEqual(path["path_deltas"]["Q1"], -102.3)
        self.assertEqual(path["path_deltas"]["Q4"], -102.3)
        annual_delta_shipments = sum(path["path_deltas"].values())
        self.assertAlmostEqual(annual_delta_shipments, -13640.0 * 0.03, places=6)
        revenue = inflation["financial_estimates"]["revenue"]
        self.assertAlmostEqual(revenue["total_delta"], annual_delta_shipments * (6005.0 * 0.75 / 13640.0), places=6)
        self.assertAlmostEqual(revenue["total_low"], annual_delta_shipments * (6005.0 * 0.50 / 13640.0), places=6)
        self.assertAlmostEqual(revenue["total_high"], annual_delta_shipments * (6005.0 * 1.00 / 13640.0), places=6)
        # Four-quarter sum equals one annual shipment change times annual revenue per shipment (not /4 twice).
        self.assertAlmostEqual(revenue["total_delta"], -409.2 * (6005.0 * 0.75 / 13640.0), places=6)

    def test_spare_parts_contamination_is_explicit_not_silently_embedded(self):
        self.assertTrue(self.exposure["estimation_method"].startswith("E_"))
        self.assertEqual(self.exposure["evidence_class"], "assumption_range")
        self.assertTrue(self.exposure["missing_information"])
        self.assertIn("spare", (self.exposure["mechanism"] + " " + " ".join(self.exposure["estimation_limitations"])).lower())
        assumptions = self.exposure["calculation_audit"].get("inputs", [])
        share = next(item for item in assumptions if item["name"] == "shipment_linked_revenue_share")
        self.assertTrue(share["assumption"])
        self.assertAlmostEqual(share["low"], 0.5)
        self.assertAlmostEqual(share["high"], 1.0)
        self.assertAlmostEqual(share["base"], 0.75)
        self.assertTrue(self.ferrari["materiality_summary"]["max_scenario_impact_pct_by_line"])


class MetricTaxonomyTests(unittest.TestCase):
    """Explicit revenue/opex/EBITDA/EBIT/pre-tax/after-tax/cash-flow distinctions."""

    def test_metric_classification_and_tax_basis(self):
        self.assertEqual(classify_metric("operating_profit"), "ebit")
        self.assertEqual(classify_metric("upstream_earnings_after_tax"), "after_tax_income")
        self.assertEqual(classify_metric("fuel_expense"), "operating_expense")
        self.assertEqual(classify_metric("subscription_revenue"), "revenue")
        self.assertEqual(classify_metric("fcff"), "fcff")
        self.assertEqual(tax_basis("upstream_earnings_after_tax"), "after_tax")
        self.assertEqual(tax_basis("operating_income"), "pre_tax")
        self.assertEqual(tax_basis("operating_cash_flow"), "after_tax")

    def test_incompatible_tax_basis_propagation_and_currency_mismatch(self):
        base = {
            "edge_id": "bad_tax",
            "cause_id": "xom.upstream_earnings_after_tax",
            "effect_id": "xom.operating_profit",
            "company_id": "xom",
            "mechanism": "test",
            "direction": 1,
            "financial_line": "operating_profit",
            "factor_unit": "USD_m",
            "effect_unit": "USD_m",
            "sensitivity": {"low": 1, "base": 1, "high": 1, "unit": "USD_m"},
            "status": "validated",
            "scenario": "all",
        }
        edges = [DependencyEdge.from_dict(base)]
        issues = validate_metric_propagation(edges)
        self.assertTrue(any(item["code"] == "after_tax_to_pre_tax_incompatible" for item in issues))
        # Pre-tax -> after-tax requires explicit deterministic tax treatment.
        pre_to_after = copy.deepcopy(base)
        pre_to_after["edge_id"] = "pre_to_after"
        pre_to_after["cause_id"] = "xom.upstream_revenue"
        pre_to_after["financial_line"] = "upstream_earnings_after_tax"
        issues2 = validate_metric_propagation([DependencyEdge.from_dict(pre_to_after)])
        self.assertTrue(any(item["code"] == "pre_tax_to_after_tax_without_explicit_tax" for item in issues2))
        pre_to_after["calculation_audit"] = {"tax_treatment": "pre_tax * (1 - 0.31)"}
        issues3 = validate_metric_propagation([DependencyEdge.from_dict(pre_to_after)])
        self.assertFalse(any(item["code"] == "pre_tax_to_after_tax_without_explicit_tax" for item in issues3))
        # Currency mismatch against company unit.
        company = CompanyBusinessMap(company_id="xom", name="Exxon", reporting_currency="USD", unit="USD_m")
        mismatch = copy.deepcopy(base)
        mismatch["edge_id"] = "fx_mismatch"
        mismatch["cause_id"] = "xom.upstream_revenue"
        mismatch["effect_unit"] = "EUR_m"
        issues4 = validate_metric_propagation([DependencyEdge.from_dict(mismatch)], {"xom": company})
        self.assertTrue(any(item["code"] == "currency_unit_mismatch" for item in issues4))

    def test_real_report_metric_check_and_no_double_taxation_markers(self):
        report = build_dependencies_research_report()
        check = next(c for c in report["validation_checks"] if c["name"] == "metric_basis_and_unit_consistency")
        self.assertTrue(check["passed"])
        issues = report["framework"]["graph_compilation"]["metric_consistency_issues"]
        self.assertFalse(any(item.get("severity") == "error" for item in issues))
        # XOM after-tax Upstream line remains after-tax; Delta fuel expense remains operating cost feeding pre-tax EBIT.
        xom = next(e for e in report["companies"]["xom"]["material_dependencies"] if e["edge_id"] == "brent_upstream_earnings")
        self.assertEqual(xom["financial_line"], "upstream_earnings_after_tax")
        self.assertEqual(tax_basis(xom["financial_line"]), "after_tax")
        delta = next(e for e in report["companies"]["dal"]["material_dependencies"] if e["edge_id"] == "fuel_expense_to_operating_profit")
        self.assertEqual(delta["financial_line"], "operating_profit")
        self.assertEqual(tax_basis(delta["financial_line"]), "pre_tax")


class EmpiricalRangePropagationTests(unittest.TestCase):
    """Applicable range, scope, uncertainty and extrapolation warnings survive scenario propagation."""

    def test_empirical_metadata_and_out_of_range_scenario_flag(self):
        report = build_dependencies_research_report()
        empirical = report["empirical_models"][0]["audit"]
        self.assertIn("applicable_range", empirical)
        self.assertLess(empirical["applicable_range"]["independent_level_min"], empirical["applicable_range"]["independent_level_max"])
        self.assertIn("Gulf Coast", empirical["geographic_scope"]["dependent_scope"])
        self.assertTrue(empirical["geographic_scope"]["proxy_warning"])
        self.assertTrue(empirical["statistical_limitations"])
        # Scenario propagation inside normal sample range has no extrapolation event.
        self.assertEqual(report["scenarios"]["GLOBAL_INFLATION_SHOCK"].get("extrapolation_events", []), [])
        # Build a small empirical graph with declared applicable range [50,100] and shock outside it.
        registry = EconomicFactorRegistry()
        oil, _ = registry.propose(
            {"subject": "Brent crude", "metric": "price", "geography": "global", "grade": "dated", "unit": "USD_per_bbl", "currency": "USD", "basis": "spot", "time_bucket": "quarterly"}
        )
        jet, _ = registry.propose(
            {"subject": "jet fuel", "metric": "price", "geography": "global", "grade": "jet a1", "unit": "USD_per_bbl", "currency": "USD", "basis": "all_in", "time_bucket": "quarterly"}
        )
        registry.add_observation(oil, version="v1", available_at=datetime(2026, 12, 22, 12, tzinfo=UTC), value=60.0)
        registry.add_observation(jet, version="v1", available_at=datetime(2026, 12, 22, 12, tzinfo=UTC), value=80.0)
        company = CompanyBusinessMap(company_id="dal", name="Delta", reporting_currency="USD", unit="USD_m", financial_estimates={"fuel_expense": 1000.0, "operating_profit": 200.0})
        graph = ResearchGraph()
        graph.add_node({"node_id": "dal.fuel_expense", "company_id": "dal", "kind": "operating_driver", "unit": "USD_m", "baseline_value": 1000.0, "financial_line": "fuel_expense"})
        edge = DependencyEdge.from_dict(
            {
                "edge_id": "emp",
                "cause_id": oil,
                "effect_id": jet,
                "company_id": "global",
                "mechanism": "empirical pass-through",
                "direction": 1,
                "financial_line": "price_pass_through",
                "factor_unit": "USD_per_bbl",
                "effect_unit": "USD_per_bbl",
                "sensitivity": {"low": 0.8, "base": 1.0, "high": 1.3, "unit": "USD_per_bbl"},
                "estimation_method": "C_empirical_historical_relationship",
                "evidence_class": "empirical_estimate",
                "causal_status": "not_established_by_statistics",
                "status": "validated_empirical",
                "source": "synthetic_fixture",
                "scenario": "all",
                "calculation_audit": {
                    "empirical": {
                        "applicable_range": {"independent_level_min": 50.0, "independent_level_max": 100.0, "unit": "USD_per_bbl"},
                        "geographic_scope": {"dependent_scope": "US Gulf Coast jet fuel proxy"},
                        "statistical_limitations": ["observational proxy"],
                    }
                },
            }
        )
        graph.add_edge(edge)
        graph.add_edge(
            DependencyEdge.from_dict(
                {
                    "edge_id": "fuel_cost",
                    "cause_id": jet,
                    "effect_id": "dal.fuel_expense",
                    "company_id": "dal",
                    "mechanism": "fuel cost",
                    "direction": 1,
                    "financial_line": "fuel_expense",
                    "factor_unit": "USD_per_bbl",
                    "effect_unit": "USD_m",
                    "sensitivity": {"low": 1.0, "base": 1.0, "high": 1.0, "unit": "USD_m"},
                    "status": "validated",
                    "source": "synthetic_fixture",
                    "scenario": "all",
                }
            )
        )
        compiled = GraphCompiler(registry, {"dal": company}, DiscoveryConfig()).compile(graph, scenario="baseline", horizon=1)
        result = simulate_shock(compiled, registry, {"dal": company}, [FactorShock(oil, 50.0, "USD_per_bbl", "+50")])
        self.assertTrue(result["extrapolation_events"])
        event = result["extrapolation_events"][0]
        self.assertEqual(event["edge_id"], "emp")
        self.assertEqual(event["applicable_range"], [50.0, 100.0])
        self.assertIn("Gulf Coast", event["geographic_scope"]["dependent_scope"])
        usage = result["empirical_model_usage"][0]
        self.assertTrue(usage["extrapolation_flagged"])
        self.assertEqual(usage["uncertainty_range"]["low"], 0.8)
        self.assertEqual(usage["uncertainty_range"]["high"], 1.3)
        self.assertEqual(usage["causal_status"], "not_established_by_statistics")


class ColdCacheResearchTests(unittest.TestCase):
    """Controlled cold-cache test on an unseen company without pre-populated company data."""

    def test_identity_resolution_uses_sec_registry_without_ticker_code(self):
        payload = {"0": {"cik_str": 18230, "ticker": "CAT", "title": "CATERPILLAR INC"}}
        transport = type(
            "T",
            (),
            {
                "request": lambda self, method, url, headers, body, timeout: (200, "application/json", json.dumps(payload).encode()),
            },
        )()
        with tempfile.TemporaryDirectory() as tmp:
            http = CachedHttpClient(transport=transport, cache_dir=Path(tmp), user_agent="PersonalResearchInvest/0.1 test@example.com", min_interval_seconds=0)
            identity = resolve_unseen_company(http, "CAT")
            self.assertEqual(identity["cik"], "18230")
            self.assertEqual(identity["name"], "CATERPILLAR INC")
            self.assertEqual(identity["company_id"], "caterpillar_inc")
            self.assertEqual(identity["identity_source"]["registry"], "SEC company_tickers.json")
            self.assertEqual(identity["identity_source"]["http_status"], 200)
            with self.assertRaises(ValidationError):
                resolve_unseen_company(http, "NOTATICKER")

    def test_recorded_cold_cache_discovery_fixture(self):
        fixture = json.loads((fixtures_dir() / "dependencies" / "cold_cache_unseen_company.json").read_text())
        self.assertEqual(fixture["test_type"], "controlled_cold_cache_unseen_company_research")
        self.assertEqual(fixture["ticker"], "CAT")
        self.assertEqual(fixture["initial_evidence_count"], 0)
        self.assertTrue(fixture["cold_cache"]["cache_dir_was_empty"])
        self.assertEqual(fixture["identity"]["identity_source"]["registry"], "SEC company_tickers.json")
        self.assertEqual(fixture["identity"]["cik"], "18230")
        self.assertTrue(fixture["planner"]["plan"]["assessment"]["initial_evidence_sufficient"] is False)
        self.assertGreaterEqual(len(fixture["planner"]["plan"]["research_requests"]), 3)
        self.assertTrue(fixture["planner"]["call"]["ok"])
        self.assertGreater(fixture["planner"]["call"]["input_tokens"], 0)
        self.assertGreater(fixture["planner"]["call"]["output_tokens"], 0)
        self.assertGreater(fixture["external_http_calls_observed"], 0)
        self.assertGreater(fixture["source_record_count"], 5)
        self.assertGreaterEqual(len(fixture["sources_retrieved"]), 3)
        self.assertTrue(fixture["execution"]["ledger"])
        kinds = {record["kind"] for record in fixture["execution"]["evidence"]}
        self.assertIn("filing_excerpt", kinds)
        self.assertIn("sec_company_fact", kinds)
        self.assertTrue(any(record["kind"].startswith("shared_condition") for record in fixture["execution"]["evidence"]))
        fact = next(record for record in fixture["execution"]["evidence"] if record["kind"] == "sec_company_fact" and record["metadata"]["metric"] == "net_income")
        self.assertGreaterEqual(int(fact["metadata"]["period_end"][:4]), 2024)
        for record in fixture["execution"]["evidence"]:
            self.assertTrue(record["source_url"])
            self.assertTrue(record["locator"])
            self.assertTrue(record["sha256"])
            self.assertIn("rights", record)
            self.assertTrue(record["text"])
        # No manually predefined company dependencies: evidence only came from planned research.
        self.assertEqual(fixture["execution"]["rejected_requests"], [])
        self.assertGreaterEqual(fixture["execution"]["cache_reuse"]["cache_hits"], 1)
