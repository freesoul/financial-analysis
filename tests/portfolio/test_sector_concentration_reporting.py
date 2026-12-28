"""Sector exposure and concentration reporting tests for the integrated report."""

from __future__ import annotations

import unittest

from invest.portfolio.integrated import _render_strategic_groups_section
from invest.portfolio.sector_reporting import build_sector_analysis, render_sector_analysis


def _decision_report() -> dict:
    return {
        "portfolio_construction": {
            "base_summary": {
                "nav": 1000.0,
                "current_weights": {
                    "issuer:A": 0.30,
                    "issuer:B": 0.20,
                    "issuer:C": 0.10,
                    "issuer:F": 0.10,
                    "issuer:U": 0.05,
                },
                "metadata": {
                    "issuer:A": {"issuer_id": "A", "sector": "Technology", "country": "United States", "asset_class": "equity"},
                    "issuer:B": {"issuer_id": "B", "sector": "Unknown", "country": "Unknown", "asset_class": "equity"},
                    "issuer:C": {"issuer_id": "C", "sector": "Consumer Defensive", "country": "United States", "asset_class": "equity"},
                    "issuer:F": {"issuer_id": "F", "sector": "Funds & ETFs", "country": "Ireland", "asset_class": "fund"},
                    "issuer:U": {"issuer_id": "U", "sector": "Unknown", "country": "Unknown", "asset_class": "equity"},
                },
            }
        },
        "security_assessments": [
            {"issuer_id": "A", "issuer_name": "Alpha Corp", "ticker": "AAA"},
            {"issuer_id": "B", "issuer_name": "Beta Co", "ticker": "BBB"},
            {"issuer_id": "C", "issuer_name": "Gamma Inc", "ticker": "CCC"},
            {"issuer_id": "F", "issuer_name": "World Fund", "ticker": "FUND"},
            {"issuer_id": "U", "issuer_name": "Unresolved Co", "ticker": "UUU"},
        ],
    }


