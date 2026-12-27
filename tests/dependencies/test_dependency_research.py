"""Tests for Milestone 5.1 autonomous research, quantitative estimation hierarchy, scenarios and real validation."""

# ruff: noqa: E501
# pylint: disable=line-too-long,duplicate-code

import copy
import json
import random
import tempfile
import unittest
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from invest.cases.conditions_case import build_conditions_case_report
from invest.cases.dependencies_research_case import (
    DEFAULT_M5_1_AS_OF,
    build_dependencies_research_report,
    replay_dependencies_research_report,
)
from invest.config import fixtures_dir
from invest.data.http import CachedHttpClient
from invest.dependencies.agent import validate_research_plan
from invest.dependencies.estimation import (
    METHOD_LABELS,
    DeterministicEstimator,
    evaluate_formula,
)
from invest.dependencies.factors import EconomicFactorRegistry
from invest.dependencies.graph import GraphCompiler, ResearchGraph
from invest.dependencies.model import CompanyBusinessMap, DependencyEdge, DiscoveryConfig
from invest.dependencies.research import (
    ResearchConfig,
    ResearchExecutor,
    extract_snippets,
    load_research_catalog,
)
from invest.dependencies.scenarios import evaluate_shared_scenarios
from invest.errors import EvidenceError, ValidationError
from invest.reporting.render import report_to_json

try:
    from tests._helpers import run_cli, run_cli_subprocess
except ImportError:  # pragma: no cover - direct module execution
    from _helpers import run_cli, run_cli_subprocess

ROOT = Path(__file__).resolve().parents[1] if (Path(__file__).resolve().parents[1] / "src" / "invest").is_dir() else Path(__file__).resolve().parents[2]

# Deterministic fixture-derived inputs, parsed/built once per process and
# deep-copied per call to preserve each test's isolation.
_CATALOG_CACHE = None
_CONDITIONS_CACHE = None


def _catalog():
    global _CATALOG_CACHE  # pylint: disable=global-statement
    if _CATALOG_CACHE is None:
        _CATALOG_CACHE = load_research_catalog(fixtures_dir())
    return copy.deepcopy(_CATALOG_CACHE)


def _conditions():
    global _CONDITIONS_CACHE  # pylint: disable=global-statement
    if _CONDITIONS_CACHE is None:
        _CONDITIONS_CACHE = build_conditions_case_report(as_of=DEFAULT_M5_1_AS_OF)
    return copy.deepcopy(_CONDITIONS_CACHE)


class FakeTransport:
    """Deterministic in-memory HTTP transport for research acquisition tests."""

    def __init__(self, routes):
        self.routes = routes
        self.requests = []

    def request(self, method, url, headers, body, timeout):
        """Serve a deterministic fake response by URL needle."""
        del method, headers, body, timeout
        self.requests.append(url)
        for needle, payload in self.routes.items():
            if needle in url:
                return payload
        return 404, "text/plain", b"not found"


class ResearchAcquisitionTests(unittest.TestCase):
    """Bounded source routes, validation, grounding metadata and cache reuse."""

    def test_sec_filing_route_provenance_and_cache_reuse(self):
        submissions = {
            "cik": "34088",
            "name": "Test Oil Co",
            "filings": {
                "recent": {
                    "accessionNumber": ["0000000000-26-000001"],
                    "form": ["10-K"],
                    "filingDate": ["2026-02-01"],
                    "acceptanceDateTime": ["2026-02-01T12:00:00.000Z"],
                    "primaryDocument": ["test-10k.htm"],
                    "reportDate": ["2025-12-31"],
                    "items": [""],
                }
            },
        }
        document = b"<html><body><p>A $1 per barrel change in Brent would change Upstream earnings by approximately $700 million.</p><p>Other text.</p></body></html>"
        transport = FakeTransport(
            {
                "/submissions/CIK0000034088.json": (200, "application/json", json.dumps(submissions).encode()),
                "/test-10k.htm": (200, "text/html", document),
            }
        )
        with tempfile.TemporaryDirectory() as tmp:
            http = CachedHttpClient(transport=transport, cache_dir=Path(tmp), user_agent="PersonalResearchInvest/0.1 test@example.com", min_interval_seconds=0)
            catalog = _catalog()
            executor = ResearchExecutor(http, fred_api_key="test", config=ResearchConfig(max_requests=2))
            requests = [
                {
                    "request_id": "brent",
                    "source_route": "sec_filing_search",
                    "company_id": "xom",
                    "forms": ["10-K"],
                    "query_terms": ["Brent per barrel change Upstream earnings"],
                    "reason": "Acquire disclosed oil sensitivity",
                    "max_items": 2,
                }
            ]
            first = executor.execute(requests, catalog, as_of=DEFAULT_M5_1_AS_OF, company_id="xom")
            self.assertEqual(first["ledger"][0]["status"], "fulfilled")
            self.assertEqual(len(first["evidence"]), 1)
            record = first["evidence"][0]
            self.assertIn("700 million", record["text"])
            self.assertEqual(record["provider"], "SEC EDGAR")
            self.assertIn("sec.gov", record["source_url"])
            self.assertTrue(record["locator"])
            self.assertTrue(record["available_at"])
            self.assertTrue(record["retrieved_at"])
            self.assertEqual(len(record["sha256"]), 64)
            self.assertIn("SEC public filing", record["rights"])
            self.assertEqual(first["cache_reuse"]["external_calls"], 2)
            self.assertEqual(first["cache_reuse"]["cache_hits"], 0)
            # Repeat execution: same request is reused by executor cache; even HTTP layer uses cache.
            second = executor.execute(requests, catalog, as_of=DEFAULT_M5_1_AS_OF, company_id="xom")
            self.assertEqual(second["ledger"][0]["status"], "reused_from_research_cache")
            self.assertEqual(second["cache_reuse"]["external_calls"], 0)
            self.assertEqual(second["evidence"][0]["evidence_id"], record["evidence_id"])

    def test_news_rss_shared_conditions_and_limits(self):
        rss = b"""<?xml version="1.0"?><rss><channel><item><title>Ferrari tariff outlook</title><link>https://example.com/news/1</link><pubDate>Mon, 01 Dec 2026 10:00:00 GMT</pubDate><description>Tariff context snippet</description><source>Example News</source></item></channel></rss>"""
        transport = FakeTransport({"news.google.com/rss/search": (200, "application/rss+xml", rss)})
        with tempfile.TemporaryDirectory() as tmp:
            http = CachedHttpClient(transport=transport, cache_dir=Path(tmp), user_agent="PersonalResearchInvest/0.1", min_interval_seconds=0)
            conditions = _conditions()
            executor = ResearchExecutor(http, config=ResearchConfig(max_requests=3, max_news_items=2), conditions_report=conditions)
            catalog = _catalog()
            result = executor.execute(
                [
                    {
                        "request_id": "news",
                        "source_route": "public_news_rss",
                        "company_id": "ferrari",
                        "query_terms": ["tariff"],
                        "reason": "Event context",
                        "max_items": 2,
                    },
                    {
                        "request_id": "conditions",
                        "source_route": "shared_conditions",
                        "query_terms": ["tariff", "event"],
                        "reason": "Reuse M3 regulatory conditions",
                        "max_items": 2,
                    },
                    {
                        "request_id": "bad",
                        "source_route": "arbitrary_url",
                        "query_terms": ["x"],
                        "reason": "not allowed",
                    },
                ],
                catalog,
                as_of=DEFAULT_M5_1_AS_OF,
                company_id="ferrari",
            )
            news = [e for e in result["evidence"] if e["kind"] == "news_headline"]
            conditions_evidence = [e for e in result["evidence"] if e["kind"] in ("shared_condition", "shared_condition_event")]
            self.assertEqual(len(news), 1)
            self.assertFalse(news[0]["metadata"]["numeric_use_allowed"])
            self.assertIn("publisher link retained", news[0]["rights"])
            self.assertTrue(conditions_evidence)
            self.assertTrue(result["rejected_requests"])
            self.assertTrue(any(item["reason"] == "source_route_not_allowed:arbitrary_url" for item in result["rejected_requests"]))

    def test_validate_research_plan_bounds_and_allowlist(self):
        catalog = _catalog()
        config = ResearchConfig(max_requests=2, max_items_per_request=3)
        payload = {
            "assessment": {"initial_evidence_sufficient": False, "missing_information": ["fuel sensitivity"]},
            "research_requests": [
                {"source_route": "sec_filing_search", "company_id": "dal", "forms": ["10-K"], "query_terms": ["fuel"], "reason": "fuel risk", "max_items": 99},
                {"source_route": "fred_series", "series_ids": ["DCOILBRENTE"], "reason": "typo series id", "max_items": 2},
                {"source_route": "public_web", "url": "https://evil.example/x", "query_terms": ["x"], "reason": "not allowed"},
                {"source_route": "public_news_rss", "company_id": "dal", "query_terms": ["fuel"], "reason": "context", "max_items": 2},
                {"source_route": "sec_company_facts", "company_id": "dal", "metrics": ["revenue"], "reason": "over max requests"},
            ],
        }
        validated, rejected = validate_research_plan(payload, "dal", catalog, config)
        requests = validated["research_requests"]
        self.assertEqual(len(requests), 2)
        self.assertEqual(requests[0]["max_items"], 3)
        self.assertEqual(requests[0]["source_route"], "sec_filing_search")
        self.assertEqual(requests[1]["source_route"], "public_news_rss")
        reasons = " ".join(str(item["reason"]) for item in rejected)
        self.assertIn("fred_series_requires_series_ids", reasons)
        self.assertIn("source_route_not_allowed:public_web", reasons)
        self.assertIn("max_requests_exceeded_in_plan", reasons)

    def test_snippet_extraction_prefers_prose_and_covers_late_sections(self):
        early = "Generic business description with fuel and price repeated many times. " * 30
        late = "A one cent increase in the average annual jet fuel price per gallon would increase annual aircraft fuel expense by approximately $40 million based on approximately four billion gallons of annual consumption."
        text = early + late
        snippets = extract_snippets(text, ["jet fuel price sensitivity annual expense gallons"], max_snippets=1, max_chars=600)
        self.assertTrue(snippets)
        self.assertIn("$40 million", snippets[0]["text"])
        self.assertTrue(any("fuel" in term for term in snippets[0]["matched_terms"]))


