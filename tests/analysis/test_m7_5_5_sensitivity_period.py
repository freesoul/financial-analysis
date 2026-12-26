# pylint: disable=line-too-long,missing-function-docstring,too-many-locals
"""Milestone 7.5.5 WP1.1: explicit sensitivity period basis (no 4x / 1/4x errors).

Regression fixture: a filing discloses "$700 million annual after-tax effect
per $1/bbl Brent move".  Annual 700 -> quarterly edge 175 -> annual schedule
700 per $1.  A sustained +$5/bbl for 12 months is $3,500m -- never $875m
(the quarterly value mistaken for annual) and never $14,000m (the annual
value mistakenly multiplied by four again).
"""

from __future__ import annotations

import unittest
from datetime import UTC, datetime

from invest.analysis.disclosed_sensitivities import disclosed_proposals_for_company, parse_disclosed_sensitivities
from invest.analysis.event_financial_integration import activate_company_dependencies
from invest.dependencies.estimation import DeterministicEstimator
from invest.dependencies.factors import EconomicFactorRegistry
from invest.dependencies.model import CompanyBusinessMap, DependencyEdge
from invest.errors import ValidationError

AS_OF = datetime(2026, 12, 26, tzinfo=UTC)
QUOTE = (
    "For the year 2026, a $1 per barrel change in the Brent price would have an approximately $700 million annual "
    "after-tax effect on Upstream consolidated plus equity company earnings, excluding the impact of derivative instruments."
)
EVENT = {"canonical_event_id": "OIL1", "title": "Brent crude supply disruption", "summary": "Crude production cuts raise Brent prices.", "event_category": "supply_disruption"}


def _parsed_row() -> dict:
    rows = parse_disclosed_sensitivities(QUOTE, source_url="https://sec.example/10k")
    assert len(rows) == 1
    row = dict(rows[0])
    row["evidence_id"] = "EV_XOM_10K"
    return row


def _document(*, disclosed=(), edges=()) -> dict:
    return {
        "ticker": "XOM",
        "profile": {"company_id": "XOM", "valuation_currency": "USD", "unit": "USD_m"},
        "dependencies": {
            "dependencies": list(edges),
            "disclosed_sensitivities": {"sensitivities": list(disclosed)},
        },
    }


def _native_edge(sensitivity: float, period_basis: str | None = None, *, high: float | None = None, **extra) -> dict:
    edge = {
        "dependency_id": "brent_to_upstream",
        "edge_id": "brent_to_upstream",
        "cause_id": "brent_crude.price",
        "effect_id": "upstream_earnings_after_tax",
        "financial_line": "upstream_earnings_after_tax",
        "sensitivity": {"base": sensitivity, "low": sensitivity, "high": sensitivity if high is None else high},
        "factor_unit": "USD_per_bbl",
        "mechanism": "Upstream earnings move with Brent crude prices",
        "supporting_evidence_ids": ["EV_XOM_10K"],
        "estimation_method": "B_derived_from_existing_validated_dependency",
    }
    if period_basis is not None:
        edge["period_basis"] = period_basis
    edge.update(extra)
    return edge


def _activate(document: dict, *, delta: float = 5.0, duration_months=12, lag_months=0, horizon_years: int = 5) -> dict:
    return activate_company_dependencies(
        EVENT,
        document,
        shock={
            "commodity": "brent_crude",
            "factor_unit": "USD_per_bbl",
            "factor_delta": delta,
            "scenario_name": "brent_up",
            "duration_months": duration_months,
            "lag_months": lag_months,
            "horizon_years": horizon_years,
        },
    )


def _registry_and_estimator():
    registry = EconomicFactorRegistry()
    brent_key = {"subject": "Brent crude", "metric": "price", "geography": "global", "grade": "dated", "unit": "USD_per_bbl", "currency": "USD", "basis": "spot", "time_bucket": "quarterly"}
    factor_id, _ = registry.propose(brent_key)
    evidence_by_id = {"EV_XOM_10K": {"evidence_id": "EV_XOM_10K", "company_id": "xom", "kind": "filing_excerpt", "text": QUOTE}}
    company = CompanyBusinessMap(company_id="xom", name="Exxon Mobil", reporting_currency="USD", unit="USD_m", financial_estimates={"upstream_earnings_after_tax": 21000.0})
    estimator = DeterministicEstimator(registry, evidence_by_id, {}, companies={"xom": company}, as_of=AS_OF)
    return registry, estimator, company, evidence_by_id, factor_id


