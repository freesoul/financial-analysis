"""Interactive HTML research report renderer tests (offline)."""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

from invest.reporting.research_html import _safe_href, render_analysis_html

_ADBE_PATH = Path(__file__).resolve().parents[2] / ".cache" / "reports" / "research" / "ADBE_72g.json"


def _minimal_result(**overrides):
    result = {
        "ticker": "ACME",
        "identity": {"name": "Acme Corp", "ticker": "ACME", "reporting_currency": "USD"},
        "market": {"price": 100.0, "price_currency": "USD"},
        "base_value_per_share_published": 120.0,
        "valuation": {"base_upside_downside_pct": 20.0, "valuation_status": "published"},
    }
    result.update(overrides)
    return result


def _visible_html(rendered: str) -> str:
    """HTML as an investor sees it first: details collapsed, badges/hrefs removed."""
    visible = re.sub(r"<details.*?</details>", "", rendered, flags=re.DOTALL)
    visible = re.sub(r'href="[^"]*"', 'href=""', visible)
    visible = re.sub(r'<a class="evidence-badge[^>]*>.*?</a>', "", visible)
    visible = re.sub(r'<span class="evidence-badge[^>]*>.*?</span>', "", visible)
    return visible


def _section_slice(rendered: str, section_id: str) -> str:
    start = rendered.index(f'id="{section_id}"')
    nxt = rendered.find('<section class="panel"', start + 10)
    return rendered[start : nxt if nxt != -1 else len(rendered)]


class ResearchHtmlHeadlineTests(unittest.TestCase):
    def test_headline_cards_range_and_warnings(self):
        result = _minimal_result(
            valuation={
                "base_upside_downside_pct": 20.04,
                "valuation_status": "conditional_on_unresolved_claims",
            },
            valuation_model={
                "valuation_range": {
                    "low": 110.0,
                    "base": 120.0,
                    "high": 150.0,
                    "plausible_range": {"low": 90.0, "high": 160.0},
                }
            },
            eligibility={"manual_review_required": True, "conditional_valuation": True},
            redflag_coverage={"assessed_fraction": 0.308, "overall": "partially_assessed"},
            financial_data_quality={
                "financial_freshness": {
                    "status": "newer_earnings_release_not_fully_incorporated",
                    "anchor_may_understate_most_recent_period": True,
                    "note": "A newer earnings release post-dates the anchor.",
                }
            },
        )
        rendered = render_analysis_html({"results": [result]})
        self.assertIn("<!DOCTYPE html>", rendered)
        self.assertIn("100.00", rendered)
        self.assertIn("120.00", rendered)
        self.assertIn("+20.0%", rendered)
        self.assertIn("110.00", rendered)
        self.assertIn("150.00", rendered)
        self.assertIn("Manual review", rendered)
        self.assertIn("Conditional", rendered)
        self.assertIn("30.8%", rendered)
        self.assertIn("freshness", rendered.lower())
        self.assertIn("<svg", rendered)

    def test_title_override_and_escaping(self):
        rendered = render_analysis_html({"results": [_minimal_result()]}, title="Custom <Report>")
        self.assertIn("<title>Custom &lt;Report&gt;</title>", rendered)
        self.assertNotIn("<title>Custom <Report></title>", rendered)


class ResearchHtmlSectionTests(unittest.TestCase):
    def _rich_result(self):
        result = _minimal_result()
        result["valuation_model"] = {
            "valuation_range": {"low": 110.0, "base": 120.0, "high": 150.0},
            "methods": [
                {
                    "template_id": "consolidated_fcff_dcf",
                    "status": "production",
                    "outputs": {"value_per_share": 120.0, "terminal_value_share": 0.6},
                    "warnings": [],
                },
                {
                    "template_id": "peer_valuation",
                    "status": "production",
                    "outputs": {"value_per_share": 135.5, "terminal_value_share": 0.5},
                    "warnings": ["excluded_peer:SHOP:outlier"],
                },
            ],
            "sensitivities": {
                "wacc_terminal_growth": {
                    "row_parameter": "wacc",
                    "column_parameter": "growth",
                    "row_values": [0.08, 0.1],
                    "column_values": [0.02, 0.03],
                    "cells": [
                        {"row_value": 0.08, "cells": [{"value": 130.0, "error": None}, {"value": 140.0, "error": None}]},
                        {"row_value": 0.1, "cells": [{"value": 110.0, "error": None}, {"value": 115.0, "error": None}]},
                    ],
                }
            },
            "driver_contributions": {"drivers": [{"driver": "wacc_plus_1pp", "value": 110.0, "value_change": -10.0, "contribution_pct_of_base": -8.3}]},
            "scenarios": {
                "base": {"value_per_share": 120.0, "scenario_label": "Base case", "is_comprehensive_company_level_bear_bull": True},
                "bear": {
                    "value_per_share": 100.0,
                    "scenario_label": "Global contraction (shared macro scenario)",
                    "scenario_semantics": "factor_direction_scenario_not_company_level_bear_case",
                    "is_comprehensive_company_level_bear_bull": False,
                    "company_outcome_label": "adverse company outcome",
                },
            },
            "scenario_semantics": {"shared_macro_scenarios_are_factor_direction_not_company_level_bear_bull": True},
            "reverse_dcf": {
                "wacc": {"implied_parameter": 0.1302, "bounds": [0.03, 0.2], "solutions": [0.1302], "solution_count": 1, "solved": True},
                "terminal_growth": {"bounds": [0.0, 0.09], "solutions": [], "solution_count": 0, "solved": False, "no_solution": True},
                "growth_shift": {
                    "implied_parameter": -0.05,
                    "bounds": [-0.15, 0.15],
                    "solutions": [-0.05],
                    "solution_count": 1,
                    "solved": True,
                    "implied_path": [0.04, 0.03, 0.02],
                },
            },
            "terminal_value_dependence": {"terminal_value_share": 0.6},
        }
        result["cost_of_capital"] = {
            "wacc": 0.097,
            "cost_of_equity": 0.11,
            "selected_beta": 1.2,
            "risk_free_rate": 0.04,
            "equity_risk_premium": 0.05,
        }
        result["forecast"] = {
            "base_forecast": {
                "rows": [
                    {"year": 1, "revenue": 1100.0, "ebit": 300.0, "revenue_growth": 0.1, "ebit_margin": 0.27, "fcff": 250.0},
                    {"year": 2, "revenue": 1200.0, "ebit": 330.0, "revenue_growth": 0.09, "ebit_margin": 0.275, "fcff": 270.0},
                ]
            },
            "assumptions_fixture": {"terminal_growth": 0.03, "assumptions": {"revenue_growth": [0.1, 0.09]}},
            "adversarial_review": {
                "strongest_counter_thesis": "Demand may not persist.",
                "verdict": "challenged",
                "material_challenges": [
                    {"assumption_metric": "revenue_growth", "severity": "high", "challenge": "Growth is assumed.", "suggested_review": "Test lower growth.", "evidence_ids": ["EV1"]}
                ],
            },
        }
        result["research"] = {
            "business_model": {"classification": "subscription software"},
            "financial_position": {
                "facts": {"revenue": 1000.0, "operating_income": 270.0, "operating_margin": 0.27},
                "metrics": {"net_margin": 0.2, "cash_conversion": 1.4},
            },
            "synthesis_claims": [{"statement": "Recurring revenue dominates.", "evidence_ids": ["EV1"]}],
            "management_and_governance": {"claims": [{"statement": "Management guides to growth.", "evidence_ids": ["EV1"]}]},
            "unknowns": ["Retention rates are unknown."],
        }
        result["peers"] = {
            "baskets": {
                "business_similarity": {
                    "members": ["XYZ"],
                    "count": 1,
                    "adequate": True,
                    "median": {"operating_margin": 0.2, "ev_ebitda": 14.0},
                    "peers": [{"ticker": "XYZ", "name": "Xyzzy Inc", "operating_margin": 0.25, "ev_ebitda": 15.0, "period_end": "2025-12-31"}],
                }
            }
        }
        result["redflag_coverage"] = {
            "assessed_fraction": 0.5,
            "overall": "partially_assessed",
            "counts": {"fully_assessed": 5, "partially_assessed": 1, "insufficient_evidence": 2, "unassessed": 2, "not_applicable": 0},
            "categories": {"accounting": {"label": "Accounting", "state": "partially_assessed", "assessed_fraction": 0.5, "applicable_rules": 4}},
        }
        result["red_flags"] = {"findings": [{"name": "cash_conversion", "status": "clear", "severity": "medium", "statement": "Cash conversion is fine."}]}
        result["confidence"] = {
            "overall_score_0_100": 65.0,
            "confidence_label": "medium",
            "category_assessment": {"financial_data_quality": {"score": 60.0, "label": "medium", "issues": ["Mixed periods"]}},
        }
        result["eligibility"] = {"manual_review_required": False, "flags": []}
        result["evidence"] = [{"evidence_id": "EV1", "kind": "filing_excerpt", "provider": "SEC EDGAR", "source_url": "https://www.sec.gov/filing.htm", "text": "Evidence excerpt text."}]
        return result

    def test_all_sections_charts_and_interactive_markers(self):
        rendered = render_analysis_html({"results": [self._rich_result()]})
        for section_id in ("overview", "thesis", "financials", "valuation", "expectations", "sensitivity", "peers", "risks", "management", "confidence", "evidence"):
            self.assertIn(f'id="{section_id}"', rendered, section_id)
        self.assertGreaterEqual(rendered.count("<svg"), 4)
        # Valuation methods + core assumptions
        self.assertIn("Consolidated FCFF DCF", rendered)
        self.assertNotIn("consolidated_fcff_dcf", rendered)
        self.assertIn("135.50", rendered)
        self.assertIn("9.7%", rendered)  # WACC 0.097
        self.assertIn("Terminal value", rendered)
        self.assertIn("60.0%", rendered)
        # Reverse DCF
        self.assertIn("13.02%", rendered)
        self.assertIn("No solution", rendered)
        # Sensitivity modes + no-JS values
        self.assertIn("Upside vs price", rendered)
        self.assertIn("Change vs base", rendered)
        self.assertIn("130.00", rendered)
        self.assertIn("data-upside=", rendered)
        self.assertIn("data-change=", rendered)
        self.assertIn("data-value=", rendered)
        # Tornado + scenarios
        self.assertIn("WACC +1 pp", rendered)
        self.assertNotIn("wacc_plus_1pp", rendered)
        self.assertIn("scenario-btn", rendered)
        self.assertIn("factor-direction", rendered)
        self.assertIn("Global contraction", rendered)
        # Peers sortable + baskets
        self.assertIn("Xyzzy Inc", rendered)
        self.assertIn("sortable", rendered)
        self.assertIn("basket-btn", rendered)
        self.assertIn("data-sort=", rendered)
        # Forecast table + thesis counter
        self.assertIn("Year 1", rendered)
        self.assertIn("Demand may not persist.", rendered)
        self.assertIn("Test lower growth.", rendered)
        # Evidence citation resolution
        self.assertIn('href="#evidence-EV1"', rendered)
        self.assertIn('id="evidence-EV1"', rendered)
        self.assertIn("<details", rendered)

    def test_no_java_script_values_still_visible(self):
        rendered = render_analysis_html({"results": [self._rich_result()]})
        # Heatmap base-case cells render their value text server-side.
        self.assertIn(">130.00</td>", rendered)
        # Scenario rows remain in the table even though panels toggle.
        self.assertIn("Base case", rendered)


