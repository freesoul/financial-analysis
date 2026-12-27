"""Offline tests for briefing transmission (synthetic fixtures only)."""

from __future__ import annotations

import unittest

from invest.briefing.transmission import trace_transmission

DEVELOPMENT = {
    "development_id": "DEV_OIL",
    "event_id": "EVT_OIL",
    "category": "commodity_supply_or_demand_change",
    "title": "Oil supply disruption lifts crude prices",
    "what_happened": "Supply disruption raises Brent by $10/bbl in the scenario.",
    "payload": {"factor_id": "brent_crude", "factor_delta": 10.0},
}

EDGES = [
    {
        "edge_id": "E_OIL",
        "cause_id": "brent_crude",
        "effect_id": "revenue",
        "company_id": "OILCO",
        "ticker": "OILCO",
        "mechanism": "Crude producer realizes higher prices on unhedged production",
        "direction": 1,
        "financial_line": "revenue",
        "factor_unit": "USD per barrel",
        "effect_unit": "USD_m per USD_per_bbl",
        "sensitivity": {"low": 1.5, "base": 2.0, "high": 2.5, "unit": "USD_m per USD_per_bbl"},
        "period_basis": "annual",
        "estimation_method": "A",
        "supporting_evidence_ids": ["ev_oil_sensitivity"],
        "affected_share": 0.6,
        "pass_through": 0.8,
        "lag_periods": 1,
        "duration_periods": 4,
        "hedge_coverage": 0.2,
    },
    {
        "edge_id": "E_AIR",
        "cause_id": "jet_fuel_price",
        "effect_id": "cogs",
        "company_id": "AIRCO",
        "ticker": "AIRCO",
        "mechanism": "Airline fuel cost rises with jet fuel prices net of hedging",
        "direction": -1,
        "financial_line": "cogs",
        "factor_unit": "USD per gallon",
        "effect_unit": "USD_m per USD_per_gallon",
        "sensitivity": {"low": -1.8, "base": -1.2, "high": -0.6, "unit": "USD_m per USD_per_gallon"},
        "period_basis": "quarterly",
        "estimation_method": "C",
        "supporting_evidence_ids": ["ev_air_regression"],
        "lag_periods": 0,
        "duration_periods": 2,
        "pass_through": 0.3,
        "hedge_coverage": 0.4,
        "scope": "input cost",
    },
    {
        "edge_id": "E_QUAL",
        "cause_id": "brent_crude",
        "effect_id": "revenue",
        "company_id": "SHIPCO",
        "ticker": "SHIPCO",
        "mechanism": "Freight exposure discussed qualitatively by management",
        "direction": "mixed",
        "financial_line": "revenue",
        "estimation_method": "F",
        "supporting_evidence_ids": [],
    },
    {
        "edge_id": "E_NOEV",
        "cause_id": "brent_crude",
        "effect_id": "revenue",
        "company_id": "NOEVCO",
        "ticker": "NOEVCO",
        "mechanism": "Claimed numeric sensitivity without evidence",
        "direction": 1,
        "financial_line": "revenue",
        "factor_unit": "USD per barrel",
        "sensitivity": {"base": 9.9, "unit": "USD_m"},
        "estimation_method": "A",
        "supporting_evidence_ids": [],
    },
    {
        "edge_id": "E_UNRES",
        "cause_id": "brent_crude",
        "effect_id": "revenue",
        "company_id": "UNRESCO",
        "ticker": "UNRESCO",
        "mechanism": "Possible exposure via a supplier in the restricted region",
        "direction": -1,
        "financial_line": "revenue",
        "estimation_method": "D",
        "sensitivity": {"base": 1.0, "unit": "USD_m"},
        "supporting_evidence_ids": ["ev_unres"],
    },
]

ASSESSMENT = {
    "company_id": "UNRESCO",
    "geopolitical_exposure": {"company_id": "UNRESCO", "applicability_status": "unresolved_applicability"},
    "beneficiary_candidates": [
        {
            "company_id": "COMPCO",
            "ticker": "COMPCO",
            "why_it_could_benefit": "Competitor weakness after the supply disruption",
            "competitor_weakness_only": True,
            "evidence_ids": ["ev_comp_claim"],
        },
        {
            "company_id": "CAPCO",
            "ticker": "CAPCO",
            "why_it_could_benefit": "Has spare refining capacity and disclosed customer switching contracts to capture diverted volumes",
            "available_capacity": "spare capacity disclosed",
            "differentiated_capability": "switching contracts",
            "evidence_ids": ["ev_cap_capacity"],
        },
    ],
}