class DisclosedProposalPeriodBasisTests(unittest.TestCase):
    def test_parsed_row_records_annual_source_basis_and_supported_period(self):
        row = _parsed_row()
        self.assertEqual(row["period_basis"], "annual")
        self.assertEqual(row["source_period_basis"], "annual")
        self.assertEqual(row["period_type"], "annual")
        self.assertEqual(row["supported_duration_months"], 12)
        self.assertEqual(row["period_year"], 2026)
        self.assertEqual(row["tax_basis"], "after_tax")

    def test_disclosed_proposal_records_both_bases_and_explicit_conversion(self):
        registry, _estimator, _company, evidence_by_id, _factor_id = _registry_and_estimator()
        proposals = disclosed_proposals_for_company("xom", "USD_m", "USD", [_parsed_row()], evidence_by_id, registry=registry)
        self.assertEqual(len(proposals), 1)
        proposal = proposals[0]
        self.assertEqual(proposal["period_basis"], "quarterly")
        self.assertEqual(proposal["source_period_basis"], "annual")
        self.assertEqual(proposal["inputs"][0]["base"], 700.0)
        self.assertIn("quarters_per_year", proposal["formula"])
        conversion = proposal["period_basis_conversion"]
        self.assertEqual(conversion["from_period_basis"], "annual")
        self.assertEqual(conversion["to_period_basis"], "quarterly")
        self.assertAlmostEqual(conversion["factor"], 0.25)
        self.assertAlmostEqual(conversion["annual_sensitivity_per_unit_m"], 700.0)
        self.assertAlmostEqual(conversion["model_period_sensitivity_per_unit_m"], 175.0)
        self.assertEqual(proposal["period_applicability"]["supported_duration_months"], 12)
        self.assertEqual(proposal["period"]["source_period_basis"], "annual")
        self.assertEqual(proposal["period"]["model_period_basis"], "quarterly")

    def test_estimator_produces_quarterly_edge_175_from_annual_700(self):
        registry, estimator, company, evidence_by_id, _factor_id = _registry_and_estimator()
        proposal = disclosed_proposals_for_company("xom", "USD_m", "USD", [_parsed_row()], evidence_by_id, registry=registry)[0]
        outcome = estimator.estimate(company, proposal)
        self.assertTrue(outcome.ok, outcome.errors)
        edge = outcome.edge
        self.assertAlmostEqual(edge.sensitivity["base"], 175.0)
        self.assertEqual(edge.period_basis, "quarterly")
        self.assertEqual(edge.source_period_basis, "annual")
        self.assertEqual(edge.calculation_audit["period_basis"], "quarterly")
        self.assertEqual(edge.calculation_audit["source_period_basis"], "annual")
        self.assertEqual(edge.calculation_audit["period_basis_info"]["conversion"]["factor"], 0.25)
        self.assertEqual(edge.calculation_audit["tax_basis"], "after_tax")
        self.assertIn("Upstream", edge.calculation_audit["scope"])
        self.assertEqual(edge.calculation_audit["filing_year"], 2026)
        self.assertIn("EV_XOM_10K", edge.supporting_evidence_ids)

    def test_estimator_propagates_explicit_annual_basis_without_quarterly_conversion(self):
        _registry, estimator, company, _evidence, factor_id = _registry_and_estimator()
        proposal = {
            "dependency_id": "annual_edge",
            "existing_factor_id": factor_id,
            "effect_node": "xom.upstream_earnings_after_tax",
            "effect_unit": "USD_m",
            "financial_line": "upstream_earnings_after_tax",
            "mechanism": "A $1 per barrel change in Brent changes Upstream earnings by approximately $700 million annually.",
            "direction": "positive",
            "estimation_method": "A_direct_disclosed_sensitivity",
            "formula": "annual_effect",
            "inputs": [{"name": "annual_effect", "base": 700, "unit": "USD_m", "evidence_ids": ["EV_XOM_10K"], "assumption": False}],
            "evidence_ids": ["EV_XOM_10K"],
            "period_basis": "annual",
            "source_period_basis": "annual",
        }
        outcome = estimator.estimate(company, proposal)
        self.assertTrue(outcome.ok, outcome.errors)
        self.assertAlmostEqual(outcome.edge.sensitivity["base"], 700.0)
        self.assertEqual(outcome.edge.period_basis, "annual")
        self.assertEqual(outcome.edge.source_period_basis, "annual")

    def test_estimator_rejects_unsupported_period_basis(self):
        _registry, estimator, company, _evidence, factor_id = _registry_and_estimator()
        proposal = {
            "dependency_id": "weekly_edge",
            "existing_factor_id": factor_id,
            "effect_node": "xom.upstream_earnings_after_tax",
            "effect_unit": "USD_m",
            "financial_line": "upstream_earnings_after_tax",
            "mechanism": "Weekly Brent sensitivity for Upstream earnings of approximately $700 million.",
            "direction": "positive",
            "estimation_method": "A_direct_disclosed_sensitivity",
            "formula": "annual_effect",
            "inputs": [{"name": "annual_effect", "base": 700, "unit": "USD_m", "evidence_ids": ["EV_XOM_10K"], "assumption": False}],
            "evidence_ids": ["EV_XOM_10K"],
            "period_basis": "weekly",
        }
        outcome = estimator.estimate(company, proposal)
        self.assertFalse(outcome.ok)
        self.assertTrue(any("unsupported period_basis" in error for error in outcome.errors), outcome.errors)


