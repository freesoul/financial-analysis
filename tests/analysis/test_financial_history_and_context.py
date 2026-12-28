"""Tests for improved SEC annual history selection and supplemental context facts."""

from __future__ import annotations

import copy
import unittest
from datetime import UTC, date, datetime

from invest.analysis.economic_validation import _peer_medians, validate_economic_forecast
from invest.analysis.reliability import _confidence_and_uncertainty
from invest.redflags.context_builder import build_payload_from_analysis
from invest.redflags.service import run_red_flags
from invest.valuation.data import (
    build_actuals_from_metrics,
    classify_metric_completeness,
    extract_annual_history,
    select_context_metrics,
    select_valuation_metrics,
)

try:
    from tests.redflags import _builder_fixtures as fixtures
except ImportError:  # pragma: no cover
    import _builder_fixtures as fixtures  # type: ignore[no-redef]


def _flow(year: int, value: float, *, filed: str | None = None, form: str = "10-K") -> dict:
    return {
        "start": f"{year}-01-01",
        "end": f"{year}-12-31",
        "val": value * 1_000_000,
        "fy": year,
        "fp": "FY",
        "form": form,
        "filed": filed or f"{year + 1}-02-15",
        "frame": f"CY{year}",
    }


def _instant(value: float, *, end: str = "2025-12-31", filed: str = "2026-02-15", form: str = "10-K") -> dict:
    return {"end": end, "val": value * 1_000_000, "fy": int(end[:4]), "fp": "FY", "form": form, "filed": filed}


def _synthetic_facts() -> dict:
    years = [2021, 2022, 2023, 2024, 2025]
    tags = {}

    def flow_tag(tag: str, values: dict[int, float]):
        tags[tag] = {"units": {"USD": [_flow(year, value) for year, value in values.items()]}}

    def instant_tag(tag: str, values: dict[int, float]):
        tags[tag] = {"units": {"USD": [_instant(value, end=f"{year}-12-31") for year, value in values.items()]}}

    flow_tag("RevenueFromContractWithCustomerExcludingAssessedTax", {year: 1000.0 + 100.0 * i for i, year in enumerate(years)})
    flow_tag("OperatingIncomeLoss", {year: 250.0 + 20.0 * i for i, year in enumerate(years)})
    flow_tag("NetIncomeLoss", {year: 180.0 + 10.0 * i for i, year in enumerate(years)})
    flow_tag("IncomeTaxExpenseBenefit", {year: 45.0 for year in years})
    flow_tag("NetCashProvidedByUsedInOperatingActivities", {year: 260.0 + 15.0 * i for i, year in enumerate(years)})
    flow_tag("PaymentsToAcquirePropertyPlantAndEquipment", {year: 40.0 for year in years})
    flow_tag("DepreciationDepletionAndAmortization", {year: 80.0 for year in years})
    flow_tag("AmortizationOfIntangibleAssets", {year: 25.0 for year in years})
    flow_tag("ResearchAndDevelopmentExpense", {year: 150.0 for year in years})
    instant_tag("RevenueRemainingPerformanceObligation", {year: 1500.0 + 100.0 * i for i, year in enumerate(years)})
    instant_tag("AccountsReceivableNetCurrent", {year: 110.0 for year in years})
    instant_tag("AccountsPayableCurrent", {year: 90.0 for year in years})
    flow_tag("CostOfRevenue", {year: 300.0 for year in years})
    flow_tag("SellingAndMarketingExpense", {year: 120.0 for year in years})
    flow_tag("GeneralAndAdministrativeExpense", {year: 80.0 for year in years})
    instant_tag("CashAndCashEquivalentsAtCarryingValue", {year: 300.0 for year in years})
    instant_tag("LongTermDebt", {year: 200.0 for year in years})
    instant_tag("StockholdersEquity", {year: 1000.0 for year in years})
    instant_tag("Assets", {year: 3000.0 for year in years})
    instant_tag("Goodwill", {year: 500.0 for year in years})
    instant_tag("FiniteLivedIntangibleAssetsNet", {year: 100.0 for year in years})
    instant_tag("RetainedEarningsAccumulatedDeficit", {year: 700.0 for year in years})
    instant_tag("AssetsCurrent", {year: 800.0 for year in years})
    instant_tag("LiabilitiesCurrent", {year: 450.0 for year in years})
    instant_tag("PropertyPlantAndEquipmentNet", {year: 400.0 for year in years})
    tags["WeightedAverageNumberOfDilutedSharesOutstanding"] = {"units": {"shares": [_flow(year, 100.0) for year in years]}}
    # Filing cover share counts are dated weeks after fiscal year-end and belong to the same filing.
    tags["EntityCommonStockSharesOutstanding"] = {
        "units": {
            "shares": [
                _instant(101.0 - i, end=f"{year + 1}-01-25", filed=f"{year + 1}-02-15") for i, year in enumerate(years)
            ]
        }
    }
    return {"facts": {"us-gaap": tags, "dei": {}}}


