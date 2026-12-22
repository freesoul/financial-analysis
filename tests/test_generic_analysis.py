# pylint: disable=duplicate-code,unsupported-assignment-operation,unsubscriptable-object
"""Tests for the unified generic research integration, financial extraction, economic validation and reporting."""

from __future__ import annotations

import unittest
from datetime import UTC, datetime
from pathlib import Path

from invest.analysis.economic_validation import validate_economic_forecast
from invest.analysis.financials import _extract_cover_share_info, _sec_interim_ttm
from invest.analysis.orchestrator import _compute_claim_bounds
from invest.analysis.reporting import render_company_report, render_comparison_table, shared_factor_reuse_summary
from invest.analysis.stability import _dispersion

ROOT = Path(__file__).resolve().parents[1]


class _FakeSec:
    """Minimal SEC client stub returning a filing document."""

    def __init__(self, text: str):
        self.text = text

    def fetch_filing_document(self, *_args, **_kwargs):
        """Return encoded document and a response timestamp stub."""
        return self.text.encode("utf-8"), type("Response", (), {"retrieved_at": "2026-12-22T00:00:00Z"})()


class FilingCoverAndInterimTests(unittest.TestCase):
    """Tests for SEC cover share/ADS extraction and interim/TTM bridge."""

    def test_cover_share_table_and_ads_ratio_extraction(self):
        text = (
            "<html><body>As of October 29, 2026, the registrant's shares of common stock outstanding were as follows. "
            "Class Shares outstanding Class A common stock 1,724,473,215 Class B-1 common stock 2,180,148 "
            "Class B-2 common stock 486,669 Class B-3 common stock 60,589,871 Class C common stock 9,080,220 "
            "Each ADS represents one ordinary share.</body></html>"
        )
        result = _extract_cover_share_info(_FakeSec(text), "1403161", {"accession": "acc", "primary_document": "doc.htm", "form": "10-K"})
        self.assertAlmostEqual(result["shares_m"], 1796.81, places=2)
        self.assertEqual(result["ads_ratio"], 1.0)
        self.assertIn("cover", result["shares_source"])

    def test_sec_interim_ttm_annual_plus_ytd_bridge(self):
        def rec(value, start, end, filed, form="10-Q", accn="a"):
            return {"val": value, "start": start, "end": end, "filed": filed, "form": form, "unit": "USD", "accn": accn}

        facts = {
            "facts": {
                "us-gaap": {
                    "RevenueFromContractWithCustomerExcludingAssessedTax": {
                        "units": {
                            "USD": [
                                rec(100e9, "2025-01-01", "2025-12-31", "2026-02-01", form="10-K"),
                                rec(80e9, "2026-01-01", "2026-09-30", "2026-10-30", accn="cur"),
                                rec(70e9, "2025-01-01", "2025-09-30", "2025-10-30", accn="prior"),
                            ]
                        }
                    },
                    "OperatingIncomeLoss": {
                        "units": {
                            "USD": [
                                rec(20e9, "2025-01-01", "2025-12-31", "2026-02-01", form="10-K"),
                                rec(18e9, "2026-01-01", "2026-09-30", "2026-10-30", accn="cur"),
                                rec(14e9, "2025-01-01", "2025-09-30", "2025-10-30", accn="prior"),
                            ]
                        }
                    },
                }
            }
        }
        actuals = {"revenue": 100_000.0, "operating_income": 20_000.0, "net_income": 15_000.0}
        interim = _sec_interim_ttm(facts, actuals, "2025-12-31", datetime(2026, 12, 22, tzinfo=UTC), "USD")
        self.assertTrue(interim["available"])
        self.assertAlmostEqual(interim["ttm"]["revenue_m"], 110_000.0, places=1)
        self.assertAlmostEqual(interim["ttm"]["operating_income_m"], 24_000.0, places=1)
        self.assertTrue(interim["ttm_supersedes_annual"])