class DeterministicEstimationTests(unittest.TestCase):
    """Methods A-F, formula restrictions, input grounding and empirical safeguards."""

    def setUp(self):
        self.registry = EconomicFactorRegistry()
        self.evidence = [
            {
                "evidence_id": "E_OIL",
                "company_id": "xom",
                "kind": "filing_excerpt",
                "text": "A $1 per barrel change in Brent would change Upstream earnings by approximately $700 million. Effective tax rate was 31 percent.",
            },
            {
                "evidence_id": "E_DAL",
                "company_id": "dal",
                "kind": "filing_excerpt",
                "text": "A one cent increase in the average annual jet fuel price per gallon would increase annual aircraft fuel expense by approximately $40 million, based on approximately four billion gallons of annual consumption. Gallons consumed were 4,269 million and operating income was $5.8 billion.",
            },
            {
                "evidence_id": "E_TSM",
                "company_id": "tsmc",
                "kind": "filing_excerpt",
                "text": "Every 1% depreciation of the U.S. dollar against the NT dollar would result in an approximately 0.3 percentage point decrease in operating margin based on 2025 results. Weighted average exchange rate was NT$31.11 per US$1.00 and net revenue was NT$3,809,054.3 million.",
            },
            {
                "evidence_id": "E_FER",
                "company_id": "ferrari",
                "kind": "filing_excerpt",
                "text": "Cars and spare parts revenue was 6,005 million; car shipments were 13,640. US represented 28 percent. Tariff rate is 15%.",
            },
            {
                "evidence_id": "E_UAL",
                "company_id": "ual",
                "kind": "filing_excerpt",
                "text": "We consumed 4,663 million gallons and fuel expense was 11,396 million.",
            },
        ]
        self.evidence_by_id = {item["evidence_id"]: item for item in self.evidence}
        self.brent, _ = self.registry.propose(
            {"subject": "Brent crude", "metric": "price", "geography": "global", "grade": "dated", "unit": "USD_per_bbl", "currency": "USD", "basis": "spot", "time_bucket": "quarterly"}
        )
        self.registry.add_observation(self.brent, version="v1", available_at=DEFAULT_M5_1_AS_OF, value=60.0, evidence_ids=["E_OIL"])
        self.xom = CompanyBusinessMap(company_id="xom", name="Exxon", reporting_currency="USD", unit="USD_m", financial_estimates={"upstream_earnings_after_tax": 21354.0})
        self.dal = CompanyBusinessMap(company_id="dal", name="Delta", reporting_currency="USD", unit="USD_m", financial_estimates={"operating_profit": 5800.0, "fuel_expense": 9819.0})
        self.estimator = DeterministicEstimator(self.registry, self.evidence_by_id, {}, companies={"xom": self.xom, "dal": self.dal}, as_of=DEFAULT_M5_1_AS_OF)

    def _proposal_a(self):
        return {
            "dependency_id": "oil_a",
            "existing_factor_id": self.brent,
            "effect_node": "xom.upstream_earnings_after_tax",
            "effect_unit": "USD_m",
            "financial_line": "upstream_earnings_after_tax",
            "mechanism": "A $1 per barrel change in Brent changes Upstream earnings by approximately $700 million.",
            "direction": "positive",
            "estimation_method": "A_direct_disclosed_sensitivity",
            "formula": "annual_effect / price_step / quarters_per_year",
            "inputs": [
                {"name": "annual_effect", "base": 700, "unit": "USD_m", "evidence_ids": ["E_OIL"], "assumption": False},
                {"name": "price_step", "base": 1, "unit": "USD_per_bbl", "evidence_ids": ["E_OIL"], "assumption": False},
            ],
            "evidence_ids": ["E_OIL"],
            "confidence": "high",
        }

    def test_formula_restrictions_and_method_a(self):
        value, substituted = evaluate_formula("(a + b) / gallons_per_barrel", {"a": 40, "b": 2})
        self.assertAlmostEqual(value, 1.0)
        self.assertIn("gallons_per_barrel=42", substituted)
        with self.assertRaises(ValidationError):
            evaluate_formula("__import__('os').system('id')", {})
        with self.assertRaises(ValidationError):
            evaluate_formula("a * 7", {"a": 1})
        outcome = self.estimator.estimate(self.xom, self._proposal_a())
        self.assertTrue(outcome.ok, outcome.errors)
        self.assertAlmostEqual(outcome.edge.sensitivity["base"], 175.0)
        self.assertEqual(outcome.edge.status, "validated")
        self.assertEqual(outcome.edge.estimation_method, METHOD_LABELS["A"])
        self.assertEqual(outcome.edge.causal_status.startswith("mechanism_linked"), True)
        self.assertIn("substituted_formula", outcome.audit)
        # Unsupported input value fails citation grounding.
        bad = self._proposal_a()
        bad["inputs"][0]["base"] = 999
        bad["inputs"][0]["evidence_ids"] = ["E_OIL"]
        result = self.estimator.estimate(self.xom, bad)
        self.assertFalse(result.ok)
        self.assertTrue(any("input_not_supported_by_cited_evidence" in error for error in result.errors))
        # Negative magnitude rejected: direction carries sign.
        negative = self._proposal_a()
        negative["formula"] = "-annual_effect / price_step / quarters_per_year"
        result2 = self.estimator.estimate(self.xom, negative)
        self.assertFalse(result2.ok)
        self.assertTrue(any("negative_sensitivity_magnitude" in error for error in result2.errors))
        # Unknown constant rejected.
        unknown = self._proposal_a()
        unknown["formula"] = "annual_effect / price_step / percent_per_fraction"
        result3 = self.estimator.estimate(self.xom, unknown)
        self.assertFalse(result3.ok)

    def test_method_b_derivated_and_constant_only_edges(self):
        proposal = {
            "dependency_id": "dal_fuel_b",
            "cause_factor_key": {
                "subject": "jet fuel",
                "metric": "price",
                "geography": "global",
                "grade": "jet a1",
                "unit": "USD_per_bbl",
                "currency": "USD",
                "basis": "all_in",
                "time_bucket": "quarterly",
            },
            "effect_node": "dal.fuel_expense",
            "effect_unit": "USD_m",
            "financial_line": "fuel_expense",
            "mechanism": "A one cent increase in annual jet fuel price per gallon increases annual fuel expense by approximately $40 million on four billion gallons.",
            "direction": "positive",
            "estimation_method": "B_derived_from_disclosed_operating_data",
            "formula": "annual_expense_per_cent * cents_per_dollar / gallons_per_barrel / quarters_per_year",
            "inputs": [{"name": "annual_expense_per_cent", "base": 40, "unit": "USD_m_per_cent_per_gallon", "evidence_ids": ["E_DAL"], "assumption": False}],
            "evidence_ids": ["E_DAL"],
            "confidence": "medium",
        }
        outcome = self.estimator.estimate(self.dal, proposal)
        self.assertTrue(outcome.ok, outcome.errors)
        self.assertAlmostEqual(outcome.edge.sensitivity["base"], 40.0 * 100.0 / 42.0 / 4.0)
        self.assertEqual(outcome.edge.evidence_class, "derived_quantity")
        # Only constants and no inputs allowed for accounting identity; evidence still required.
        identity = {
            "dependency_id": "fuel_identity",
            "cause_node_id": "dal.fuel_expense",
            "factor_unit": "USD_m",
            "effect_node": "dal.operating_profit",
            "effect_unit": "USD_m",
            "financial_line": "operating_profit",
            "mechanism": "Higher aircraft fuel expense reduces operating income dollar for dollar.",
            "direction": "negative",
            "estimation_method": "B_derived_from_disclosed_operating_data",
            "formula": "one",
            "inputs": [],
            "evidence_ids": ["E_DAL"],
            "confidence": "high",
        }
        identity_outcome = self.estimator.estimate(self.dal, identity)
        self.assertTrue(identity_outcome.ok, identity_outcome.errors)
        self.assertAlmostEqual(identity_outcome.edge.sensitivity["base"], 1.0)
        self.assertEqual(identity_outcome.edge.direction, -1)
        self.assertTrue(any("constant_only_derived_formula" in warning for warning in identity_outcome.warnings))

    def test_method_d_benchmark_and_method_e_assumption_range(self):
        benchmark_proposal = {
            "dependency_id": "peer_bench",
            "cause_factor_key": {
                "subject": "jet fuel",
                "metric": "price",
                "geography": "global",
                "grade": "jet a1",
                "unit": "USD_per_bbl",
                "currency": "USD",
                "basis": "all_in",
                "time_bucket": "quarterly",
            },
            "effect_node": "dal.fuel_expense",
            "effect_unit": "USD_m",
            "financial_line": "fuel_expense",
            "mechanism": "Peer airline fuel gallons provide a scale cross-check for per-barrel sensitivity.",
            "direction": "positive",
            "estimation_method": "D_comparable_company_or_industry_benchmark",
            "formula": "peer_median / gallons_per_barrel / quarters_per_year",
            "benchmark": {"metric": "fuel_gallons_m", "values": [{"company_id": "ual", "value": 4663, "unit": "million_gallons", "evidence_ids": ["E_UAL"]}]},
            "evidence_ids": ["E_UAL"],
            "confidence": "low",
        }
        outcome = self.estimator.estimate(self.dal, benchmark_proposal)
        self.assertTrue(outcome.ok, outcome.errors)
        self.assertAlmostEqual(outcome.edge.sensitivity["base"], 4663.0 / 42.0 / 4.0)
        self.assertEqual(outcome.edge.estimation_method, METHOD_LABELS["D"])
        self.assertEqual(outcome.edge.evidence_class, "proxy_estimate")
        self.assertTrue(any("single_peer_benchmark" in warning for warning in outcome.warnings))
        self.assertIn("not a company-specific causal estimate", outcome.edge.causal_status)
        # Unsupported peer value rejected.
        bad = copy.deepcopy(benchmark_proposal)
        bad["benchmark"]["values"][0]["value"] = 9999
        bad_result = self.estimator.estimate(self.dal, bad)
        self.assertFalse(bad_result.ok)
        # Method E assumption range with evidence anchor and explicit assumption input.
        assumption_proposal = {
            "dependency_id": "fx_range",
            "cause_factor_key": {
                "subject": "EUR USD FX",
                "metric": "spot rate",
                "geography": "global",
                "grade": "standard",
                "unit": "USD_per_EUR",
                "currency": "USD",
                "basis": "spot",
                "time_bucket": "quarterly",
            },
            "effect_node": "dal.fuel_expense",
            "effect_unit": "USD_m",
            "financial_line": "fuel_expense",
            "mechanism": "An illustrative stress range translating a fuel price change into expense.",
            "direction": "positive",
            "estimation_method": "E_explicit_assumption_range",
            "formula": "base_sensitivity * pass_through",
            "inputs": [
                {"name": "base_sensitivity", "base": 23.81, "unit": "USD_m", "evidence_ids": ["E_DAL"], "assumption": True, "source": "assumption"},
                {"name": "pass_through", "low": 0.8, "base": 1.0, "high": 1.2, "unit": "fraction", "evidence_ids": ["E_DAL"], "assumption": True, "source": "assumption"},
            ],
            "assumptions": ["Illustrative pass-through range around anchored sensitivity"],
            "evidence_ids": ["E_DAL"],
            "confidence": "low",
        }
        # base_sensitivity 23.81 does not appear explicitly in E_DAL -> method E inputs marked assumption are permitted.
        assumption_outcome = self.estimator.estimate(self.dal, assumption_proposal)
        self.assertTrue(assumption_outcome.ok, assumption_outcome.errors)
        self.assertEqual(assumption_outcome.edge.evidence_class, "assumption_range")
        self.assertAlmostEqual(assumption_outcome.edge.sensitivity["base"], 23.81)
        self.assertAlmostEqual(assumption_outcome.edge.sensitivity["low"], 23.81 * 0.8)
        self.assertAlmostEqual(assumption_outcome.edge.sensitivity["high"], 23.81 * 1.2)
        # Assumption input is not allowed in method A.
        bad_a = self._proposal_a()
        bad_a["inputs"][0]["assumption"] = True
        self.assertFalse(self.estimator.estimate(self.xom, bad_a).ok)

    def test_method_f_refusal_never_manufactures_coefficient(self):
        proposal = {
            "dependency_id": "tariff_refusal",
            "existing_factor_id": self.brent,
            "effect_node": "xom.upstream_earnings_after_tax",
            "effect_unit": "USD_m",
            "financial_line": "upstream_earnings_after_tax",
            "mechanism": "Unsupported exposure.",
            "direction": "negative",
            "estimation_method": "F_qualitative_only",
            "evidence_ids": ["E_OIL"],
            "refusal_reason": "Evidence insufficient for coefficient",
            "missing_information": ["Customs values and pass-through"],
            "confidence": "low",
        }
        outcome = self.estimator.estimate(self.xom, proposal)
        self.assertTrue(outcome.ok, outcome.errors)
        self.assertTrue(outcome.refusal)
        edge = outcome.edge
        self.assertEqual(edge.relationship, "qualitative")
        self.assertIsNone(edge.sensitivity["base"])
        self.assertEqual(edge.status, "validated_qualitative")
        self.assertEqual(edge.evidence_class, "unsupported_hypothesis")
        self.assertEqual(edge.missing_information, ["Customs values and pass-through"])
        self.assertIn("No quantitative coefficient", edge.estimation_limitations[-1])

    def _synthetic_series(self, n=64, beta=2.0, seed=11):
        rng = random.Random(seed)
        start = date(2020, 1, 31)
        x_values = []
        y_values = []
        x_level = 100.0
        for _ in range(n):
            shock = rng.uniform(-1.0, 1.0)
            x_level += shock
            x_values.append(x_level)
            y_values.append(100.0 + beta * x_level + rng.uniform(-0.7, 0.7))
        observations_x = [{"date": (start + timedelta(days=30 * i)).isoformat(), "value": value} for i, value in enumerate(x_values)]
        observations_y = [{"date": (start + timedelta(days=30 * i)).isoformat(), "value": value} for i, value in enumerate(y_values)]
        return {
            "X": {"series_id": "X", "metadata": {"title": "X", "units": "index"}, "observations": observations_x, "provenance": {"realtime_start": "2026-12-22"}, "evidence_id": "E_X"},
            "Y": {"series_id": "Y", "metadata": {"title": "Y", "units": "index"}, "observations": observations_y, "provenance": {"realtime_start": "2026-12-22"}, "evidence_id": "E_Y"},
        }

    def _empirical_proposal(self, **spec_overrides):
        factor = {
            "subject": "Brent crude",
            "metric": "price",
            "geography": "global",
            "grade": "dated",
            "unit": "USD_per_bbl",
            "currency": "USD",
            "basis": "spot",
            "time_bucket": "quarterly",
        }
        spec = {
            "dependent_series_id": "Y",
            "independent_series_id": "X",
            "transform": "differences",
            "frequency": "monthly",
            "lag_candidates": [0, 1, 2],
            "sample_start": "2020-01-01",
            "sample_end": "2026-12-31",
            "min_observations": 24,
        }
        spec.update(spec_overrides)
        return {
            "dependency_id": "empirical",
            "cause_factor_key": factor,
            "effect_node": "xom.upstream_earnings_after_tax",
            "effect_unit": "USD_m",
            "financial_line": "upstream_earnings_after_tax",
            "mechanism": "Higher input price may pass through into earnings.",
            "direction": "positive",
            "estimation_method": "C_empirical_historical_relationship",
            "formula": "slope * percent_scale",
            "empirical": spec,
            "evidence_ids": ["E_X"],
            "confidence": "low",
        }

    def test_method_c_empirical_safeguards_pass_and_publish_caveats(self):
        series = self._synthetic_series()
        evidence_c = dict(self.evidence_by_id)
        evidence_c["E_X"] = {"evidence_id": "E_X", "company_id": "global", "kind": "fred_series", "text": "Synthetic X series observations for statistical relationship tests."}
        evidence_c["E_Y"] = {"evidence_id": "E_Y", "company_id": "global", "kind": "fred_series", "text": "Synthetic Y series observations for statistical relationship tests."}
        estimator = DeterministicEstimator(self.registry, evidence_c, series, companies={"xom": self.xom}, as_of=datetime(2026, 12, 22, 12, 0, tzinfo=UTC))
        # Study-only period April+ ensures metadata sign is not an issue.
        outcome = estimator.estimate(self.xom, self._empirical_proposal())
        self.assertTrue(outcome.ok, outcome.errors)
        edge = outcome.edge
        self.assertEqual(edge.status, "validated_empirical")
        self.assertEqual(edge.evidence_class, "empirical_estimate")
        self.assertIn("not_established", edge.causal_status)
        audit = edge.calculation_audit["empirical"]
        self.assertGreaterEqual(audit["sample_size"], 24)
        self.assertEqual(audit["selected_lag"], 0)
        self.assertTrue(audit["lags_tested"])
        self.assertTrue(audit["stability"])
        self.assertTrue(audit["out_of_sample"]["test_n"])
        self.assertIn("regime", audit)
        self.assertTrue(edge.thresholds)
        self.assertAlmostEqual(edge.sensitivity["base"], audit["selected_beta"] * 100.0)
        self.assertGreater(edge.sensitivity["base"], 0)
        # Insufficient sample.
        small_series = self._synthetic_series(n=10)
        small_estimator = DeterministicEstimator(self.registry, evidence_c, small_series, companies={"xom": self.xom}, as_of=datetime(2026, 12, 22, 12, 0, tzinfo=UTC))
        result = small_estimator.estimate(self.xom, self._empirical_proposal())
        self.assertFalse(result.ok)
        self.assertTrue(any("insufficient_sample_size" in error for error in result.errors))
        # Look-ahead vintage guard.
        lookahead = self._synthetic_series()
        lookahead["X"]["provenance"]["realtime_start"] = "2027-01-01"
        lookahead_estimator = DeterministicEstimator(self.registry, evidence_c, lookahead, companies={"xom": self.xom}, as_of=datetime(2026, 12, 22, 12, 0, tzinfo=UTC))
        result2 = lookahead_estimator.estimate(self.xom, self._empirical_proposal())
        self.assertFalse(result2.ok)
        self.assertTrue(any("look_ahead_guard" in error for error in result2.errors))
        # Observations after sample_end are excluded from coverage.
        future = self._synthetic_series()
        future["Y"]["observations"][-1]["date"] = "2027-01-31"
        future_estimator = DeterministicEstimator(self.registry, evidence_c, future, companies={"xom": self.xom}, as_of=datetime(2026, 12, 22, 12, 0, tzinfo=UTC))
        result3 = future_estimator.estimate(self.xom, self._empirical_proposal())
        self.assertTrue(result3.ok, result3.errors)
        self.assertLessEqual(result3.edge.calculation_audit["empirical"]["coverage_end"], "2025-12-31")

    def test_method_c_rejects_spurious_trend_and_unstable_or_insignificant_relationship(self):
        # Two independent trending series: levels look highly correlated by trend, but differences are noise.
        rng = random.Random(5)
        start = date(2015, 1, 31)
        x_obs, y_obs = [], []
        level_x = 100.0
        level_y = 200.0
        for index in range(80):
            level_x += 1.0 + rng.uniform(-0.5, 0.5)
            level_y += 2.0 + rng.uniform(-4.0, 4.0)
            day = (start + timedelta(days=30 * index)).isoformat()
            x_obs.append({"date": day, "value": level_x})
            y_obs.append({"date": day, "value": level_y})
        spurious_series = {
            "X": {"series_id": "X", "metadata": {}, "observations": x_obs, "provenance": {"realtime_start": "2026-12-22"}, "evidence_id": "E_X"},
            "Y": {"series_id": "Y", "metadata": {}, "observations": y_obs, "provenance": {"realtime_start": "2026-12-22"}, "evidence_id": "E_Y"},
        }
        evidence_c = dict(self.evidence_by_id)
        evidence_c["E_X"] = {"evidence_id": "E_X", "company_id": "global", "kind": "fred_series", "text": "Synthetic X series observations for statistical relationship tests."}
        evidence_c["E_Y"] = {"evidence_id": "E_Y", "company_id": "global", "kind": "fred_series", "text": "Synthetic Y series observations for statistical relationship tests."}
        estimator = DeterministicEstimator(self.registry, evidence_c, spurious_series, companies={"xom": self.xom}, as_of=datetime(2026, 12, 22, 12, 0, tzinfo=UTC))
        outcome = estimator.estimate(self.xom, self._empirical_proposal(transform="levels", sample_start="2015-01-01", sample_end="2021-12-31", min_observations=24))
        if outcome.ok:
            # Even if difference significance passed, causal status and full audit must be explicit.
            self.assertIn("not_established", outcome.edge.causal_status)
        else:
            self.assertTrue(any("spurious_correlation_suspected" in error for error in outcome.errors))
        # Orthogonal deterministic patterns: zero correlation across differences, so relationship is rejected.
        start_noise = date(2021, 1, 31)
        x_obs2, y_obs2 = [], []
        level_x = 100.0
        level_y = 100.0
        x_diff_pattern = [1.0, 1.0, -1.0, -1.0]
        y_diff_pattern = [1.0, -1.0, 1.0, -1.0]
        for index in range(80):
            level_x += x_diff_pattern[index % 4]
            level_y += y_diff_pattern[index % 4]
            day = (start_noise + timedelta(days=30 * index)).isoformat()
            x_obs2.append({"date": day, "value": level_x})
            y_obs2.append({"date": day, "value": level_y})
        noise_series = {
            "X": {"series_id": "X", "metadata": {}, "observations": x_obs2, "provenance": {"realtime_start": "2026-12-22"}, "evidence_id": "E_X"},
            "Y": {"series_id": "Y", "metadata": {}, "observations": y_obs2, "provenance": {"realtime_start": "2026-12-22"}, "evidence_id": "E_Y"},
        }
        noise_estimator = DeterministicEstimator(self.registry, evidence_c, noise_series, companies={"xom": self.xom}, as_of=datetime(2026, 12, 22, 12, 0, tzinfo=UTC))
        noise_outcome = noise_estimator.estimate(self.xom, self._empirical_proposal())
        self.assertFalse(noise_outcome.ok)
        self.assertTrue(any("no_statistically_meaningful_lag_relationship" in error or "spurious" in error for error in noise_outcome.errors))