class EdgePeriodBasisRoundTripTests(unittest.TestCase):
    def _payload(self, **overrides):
        payload = {
            "edge_id": "e1",
            "cause_id": "brent_crude.price",
            "effect_id": "xom.upstream_earnings_after_tax",
            "company_id": "xom",
            "mechanism": "Brent moves upstream earnings",
            "direction": 1,
            "financial_line": "upstream_earnings_after_tax",
            "factor_unit": "USD_per_bbl",
            "effect_unit": "USD_m",
            "sensitivity": {"low": 175.0, "base": 175.0, "high": 175.0, "unit": "USD_m"},
        }
        payload.update(overrides)
        return payload

    def test_period_basis_round_trips_through_to_dict_from_dict(self):
        for basis, source in (("quarterly", "annual"), ("annual", "annual"), ("semi-annual", "semi-annual"), ("monthly", "monthly")):
            with self.subTest(basis=basis):
                edge = DependencyEdge.from_dict(self._payload(period_basis=basis, source_period_basis=source))
                self.assertEqual(edge.period_basis, basis)
                self.assertEqual(edge.source_period_basis, source)
                restored = DependencyEdge.from_dict(edge.to_dict())
                self.assertEqual(restored.period_basis, basis)
                self.assertEqual(restored.source_period_basis, source)
                self.assertEqual(restored.to_dict()["period_basis"], basis)

    def test_legacy_edge_without_basis_defaults_to_model_period_quarterly(self):
        edge = DependencyEdge.from_dict(self._payload())
        self.assertEqual(edge.period_basis, "quarterly")
        self.assertIsNone(edge.source_period_basis)

    def test_legacy_prose_audit_period_basis_does_not_break_loading(self):
        edge = DependencyEdge.from_dict(self._payload(calculation_audit={"period_basis": "sensitivity expressed per model period; any annual-to-quarter conversion must be explicit in formula/audit"}))
        self.assertEqual(edge.period_basis, "quarterly")

    def test_unsupported_explicit_period_basis_raises(self):
        with self.assertRaises(ValidationError):
            DependencyEdge.from_dict(self._payload(period_basis="weekly"))