class ResearchHtmlReadabilityTests(unittest.TestCase):
    def test_overview_warnings_prioritized_plain_language_with_freshness(self):
        result = _minimal_result(
            valuation={"base_upside_downside_pct": 20.0, "valuation_status": "conditional_on_unresolved_claims"},
            eligibility={
                "manual_review_required": True,
                "conditional_valuation": True,
                "flags": ["redflag_coverage_insufficient", "conditional_claim_bridge", "adversarial_high_challenges:3"],
            },
            claims={"bridge_conditional": True, "unresolved_claims": ["lease_claim", "minority_interest"]},
            redflag_coverage={"assessed_fraction": 0.308, "overall": "partially_assessed"},
            financial_data_quality={
                "financial_freshness": {
                    "status": "newer_earnings_release_not_fully_incorporated",
                    "anchor_may_understate_most_recent_period": True,
                    "anchor_period_end": "2026-08-28",
                    "note": "A newer earnings release post-dates the numeric statement anchor.",
                }
            },
            forecast={
                "adversarial_review": {
                    "verdict": "challenged",
                    "material_challenges": [
                        {"assumption_metric": "revenue_growth", "severity": "high", "challenge": "Growth may fade."},
                        {"assumption_metric": "ebit_margin", "severity": "high", "challenge": "Margins may compress."},
                    ],
                }
            },
        )
        rendered = render_analysis_html({"results": [result]})
        overview = _visible_html(rendered.split('id="thesis"', 1)[0])
        self.assertIn("Manual review required", overview)
        self.assertIn("Conditional valuation", overview)
        self.assertIn("Lease claim", overview)
        self.assertIn("Minority interest", overview)
        self.assertIn("newer earnings release is not fully incorporated", overview)
        self.assertIn("2 high-severity adversarial challenges", overview)
        self.assertIn("30.8%", overview)
        for raw in (
            "redflag_coverage_insufficient",
            "conditional_claim_bridge",
            "adversarial_high_challenges",
            "conditional_on_unresolved_claims",
            "partially_assessed",
            "lease_claim",
            "further warnings",
        ):
            self.assertNotIn(raw, overview, raw)
        # Valuation status line must not print the raw code.
        self.assertNotIn("(conditional_on_unresolved_claims)", rendered)

    def test_financial_snapshot_units_periods_and_humanized_labels(self):
        result = _minimal_result(
            valuation={"base_upside_downside_pct": 20.0, "valuation_status": "published", "valuation_currency": "USD", "unit": "USD_m"},
            financial_data_quality={
                "reporting_currency": "USD",
                "metric_periods": {
                    "revenue": "ttm",
                    "operating_income": "ttm",
                    "net_income": "ttm",
                    "operating_cash_flow": "ttm",
                    "capex": "annual",
                    "total_assets": "annual",
                    "total_debt": "annual",
                    "stockholders_equity": "annual",
                },
            },
            research={
                "financial_position": {
                    "facts": {
                        "revenue": 25970.0,
                        "operating_income": 9271.0,
                        "operating_margin": 0.357,
                        "operating_cash_flow": 10031.0,
                        "capex": 1000.0,
                        "assets": 29496.0,
                    },
                    "metrics": {
                        "ocf_margin": 0.416,
                        "capex_intensity": 0.0069,
                        "debt_to_assets": 0.2105,
                        "equity_ratio": 0.394,
                        "cash_conversion": 1.48,
                        "net_debt": -385.0,
                        "free_cash_flow": 10627.0,
                        "fcf_margin_suppressed_reason": "operating_cash_flow and capex use different periods",
                    },
                }
            },
        )
        rendered = render_analysis_html({"results": [result]})
        financials = _visible_html(_section_slice(rendered, "financials"))
        self.assertIn("Operating margin", financials)
        self.assertIn("35.7%", financials)
        self.assertNotIn("0.357 USD", financials)
        self.assertNotIn("0.357", financials)
        self.assertIn("25,970 USDm", financials)
        self.assertIn("TTM", financials)
        self.assertIn("Annual", financials)
        self.assertIn("OCF margin", financials)
        self.assertNotIn("Ocf margin", financials)
        self.assertIn("Debt to assets", financials)
        self.assertIn("21.1%", financials)
        self.assertNotIn("0.2105", financials)
        self.assertNotIn("0.0069", financials)
        self.assertIn("0.7%", financials)
        self.assertIn("Free cash flow margin", financials)
        self.assertIn("Operating cash flow and capex use different periods", financials)
        self.assertIn("Mixed periods", financials)
        self.assertNotIn("operating_cash_flow", financials)

    def test_reverse_dcf_internal_vs_market_implied_comparison(self):
        result = _minimal_result(
            cost_of_capital={"wacc": 0.0974},
            forecast={
                "base_forecast": {"rows": [{"year": 1, "revenue_growth": 0.09, "ebit_margin": 0.355}]},
                "assumptions_fixture": {"terminal_growth": 0.03},
            },
            valuation_model={
                "reverse_dcf": {
                    "growth_shift": {
                        "implied_parameter": -0.0813,
                        "bounds": [-0.15, 0.15],
                        "solutions": [-0.0813],
                        "solution_count": 1,
                        "solved": True,
                        "implied_path": [0.0087, 0.02, 0.03],
                    },
                    "margin_shift": {
                        "implied_parameter": -0.12,
                        "bounds": [-0.2, 0.05],
                        "solutions": [-0.12],
                        "solution_count": 1,
                        "solved": True,
                        "implied_path": [0.235, 0.25, 0.27],
                    },
                    "wacc": {"implied_parameter": 0.1302, "bounds": [0.035, 0.2], "solutions": [0.1302], "solution_count": 1, "solved": True},
                    "terminal_growth": {"bounds": [0.0, 0.09], "solutions": [], "solution_count": 0, "solved": False, "no_solution": True},
                }
            },
        )
        rendered = render_analysis_html({"results": [result]})
        expectations = _visible_html(_section_slice(rendered, "expectations"))
        for expected in (
            "Internal base",
            "Market-implied",
            "Adjustment",
            "9.0%",
            "0.9%",
            "-8.13 pp",
            "35.5%",
            "23.5%",
            "-12.00 pp",
            "9.74%",
            "13.02%",
            "+3.28 pp",
            "3.0%",
            "No solution within tested bounds",
        ):
            self.assertIn(expected, expectations, expected)
        self.assertIn("independent single-unknown solves", expectations)
        for raw in ("growth_shift", "margin_shift", "terminal_growth"):
            self.assertNotIn(raw, rendered, raw)

    def test_humanized_labels_across_analytical_sections(self):
        result = _minimal_result(
            valuation_model={
                "methods": [
                    {"template_id": "consolidated_fcff_dcf", "status": "production", "outputs": {"value_per_share": 120.0, "value_per_share_range": [281.74, 769.62]}, "warnings": []},
                    {"template_id": "multi_stage_fade_fcff", "status": "production", "outputs": {"value_per_share": 121.0}, "warnings": []},
                    {
                        "template_id": "peer_valuation",
                        "status": "production",
                        "outputs": {"value_per_share": 135.5, "value_per_share_range": [281.74, 769.62]},
                        "warnings": ["excluded_peer:SHOP:outlier"],
                    },
                ],
                "sensitivities": {
                    "wacc_terminal_growth": {
                        "row_parameter": "wacc",
                        "column_parameter": "growth",
                        "row_values": [0.08],
                        "column_values": [0.03],
                        "cells": [{"row_value": 0.08, "cells": [{"value": 130.0, "error": None}]}],
                    }
                },
                "driver_contributions": {
                    "drivers": [
                        {"driver": "wacc_plus_1pp", "value": 110.0, "value_change": -10.0},
                        {"driver": "revenue_growth_plus_1pp", "value": 125.0, "value_change": 5.0},
                        {"driver": "terminal_growth_plus_50bp", "value": 128.0, "value_change": 8.0},
                        {"driver": "ebit_margin_plus_1pp", "value": 132.0, "value_change": 12.0},
                        {"driver": "capex_minus_1pct_revenue", "value": 270.2648, "value_change": 150.2648},
                    ]
                },
            },
            forecast={
                "adversarial_review": {
                    "material_challenges": [
                        {"assumption_metric": "historical_anchors_and_cash_tax_rate", "severity": "high", "challenge": "Calibration is weak.", "mechanism_flaw": "Periods may mismatch."}
                    ]
                }
            },
            peers={
                "baskets": {
                    "business_similarity": {
                        "members": ["XYZ"],
                        "count": 1,
                        "adequate": True,
                        "median": {"operating_margin": 0.2, "ev_ebitda": 14.0, "pe": 16.0, "capex_pct_revenue": 0.03},
                        "peers": [{"ticker": "XYZ", "name": "Xyzzy Inc", "operating_margin": 0.25, "ev_ebitda": 15.0, "period_end": "2025-12-31"}],
                    }
                }
            },
            confidence={"reasons": ["accounting_bridge_limitation:Software investment was not separately acquired; reinvestment may be understated."]},
        )
        rendered = render_analysis_html({"results": [result]})
        visible = _visible_html(rendered)
        for expected in (
            "Consolidated FCFF DCF",
            "Multi-stage FCFF DCF",
            "Peer valuation",
            "281.74",
            "769.62",
            "stored per-share output range",
            "WACC +1 pp",
            "Revenue growth +1 pp",
            "Terminal growth +50 bp",
            "EBIT margin +1 pp",
            "Capex -1% of revenue",
            "270.26",
            "Sensitivity: WACC \u00d7 terminal growth",
            "Business similarity",
            "EV / EBITDA",
            "P/E",
            "Capex % revenue",
            "Historical anchors and cash tax rate",
            "Accounting bridge limitation",
        ):
            self.assertIn(expected, visible, expected)
        for raw in (
            "consolidated_fcff_dcf",
            "multi_stage_fade_fcff",
            "peer_valuation",
            "wacc_terminal_growth",
            "wacc_plus_1pp",
            "capex_minus_1pct_revenue",
            "281.7446",
            "270.2648",
            "historical_anchors_and_cash_tax_rate",
            "accounting_bridge_limitation:",
        ):
            self.assertNotIn(raw, visible, raw)