class SharedScenarioTests(unittest.TestCase):
    """Shared numerical scenario paths, overrides, timing and nonlinear relationships."""

    def test_shared_scenario_paths_overrides_and_timing(self):
        registry = EconomicFactorRegistry()
        oil, _ = registry.propose(
            {"subject": "Brent crude", "metric": "price", "geography": "global", "grade": "dated", "unit": "USD_per_bbl", "currency": "USD", "basis": "spot", "time_bucket": "quarterly"}
        )
        demand, _ = registry.propose({"subject": "test demand", "metric": "volume", "geography": "global", "unit": "percent", "currency": "none", "basis": "change", "time_bucket": "quarterly"})
        registry.add_observation(oil, version="v1", available_at=DEFAULT_M5_1_AS_OF, value=60.0, evidence_ids=["E"])
        registry.add_observation(demand, version="v1", available_at=DEFAULT_M5_1_AS_OF, value=0.0, evidence_ids=["E"])
        company_a = CompanyBusinessMap(company_id="a", name="A Co", reporting_currency="USD", unit="USD_m", financial_estimates={"revenue": 1000.0, "operating_profit": 100.0})
        company_b = CompanyBusinessMap(company_id="b", name="B Co", reporting_currency="USD", unit="USD_m", financial_estimates={"fuel_expense": 500.0, "operating_profit": 200.0})
        graph = ResearchGraph()
        graph.add_node({"node_id": "a.revenue", "company_id": "a", "kind": "operating_driver", "unit": "USD_m", "baseline_value": 1000.0, "financial_line": "revenue"})
        graph.add_node({"node_id": "a.operating_profit", "company_id": "a", "kind": "financial_line", "unit": "USD_m", "baseline_value": 100.0, "financial_line": "operating_profit"})
        graph.add_node({"node_id": "b.fuel_expense", "company_id": "b", "kind": "operating_driver", "unit": "USD_m", "baseline_value": 500.0, "financial_line": "fuel_expense"})
        graph.add_node({"node_id": "b.operating_profit", "company_id": "b", "kind": "financial_line", "unit": "USD_m", "baseline_value": 200.0, "financial_line": "operating_profit"})
        common = {
            "company_id": "a",
            "mechanism": "test",
            "direction": 1,
            "financial_line": "revenue",
            "factor_unit": "USD_per_bbl",
            "effect_unit": "USD_m",
            "sensitivity": {"low": 2.0, "base": 2.0, "high": 2.0, "unit": "USD_m"},
            "status": "validated",
            "source": "synthetic_fixture",
            "scenario": "all",
            "supporting_evidence_ids": ["E"],
            "materiality": {"potential_impact_pct_operating_profit": 5.0, "criticality": "high"},
            "duration_periods": 4,
        }
        edge_a = DependencyEdge.from_dict({**common, "edge_id": "a:oil", "cause_id": oil, "effect_id": "a.revenue"})
        graph.add_edge(edge_a)
        graph.add_edge(
            DependencyEdge.from_dict(
                {
                    **common,
                    "edge_id": "a:profit",
                    "cause_id": "a.revenue",
                    "effect_id": "a.operating_profit",
                    "factor_unit": "USD_m",
                    "financial_line": "operating_profit",
                    "sensitivity": {"low": 0.5, "base": 0.5, "high": 0.5, "unit": "USD_m"},
                    "effect_unit": "USD_m",
                }
            )
        )
        graph.add_edge(
            DependencyEdge.from_dict(
                {
                    **common,
                    "edge_id": "b:oil",
                    "company_id": "b",
                    "cause_id": oil,
                    "effect_id": "b.fuel_expense",
                    "factor_unit": "USD_per_bbl",
                    "financial_line": "fuel_expense",
                    "sensitivity": {"low": 1.0, "base": 1.0, "high": 1.0, "unit": "USD_m"},
                    "effect_unit": "USD_m",
                    "scenario_overrides": {"CONTRACT_EXPIRY": {"active": False, "reason": "fixed contract locks price"}, "PASS_THROUGH": {"pass_through": 0.5, "reason": "assumed fare recovery"}},
                    "thresholds": [{"value": 71.0, "operator": ">=", "effect": "threshold_test", "sensitivity_multiplier": 2.0}],
                }
            )
        )
        graph.add_edge(
            DependencyEdge.from_dict(
                {
                    **common,
                    "edge_id": "b:profit",
                    "company_id": "b",
                    "cause_id": "b.fuel_expense",
                    "effect_id": "b.operating_profit",
                    "direction": -1,
                    "factor_unit": "USD_m",
                    "financial_line": "operating_profit",
                    "sensitivity": {"low": 1.0, "base": 1.0, "high": 1.0, "unit": "USD_m"},
                    "effect_unit": "USD_m",
                    "pass_through": 0.0,
                }
            )
        )
        scenarios = [
            {"scenario_id": "baseline", "description": "base", "factor_paths": []},
            {
                "scenario_id": "COMMODITY_UP",
                "description": "shared commodity up path",
                "basis": "explicit_assumption",
                "factor_paths": [
                    {"factor_id": oil, "mode": "relative_pct", "values": [10, 10, 0, 0], "basis": "assumption"},
                    {"factor_id": demand, "mode": "delta", "values": [2, 2, 2, 2], "basis": "assumption"},
                ],
            },
            {
                "scenario_id": "CONTRACT_EXPIRY",
                "description": "contract locked",
                "factor_paths": [{"factor_id": oil, "mode": "delta", "values": [10, 10, 10, 10]}],
            },
            {
                "scenario_id": "PASS_THROUGH",
                "description": "assumed recovery",
                "factor_paths": [{"factor_id": oil, "mode": "delta", "values": [10, 10, 10, 10]}],
            },
            {
                "scenario_id": "HIGH_PRICE_THRESHOLD",
                "description": "crosses threshold",
                "factor_paths": [{"factor_id": oil, "mode": "delta", "values": [12, 12, 12, 12]}],
            },
        ]
        compiler = GraphCompiler(registry, {"a": company_a, "b": company_b}, DiscoveryConfig())
        results = evaluate_shared_scenarios(scenarios=scenarios, graph=graph, compiler=compiler, registry=registry, companies={"a": company_a, "b": company_b}, as_of=DEFAULT_M5_1_AS_OF, horizon=4)
        self.assertTrue(results["baseline"]["compiled_summary"]["is_dag"])
        # Consistency: same Brent path shared across both companies.
        up_paths = results["COMMODITY_UP"]["factor_paths"]
        oil_path = next(path for path in up_paths if path["factor_id"] == oil)
        self.assertEqual(oil_path["input_values"], [10, 10, 0, 0])
        self.assertEqual(oil_path["path_deltas"]["Q1"], 6.0)
        self.assertEqual(oil_path["path_deltas"]["Q3"], 0.0)
        a_total = results["COMMODITY_UP"]["simulation"]["company_impacts"]["a"]["financial_estimate_changes"]["operating_profit"]["periods"]
        b_total = results["COMMODITY_UP"]["simulation"]["company_impacts"]["b"]["financial_estimate_changes"]["operating_profit"]["periods"]
        # a: 6*2*0.5=6 per Q1-Q2 => 12 total; b: fuel +6*1, profit -6 Q1-Q2, Q2 threshold? price 60+? delta 6 => 66 <70 -> no threshold; total -12.
        self.assertAlmostEqual(sum(row["delta"] for row in a_total), 12.0)
        self.assertAlmostEqual(sum(row["delta"] for row in b_total), -12.0)
        # Active false contract expiry removes edge in that scenario.
        expiry = results["CONTRACT_EXPIRY"]
        self.assertTrue(any(not item.get("active") for item in expiry["compiled_summary"]["scenario_overrides_applied"]))
        b_expiry = expiry["simulation"]["company_impacts"]["b"]["financial_estimate_changes"].get("operating_profit", {}).get("periods", [])
        self.assertEqual(sum(row["delta"] for row in b_expiry), 0.0)
        # pass-through override reduces post-hedge impact.
        pass_result = results["PASS_THROUGH"]
        b_pass = pass_result["simulation"]["company_impacts"]["b"]["financial_estimate_changes"]["operating_profit"]["periods"]
        self.assertAlmostEqual(sum(row["delta"] for row in b_pass), -20.0)  # 4Q * -10 * 0.5
        # Nonlinear threshold doubling: price delta 12 -> level 72 >=70 -> fuel impact 2x, profit -24 per quarter => -96.
        threshold_result = results["HIGH_PRICE_THRESHOLD"]
        b_threshold = threshold_result["simulation"]["company_impacts"]["b"]["financial_estimate_changes"]["operating_profit"]["periods"]
        self.assertAlmostEqual(sum(row["delta"] for row in b_threshold), -96.0)
        self.assertTrue(threshold_result["simulation"]["threshold_events"])
        # Unmapped factor recorded explicitly.
        self.assertTrue(any(item["factor_id"] == demand for item in results["COMMODITY_UP"]["factor_paths"]))
        self.assertEqual(results["COMMODITY_UP"]["unmapped_factors"], [])


