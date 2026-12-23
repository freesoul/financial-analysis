"""Offline tests for the seeded economic factor map and classification-aware mapping (7.1.3D)."""

import unittest

from invest.portfolio.classification import classify_instrument
from invest.portfolio.factor_map import apply_factor_map_to_market_data, factor_from_classification, seed_factor_map


class FactorMapTests(unittest.TestCase):
    def test_factor_from_classification_industry_beats_sector(self):
        self.assertEqual(factor_from_classification({"sector": "Technology", "industry": "Semiconductors"})[0], "semiconductor_demand_capacity")
        self.assertEqual(factor_from_classification({"sector": "Real Estate", "industry": "Retail REIT"})[0], "interest_rates")
        self.assertEqual(factor_from_classification({"sector": "Unknown"})[0], None)

    def test_company_research_dependency_wins(self):
        portfolio = {"instruments": {"i": {"instrument_id": "i", "symbol": "NVDA", "classification": {"sector": "Technology"}}}}
        analysis = {"NVDA": {"dependencies": {"dependencies": [{"cause_id": "ai_demand", "name": "AI capex", "mechanism": "data centre capex"}, {"cause_id": "ai_demand", "name": "AI capex"}]}}}
        seeded = seed_factor_map(portfolio, analysis)
        self.assertEqual(seeded["map"]["i"]["factor"], "ai_infrastructure_capex")
        self.assertEqual(seeded["map"]["i"]["source"], "company_research_dependency_graph")

    def test_fund_inherits_looked_through_factor(self):
        portfolio = {"instruments": {"f": {"instrument_id": "f", "symbol": "SPYL", "classification": {"fund_structure": "etf"}}}}
        lookthrough = {"funds": [{"ticker": "SPYL", "coverage": {"status": "complete"}, "holdings": [{"ticker": "NVDA", "weight": 0.6}, {"ticker": "JPM", "weight": 0.4}]}]}
        seeded = seed_factor_map(portfolio, {}, lookthrough)
        self.assertEqual(seeded["map"]["f"]["factor"], "semiconductor_demand_capacity")
        self.assertEqual(seeded["map"]["f"]["source"], "fund_lookthrough_dominant_weight")

    def test_partial_lookthrough_is_labelled_assumption(self):
        portfolio = {"instruments": {"f": {"instrument_id": "f", "symbol": "SPYL", "classification": {"fund_structure": "etf"}}}}
        lookthrough = {"funds": [{"ticker": "SPYL", "coverage": {"status": "partial_top_holdings"}, "holdings": [{"ticker": "NVDA", "weight": 0.6}]}]}
        seeded = seed_factor_map(portfolio, {}, lookthrough)
        self.assertEqual(seeded["map"]["f"]["source"], "fund_lookthrough_dominant_weight_assumption")
        self.assertFalse(seeded["map"]["f"]["lookthrough_complete"])

    def test_unmapped_is_reported_not_zeroed(self):
        portfolio = {"instruments": {"x": {"instrument_id": "x", "symbol": "ZZZZ", "classification": {"sector": "Unknown"}}}}
        seeded = seed_factor_map(portfolio, {})
        self.assertNotIn("x", seeded["map"])
        self.assertIn("ZZZZ", seeded["unmapped"])

    def test_market_data_merge_preserves_explicit_entries(self):
        market = {"economic_factor_map": {"i": "oil_energy"}}
        seeded = {"map": {"i": {"factor": "ai_infrastructure_capex", "source": "company_research_dependency_graph"}}, "unmapped": []}
        merged = apply_factor_map_to_market_data(market, seeded)
        self.assertEqual(merged["economic_factor_map"]["i"], "oil_energy")
        self.assertEqual(merged["factor_map_seed"]["entries"], 1)

    def test_curated_sector_lookup_classifies_common_holdings(self):
        classification = classify_instrument({"instrument_id": "r", "symbol": "RMS", "name": "Hermès"}, {"exchange": "SBF", "currency": "EUR"})
        self.assertEqual(classification.sector, "Consumer Discretionary")
        self.assertEqual(classification.source, "curated_sector_lookup")


if __name__ == "__main__":
    unittest.main()


class FactorClassificationRefinementTests(unittest.TestCase):
    def test_semiconductor_and_software_demand_are_distinct(self):
        from invest.portfolio.factors import TAXONOMY, classify_economic_factor

        self.assertEqual(classify_economic_factor("semiconductor_capacity_utilization.wafer_output_volume_change.global.standard.percent.none.change.quarterly", ""), "semiconductor_demand_capacity")
        self.assertEqual(
            classify_economic_factor("enterprise_software_demand.demand_growth_change.global.standard.percent.none.change.quarterly", "Stronger enterprise software demand may support sales"),
            "software_demand",
        )
        self.assertIn("software_demand", TAXONOMY)