class ResearchHtmlReviewFixTests(unittest.TestCase):
    def test_xss_currency_units_and_metadata_escaping(self):
        result = _minimal_result(
            identity={"name": "X Co", "ticker": "X", "reporting_currency": "USD<script>alert(9)</script>"},
            market={"price": 10.0, "price_currency": 'USD<img src=x onerror="alert(1)">'},
            valuation={"base_upside_downside_pct": 20.0, "valuation_currency": "USD<svg onload=alert(2)>", "unit": "USD_m"},
            financial_data_quality={"reporting_currency": "USD<script>alert(9)</script>", "metric_periods": {"revenue": "ttm"}},
            valuation_model={"methods": [{"template_id": "<script>alert(3)</script>", "status": "production", "outputs": {"value_per_share": 12.0}}]},
            research={"financial_position": {"facts": {"revenue": 1000.0}, "metrics": {}}},
        )
        rendered = render_analysis_html({"results": [result]})
        for injected in ("<script>alert(9)</script>", "<img src=x", "<svg onload", "<script>alert(3)</script>"):
            self.assertNotIn(injected, rendered, injected)
        self.assertIn("&lt;script&gt;", rendered)

    def test_refused_retained_numerics_suppressed_everywhere(self):
        refused = {
            "ticker": "REF",
            "identity": {"name": "Ref Co", "ticker": "REF"},
            "market": {"price": 100.0, "price_currency": "USD"},
            "base_value_per_share_published": None,
            "diagnostic_valuation": {"base_value_per_share": 999.99},
            "valuation": {"base_value_per_share": 999.99, "base_upside_downside_pct": 899.9, "valuation_status": "refused", "valuation_currency": "USD"},
            "valuation_model": {
                "valuation_range": {"low": 900.0, "base": 999.99, "high": 1100.0},
                "methods": [{"template_id": "consolidated_fcff_dcf", "status": "refused", "refusal": "no data", "outputs": {"value_per_share": 999.99}}],
                "scenarios": {"base": {"value_per_share": 999.99, "scenario_label": "Base"}},
                "sensitivities": {
                    "wacc_terminal_growth": {
                        "row_parameter": "wacc",
                        "column_parameter": "growth",
                        "row_values": [0.08],
                        "column_values": [0.03],
                        "cells": [{"row_value": 0.08, "cells": [{"value": 999.99, "error": None}]}],
                    }
                },
            },
        }
        rendered = render_analysis_html({"results": [refused]})
        self.assertIn("Refused", rendered)
        self.assertNotIn("999.99", rendered)
        self.assertNotIn("899.9", rendered)
        dashboard = render_analysis_html({"results": [refused, _minimal_result()]})
        self.assertIn("Refused", _section_slice(dashboard, "dashboard"))
        self.assertNotIn("999.99", dashboard)
        unpublished = _minimal_result(base_value_per_share_published=888.88, publication={"point_estimate_publishable": False})
        unpublished_rendered = render_analysis_html({"results": [unpublished]})
        self.assertIn("Withheld", unpublished_rendered)
        self.assertNotIn("888.88", unpublished_rendered)

    def test_scenario_endpoint_six_year_horizon_reconciles_to_year_6(self):
        rows = [{"year": year, "revenue": 1000.0 * year, "ebit": 100.0 * year, "revenue_growth": 0.09, "ebit_margin": 0.3} for year in range(1, 7)]
        rows[-1] = {"year": 6, "revenue": 40634.39, "ebit": 14912.82, "revenue_growth": 0.065, "ebit_margin": 0.367}
        result = _minimal_result(
            forecast={"base_forecast": {"rows": rows}},
            valuation_model={
                "scenarios": {
                    "bear": {
                        "value_per_share": 90.0,
                        "scenario_label": "Bear case",
                        "financial_estimates": {"revenue": {"year1": 28047.6, "year5": 40634.39}, "ebit": {"year1": 9536.18, "year5": 14912.82}},
                    }
                }
            },
        )
        rendered = render_analysis_html({"results": [result]})
        sensitivity = _section_slice(rendered, "sensitivity")
        self.assertIn("Year 6", sensitivity)
        self.assertIn("40,634.39", sensitivity)
        self.assertNotIn("(Year 1 / Year 5)", sensitivity)
        unreconciled = _minimal_result(
            forecast={"base_forecast": {"rows": rows}},
            valuation_model={
                "scenarios": {
                    "bear": {
                        "value_per_share": 90.0,
                        "scenario_label": "Bear case",
                        "financial_estimates": {"revenue": {"year1": 100.0, "year5": 200.0}},
                    }
                }
            },
        )
        sensitivity2 = _section_slice(render_analysis_html({"results": [unreconciled]}), "sensitivity")
        self.assertIn("Final endpoint (period unspecified in stored estimates)", sensitivity2)
        self.assertNotIn("(Year 1 / Year 6)", sensitivity2)

    def test_method_svg_domain_contains_whiskers_and_table_range(self):
        result = _minimal_result(
            market={"price": 209.69, "price_currency": "USD"},
            valuation_model={
                "methods": [
                    {"template_id": "peer_valuation", "status": "production", "outputs": {"value_per_share": 400.51, "value_per_share_range": [281.74, 769.62]}},
                    {"template_id": "multi_stage_fade_fcff", "status": "production", "outputs": {"value_per_share": -50.0, "value_per_share_range": [-80.0, 10.0]}},
                    {"template_id": "consolidated_fcff_dcf", "status": "production", "outputs": {"value_per_share": 0.0, "value_per_share_range": [0.0, 0.0]}},
                ]
            },
        )
        rendered = render_analysis_html({"results": [result]})
        start = rendered.index('aria-label="Valuation by method')
        svg = rendered[rendered.rindex("<svg", 0, start) : rendered.index("</svg>", start) + 6]
        viewbox = re.search(r'viewBox="0 0 ([\d.]+) ([\d.]+)"', svg)
        self.assertIsNotNone(viewbox)
        width = float(viewbox.group(1))  # type: ignore[union-attr]
        self.assertNotIn('width="-', svg)
        for rect in re.finditer(r'<rect x="([\d.-]+)" y="[\d.]+" width="([\d.]+)"', svg):
            x_value, rect_width = float(rect.group(1)), float(rect.group(2))
            self.assertGreaterEqual(x_value, 0.0)
            self.assertLessEqual(x_value + rect_width, width + 0.01)
        for line in re.finditer(r'x1="([\d.-]+)"[^>]*x2="([\d.-]+)"', svg):
            for coord in (float(line.group(1)), float(line.group(2))):
                self.assertGreaterEqual(coord, 0.0)
                self.assertLessEqual(coord, width + 0.01)
        self.assertIn("769.62", rendered)
        self.assertIn("Stored output range", rendered)

    def test_currency_separation_upside_and_missing_reporting(self):
        cross = _minimal_result(
            market={"price": 100.0, "price_currency": "USD"},
            valuation={"base_upside_downside_pct": 20.0, "valuation_currency": "EUR"},
        )
        rendered = render_analysis_html({"results": [cross]})
        overview = _section_slice(rendered, "overview")
        self.assertIn("100.00 USD", overview)
        self.assertIn("120.00 EUR", overview)
        self.assertIn("Unavailable", overview)
        self.assertIn("differs from valuation currency", overview)
        self.assertNotIn("+20.0%", overview)
        missing_val_currency = _minimal_result(market={"price": 100.0, "price_currency": "USD"})
        missing_rendered = render_analysis_html({"results": [missing_val_currency]})
        self.assertIn("+20.0%", _section_slice(missing_rendered, "overview"))
        no_reporting = _minimal_result(
            identity={"name": "NoRep Co", "ticker": "ACME"},
            financial_data_quality={},
            research={"financial_position": {"facts": {"revenue": 1000.0}, "metrics": {}}},
        )
        financials = _section_slice(render_analysis_html({"results": [no_reporting]}), "financials")
        self.assertNotIn("USD", financials)

    def test_non_million_unit_scale_is_respected(self):
        result = _minimal_result(
            valuation={"base_upside_downside_pct": 20.0, "valuation_status": "published", "valuation_currency": "USD", "unit": "USD_k"},
            financial_data_quality={"reporting_currency": "USD", "metric_periods": {"revenue": "ttm"}},
            research={"financial_position": {"facts": {"revenue": 25970.0}, "metrics": {}}},
        )
        financials = _section_slice(render_analysis_html({"results": [result]}), "financials")
        self.assertIn("25,970 USDk", financials)
        self.assertIn("thousands", financials)
        self.assertNotIn("USDm", financials)

    def test_sensitivity_unavailable_modes_caption_and_print_hooks(self):
        grid = {
            "wacc_terminal_growth": {
                "row_parameter": "wacc",
                "column_parameter": "growth",
                "row_values": [0.08],
                "column_values": [0.03],
                "cells": [{"row_value": 0.08, "cells": [{"value": 130.0, "error": None}]}],
            }
        }
        no_price = _minimal_result(market={"price_currency": "USD"}, valuation_model={"sensitivities": grid})
        rendered = render_analysis_html({"results": [no_price]})
        self.assertIn('<option value="upside" disabled>', rendered)
        self.assertIn("Upside vs price (Unavailable)", rendered)
        self.assertIn('id="heatmap-0-caption"', rendered)
        self.assertIn("Showing: Value per share", rendered)
        self.assertIn("beforeprint", rendered)
        self.assertIn("afterprint", rendered)
        self.assertIn("[hidden]{display:block!important}", rendered)
        no_base = _minimal_result(base_value_per_share_published=None, valuation_model={"sensitivities": grid})
        rendered2 = render_analysis_html({"results": [no_base]})
        self.assertIn('<option value="change" disabled>', rendered2)

    def test_tab_accessibility_and_sort_direction_markup(self):
        result = _minimal_result(
            valuation_model={
                "scenarios": {
                    "base": {"value_per_share": 120.0, "scenario_label": "Base case"},
                    "bear": {"value_per_share": 100.0, "scenario_label": "Bear case"},
                }
            },
            peers={
                "baskets": {
                    "business_similarity": {
                        "members": ["XYZ"],
                        "count": 1,
                        "adequate": True,
                        "median": {"operating_margin": 0.2},
                        "peers": [{"ticker": "XYZ", "name": "Xyzzy Inc", "operating_margin": 0.25, "ev_ebitda": 15.0}],
                    }
                }
            },
        )
        rendered = render_analysis_html({"results": [result]})
        for expected in (
            'aria-pressed="true"',
            'aria-pressed="false"',
            'aria-controls="scenario-0"',
            'id="scenario-btn-0"',
            'aria-labelledby="scenario-btn-0"',
            'aria-controls="basket-0"',
            'id="basket-btn-0"',
            'aria-sort="none"',
            "firstByGroup",
            "beforeprint",
        ):
            self.assertIn(expected, rendered, expected)
        self.assertNotIn('role="tablist"', rendered)

    def test_safe_href_rejects_network_and_backslash_forms(self):
        for unsafe in ("//evil.com/x", "\\\\evil.com\\x", "/\\evil.com", "%5Cevil.com", "https:%5C%5Cevil.com", "javascript:alert(1)"):
            self.assertIsNone(_safe_href(unsafe), unsafe)
        for safe in ("https://example.com/a?x=1", "/abs/path.html", "./rel.html", "../up.html", "#anchor", "mailto:a@b.com", "file:///tmp/x.html"):
            self.assertEqual(safe, _safe_href(safe), safe)
        result = _minimal_result(evidence=[{"evidence_id": "EVX", "kind": "filing", "provider": "SEC", "source_url": "//evil.com/steal", "text": "evidence text"}])
        rendered = render_analysis_html({"results": [result]})
        self.assertNotIn("evil.com", rendered)

    def test_warnings_many_refusals_retain_freshness_and_overflow(self):
        reasons = [f"Refusal reason number {index} applies." for index in range(10)]
        result = _minimal_result(
            base_value_per_share_published=None,
            diagnostic_valuation={"base_value_per_share": 999.99},
            eligibility={"manual_review_required": True, "point_estimate_publishable": False, "restrictions": ["allocation_blocked_pending_review"]},
            point_estimate_refusal_reasons=reasons,
            redflag_coverage={"assessed_fraction": 0.5, "overall": "partially_assessed"},
            financial_data_quality={
                "financial_freshness": {
                    "status": "newer_earnings_release_not_fully_incorporated",
                    "anchor_may_understate_most_recent_period": True,
                    "anchor_period_end": "2026-08-28",
                    "note": "A newer release post-dates the anchor.",
                }
            },
            forecast={"adversarial_review": {"verdict": "challenged", "material_challenges": [{"assumption_metric": "revenue_growth", "severity": "high", "challenge": "Growth may fade."}]}},
        )
        rendered = render_analysis_html({"results": [result]})
        overview = _visible_html(rendered.split('id="thesis"', 1)[0])
        self.assertIn("Manual review required", overview)
        self.assertIn("newer earnings release is not fully incorporated", overview)
        self.assertIn("high-severity adversarial", overview)
        self.assertIn("50.0%", overview)
        self.assertIn("Allocation restriction", overview)
        self.assertIn("+6 further warnings", overview)

    def test_dashboard_conditional_from_claim_bridge_and_status(self):
        conditional_company = _minimal_result(
            ticker="COND",
            identity={"name": "Cond Co", "ticker": "COND"},
            valuation={"base_upside_downside_pct": 20.0, "valuation_status": "conditional_on_unresolved_claims"},
            claims={"bridge_conditional": True, "unresolved_claims": ["lease_claim"]},
        )
        rendered = render_analysis_html({"results": [conditional_company, _minimal_result()]})
        dashboard = _section_slice(rendered, "dashboard")
        self.assertIn("Conditional", dashboard)
        self.assertIn("Published", dashboard)

    def test_historical_chart_negative_gaps_and_same_year_periods(self):
        result = _minimal_result()
        result["research"] = {
            "management_guidance_and_accuracy": {
                "historical_indicators": {
                    "history": [
                        {"period_end": "2025-02-28", "metrics": {"revenue": 1000.0, "operating_income": -50.0}},
                        {"period_end": "2025-08-31", "metrics": {"revenue": 1100.0, "operating_income": None}},
                        {"period_end": "2026-02-28", "metrics": {"revenue": 1200.0, "operating_income": 100.0}},
                    ]
                }
            },
            "financial_position": {"facts": {}, "metrics": {}},
        }
        result["forecast"] = {"base_forecast": {"rows": [{"year": 1, "revenue": 1300.0, "ebit": 120.0}]}}
        rendered = render_analysis_html({"results": [result]})
        financials = _section_slice(rendered, "financials")
        self.assertIn("2025-02", financials)
        self.assertIn("2025-08", financials)
        self.assertIn("Historical data", financials)
        self.assertIn("-50", financials)
        self.assertNotIn(">2025<", financials)
        start = financials.index('aria-label="Historical and forecast')
        svg = financials[financials.rindex("<svg", 0, start) : financials.index("</svg>", start) + 6]
        viewbox = re.search(r'viewBox="0 0 ([\d.]+) ([\d.]+)"', svg)
        self.assertIsNotNone(viewbox)
        height = float(viewbox.group(2))  # type: ignore[union-attr]
        self.assertGreaterEqual(svg.count("<polyline"), 1)
        for rect in re.finditer(r'<rect x="[\d.]+" y="([\d.]+)"[^>]*height="([\d.]+)"', svg):
            self.assertGreaterEqual(float(rect.group(1)), 0.0)
            self.assertLessEqual(float(rect.group(1)) + float(rect.group(2)), height + 0.01)

    def test_compact_citation_badges_keep_full_id_in_title_and_register(self):
        result = _minimal_result(
            evidence=[
                {"evidence_id": "EV_LONG_0001", "kind": "filing", "provider": "SEC", "text": "first"},
                {"evidence_id": "EV_LONG_0002", "kind": "filing", "provider": "SEC", "text": "second"},
            ],
            research={"synthesis_claims": [{"statement": "Strong revenue.", "evidence_ids": ["EV_LONG_0001", "EV_LONG_0002"]}]},
        )
        rendered = render_analysis_html({"results": [result]})
        self.assertIn(">E1<", rendered)
        self.assertIn(">E2<", rendered)
        self.assertIn('title="EV_LONG_0001"', rendered)
        self.assertIn('href="#evidence-EV_LONG_0001"', rendered)
        self.assertIn('id="evidence-EV_LONG_0001"', rendered)
        self.assertNotIn(">EV_LONG_0001</a>", rendered)

    def test_explicit_null_published_base_is_withheld_not_raw_fallback(self):
        explicit_null = {
            "ticker": "NULL",
            "identity": {"name": "Null Co", "ticker": "NULL"},
            "market": {"price": 100.0, "price_currency": "USD"},
            "base_value_per_share_published": None,
            "valuation": {
                "base_value_per_share": 120.0,
                "base_upside_downside_pct": 20.0,
                "valuation_currency": "USD",
            },
            "valuation_model": {"valuation_range": {"low": 110.0, "base": 120.0, "high": 150.0}},
        }
        rendered = render_analysis_html({"results": [explicit_null]})
        self.assertIn("Withheld", rendered)
        self.assertNotIn("Published base case", rendered)
        for leaked in ("120.00", "110.00", "150.00", "+20.0%"):
            self.assertNotIn(leaked, rendered, leaked)
        # An absent published field may retain the legacy raw fallback.
        absent = dict(explicit_null)
        absent.pop("base_value_per_share_published")
        absent["valuation"] = {
            "base_value_per_share": 120.0,
            "base_upside_downside_pct": 20.0,
            "valuation_currency": "USD",
        }
        rendered_absent = render_analysis_html({"results": [absent]})
        self.assertIn("120.00", rendered_absent)
        self.assertIn("Published base case", rendered_absent)

    def test_refused_and_nonapplicable_methods_suppressed_alongside_production(self):
        result = _minimal_result(
            valuation_model={
                "methods": [
                    {
                        "template_id": "consolidated_fcff_dcf",
                        "status": "production",
                        "applicable": True,
                        "outputs": {"value_per_share": 120.0, "value_per_share_range": [110.0, 130.0], "terminal_value_share": 0.6},
                    },
                    {
                        "template_id": "peer_valuation",
                        "status": "refused",
                        "applicable": False,
                        "refusal": "insufficient credible peers",
                        "refusal_reasons": ["fewer_than_3_credible_peers"],
                        "outputs": {"value_per_share": 999.99, "value_per_share_range": [900.0, 1100.0], "terminal_value_share": 0.9},
                    },
                    {
                        "template_id": "multi_stage_fade_fcff",
                        "status": "not_applicable",
                        "applicable": False,
                        "outputs": {"value_per_share": 888.88, "value_per_share_range": [700.0, 800.0], "terminal_value_share": 0.8},
                    },
                ]
            }
        )
        rendered = render_analysis_html({"results": [result]})
        valuation = _section_slice(rendered, "valuation")
        self.assertIn("Consolidated FCFF DCF", valuation)
        for expected in ("120.00", "110.00", "130.00", "Refused", "Not applicable"):
            self.assertIn(expected, valuation, expected)
        for leaked in ("999.99", "900.00", "1,100.00", "888.88", "700.00", "800.00"):
            self.assertNotIn(leaked, rendered, leaked)
        self.assertNotIn("900.00", rendered)
        start = rendered.index('aria-label="Valuation by method')
        svg = rendered[rendered.rindex("<svg", 0, start) : rendered.index("</svg>", start) + 6]
        for leaked in ("999.99", "900.00", "1,100.00", "888.88", "700.00", "800.00"):
            self.assertNotIn(leaked, svg, leaked)

    def test_cross_currency_fx_rate_does_not_compute_or_mark_comparisons(self):
        result = _minimal_result(
            market={"price": 100.0, "price_currency": "USD"},
            valuation={
                "base_value_per_share": 120.0,
                "base_upside_downside_pct": 20.0,
                "valuation_status": "published",
                "valuation_currency": "EUR",
                "fx_rate": 1.5,
                "fx_conversion_rate": 1.5,
                "fx_verified": True,
            },
            valuation_model={
                "valuation_range": {"low": 110.0, "base": 120.0, "high": 130.0},
                "methods": [
                    {
                        "template_id": "consolidated_fcff_dcf",
                        "status": "production",
                        "outputs": {"value_per_share": 120.0, "value_per_share_range": [110.0, 130.0]},
                    }
                ],
                "sensitivities": {
                    "wacc_terminal_growth": {
                        "row_parameter": "wacc",
                        "column_parameter": "growth",
                        "row_values": [0.08],
                        "column_values": [0.03],
                        "cells": [{"row_value": 0.08, "cells": [{"value": 130.0, "error": None}]}],
                    }
                },
                "scenarios": {
                    "base": {"value_per_share": 120.0, "scenario_label": "Base case", "upside_downside_pct": 20.0},
                    "bear": {"value_per_share": 100.0, "scenario_label": "Bear case", "upside_downside_pct": 0.0},
                },
            },
        )
        rendered = render_analysis_html({"results": [result]})
        overview = _section_slice(rendered, "overview")
        self.assertIn("100.00 USD", overview)
        self.assertIn("120.00 EUR", overview)
        self.assertIn("differs from valuation currency", overview)
        self.assertNotIn("+20.0%", rendered)
        self.assertNotIn("+30.0%", rendered)
        self.assertNotIn("+0.0%", rendered)
        for label in ("Valuation range versus market price", "Valuation by method versus market price"):
            start = rendered.index(f'aria-label="{label}')
            svg = rendered[rendered.rindex("<svg", 0, start) : rendered.index("</svg>", start) + 6]
            self.assertNotIn('stroke="#b42318"', svg, label)
            self.assertNotIn("Price 100.00", svg, label)
        sensitivity = _section_slice(rendered, "sensitivity")
        self.assertIn('<option value="upside" disabled>', sensitivity)
        self.assertIn('data-upside=""', sensitivity)
        self.assertEqual([], [v for v in re.findall(r'data-upside="([^"]*)"', sensitivity) if v])
        self.assertIn("Unavailable", sensitivity)

    def test_same_and_missing_currency_comparison_behavior(self):
        grid = {
            "wacc_terminal_growth": {
                "row_parameter": "wacc",
                "column_parameter": "growth",
                "row_values": [0.08],
                "column_values": [0.03],
                "cells": [{"row_value": 0.08, "cells": [{"value": 130.0, "error": None}]}],
            }
        }
        same = _minimal_result(
            market={"price": 100.0, "price_currency": "USD"},
            valuation={"base_upside_downside_pct": 20.0, "valuation_status": "published", "valuation_currency": "USD"},
            valuation_model={
                "valuation_range": {"low": 110.0, "base": 120.0, "high": 130.0},
                "methods": [{"template_id": "consolidated_fcff_dcf", "status": "production", "outputs": {"value_per_share": 120.0}}],
                "sensitivities": grid,
            },
        )
        rendered_same = render_analysis_html({"results": [same]})
        self.assertIn("+20.0%", _section_slice(rendered_same, "overview"))
        self.assertIn("<option value=\"upside\">Upside vs price</option>", rendered_same)
        self.assertIn('data-upside="+30.0%"', rendered_same)
        for label in ("Valuation range versus market price", "Valuation by method versus market price"):
            start = rendered_same.index(f'aria-label="{label}')
            svg = rendered_same[rendered_same.rindex("<svg", 0, start) : rendered_same.index("</svg>", start) + 6]
            self.assertIn('stroke="#b42318"', svg, label)
        # Missing valuation currency retains legacy behavior (no known mismatch).
        missing_val_currency = _minimal_result(
            market={"price": 100.0, "price_currency": "USD"},
            valuation={"base_upside_downside_pct": 20.0, "valuation_status": "published"},
        )
        missing_rendered = render_analysis_html({"results": [missing_val_currency]})
        missing_overview = _section_slice(missing_rendered, "overview")
        self.assertIn("+20.0%", missing_overview)
        self.assertNotIn("differs from valuation currency", missing_overview)
        # Missing price currency also cannot be identified as a currency mismatch.
        missing_price_currency = _minimal_result(
            market={"price": 100.0},
            valuation={"base_upside_downside_pct": 20.0, "valuation_status": "published", "valuation_currency": "USD"},
        )
        missing_price_rendered = render_analysis_html({"results": [missing_price_currency]})
        missing_price_overview = _section_slice(missing_price_rendered, "overview")
        self.assertIn("+20.0%", missing_price_overview)
        self.assertNotIn("differs from valuation currency", missing_price_overview)

    def test_scenario_endpoint_requires_all_metrics_to_reconcile(self):
        rows = [{"year": year, "revenue": 1000.0 * year, "ebit": 100.0 * year, "revenue_growth": 0.09, "ebit_margin": 0.3} for year in range(1, 7)]
        rows[-1] = {"year": 6, "revenue": 40634.39, "ebit": 14912.82, "revenue_growth": 0.065, "ebit_margin": 0.367}
        result = _minimal_result(
            forecast={"base_forecast": {"rows": rows}},
            valuation_model={
                "scenarios": {
                    "bear": {
                        "value_per_share": 90.0,
                        "scenario_label": "Bear case",
                        "financial_estimates": {
                            "revenue": {"year1": 28047.6, "year5": 40634.39},
                            "ebit": {"year1": 9536.18, "year5": 14000.0},
                        },
                    }
                }
            },
        )
        sensitivity = _section_slice(render_analysis_html({"results": [result]}), "sensitivity")
        self.assertIn("Final endpoint (period unspecified in stored estimates)", sensitivity)
        self.assertNotIn("(Year 1 / Year 6)", sensitivity)

    def test_print_opens_and_restores_details_state(self):
        rendered = render_analysis_html({"results": [_minimal_result()]})
        for expected in (
            "printState={panels:[],selects:[],details:[]}",
            'querySelectorAll("details")',
            "details.open=true",
            "saved.el.open=saved.open",
        ):
            self.assertIn(expected, rendered, expected)