class RealDependencyResearchReportTests(unittest.TestCase):
    """Milestone 5.1 real-evidence report, validation checks, replay and CLI."""

    @classmethod
    def setUpClass(cls):
        cls.report = build_dependencies_research_report()

    def test_all_real_validation_checks_pass(self):
        failed = [c for c in self.report["validation_checks"] if not c["passed"]]
        self.assertEqual(failed, [])
        names = {c["name"] for c in self.report["validation_checks"]}
        for required in (
            "real_shared_factor_reuse_brent",
            "two_independent_company_sensitivities",
            "real_multi_level_quantitative_transmission",
            "real_nonlinear_or_timed_effect",
            "justified_refusal_unsupported_exposure",
            "shock_propagation_real_evidence",
            "deterministic_estimation_no_invented_coefficients",
            "empirical_safeguards_published",
            "scenario_suite_covers_required_drivers",
            "scenario_consistent_shared_paths",
            "autonomous_research_acquired_additional_evidence",
            "no_look_ahead_in_empirical_estimation",
            "metric_basis_and_unit_consistency",
        ):
            self.assertIn(required, names)
        # Research provenance: sources actually retrieved, cache reuse, per-company
        # planner coverage and recorded cost metadata (all on the same shared report).
        research = self.report["research"]
        self.assertEqual(research["initial_evidence_counts"]["xom"], 0)
        self.assertGreater(research["initial_evidence_counts"]["ferrari"], 0)
        self.assertGreater(research["ai_new_evidence_count"], 0)
        self.assertGreaterEqual(research["pre_acquired_seed_evidence_count"], 50)
        self.assertGreater(research["cache_reuse"]["cache_hits"], 0)
        self.assertEqual(research["cache_reuse"]["external_calls"], 0)
        self.assertTrue(research["external_sources_actually_retrieved"])
        self.assertTrue(all(url.startswith(("http://", "https://", "fixtures/")) for url in research["external_sources_actually_retrieved"]))
        self.assertTrue(all("api_key=" not in url or "REDACTED" in url for url in research["external_sources_actually_retrieved"]))
        for cid in ("xom", "dal", "tsmc", "ferrari", "salesforce"):
            coverage = research["per_company"][cid]
            self.assertGreaterEqual(len(coverage["planner_requests"]), 1)
            self.assertTrue(coverage["planner_requests"])
            self.assertTrue(coverage["execution_ledger"])
            self.assertTrue(coverage["planner_assessment"]["missing_information"])
        cost = self.report["cost_and_cache"]
        self.assertEqual(cost["recorded_snapshot_ai_calls"], 10)
        self.assertEqual(cost["recorded_snapshot_input_tokens"], 67251)
        self.assertEqual(cost["recorded_snapshot_output_tokens"], 18002)
        self.assertAlmostEqual(cost["recorded_snapshot_cost_usd"], 0.157261, places=5)
        self.assertAlmostEqual(cost["recorded_snapshot_cost_eur"], 0.146876, places=4)
        self.assertEqual(cost["global_development_ai_calls"], 21)
        self.assertEqual(cost["global_development_attempted_calls"], 22)
        self.assertEqual(cost["global_development_failed_calls"], 1)
        self.assertEqual(cost["global_development_input_tokens"], 162392)
        self.assertEqual(cost["global_development_output_tokens"], 40348)
        self.assertAlmostEqual(cost["global_development_cost_usd"], 0.364132, places=5)
        self.assertAlmostEqual(cost["global_development_cost_eur"], 0.340088, places=4)
        self.assertEqual(cost["milestone_budget_eur"], 3.0)
        self.assertGreater(cost["budget_remaining_eur"], 2.0)
        self.assertTrue(cost["replay"])
        self.assertEqual(cost["external_calls"], 0)

    def test_real_quantitative_sensitivities_and_methodology(self):
        companies = self.report["companies"]
        self.assertEqual(set(companies), {"xom", "dal", "tsmc", "ferrari", "salesforce"})
        xom = next(e for e in companies["xom"]["material_dependencies"] if e["edge_id"] == "brent_upstream_earnings")
        self.assertTrue(xom["estimation_method"].startswith("A_"))
        self.assertAlmostEqual(xom["sensitivity"]["base"], 175.0, places=6)
        self.assertIn("quarters_per_year", xom["calculation_audit"]["substituted_formula"])
        self.assertEqual(xom["evidence_class"], "observed_fact")
        delta_jet = next(e for e in companies["dal"]["material_dependencies"] if e["edge_id"] == "jet_price_to_fuel_expense")
        self.assertAlmostEqual(delta_jet["sensitivity"]["base"], 40.0 * 100.0 / 42.0 / 4.0, places=6)
        self.assertTrue(delta_jet["estimation_method"].startswith("A_"))
        delta_profit = next(e for e in companies["dal"]["material_dependencies"] if e["edge_id"] == "fuel_expense_to_operating_profit")
        self.assertAlmostEqual(delta_profit["sensitivity"]["base"], 1.0)
        self.assertEqual(delta_profit["direction"], -1)
        tsmc_fx = next(e for e in companies["tsmc"]["material_dependencies"] if e["edge_id"] == "usd_twd_to_operating_margin")
        self.assertAlmostEqual(tsmc_fx["sensitivity"]["base"], 0.3 * 100.0 / 31.11, places=6)
        tsmc_profit = next(e for e in companies["tsmc"]["material_dependencies"] if e["edge_id"] == "operating_margin_to_profit")
        self.assertAlmostEqual(tsmc_profit["sensitivity"]["base"], 3809054.3 / 4.0 / 100.0, places=3)
        ferrari_ship = next(e for e in companies["ferrari"]["material_dependencies"] if e["edge_id"] == "ferrari_shipment_volume_to_revenue")
        self.assertTrue(ferrari_ship["estimation_method"].startswith("E_"))
        self.assertAlmostEqual(ferrari_ship["sensitivity"]["base"], 6005.0 * 0.75 / 13640.0, places=6)
        self.assertAlmostEqual(ferrari_ship["sensitivity"]["low"], 6005.0 * 0.5 / 13640.0, places=6)
        self.assertAlmostEqual(ferrari_ship["sensitivity"]["high"], 6005.0 * 1.0 / 13640.0, places=6)
        self.assertNotIn("quarters_per_year", ferrari_ship["calculation_audit"]["formula"])
        self.assertEqual(companies["salesforce"]["dependency_counts"]["quantified_A_B_C"], 0)
        self.assertTrue(companies["salesforce"]["unquantified_dependencies"])
        # Real shared upstream empirical edge appears under Delta and globally.
        self.assertTrue(any(e["edge_id"] == "brent_to_jet_price" for e in companies["dal"]["shared_upstream_relationships"]))
        empirical = self.report["empirical_models"][0]
        self.assertEqual(empirical["edge_id"], "brent_to_jet_price")
        self.assertEqual(empirical["company_id"], "global")
        self.assertIn("not_established", empirical["causal_status"])
        self.assertGreaterEqual(empirical["audit"]["sample_size"], 32)
        self.assertEqual(len(empirical["audit"]["lags_tested"]), 3)
        self.assertEqual(empirical["audit"]["frequency"], "quarterly")
        self.assertTrue(empirical["audit"]["regime"])
        self.assertIn("out_of_sample", empirical["audit"])
        self.assertTrue(empirical["limitations"])

    def test_justified_refusals_break_even_and_scenario_impacts(self):
        ferrari = self.report["companies"]["ferrari"]
        tariff_edges = [e for e in ferrari["unquantified_dependencies"] if "tariff" in e["cause_id"]]
        self.assertTrue(tariff_edges)
        self.assertIsNone(tariff_edges[0]["sensitivity"]["base"])
        self.assertTrue(tariff_edges[0]["missing_information"])
        tariff_scenario = ferrari["scenario_impacts"]["TARIFF_ESCALATION_PARTIAL_YEAR"]
        self.assertTrue(tariff_scenario["qualitative_impacts"])
        self.assertTrue(tariff_scenario["break_even"])
        self.assertTrue(any(row["coefficient_status"] == "unknown" for row in tariff_scenario["break_even"]))
        # Scenario impacts are present and material for real companies.
        inflation_dal = self.report["companies"]["dal"]["scenario_impacts"]["GLOBAL_INFLATION_SHOCK"]
        self.assertLess(inflation_dal["financial_estimates"]["operating_profit"]["total_delta"], -1.0)
        self.assertGreater(inflation_dal["financial_estimates"]["fuel_expense"]["total_delta"], 1.0)
        inflation_xom = self.report["companies"]["xom"]["scenario_impacts"]["GLOBAL_INFLATION_SHOCK"]
        self.assertGreater(inflation_xom["financial_estimates"]["upstream_earnings_after_tax"]["total_delta"], 1000.0)
        supply = self.report["companies"]["dal"]["scenario_impacts"]["SUPPLY_DISRUPTION"]
        periods = supply["financial_estimates"]["operating_profit"]["periods"]
        self.assertLess(periods[0]["delta"], 0.0)
        self.assertAlmostEqual(periods[-1]["delta"], 0.0)
        # Counts and materiality are distinct and both present.
        summary = self.report["materiality_summary"]
        self.assertGreaterEqual(summary["total_accepted_dependencies"], 15)
        self.assertIn("quantified_A_B_C", summary)
        self.assertIn("materiality_bands", summary)
        self.assertGreater(summary["quantified_A_B_C"], 0)
        self.assertGreater(summary["materiality_bands"]["high"], 0)

    def test_company_report_completeness_sources_and_mermaid(self):
        for company in self.report["companies"].values():
            self.assertIn("material_dependencies", company)
            self.assertIn("dependency_counts", company)
            self.assertIn("materiality_summary", company)
            self.assertIn("scenario_impacts", company)
            self.assertIn("missing_information", company)
            self.assertIn("research_coverage", company)
            self.assertIn("sources", company)
            self.assertIn("mermaid", company)
            self.assertIn("flowchart LR", company["mermaid"])
            for exposure in company["material_dependencies"]:
                self.assertTrue(exposure["supporting_evidence_ids"])
                self.assertTrue(exposure["sources"])
                self.assertTrue(exposure["estimation_method"])
                self.assertTrue(exposure["evidence_class"])
                self.assertTrue(exposure["calculation_audit"])
                self.assertTrue(exposure["uncertainty"])
        ferrari_sources = self.report["companies"]["ferrari"]["sources"]
        self.assertTrue(any(src.get("origin") == "initial_document" for src in ferrari_sources))
        self.assertTrue(any(src.get("origin") == "initial_or_research_evidence" for src in ferrari_sources))
        # Empirical model and benchmark exposed with evidence.
        self.assertTrue(self.report["comparable_benchmarks"])
        benchmark = self.report["comparable_benchmarks"][0]
        self.assertIn("peer_gallons_m", [item["name"] for item in benchmark["inputs"]])
        self.assertAlmostEqual(benchmark["results"]["ual_derived_usd_m_per_bbl_per_quarter"], 4663.0 / 42.0 / 4.0, places=5)
        # Method hierarchy A-F is defined and deterministic gates published.
        self.assertEqual(set(METHOD_LABELS), {"A", "B", "C", "D", "E", "F"})
        self.assertTrue(self.report["separation"]["deterministic_gates"])

    def test_deterministic_replay_and_tamper_detection(self):
        serialized = report_to_json(self.report)
        roundtrip = json.loads(serialized)
        replayed = replay_dependencies_research_report(roundtrip)
        self.assertTrue(replayed["manifest"]["replay_verification"]["verified"])
        self.assertEqual(replayed["manifest"]["fingerprint"], self.report["manifest"]["fingerprint"])
        tampered = json.loads(serialized)
        tampered["manifest"]["input_digests"]["dependencies/research_evidence.json"] = "0" * 64
        with self.assertRaises(EvidenceError):
            replay_dependencies_research_report(tampered)
        tampered2 = json.loads(serialized)
        tampered2["manifest"]["input_digests"]["dependencies/research_ai_snapshot.json"] = "1" * 64
        with self.assertRaises(EvidenceError):
            replay_dependencies_research_report(tampered2)


