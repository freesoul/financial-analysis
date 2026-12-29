"""Focused tests for direct-company filtering of portfolio factor exposures."""

import unittest

from invest.portfolio.factor_map import seed_factor_map
from invest.portfolio.factors import _analysis_edges, economic_factor_exposure_analysis, is_direct_company_edge


def _seed_edge():
    return {
        "edge_id": "seed_oil_to_company",
        "cause_id": "brent_crude_price",
        "effect_id": "testco.revenue",
        "company_id": "testco",
        "factor_name": "Brent oil price",
        "mechanism": "Brent oil price affects revenue",
        "financial_line": "revenue",
        "direction": 1,
        "sensitivity": {"base": 1.0, "unit": "USD_m"},
    }


def _deep_factor_edge():
    # Deep upstream propagation: upstream cause -> seed factor (not a company node).
    return {
        "edge_id": "deep_shipping_to_seed",
        "cause_id": "shipping_disruption",
        "effect_id": "brent_crude_price",
        "company_id": "testco",
        "factor_name": "Shipping disruption",
        "mechanism": "Shipping disruption raises oil supply costs",
        "financial_line": "operating_profit",
        "direction": 1,
        "sensitivity": {"base": 2.0, "unit": "index"},
    }


def _analysis_with_edges(edges):
    return {"company_id": "testco", "ticker": "TESTCO", "dependencies": {"dependencies": edges}}


class DirectCompanyEdgeFilterTests(unittest.TestCase):
    def test_factor_to_factor_edge_excluded_seed_edge_kept(self):
        analysis = _analysis_with_edges([_seed_edge(), _deep_factor_edge()])
        ids = [row["edge_id"] for row in _analysis_edges(analysis)]
        self.assertEqual(ids, ["seed_oil_to_company"])
        self.assertTrue(is_direct_company_edge(_seed_edge(), analysis))
        self.assertFalse(is_direct_company_edge(_deep_factor_edge(), analysis))

    def test_legacy_rows_without_effect_or_company_are_kept(self):
        legacy = {"cause_id": "ai_demand", "name": "AI capex", "mechanism": "data centre capex"}
        self.assertTrue(is_direct_company_edge(legacy, {}))
        self.assertTrue(is_direct_company_edge(legacy, {"dependencies": {"dependencies": [legacy]}}))
        self.assertEqual([row["cause_id"] for row in _analysis_edges({"dependencies": {"dependencies": [legacy]}})], ["ai_demand"])

    def test_exposure_analysis_does_not_double_count_deep_propagation_edge(self):
        computed = {
            "base_currency": "EUR",
            "totals": {"total_net_assets": 1000.0},
            "positions": [
                {
                    "lot_id": "L1",
                    "listing_id": "TESTCO_listing",
                    "instrument_id": "testco_inst",
                    "symbol": "TESTCO",
                    "issuer_id": "testco",
                    "asset_class": "equity",
                    "market_value_base": 1000.0,
                }
            ],
            "cash_positions": [],
        }
        analysis_results = {"TESTCO": _analysis_with_edges([_seed_edge(), _deep_factor_edge()])}
        result = economic_factor_exposure_analysis(computed, {}, analysis_results, {})
        self.assertEqual(result["dependency_graph_integration"]["dependency_edges_used"], 1)
        self.assertEqual([row["edge_id"] for row in result["exposures"]], ["seed_oil_to_company"])
        self.assertEqual(set(result["factor_exposures"]), {"oil_energy"})
        self.assertNotIn("supply_chain_disruptions", result["factor_exposures"])

    def test_factor_map_vote_ignores_factor_to_factor_edges(self):
        # Two deep propagation votes for supply-chain would dominate the single
        # direct oil vote if they were (incorrectly) counted.
        deep2 = {**_deep_factor_edge(), "edge_id": "deep_shipping_to_seed_2"}
        record = _analysis_with_edges([_seed_edge(), _deep_factor_edge(), deep2])
        portfolio = {"instruments": {"i": {"instrument_id": "i", "symbol": "TESTCO", "classification": {"sector": "Technology"}}}}
        seeded = seed_factor_map(portfolio, {"TESTCO": record})
        self.assertEqual(seeded["map"]["i"]["factor"], "oil_energy")
        self.assertEqual(seeded["map"]["i"]["source"], "company_research_dependency_graph")


if __name__ == "__main__":
    unittest.main()