class ActivationPeriodConversionTests(unittest.TestCase):
    def test_disclosed_annual_700_gives_3500_for_5_usd_12_months(self):
        activation = _activate(_document(disclosed=[_parsed_row()]))
        self.assertEqual(len(activation["activations"]), 1)
        row = activation["activations"][0]
        self.assertEqual(row["kind"], "disclosed_sensitivity")
        self.assertAlmostEqual(row["annual_effect_m"], 3500.0)
        self.assertEqual(row["path_m"], [3500.0, 0.0, 0.0, 0.0, 0.0])
        self.assertEqual(row["period_basis"], "annual")
        self.assertEqual(row["annualization_factor"], 1.0)
        self.assertAlmostEqual(row["annual_sensitivity_per_unit_m"], 700.0)
        self.assertEqual(row["tax_basis"], "after_tax")
        self.assertEqual(row["filing_year"], 2026)
        self.assertEqual(row["evidence_id"], "EV_XOM_10K")
        self.assertEqual(row["sensitivity_currency"], "USD")
        self.assertEqual(row["currency"], "USD")
        self.assertEqual(row["unit_scale"], "USD_m")
        self.assertIn("Upstream", row["scope"])
        self.assertFalse(row["extrapolation_beyond_supported_period"])

    def test_estimator_quarterly_edge_reconstructs_same_annual_effect(self):
        registry, estimator, company, evidence_by_id, _factor_id = _registry_and_estimator()
        proposal = disclosed_proposals_for_company("xom", "USD_m", "USD", [_parsed_row()], evidence_by_id, registry=registry)[0]
        outcome = estimator.estimate(company, proposal)
        self.assertTrue(outcome.ok, outcome.errors)
        edge_dict = outcome.edge.to_dict()
        # Independent reconstruction: 175 per quarter x 4 quarters x $5.
        self.assertAlmostEqual(175.0 * 4 * 5.0, 3500.0)
        activation = _activate(_document(edges=[edge_dict]))
        self.assertEqual(len(activation["activations"]), 1)
        row = activation["activations"][0]
        self.assertAlmostEqual(row["annual_effect_m"], 3500.0)
        self.assertNotAlmostEqual(row["annual_effect_m"], 875.0)
        self.assertNotAlmostEqual(row["annual_effect_m"], 14000.0)
        self.assertEqual(row["period_basis"], "quarterly")
        self.assertEqual(row["source_period_basis"], "annual")
        self.assertEqual(row["annualization_factor"], 4.0)

    def test_legacy_quarterly_edge_175_annualises_by_four(self):
        activation = _activate(_document(edges=[_native_edge(175.0, "quarterly")]))
        self.assertEqual(len(activation["activations"]), 1)
        row = activation["activations"][0]
        self.assertAlmostEqual(row["annual_effect_m"], 3500.0)
        self.assertEqual(row["path_m"], [3500.0, 0.0, 0.0, 0.0, 0.0])
        self.assertEqual(row["annualization_factor"], 4.0)

    def test_native_annual_edge_700_is_never_multiplied_by_four(self):
        for high in (700.0, 100.0, 10000.0):
            with self.subTest(high=high):
                activation = _activate(_document(edges=[_native_edge(700.0, "annual", high=high)]))
                self.assertEqual(len(activation["activations"]), 1)
                row = activation["activations"][0]
                self.assertAlmostEqual(row["annual_effect_m"], 3500.0)
                self.assertNotAlmostEqual(row["annual_effect_m"], 14000.0)
                self.assertEqual(row["annualization_factor"], 1.0)

    def test_semi_annual_and_monthly_bases_annualise_by_two_and_twelve(self):
        semi = _activate(_document(edges=[_native_edge(350.0, "semi-annual")]))
        self.assertAlmostEqual(semi["activations"][0]["annual_effect_m"], 3500.0)
        self.assertEqual(semi["activations"][0]["annualization_factor"], 2.0)
        monthly = _activate(_document(edges=[_native_edge(700.0 / 12.0, "monthly")]))
        self.assertAlmostEqual(monthly["activations"][0]["annual_effect_m"], 3500.0)
        self.assertEqual(monthly["activations"][0]["annualization_factor"], 12.0)

    def test_unsupported_period_basis_is_refused_not_guessed(self):
        activation = _activate(_document(edges=[_native_edge(175.0, "weekly")]))
        self.assertEqual(activation["activations"], [])
        self.assertTrue(any("unsupported_period_basis:weekly" in str(item.get("reason")) for item in activation["refused"]), activation["refused"])
        disclosed_row = {**_parsed_row(), "period_basis": "weekly"}
        activation2 = _activate(_document(disclosed=[disclosed_row]))
        self.assertEqual(activation2["activations"], [])
        self.assertTrue(any("unsupported_period_basis:weekly" in str(item.get("reason")) for item in activation2["refused"]), activation2["refused"])