class ResearchHtmlDependencyTests(unittest.TestCase):
    def _result_with_dependencies(self, *, with_graph=True):
        result = _minimal_result(
            valuation_model={"valuation_range": {"low": 110.0, "base": 120.0, "high": 150.0}},
            research={
                "financial_position": {
                    "facts": {"revenue": 2000.0, "operating_income": 360.0},
                    "metrics": {"operating_margin": 0.18},
                }
            },
        )
        rows = [
            {
                "edge_id": "e1",
                "financial_line": "revenue",
                "cause_id": "subscriber_growth",
                "effect_id": "revenue",
                "estimation_method": "two_factor",
                "quantified": True,
                "direction": "positive",
                "direction_status": "positive",
                "mechanism": "More <subscribers> & ARPU lift revenue.",
                "sensitivity": {"base": 1.5, "low": 1.0, "high": 2.0, "unit": "USD_m"},
                "lifecycle": {"compiled_active": True, "affects_valuation": True},
            },
            {
                "edge_id": "e2",
                "financial_line": "capex",
                "cause_id": "eu_tariff",
                "effect_id": "capex",
                "estimation_method": "qualitative",
                "quantified": False,
                "direction": "negative",
                "direction_status": "negative",
                "mechanism": "Tariffs raise device costs.",
                "blocked_reason": "schedule_zero",
                "inactive_reasons": ["jurisdiction unknown"],
                "lifecycle": {"compiled_active": False, "material_inactive": True},
            },
        ]
        dependencies = {
            "coverage": {
                "discovered_edges": 2,
                "quantitative_edges": 1,
                "qualitative_edges": 1,
                "compiled_active_dependencies": 1,
                "material_inactive_dependencies": 1,
            },
            "dependencies": rows,
        }
        if with_graph:
            dependencies["graph"] = {
                "nodes": [
                    {"node_id": "subscriber_growth", "name": "Subscriber growth"},
                    {"node_id": "revenue", "name": "Revenue"},
                    {"node_id": "eu_tariff", "name": "EU tariff"},
                    {"node_id": "capex", "name": "Capex"},
                ],
                "edges": [
                    {
                        "edge_id": "e1",
                        "cause_id": "subscriber_growth",
                        "effect_id": "revenue",
                        "financial_line": "revenue",
                        "direction": 1,
                        "direction_status": "positive",
                        "estimation_method": "two_factor",
                        "mechanism": "More <subscribers> & ARPU lift revenue.",
                        "sensitivity": {"base": 1.5, "low": 1.0, "high": 2.0, "unit": "USD_m"},
                    },
                    {
                        "edge_id": "e2",
                        "cause_id": "eu_tariff",
                        "effect_id": "capex",
                        "financial_line": "capex",
                        "direction": -1,
                        "direction_status": "negative",
                        "estimation_method": "qualitative",
                        "mechanism": "Tariffs raise device costs.",
                    },
                ],
            }
        result["dependencies"] = dependencies
        result["isolated_factor_valuations"] = {
            "oil_price": {"status": "evaluated", "intrinsic_value_per_share": {"value_change": -5.0}}
        }
        return result

    def test_economic_dependencies_section_with_svg_and_table(self):
        for with_graph in (True, False):
            with self.subTest(with_graph=with_graph):
                rendered = render_analysis_html({"results": [self._result_with_dependencies(with_graph=with_graph)]})
                self.assertIn('id="dependencies"', rendered)
                self.assertIn(">Economic dependencies<", rendered)
                # Positioned after financials and before valuation.
                financials_at = rendered.find('id="financials"')
                dependencies_at = rendered.find('id="dependencies"')
                valuation_at = rendered.find('id="valuation"')
                if financials_at != -1 and valuation_at != -1:
                    self.assertLess(financials_at, dependencies_at)
                    self.assertLess(dependencies_at, valuation_at)
                section = _section_slice(rendered, "dependencies")
                self.assertIn('class="chart dependency-diagram"', section)
                self.assertIn("<svg", section)
                self.assertIn("<figcaption>", section)
                self.assertIn("Subscriber growth", section)
                self.assertIn("&lt;subscribers&gt;", section)
                self.assertNotIn("<subscribers>", section)
                self.assertIn("Tariffs raise device costs", section)
                self.assertIn("Financial line", section)
                self.assertIn("Driver / factor", section)
                self.assertIn("jurisdiction unknown", section)

    def test_dependencies_section_absent_without_dependency_content(self):
        rendered = render_analysis_html({"results": [_minimal_result()]})
        self.assertNotIn('id="dependencies"', rendered)
        self.assertIn("<!DOCTYPE html>", rendered)


