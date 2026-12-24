"""Offline tests for fund look-through and company-research coverage (7.1.3C)."""

import json
import tempfile
import unittest
from pathlib import Path

from invest.portfolio.lookthrough import (
    aggregate_issuer_exposure,
    build_lookthrough,
    company_analysis_envelope,
    load_provider_holdings,
    resolve_fund_holdings,
)


class LookthroughTests(unittest.TestCase):
    def test_curated_holdings_are_partial_and_flagged(self):
        fund = {"ticker": "SPYL", "isin": "IE000XZSV718", "fund_structure": "etf", "value_base": 1000.0}
        result = resolve_fund_holdings(fund)
        self.assertEqual(result["coverage"]["status"], "partial_top_holdings")
        self.assertGreater(result["coverage"]["looked_through_weight"], 0.0)
        self.assertLessEqual(result["coverage"]["looked_through_weight"], 1.0)
        total = sum(row["weight"] for row in result["holdings"])
        # Reported top-holding weights are preserved; the unlisted remainder is disclosed.
        self.assertLess(total, 1.0)
        self.assertGreater(result["coverage"]["residual_weight"], 0.0)

    def test_non_equity_structure_is_not_looked_through(self):
        result = resolve_fund_holdings({"ticker": "WGLD", "fund_structure": "etc", "value_base": 500.0})
        self.assertEqual(result["coverage"]["status"], "lookthrough_not_applicable")
        self.assertEqual(result["holdings"], [])

    def test_unavailable_holdings_not_backfilled(self):
        result = resolve_fund_holdings({"ticker": "UNKNOWN-ETF", "fund_structure": "etf", "value_base": 500.0})
        self.assertEqual(result["coverage"]["status"], "holdings_unavailable")
        self.assertEqual(result["residual_weight"] if "residual_weight" in result else result["coverage"]["residual_weight"], 1.0)

    def test_provider_cache_preferred_over_curated(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "fund_holdings.json"
            cache.write_text(
                json.dumps(
                    {
                        "IE000XZSV718": {
                            "source": "issuer_csv",
                            "as_of": "2026-12-01",
                            "holdings": [{"ticker": "AAPL", "weight": 0.5}, {"ticker": "MSFT", "weight": 0.5}],
                        }
                    }
                )
            )
            provider = load_provider_holdings(Path(tmp), "IE000XZSV718", "SPYL")
            self.assertEqual(provider["source"], "issuer_csv")
            result = resolve_fund_holdings({"ticker": "SPYL", "isin": "IE000XZSV718", "fund_structure": "etf", "value_base": 100.0}, cache_dir=Path(tmp))
            self.assertEqual(result["coverage"]["status"], "complete")
            self.assertEqual({row["ticker"] for row in result["holdings"]}, {"AAPL", "MSFT"})

    def test_build_lookthrough_exposure_only(self):
        funds = [
            {"ticker": "SPYL", "fund_structure": "etf", "value_base": 1000.0},
            {"ticker": "WGLD", "fund_structure": "etc", "value_base": 500.0},
        ]
        result = build_lookthrough(funds)
        self.assertTrue(result["coverage"]["lookthrough_is_exposure_only_never_added_to_nav"])
        self.assertEqual(result["coverage"]["fund_nav_value"], 1500.0)
        self.assertLess(result["coverage"]["looked_through_value"], 1500.0)

    def test_aggregate_separates_direct_and_lookthrough_overlap(self):
        direct = [{"issuer_id": "nvidia", "issuer_name": "NVIDIA", "symbol": "NVDA", "market_value_base": 200.0}]
        lookthrough = {"issuer_exposure": [{"ticker": "NVDA", "name": "NVIDIA", "value_base": 50.0, "funds": ["SPYL"]}]}
        rows = aggregate_issuer_exposure(direct, lookthrough)
        nvda = next(row for row in rows if "nvidia" in row["issuer_key"])
        self.assertEqual(nvda["direct_value_base"], 200.0)
        self.assertEqual(nvda["lookthrough_value_base"], 50.0)
        self.assertTrue(nvda["overlap"])
        self.assertEqual(nvda["total_exposure_base"], 250.0)

    def test_company_analysis_envelope_excludes_non_equity(self):
        positions = [
            {"symbol": "BNP", "asset_class": "equity", "market_value_base": 100.0},
            {"symbol": "SPYL", "asset_class": "fund", "market_value_base": 1000.0},
            {"symbol": "BTC", "asset_class": "crypto", "market_value_base": 500.0},
        ]
        analysis = {"BNP": {"valuation_available": True, "research_available": True}}
        envelope = company_analysis_envelope(analysis, positions)
        self.assertEqual(envelope["equity_positions"], 1)
        self.assertEqual(envelope["analyzed_positions"], 1)
        # Eligible-equity coverage is 100% of equity; total-NAV coverage is 100/1600.
        self.assertAlmostEqual(envelope["eligible_equity_value_covered_pct"], 100.0)
        self.assertAlmostEqual(envelope["nav_weight_coverage_pct"], 6.25)
        self.assertAlmostEqual(envelope["count_coverage_pct"], 100.0)


if __name__ == "__main__":
    unittest.main()


class ReadinessCoverageTests(unittest.TestCase):
    def test_readiness_coverage_block_discloses_engine_coverage(self):
        from invest.portfolio.readiness import _coverage_block

        report = {
            "nav_bridge": {"bridge": {"residual_unexplained": 0.05}},
            "performance": {"performance_basis": "hypothetical_current_holdings", "performance_disclosure": {"hypothetical": True}},
            "correlations": {"publishable": True, "n_obs": 120, "excluded_weight_after_covariance_exclusions": 0.07},
            "market_data": {"coverage": {"fetched": 66, "requested": 69}},
            "lookthrough": {"fund_lookthrough": {"coverage": {"looked_through_weight_pct_of_fund_nav": 5.2}}, "company_analysis_coverage": {"nav_weight_coverage_pct": 12.0}},
        }
        block = _coverage_block(report)
        self.assertEqual(block["correlation_effective_observations"], 120)
        self.assertTrue(block["hypothetical_performance"])
        self.assertEqual(block["fund_lookthrough_weight_pct_of_fund_nav"], 5.2)