class ActivationDurationAndLagTests(unittest.TestCase):
    def setUp(self):
        self.document = _document(disclosed=[_parsed_row()])

    def test_six_months_gives_half_year_effect_within_supported_period(self):
        activation = _activate(self.document, duration_months=6)
        row = activation["activations"][0]
        self.assertEqual(row["path_m"], [1750.0, 0.0, 0.0, 0.0, 0.0])
        self.assertFalse(row["extrapolation_beyond_supported_period"])
        self.assertEqual(row["period_applicability"], "within_supported_period")

    def test_one_quarter_gives_875(self):
        activation = _activate(self.document, duration_months=3)
        self.assertEqual(activation["activations"][0]["path_m"], [875.0, 0.0, 0.0, 0.0, 0.0])

    def test_24_months_gives_3500_in_each_of_two_years_and_flags_extrapolation(self):
        activation = _activate(self.document, duration_months=24)
        row = activation["activations"][0]
        self.assertEqual(row["path_m"], [3500.0, 3500.0, 0.0, 0.0, 0.0])
        self.assertTrue(row["extrapolation_beyond_supported_period"])
        self.assertEqual(row["period_applicability"], "extrapolation_beyond_supported_period")
        self.assertEqual(row["supported_period"]["supported_duration_months"], 12)
        self.assertEqual(row["supported_period"]["period_year"], 2026)
        self.assertAlmostEqual(row["period_applicability_detail"]["extrapolation_months"], 12.0)

    def test_36_months_gives_3500_in_each_of_three_years_and_flags_extrapolation(self):
        activation = _activate(self.document, duration_months=36)
        row = activation["activations"][0]
        self.assertEqual(row["path_m"], [3500.0, 3500.0, 3500.0, 0.0, 0.0])
        self.assertTrue(row["extrapolation_beyond_supported_period"])
        self.assertAlmostEqual(row["period_applicability_detail"]["extrapolation_months"], 24.0)

    def test_lag_shifts_effect_across_year_boundary(self):
        activation = _activate(self.document, duration_months=12, lag_months=6)
        row = activation["activations"][0]
        self.assertEqual(row["path_m"], [1750.0, 1750.0, 0.0, 0.0, 0.0])
        self.assertAlmostEqual(sum(row["path_m"]), 3500.0)
        self.assertTrue(row["extrapolation_beyond_supported_period"])

    def test_no_duration_over_multi_year_horizon_is_classified_as_extrapolation(self):
        activation = _activate(self.document, duration_months=None, horizon_years=2)
        row = activation["activations"][0]
        self.assertEqual(row["path_m"], [3500.0, 3500.0])
        self.assertTrue(row["extrapolation_beyond_supported_period"])

    def test_native_quarterly_edge_multi_year_matches_disclosed_path(self):
        activation = _activate(_document(edges=[_native_edge(175.0, "quarterly")]), duration_months=24)
        self.assertEqual(activation["activations"][0]["path_m"], [3500.0, 3500.0, 0.0, 0.0, 0.0])


class SameResultAndSuppressionTests(unittest.TestCase):
    def test_disclosed_and_native_paths_produce_identical_annual_effect(self):
        disclosed = _activate(_document(disclosed=[_parsed_row()]))
        quarterly = _activate(_document(edges=[_native_edge(175.0, "quarterly")]))
        annual = _activate(_document(edges=[_native_edge(700.0, "annual")]))
        effects = [result["activations"][0]["annual_effect_m"] for result in (disclosed, quarterly, annual)]
        self.assertEqual(effects, [3500.0, 3500.0, 3500.0])
        paths = [result["activations"][0]["path_m"] for result in (disclosed, quarterly, annual)]
        self.assertEqual(paths[0], paths[1])
        self.assertEqual(paths[1], paths[2])

    def test_disclosed_priority_suppresses_native_edge_no_double_counting(self):
        document = _document(disclosed=[_parsed_row()], edges=[_native_edge(175.0, "quarterly"), _native_edge(700.0, "annual")])
        document["dependencies"]["dependencies"][1]["dependency_id"] = "brent_annual_native"
        document["dependencies"]["dependencies"][1]["edge_id"] = "brent_annual_native"
        activation = _activate(document)
        self.assertEqual(len(activation["activations"]), 1)
        self.assertEqual(activation["activations"][0]["kind"], "disclosed_sensitivity")
        self.assertAlmostEqual(activation["activations"][0]["annual_effect_m"], 3500.0)
        self.assertAlmostEqual(sum(activation["adjustments_by_line"]["after_tax_income"]), 3500.0)


if __name__ == "__main__":
    unittest.main()