class EconomicValidationTests(unittest.TestCase):
    """Tests for economic challenge and mechanism-justification behavior."""

    def _payload(self, *, with_mechanism: bool):
        history = [
            {"period_end": "2022-12-31", "metrics": {"revenue": 800.0, "operating_income": 160.0, "capex": 40.0, "depreciation_amortization": 32.0}},
            {"period_end": "2023-12-31", "metrics": {"revenue": 900.0, "operating_income": 180.0, "capex": 45.0, "depreciation_amortization": 36.0}},
            {"period_end": "2024-12-31", "metrics": {"revenue": 1000.0, "operating_income": 200.0, "capex": 50.0, "depreciation_amortization": 40.0}},
        ]
        profile = {
            "actuals": {
                "revenue": 1000.0,
                "operating_income": 200.0,
                "cash_tax_rate": 0.21,
                "depreciation_amortization": 40.0,
                "capex": 50.0,
                "stockholders_equity": 500.0,
                "total_debt": 100.0,
                "cash_and_equivalents": 50.0,
            }
        }
        mechanism = "Capacity expansion and disclosed backlog support share gains with pricing offsetting input inflation." if with_mechanism else ""
        assumptions = [
            {
                "assumption_id": "g",
                "metric": "revenue_growth",
                "values": [0.45] * 5,
                "provenance": "independent_forecast",
                "rationale": "Strong demand outlook based on backlog and capacity additions described in management commentary.",
                "mechanism": mechanism,
                "evidence_ids": ["E1"],
            },
            {
                "assumption_id": "m",
                "metric": "ebit_margin",
                "values": [0.45] * 5,
                "provenance": "independent_forecast",
                "rationale": "Margin expansion from operating leverage and product mix shift toward higher-value offerings.",
                "mechanism": mechanism,
                "evidence_ids": ["E1"],
            },
            {"assumption_id": "t", "metric": "cash_tax_rate", "values": [0.21] * 5, "provenance": "derived_calculation", "rationale": "tax", "mechanism": "tax", "evidence_ids": []},
            {"assumption_id": "d", "metric": "dep_amort_pct_revenue", "values": [0.04] * 5, "provenance": "derived_calculation", "rationale": "da", "mechanism": "da", "evidence_ids": []},
            {"assumption_id": "c", "metric": "capex_pct_revenue", "values": [0.05] * 5, "provenance": "derived_calculation", "rationale": "capex", "mechanism": "capex", "evidence_ids": []},
            {"assumption_id": "n", "metric": "nwc_pct_incremental_revenue", "values": [0.02] * 5, "provenance": "independent_forecast", "rationale": "nwc", "mechanism": "nwc", "evidence_ids": []},
        ]
        evidence = [{"evidence_id": "E1", "kind": "filing_excerpt", "text": "Backlog grew and capacity utilization remained high; management discussed pricing and market share."}]
        return profile, history, assumptions, evidence

    def test_unexplained_material_departure_is_replaced_by_historical_anchor(self):
        profile, history, assumptions, evidence = self._payload(with_mechanism=False)
        result = validate_economic_forecast(
            profile=profile, assumptions=assumptions, ai_validation={}, history=history, peers={"peer_metrics": {}}, evidence=evidence, conditions={}, dependencies={}, horizon=5
        )
        revisions = {row["metric"]: row for row in result["revisions"]}
        self.assertIn("revenue_growth", revisions)
        self.assertIn("ebit_margin", revisions)
        self.assertEqual(revisions["revenue_growth"]["action"], "replaced_with_historical_anchor")
        accepted = {row["metric"]: row for row in result["accepted_assumptions"]}
        self.assertAlmostEqual(accepted["revenue_growth"]["values"][0], 0.118, places=2)  # ~11.8% historical CAGR
        self.assertAlmostEqual(accepted["ebit_margin"]["values"][0], 0.20, places=2)

    def test_mechanism_supported_material_departure_is_retained_and_flagged(self):
        profile, history, assumptions, evidence = self._payload(with_mechanism=True)
        result = validate_economic_forecast(
            profile=profile, assumptions=assumptions, ai_validation={}, history=history, peers={"peer_metrics": {}}, evidence=evidence, conditions={}, dependencies={}, horizon=5
        )
        self.assertEqual(result["revisions"], [])
        accepted = {row["metric"]: row for row in result["accepted_assumptions"]}
        self.assertEqual(accepted["revenue_growth"]["economic_validation_flag"], "justified_with_mechanism")
        self.assertEqual(accepted["ebit_margin"]["economic_validation_flag"], "justified_with_mechanism")
        self.assertGreaterEqual(len(result["material_departures"]), 2)