class ResearchHtmlRobustnessTests(unittest.TestCase):
    def test_minimal_empty_result_renders_gracefully(self):
        rendered = render_analysis_html({"results": [{}]})
        self.assertIn("Unavailable", rendered)
        self.assertNotIn("None", rendered)
        self.assertNotIn("Run errors: None", rendered)

    def test_missing_price_and_base_show_unavailable_not_zero(self):
        result = {"ticker": "MISS", "identity": {"name": "Missing Co", "ticker": "MISS"}}
        rendered = render_analysis_html({"results": [result]})
        self.assertIn("Unavailable", rendered)
        self.assertNotIn(">0.00<", rendered)

    def test_refused_valuation_is_graceful(self):
        result = {
            "ticker": "REF",
            "identity": {"name": "Refused Co", "ticker": "REF"},
            "market": {"price": 10.0, "price_currency": "USD"},
            "valuation_model": {"methods": [{"template_id": "consolidated_fcff_dcf", "status": "refused", "refusal": "insufficient data", "outputs": {}}]},
        }
        rendered = render_analysis_html({"results": [result]})
        self.assertIn("insufficient data", rendered)
        self.assertIn("Refused", rendered)

    def test_withheld_diagnostic_value_not_displayed_as_headline(self):
        result = _minimal_result(
            base_value_per_share_published=None,
            diagnostic_valuation={"base_value_per_share": 999.99},
            eligibility={"point_estimate_publishable": False, "manual_review_required": True},
            point_estimate_refusal_reasons=["unbounded claims"],
        )
        rendered = render_analysis_html({"results": [result]})
        self.assertIn("Withheld", rendered)
        self.assertNotIn("999.99", rendered)
        # Publication-flag variant with a leaked published value is also withheld.
        result2 = _minimal_result(
            base_value_per_share_published=888.88,
            publication={"authoritative_valuation_fields_withheld": True},
        )
        rendered2 = render_analysis_html({"results": [result2]})
        self.assertIn("Withheld", rendered2)
        self.assertNotIn("888.88", rendered2)

    def test_zero_results_status_page_and_error_override(self):
        rendered = render_analysis_html({"results": [], "errors": [{"ticker": "ZZZ", "message": "from-report"}]})
        self.assertIn("No analysis results", rendered)
        self.assertIn("from-report", rendered)
        overridden = render_analysis_html(
            {"results": [], "errors": [{"message": "from-report"}]},
            errors=[{"message": "from-argument"}],
        )
        self.assertIn("from-argument", overridden)
        self.assertNotIn("from-report", overridden)
        clean = render_analysis_html({"results": []})
        self.assertIn("No analysis results", clean)
        self.assertNotIn("Run errors: None", clean)

    def test_multi_company_dashboard_and_anchors(self):
        def company(ticker, price, base):
            return {
                "ticker": ticker,
                "identity": {"name": f"{ticker} Corp", "ticker": ticker},
                "market": {"price": price, "price_currency": "USD"},
                "base_value_per_share_published": base,
                "confidence": {"overall_score_0_100": 70.0, "confidence_label": "high"},
            }

        rendered = render_analysis_html({"results": [company("AAA", 10.0, 12.0), company("BBB", 20.0, 18.0)]})
        self.assertIn('id="dashboard"', rendered)
        self.assertIn('href="#company-aaa"', rendered)
        self.assertIn('id="company-aaa"', rendered)
        self.assertIn('id="company-bbb"', rendered)
        self.assertIn('id="aaa-overview"', rendered)
        self.assertIn("AAA Corp", rendered)
        self.assertIn("BBB Corp", rendered)