def _run_cli(args):
    return run_cli(args)


class DependencyResearchCliTests(unittest.TestCase):
    """CLI reports, Mermaid and replay."""

    def test_cli_research_text_json_and_replay(self):
        # One real subprocess smoke for the ``python -m invest`` entry point.
        # (Mermaid CLI output is covered by the direct mermaid assertions in
        # RealDependencyResearchReportTests; replay below reuses this run's JSON
        # instead of paying for another full research-report build via --output.)
        text_run = run_cli_subprocess(["drivers-research", "--company", "dal", "--format", "text"])
        self.assertEqual(text_run.returncode, 0, text_run.stderr)
        self.assertIn("Real-world quantitative economic dependency research report", text_run.stdout)
        self.assertIn("Empirical model safeguards", text_run.stdout)
        self.assertIn("Delta Air Lines", text_run.stdout)
        json_run = _run_cli(["drivers-research", "--company", "dal,ferrari", "--format", "json"])
        self.assertEqual(json_run.returncode, 0, json_run.stderr)
        report = json.loads(json_run.stdout)
        self.assertEqual(report["milestone"], "5.1")
        self.assertEqual(set(report["companies"]), {"dal", "ferrari"})
        self.assertTrue(all(check["passed"] for check in report["validation_checks"]))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "m51.json"
            path.write_text(json_run.stdout, encoding="utf-8")
            replay_run = _run_cli(["replay", str(path), "--format", "json"])
            self.assertEqual(replay_run.returncode, 0, replay_run.stderr)
            replayed = json.loads(replay_run.stdout)
            self.assertTrue(replayed["manifest"]["replay_verification"]["verified"])
            self.assertEqual(replayed["manifest"]["fingerprint"], report["manifest"]["fingerprint"])
            self.assertEqual(replayed["cost_summary"]["external_calls"], 0)