class ClaimBoundsAndReportingTests(unittest.TestCase):
    """Tests for bounded claim ranges and complete report rendering."""

    def test_claim_bounds_use_peer_evidence_or_refuse_when_unbounded(self):
        profile = {"claims": {"unresolved_claims": ["preferred_stock", "lease_claim"]}, "actuals": {"revenue": 1000.0}, "shares": 100.0, "reporting_to_valuation_rate": 1.0}
        peers = {
            "peer_metrics": {"P1": {"included": True, "revenue_m": 1000.0, "preferred_m": 10.0, "leases_m": 20.0}, "P2": {"included": True, "revenue_m": 2000.0, "preferred_m": 40.0, "leases_m": 60.0}}
        }
        valuation = {"base_equity_value": 10000.0, "base_value_per_share": 100.0}
        result = _compute_claim_bounds(profile, peers, {}, valuation)
        self.assertFalse(result["point_estimate_refused"])
        # preferred max 2% * 1000 * 1.25 = 25; leases max 3% * 1000 * 1.25 = 37.5
        self.assertAlmostEqual(result["total_claim_bound"], 62.5, places=4)
        self.assertAlmostEqual(result["low_value_per_share"], 99.375, places=3)
        unbounded = _compute_claim_bounds(profile, {"peer_metrics": {}}, {}, valuation)
        self.assertTrue(unbounded["point_estimate_refused"])
        self.assertIn("unbounded_claim:preferred_stock", unbounded["refusal_reasons"])

    def test_company_report_and_comparison_render_without_error(self):
        result = {
            "ticker": "TEST",
            "identity": {"name": "Test Co"},
            "as_of": "2026-12-22T00:00:00Z",
            "research_depth": "standard",
            "horizon_years": 5,
            "market": {"price": 100.0, "price_currency": "USD", "sector": "Technology", "industry": "Software"},
            "profile": {"valuation_currency": "USD"},
            "point_in_time": {"requested_as_of": "2026-12-22T00:00:00Z", "market_retrieved_at": "2026-12-22T00:00:00Z", "status": "quotes_within_requested_cutoff"},
            "valuation": {"base_value_per_share": 90.0, "base_upside_downside_pct": -10.0, "methods": [], "market_implied": {}, "reverse_dcf": {}},
            "base_value_per_share_published": 90.0,
            "valuation_model": {
                "valuation_range": {"low": 80.0, "base": 90.0, "high": 100.0, "basis": "scenario/method range"},
                "scenarios": {},
                "driver_contributions": {},
                "sensitivities": {},
                "terminal_value_dependence": {},
            },
            "confidence": {
                "confidence_label": "low",
                "overall_score_0_100": 40.0,
                "category_assessment": {},
                "dominant_uncertainty_inputs": [],
                "investment_attractiveness_note": "separate",
                "uncertainty_interval_note": "range",
            },
            "forecast": {
                "assumptions": [{"metric": "revenue_growth", "values": [0.1] * 5}],
                "assumptions_fixture": {"terminal_growth": 0.03, "terminal_roi": 0.12, "terminal_margin": 0.2},
                "economic_validation": {},
                "adversarial_review": {},
            },
            "research": {
                "business_model": {"classification": "software", "tags": [], "claims": []},
                "financial_position": {"facts": {"revenue": 1000.0, "operating_income": 200.0}, "metrics": {"operating_margin": 0.2}},
                "management_and_governance": {},
                "management_guidance_and_accuracy": {},
                "red_flags": [],
                "geopolitical_and_regulatory_exposure": {},
                "sector_and_cycle": {},
                "ai_roles": {"status": {"status": "ok"}, "outputs": {}},
            },
            "dependencies": {"coverage": {"accepted_edges": 0, "quantitative_edges": 0, "research_rounds": []}, "dependencies": [], "qualitative_dependencies": []},
            "dependency_summary": {"accepted_edges": 0, "quantitative_edges": 0, "qualitative_edges": 0, "research_rounds": 0, "stopping_reasons": []},
            "peers": {"discovery_method": "SEC SIC", "baskets": {}, "peer_metrics": {}},
            "claims": {"bridge_conditional": False},
            "claim_bounds": {"unresolved_items": [], "claim_bounds": [], "asset_bounds": [], "unbounded_items": []},
            "financial_data_quality": {
                "annual_report_date": "2025-12-31",
                "anchor_basis": "latest_annual_sec",
                "reporting_currency": "USD",
                "annual_reconciliation": {},
                "interim_reconciliation": {},
                "subsequent_filings": [],
                "alternative_sources": {},
                "annual_filing": {},
                "listing_security": {},
            },
            "fx_translation": {},
            "ads_ratio_estimate": {},
            "cost_of_capital": {"wacc": 0.09, "cost_of_equity": 0.10, "selected_beta": 1.0},
            "external_analyst_comparison": {"comparison": {"difference": {}}, "raw": {}},
            "frozen_valuation": {"fingerprint": "abc"},
            "freeze_order": {"internal_frozen_at": "2026-12-22T00:00:00Z"},
            "evidence_summary": {"total_records": 1, "by_kind": {"filing_excerpt": 1}, "unique_source_urls": 1, "unique_domains_or_sources": ["SEC"], "source_urls": ["https://sec.gov"]},
            "interventions": [],
            "limitations": [],
            "cache": {"warm_or_cold": "cold_empty", "pre_existing_files": [], "created_files": 1, "http_metrics_totals": {}, "cache": {}},
            "ai_usage": {},
            "dependencies_coverage": {},
        }
        text = render_company_report(result)
        for section in (
            "Executive investment thesis",
            "Strongest counter-thesis",
            "Current financial position",
            "Peer comparisons",
            "Economic dependency analysis",
            "Independent valuation ranges",
            "Market-implied expectations",
            "External analyst comparison",
            "Confidence, uncertainty",
            "Conditions that would invalidate",
        ):
            self.assertIn(section, text)
        table = render_comparison_table([result])
        self.assertIn("TEST", table)
        self.assertIn("90.00", table)