class ResearchHtmlSafetyTests(unittest.TestCase):
    def test_xss_escaping_and_unsafe_urls(self):
        result = _minimal_result(
            identity={"name": "Acme <script>alert(1)</script>", "ticker": "ACME"},
            evidence=[
                {
                    "evidence_id": "EV1",
                    "kind": "filing",
                    "provider": "SEC",
                    "source_url": "javascript:alert(1)",
                    "text": "<b>bold</b> [link](javascript:alert(1))",
                }
            ],
            research={"synthesis_claims": [{"statement": "Growth <i>strong</i> & durable", "evidence_ids": ["EV1"]}]},
        )
        rendered = render_analysis_html({"results": [result]})
        self.assertNotIn("<script>alert(1)</script>", rendered)
        self.assertIn("&lt;script&gt;", rendered)
        self.assertNotIn('href="javascript:', rendered)
        self.assertNotIn("javascript:", rendered)
        self.assertIn("&lt;b&gt;bold&lt;/b&gt;", rendered)

    def test_safe_urls_are_linked(self):
        result = _minimal_result(evidence=[{"evidence_id": "EV9", "kind": "filing", "provider": "SEC", "source_url": "https://www.sec.gov/a.htm?x=1&y=2", "text": "safe source"}])
        rendered = render_analysis_html({"results": [result]})
        self.assertIn('href="https://www.sec.gov/a.htm?x=1&amp;y=2"', rendered)

    def test_no_external_assets(self):
        rendered = render_analysis_html({"results": [_minimal_result()]})
        self.assertNotIn("<script src", rendered)
        self.assertNotIn("<link", rendered)
        self.assertNotIn("url(http", rendered)
        self.assertNotIn("cdn.", rendered.lower())
        # Inline interactivity is present instead.
        self.assertIn("<style>", rendered)
        self.assertIn("<script>", rendered)

    def test_no_raw_json_embedded(self):
        rendered = render_analysis_html({"results": [_minimal_result()]})
        self.assertNotIn("application/json", rendered)
        self.assertNotIn("&quot;results&quot;", rendered)