def _replace_dei(facts: dict) -> dict:
    us = facts["facts"]["us-gaap"]
    dei = facts["facts"]["dei"]
    dei["EntityCommonStockSharesOutstanding"] = us.pop("EntityCommonStockSharesOutstanding")
    return facts


class AnnualHistorySelectionTests(unittest.TestCase):
    def setUp(self):
        self.facts = _replace_dei(_synthetic_facts())
        self.as_of = datetime(2026, 3, 1, tzinfo=UTC)

    def test_history_returns_five_fiscal_years_not_cover_dates(self):
        history = extract_annual_history(self.facts, as_of=self.as_of)
        self.assertEqual([row["period_end"] for row in history], [f"{year}-12-31" for year in (2021, 2022, 2023, 2024, 2025)])
        for row in history:
            self.assertIsNotNone(row["metrics"].get("revenue"))
            self.assertEqual(row["metrics"]["revenue"], row["metrics"]["revenue"])
            # Cover share counts are attached to the fiscal period instead of creating pseudo-periods.
            self.assertIn("shares_outstanding", row["metrics"])
        self.assertEqual(history[-1]["metrics"]["shares_outstanding"], 97.0)

    def test_context_metrics_and_derivations_are_extracted(self):
        metrics, stale = select_valuation_metrics(self.facts, annual_report_date=date(2025, 12, 31), as_of=self.as_of)
        context, _ = select_context_metrics(self.facts, annual_report_date=date(2025, 12, 31), as_of=self.as_of)
        self.assertFalse(stale)
        self.assertIn("goodwill", context)
        self.assertIn("current_assets", context)
        actuals = build_actuals_from_metrics({**metrics, **context})
        self.assertAlmostEqual(actuals["goodwill_and_intangibles"], 600.0)
        self.assertAlmostEqual(actuals["working_capital"], 350.0)
        self.assertAlmostEqual(actuals["cogs"], 300.0)
        self.assertAlmostEqual(actuals["sga"], 200.0)
        self.assertAlmostEqual(actuals["amortization_intangible"], 25.0)
        self.assertAlmostEqual(actuals["long_term_debt"], 200.0)

    def test_completeness_separates_required_and_optional_metrics(self):
        completion = classify_metric_completeness(
            ["revenue", "content_assets_current", "finance_lease_liabilities", "lease_current"],
            {"lease_current": {"value_m": 1.0}},
        )
        self.assertEqual(completion["missing_required_metric_count"], 1)
        self.assertIn("revenue", completion["missing_required_metrics"][0])
        self.assertEqual(completion["missing_optional_metric_count"], 3)
        self.assertEqual(completion["stale_required_metric_count"], 0)
        self.assertEqual(completion["stale_optional_metric_count"], 1)


class ContextAndCoverageIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.facts = _replace_dei(_synthetic_facts())
        self.as_of = datetime(2026, 3, 1, tzinfo=UTC)
        metrics, _stale = select_valuation_metrics(self.facts, annual_report_date=date(2025, 12, 31), as_of=self.as_of)
        context, _ = select_context_metrics(self.facts, annual_report_date=date(2025, 12, 31), as_of=self.as_of)
        merged = {**metrics, **context}
        self.actuals = build_actuals_from_metrics(merged)
        self.history = extract_annual_history(self.facts, as_of=self.as_of)
        self.missing = sorted(set(__import__("invest.valuation.data", fromlist=["METRIC_TAGS"]).METRIC_TAGS) - set(metrics))

    def test_payload_maps_context_facts_aliases_and_rpo_growth(self):
        analysis = copy.deepcopy(fixtures.rich_analysis())
        inputs = analysis["financial_package"]["company_inputs"]
        inputs.update(
            {
                "ticker": "SYN",
                "company_id": "syn",
                "reporting_currency": "USD",
                "unit": "USD_m",
                "actuals": self.actuals,
                "facts": {**self.actuals},
                "history": self.history,
                "missing_metrics": self.missing,
                "stale_metrics": {},
                "annual_filing": {"report_date": "2025-12-31", "form": "10-K", "filing_date": "2026-02-15"},
            }
        )
        payload = build_payload_from_analysis(analysis, industry="software", as_of=self.as_of.isoformat())
        self.assertAlmostEqual(payload["facts"]["goodwill_and_intangibles"], 600.0)
        self.assertAlmostEqual(payload["facts"]["working_capital"], 350.0)
        self.assertAlmostEqual(payload["facts"]["ebit"], payload["facts"]["operating_income"])
        self.assertAlmostEqual(payload["metrics"]["gross_margin"], 1.0 - 300.0 / 1400.0)
        self.assertAlmostEqual(payload["metrics"]["rpo_growth"], 1900.0 / 1800.0 - 1.0, places=6)
        self.assertIn("rpo_growth", payload["business"]["software"])

    def test_supplemental_facts_enable_diagnostic_rules(self):
        analysis = copy.deepcopy(fixtures.rich_analysis())
        inputs = analysis["financial_package"]["company_inputs"]
        inputs.update(
            {
                "ticker": "SYN",
                "company_id": "syn",
                "reporting_currency": "USD",
                "unit": "USD_m",
                "actuals": self.actuals,
                "facts": {**self.actuals},
                "history": self.history,
                "missing_metrics": self.missing,
                "stale_metrics": {},
                "annual_filing": {"report_date": "2025-12-31", "form": "10-K", "filing_date": "2026-02-15"},
            }
        )
        payload = build_payload_from_analysis(analysis, industry="software", as_of=self.as_of.isoformat())
        result = run_red_flags(payload)
        findings = {getattr(finding, "rule_id", ""): finding for finding in result["all_findings"]}
        for rule_id in ("ACC_GOODWILL", "ACC_MARGINS", "MODEL_ALTMAN_Z", "MODEL_BENEISH_M", "MODEL_PIOTROSKI_F", "IND_SOFTWARE_RPO"):
            self.assertIn(rule_id, findings)
            self.assertNotIn(str(findings[rule_id].status).lower(), {"unknown", "insufficient_evidence"}, rule_id)
        business = result["coverage"]["categories"]["business_and_competitive"]
        self.assertEqual(getattr(findings["IND_SOFTWARE_RPO"], "status", None).value, "clear")
        self.assertGreaterEqual(business["counts"]["fully_assessed"], 1)
        self.assertNotIn("IND_SOFTWARE_RPO", business["unassessed_rules"])