POSITIONS = [
    {"issuer_id": "OILCO", "ticker": "OILCO", "nav_weight": 0.10},
    {"issuer_id": "AIRCO", "ticker": "AIRCO", "nav_weight": 0.05},
    {"issuer_id": "OTHER", "ticker": "OTHER", "nav_weight": 0.20},
]


class TransmissionTest(unittest.TestCase):
    """Transmission chain behavior."""

    def setUp(self):
        self.result = trace_transmission(
            development=DEVELOPMENT,
            dependency_graph={"edges": EDGES},
            company_summaries={"OILCO": {"ticker": "OILCO", "profile": {"geography_sales": ["US"]}}},
            event_assessment=ASSESSMENT,
            portfolio_positions=POSITIONS,
        )
        self.by_ticker = {c["ticker"]: c for c in self.result["companies"]}

    def test_shared_commodity_shock_opposite_directions(self):
        """One factor: producer loses/gains opposite to the airline."""
        self.assertEqual(self.result["factor"]["taxonomy"], "oil_energy")
        self.assertEqual(self.by_ticker["OILCO"]["direction"], "positive")
        self.assertEqual(self.by_ticker["AIRCO"]["direction"], "negative")
        self.assertEqual(self.result["portfolio_exposure"]["by_direction"]["positive"]["weight"], 0.10)
        self.assertEqual(self.result["portfolio_exposure"]["by_direction"]["negative"]["weight"], 0.05)

    def test_evidence_hierarchy_bases(self):
        """A verified, C estimated, F qualitative, evidence-free numeric refused, unresolved suppressed."""
        oil = self.by_ticker["OILCO"]
        self.assertEqual(oil["evidence_basis"], "verified_numeric")
        self.assertEqual(oil["methods"], ["A"])
        self.assertEqual(oil["magnitude"], 2.0)
        self.assertEqual(oil["timing"]["lag_months"], 12.0)  # annual lag_periods=1
        air = self.by_ticker["AIRCO"]
        self.assertEqual(air["evidence_basis"], "evidence_based_estimated")
        self.assertEqual(air["methods"], ["C"])
        self.assertEqual(air["mechanism_details"]["cost_pass_through"], 0.3)
        qual = self.by_ticker["SHIPCO"]
        self.assertEqual(qual["evidence_basis"], "qualitative_only")
        self.assertIsNone(qual["magnitude"])
        noev = self.by_ticker["NOEVCO"]
        self.assertEqual(noev["evidence_basis"], "qualitative_only")
        self.assertIsNone(noev["magnitude"])  # invented-looking 9.9 refused without evidence
        unres = self.by_ticker["UNRESCO"]
        self.assertEqual(unres["evidence_basis"], "unresolved_applicability")
        self.assertEqual(unres["applicability"], "unresolved")
        self.assertIsNone(unres["magnitude"])

    def test_competitor_beneficiary_refused_without_capture_evidence(self):
        """Competitor weakness alone never becomes a confirmed beneficiary."""
        comp = self.by_ticker["COMPCO"]
        self.assertEqual(comp["role"], "potential_beneficiary_unverified")
        self.assertEqual(comp["evidence_basis"], "unresolved_applicability")
        self.assertNotEqual(comp["direction"], "positive")
        self.assertTrue(any("competitor" in u.lower() or "beneficiary" in u.lower() for u in self.result["unresolved"]))
        cap = self.by_ticker["CAPCO"]
        self.assertEqual(cap["role"], "potential_beneficiary")
        self.assertEqual(cap["direction"], "positive")

    def test_chain_stages_and_no_invented_sensitivity(self):
        """Chain covers development->factor->driver->line->cash flow->valuation->portfolio."""
        stages = [step["stage"] for step in self.result["chain"]]
        self.assertEqual(
            stages,
            ["development", "economic_factor", "company_operating_driver", "financial_statement_line", "cash_flow_impact", "intrinsic_valuation_impact", "portfolio_exposure"],
        )
        # No company without a supplied edge may carry a numeric magnitude.
        for company in self.result["companies"]:
            if company["ticker"] in ("SHIPCO", "NOEVCO", "UNRESCO", "COMPCO"):
                self.assertIsNone(company["magnitude"])

    def test_no_edges_stays_qualitative_unresolved(self):
        """With no existing edges, summaries are not asserted as quantitatively affected."""
        result = trace_transmission(
            development=DEVELOPMENT,
            dependency_graph=None,
            company_summaries={"OILCO": {"ticker": "OILCO"}},
            portfolio_positions=POSITIONS,
        )
        for company in result["companies"]:
            self.assertIsNone(company["magnitude"])
            self.assertIn(company["evidence_basis"], ("qualitative_only", "unresolved_applicability"))
        self.assertTrue(any("no_existing_dependency_edges" in u for u in result["unresolved"]))


if __name__ == "__main__":
    unittest.main()