@unittest.skipUnless(_ADBE_PATH.exists(), "frozen ADBE report not available")
class ResearchHtmlAdbeTests(unittest.TestCase):
    def test_real_adbe_regeneration(self):
        report = json.loads(_ADBE_PATH.read_text(encoding="utf-8"))
        rendered = render_analysis_html(report)
        # Headline
        self.assertIn("209.69", rendered)
        self.assertIn("309.61", rendered)
        self.assertIn("+47.7%", rendered)
        # Material warnings
        self.assertIn("Manual review", rendered)
        self.assertIn("Conditional", rendered)
        self.assertIn("30.8%", rendered)
        self.assertIn("freshness", rendered.lower())
        # Valuation methods + WACC + reverse DCF
        self.assertIn("311.36", rendered)
        self.assertIn("400.51", rendered)
        self.assertIn("9.7%", rendered)
        self.assertIn("13.02%", rendered)
        self.assertIn("No solution", rendered)
        # Sensitivity + peers
        self.assertIn("346.31", rendered)
        self.assertIn("SHOP", rendered)
        self.assertIn("Block, Inc.", rendered)
        # Default overview must stay free of raw dicts / provider quota noise.
        overview = rendered.split('id="thesis"', 1)[0]
        self.assertNotIn("quota", overview.lower())
        self.assertNotIn("None", overview)
        self.assertNotIn("Run errors: None", rendered)
        # Investor readability: prioritized freshness warning visible in overview.
        visible_overview = _visible_html(overview)
        self.assertIn("newer earnings release is not fully incorporated", visible_overview)
        self.assertIn("Lease claim", visible_overview)
        self.assertIn("Minority interest", visible_overview)
        for raw in ("redflag_coverage_insufficient", "conditional_claim_bridge", "adversarial_high_challenges", "conditional_on_unresolved_claims", "partially_assessed", "further warnings"):
            self.assertNotIn(raw, visible_overview, raw)
        # Financial snapshot: percentages are not currency amounts; periods present.
        financials = _visible_html(_section_slice(rendered, "financials"))
        self.assertIn("35.7%", financials)
        self.assertNotIn("0.357 USD", financials)
        self.assertIn("USDm", financials)
        self.assertIn("TTM", financials)
        self.assertIn("OCF margin", financials)
        self.assertNotIn("0.0069", financials)
        self.assertNotIn("0.2105", financials)
        self.assertIn("Mixed periods", financials)
        # Reverse DCF internal-vs-market comparison.
        expectations = _visible_html(_section_slice(rendered, "expectations"))
        for expected in ("9.0%", "0.9%", "-8.13 pp", "35.5%", "23.5%", "-12.00 pp", "9.74%", "13.02%", "3.0%", "No solution within tested bounds"):
            self.assertIn(expected, expectations, expected)
        # Humanized labels; no raw identifiers in visible analytical sections.
        visible = _visible_html(rendered)
        for expected in ("Consolidated FCFF DCF", "WACC +1 pp", "270.26", "281.74", "769.62", "EV / EBITDA", "Business similarity"):
            self.assertIn(expected, visible, expected)
        for raw in ("consolidated_fcff_dcf", "wacc_plus_1pp", "growth_shift", "wacc_terminal_growth", "business_similarity", "281.7446", "270.2648"):
            self.assertNotIn(raw, rendered, raw)
        snake_tokens = re.findall(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)+", visible)
        self.assertEqual([], snake_tokens)


if __name__ == "__main__":
    unittest.main()