class ConfidenceSelectionTests(unittest.TestCase):
    def _confidence(self, fq: dict) -> dict:
        return _confidence_and_uncertainty(
            profile={},
            financial_package={"financial_data_quality": fq},
            research={},
            peers={"baskets": {"direct": {"adequate": True}}},
            dependencies={"coverage": {"quantitative_edges": 1}},
            valuation={},
            economic_validation={},
            adversarial={"material_challenges": []},
            claims_bounds={},
            stability=None,
            market={},
            redflag_consequences={"coverage": {"assessed_fraction": 1.0}},
            translation_treatment={},
        )

    def test_optional_missing_metrics_do_not_dominate_data_quality(self):
        low = self._confidence(
            {
                "interim_reconciliation": {"available": True},
                "missing_metric_count": 34,
                "stale_metric_count": 1,
                "missing_required_metric_count": 0,
                "missing_optional_metric_count": 34,
                "stale_required_metric_count": 0,
                "stale_optional_metric_count": 1,
            }
        )
        high = self._confidence(
            {
                "interim_reconciliation": {"available": True},
                "missing_metric_count": 1,
                "stale_metric_count": 0,
                "missing_required_metric_count": 1,
                "missing_optional_metric_count": 0,
                "stale_required_metric_count": 0,
                "stale_optional_metric_count": 0,
            }
        )
        low_score = low["category_assessment"]["financial_data_quality"]["score"]
        high_score = high["category_assessment"]["financial_data_quality"]["score"]
        self.assertGreater(low_score, high_score)
        self.assertGreaterEqual(low_score, 95.0)

    def test_direct_peer_medians_are_preferred_over_mixed_included_peers(self):
        peers = {
            "peer_metrics": {"OLD": {"included": True, "operating_margin": 0.10, "revenue_cagr": 0.02, "capex_pct_revenue": 0.01, "ev_ebitda": 8.0}},
            "competitive_analysis": {
                "direct_operating_competitors": ["A", "B", "C"],
                "operating_medians_direct": {"operating_margin": 0.32, "revenue_cagr": 0.11, "capex_pct_revenue": 0.02, "ev_ebitda": 20.0},
            },
        }
        selected = _peer_medians(peers)
        self.assertAlmostEqual(selected["operating_margin"], 0.32)
        self.assertAlmostEqual(selected["revenue_cagr"], 0.11)

    def test_expensed_rnd_prevents_false_low_capex_departure(self):
        def _run(rd_expense: float) -> dict:
            history = [
                {"period_end": "2024-12-31", "metrics": {"revenue": 900.0, "operating_income": 180.0, "capex": 45.0, "depreciation_amortization": 36.0, "rd_expense": rd_expense * 0.9}},
                {"period_end": "2025-12-31", "metrics": {"revenue": 1000.0, "operating_income": 200.0, "capex": 50.0, "depreciation_amortization": 40.0, "rd_expense": rd_expense}},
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
            assumptions = [
                {"assumption_id": "g", "metric": "revenue_growth", "values": [0.10] * 5, "provenance": "independent_forecast", "rationale": "x" * 40, "mechanism": "x" * 40, "evidence_ids": ["E1"]},
                {"assumption_id": "m", "metric": "ebit_margin", "values": [0.20] * 5, "provenance": "independent_forecast", "rationale": "x" * 40, "mechanism": "x" * 40, "evidence_ids": ["E1"]},
                {"assumption_id": "t", "metric": "cash_tax_rate", "values": [0.21] * 5, "provenance": "derived_calculation", "rationale": "tax", "mechanism": "tax", "evidence_ids": []},
                {"assumption_id": "d", "metric": "dep_amort_pct_revenue", "values": [0.04] * 5, "provenance": "derived_calculation", "rationale": "da", "mechanism": "da", "evidence_ids": []},
                {"assumption_id": "c", "metric": "capex_pct_revenue", "values": [0.01] * 5, "provenance": "derived_calculation", "rationale": "capex", "mechanism": "capex", "evidence_ids": []},
                {"assumption_id": "n", "metric": "nwc_pct_incremental_revenue", "values": [0.02] * 5, "provenance": "independent_forecast", "rationale": "nwc", "mechanism": "nwc", "evidence_ids": []},
            ]
            return validate_economic_forecast(
                profile=profile,
                assumptions=assumptions,
                ai_validation={},
                history=history,
                peers={"peer_metrics": {}},
                evidence=[{"evidence_id": "E1", "kind": "filing_excerpt", "text": "Revenue growth reflected pricing and market share gains."}],
                conditions={},
                dependencies={},
                horizon=5,
            )

        no_rnd = _run(0.0)
        no_rnd_reasons = [row["material_reasons"] for row in no_rnd["material_departures"] if row["metric"] == "capex_pct_revenue"]
        self.assertTrue(any("capex_below_half_of_da_while_growing" in reasons for reasons in no_rnd_reasons))
        with_rnd = _run(160.0)
        with_rnd_reasons = [row["material_reasons"] for row in with_rnd["material_departures"] if row["metric"] == "capex_pct_revenue"]
        self.assertFalse(any("capex_below_half_of_da_while_growing" in reasons for reasons in with_rnd_reasons))

if __name__ == "__main__":
    unittest.main()