class SectorAnalysisTests(unittest.TestCase):
    def test_sector_exposure_and_concentration_from_resolved_holdings(self):
        analysis = build_sector_analysis(
            computed={"totals": {"total_net_assets": 1000.0}, "positions": []},
            decision_report=_decision_report(),
            # Company-research evidence resolves B's sector and uses a provider alias.
            analysis_map={"B": {"market": {"sector": "Consumer Cyclical"}}},
        )

        self.assertEqual(analysis["nav"], 1000.0)
        self.assertEqual(analysis["position_count"], 5)
        self.assertAlmostEqual(analysis["invested_weight_of_nav"], 0.75)
        self.assertAlmostEqual(analysis["cash_or_unallocated_weight_of_nav"], 0.25)

        sectors = {row["sector"]: row for row in analysis["sector_exposure"]}
        self.assertEqual(set(sectors), {"Technology", "Consumer Discretionary", "Consumer Staples", "Funds & ETFs", "Unknown"})
        self.assertAlmostEqual(sectors["Technology"]["weight_of_nav"], 0.30)
        self.assertAlmostEqual(sectors["Technology"]["weight_of_invested"], 0.40)
        self.assertEqual(sectors["Technology"]["positions_count"], 1)
        self.assertEqual(sectors["Technology"]["top_holdings"][0]["label"], "Alpha Corp (AAA)")
        self.assertAlmostEqual(sectors["Unknown"]["weight_of_nav"], 0.05)
        # Provider alias "Consumer Defensive" is normalized to Consumer Staples.
        self.assertAlmostEqual(sectors["Consumer Staples"]["weight_of_nav"], 0.10)

        classification = analysis["classification"]
        self.assertEqual(classification["classified_positions"], 4)
        self.assertEqual(classification["unclassified_positions"], 1)
        self.assertAlmostEqual(classification["unclassified_weight_of_nav"], 0.05)
        self.assertEqual(classification["sector_count"], 4)

        concentration = analysis["concentration"]
        self.assertEqual(concentration["issuer"]["issuer_count"], 5)
        self.assertAlmostEqual(concentration["issuer"]["top_1_weight"], 0.40)
        self.assertEqual(concentration["issuer"]["top_issuers"][0]["label"], "Alpha Corp (AAA)")
        self.assertAlmostEqual(concentration["position"]["top_1_weight"], 0.40)
        self.assertEqual(concentration["sector"]["top_sectors"][0]["sector"], "Technology")
        self.assertAlmostEqual(concentration["sector"]["top_1_weight"], 0.40)
        self.assertGreater(concentration["sector"]["effective_count"], 1.0)
        self.assertGreater(concentration["issuer"]["hhi"], 0.0)
        self.assertGreater(concentration["position"]["hhi"], 0.0)

    def test_sector_analysis_renders_readable_tables_without_raw_objects(self):
        analysis = build_sector_analysis(
            computed={"totals": {"total_net_assets": 1000.0}, "positions": []},
            decision_report=_decision_report(),
            analysis_map={"B": {"market": {"sector": "Consumer Cyclical"}}},
        )
        lines = render_sector_analysis([], analysis)
        text = "\n".join(lines)
        self.assertIn("### Sector exposure (direct holdings)", text)
        self.assertIn("| Sector | Market value | % NAV | % invested | Positions | Largest holdings |", text)
        self.assertIn("| Technology | 300.00 | 30.00% | 40.00% | 1 | Alpha Corp (AAA) (30.00%) |", text)
        self.assertIn("### Concentration", text)
        self.assertIn("Holding/issuer HHI", text)
        self.assertIn("Sector HHI (all buckets including Unknown)", text)
        self.assertIn("Largest holdings (issuer-grouped)", text)
        self.assertNotIn("#### Largest positions", text)
        self.assertIn("1 unclassified position(s) (5.00% of NAV)", text)
        self.assertNotIn("{'", text)
        self.assertNotIn("factor_exposure=", text)

    def test_fallback_position_aggregation_enriches_sector_and_issuer(self):
        computed = {
            "totals": {"total_net_assets": 1000.0},
            "positions": [
                {"symbol": "AAA", "name": "Alpha Corp", "sector": "Technology", "country": "United States", "asset_class": "equity", "market_value_base": 300.0},
                {"symbol": "BBB", "name": "Beta Co", "sector": "Unknown", "country": "Unknown", "asset_class": "equity", "market_value_base": 200.0},
                {"symbol": "FUND", "name": "World Fund", "sector": "Funds & ETFs", "country": "Ireland", "asset_class": "fund", "market_value_base": 100.0},
            ],
        }
        analysis = build_sector_analysis(
            computed=computed,
            decision_report=None,
            analysis_map={"BBB": {"profile": {"sector": "Consumer Cyclical"}}},
        )
        self.assertEqual(analysis["position_count"], 3)
        self.assertAlmostEqual(analysis["invested_weight_of_nav"], 0.60)
        self.assertAlmostEqual(analysis["cash_or_unallocated_weight_of_nav"], 0.40)
        sectors = {row["sector"]: row for row in analysis["sector_exposure"]}
        self.assertAlmostEqual(sectors["Technology"]["weight_of_nav"], 0.30)
        self.assertAlmostEqual(sectors["Consumer Discretionary"]["weight_of_nav"], 0.20)
        self.assertEqual(analysis["classification"]["unclassified_positions"], 0)

    def test_strategic_groups_section_includes_sector_analysis(self):
        analysis = build_sector_analysis(
            computed={"totals": {"total_net_assets": 1000.0}, "positions": []},
            decision_report=_decision_report(),
            analysis_map={"B": {"market": {"sector": "Consumer Cyclical"}}},
        )
        lines: list[str] = []
        _render_strategic_groups_section(
            lines,
            {
                "strategic_groups": {
                    "strategic": {"mode": "security_selection_within_sleeve"},
                    "sector_analysis": analysis,
                    "concentration": {},
                    "asset_class_targets": {"equity": 90.0, "cash": 10.0},
                }
            },
        )
        text = "\n".join(lines)
        self.assertIn("Industry and strategic groups", text)
        self.assertIn("### Sector exposure (direct holdings)", text)
        self.assertIn("### Concentration", text)


if __name__ == "__main__":
    unittest.main()