class StabilityAndReuseTests(unittest.TestCase):
    """Tests for dispersion statistics and explicit cross-company shared-factor reuse verification."""

    def test_dispersion_statistics(self):
        result = _dispersion([10.0, 12.0, 14.0])
        self.assertAlmostEqual(result["mean"], 12.0)
        self.assertAlmostEqual(result["range"], 4.0)
        self.assertAlmostEqual(result["std"], 1.632993, places=5)
        self.assertAlmostEqual(result["relative_range_to_mean"], 4.0 / 12.0)

    def test_shared_factor_reuse_summary_flags_common_factors(self):
        results = [
            {
                "ticker": "AAA",
                "dependencies": {
                    "coverage": {"factor_reuse_ids": ["f1", "f2"], "quantitative_factor_reuse_ids": ["f1"]},
                    "shared_factor_keys": [{"factor_id": "f1"}, {"factor_id": "f2"}],
                    "scenario_results": {"baseline": {"factor_paths": [{"factor_id": "f1"}]}},
                },
            },
            {
                "ticker": "BBB",
                "dependencies": {
                    "coverage": {"factor_reuse_ids": ["f1"], "quantitative_factor_reuse_ids": ["f1"]},
                    "shared_factor_keys": [{"factor_id": "f1"}, {"factor_id": "f2"}],
                    "scenario_results": {"baseline": {"factor_paths": [{"factor_id": "f1"}]}},
                },
            },
        ]
        summary = shared_factor_reuse_summary(results)
        self.assertEqual(summary["companies_analyzed"], ["AAA", "BBB"])
        self.assertEqual(summary["common_shared_registry_factor_count"], 2)
        self.assertEqual(summary["common_scenario_factor_ids"], ["f1"])
        self.assertEqual(summary["quantitative_edges_reused_across_multiple_companies"], {"f1": ["AAA", "BBB"]})


class GenericAnalysisSourceTests(unittest.TestCase):
    """Tests guaranteeing production analysis modules are ticker-agnostic."""

    def test_production_pipeline_modules_have_no_ticker_specific_business_logic(self):
        for path in sorted((ROOT / "src" / "invest" / "analysis").glob("*.py")):
            source = path.read_text(encoding="utf-8").lower()
            for ticker in ("nvda", "nflx", "asml", "nvo", "adbe", "ko", "ferrari", "microsoft", "tsmc", "jpmorgan", "vici", "caterpillar", "xom", "delta"):
                self.assertNotIn(f'"{ticker}"', source, f"{path.name} contains ticker literal {ticker}")
                self.assertNotIn(f"'{ticker}'", source, f"{path.name} contains ticker literal {ticker}")


if __name__ == "__main__":
    unittest.main()
