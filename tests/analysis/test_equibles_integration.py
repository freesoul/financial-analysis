"""Equibles production normalization and integration tests (offline, deterministic)."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

from invest.analysis.distributions import extract_distribution_evidence
from invest.analysis.equibles import (
    attach_equibles_revenue_breakdown,
    build_equibles_guidance_evidence,
    build_risk_evidence,
    build_transcript_evidence,
    compare_forward_consensus,
    merge_equibles_buybacks_history,
    merge_equibles_facts,
    normalise_analyst_estimates,
    normalise_dividend_history,
    normalise_equibles_kpis,
    normalise_insider_transactions,
)
from invest.analysis.guidance import build_structured_guidance
from invest.analysis.operating_history import acquire_operating_history
from invest.data.http import CachedHttpClient
from invest.redflags.context_builder import _apply_equibles_business_scopes

AS_OF = datetime(2026, 12, 27, 12, 0, tzinfo=UTC)
PROV = {"provider": "Equibles", "source_url": "https://api.equibles.com/v1/test", "retrieved_at": "2026-12-27T00:00:00+00:00", "sha256": "abc123", "from_cache": False, "stale": False, "status": 200}


def _fact(concept, unit, annual, quarterly=None):
    return {"concept": concept, "unit": unit, "coverageNote": None, "annual": annual, "quarterly": quarterly or []}


def _annual(period_end, value, filed="2026-01-15", form="10-K", fiscal_period="FY2025", comparable=True):
    return {
        "periodStart": f"{int(period_end[:4]) - 1}{period_end[4:]}",
        "periodEnd": period_end,
        "filedDate": filed,
        "form": form,
        "fiscalPeriod": fiscal_period,
        "isComparableAnnual": comparable,
        "documentId": f"doc-{period_end}-{filed}",
        "value": value,
    }


def _package(actuals=None, history=None, currency="USD"):
    return {
        "ticker": "TEST",
        "reporting_currency": currency,
        "company_inputs": {
            "company_id": "test",
            "ticker": "TEST",
            "reporting_currency": currency,
            "actuals": dict(actuals or {}),
            "facts": {},
            "history": list(history or []),
        },
    }


class FactsMergeTests(unittest.TestCase):
    def test_fill_missing_preserve_existing_and_report_conflict(self):
        package = _package(actuals={"revenue": 1000.0, "claim_evidence": {"revenue": {"status": "directly_verified", "value_m": 1000.0}}})
        payload = {
            "ticker": "TEST",
            "companyFactsThrough": "2026-12-01",
            "data": [
                _fact("revenue", "USD", [_annual("2025-12-31", 24_000_000_000)]),
                _fact("cash", "USD", [_annual("2025-12-31", 500_000_000)]),
                _fact("short-term-debt", "USD", [_annual("2025-12-31", 0)]),
                _fact("long-term-debt", "USD", [_annual("2025-12-31", 200_000_000)]),
                _fact("weighted-average-shares-diluted", "shares", [_annual("2025-12-31", 50_000_000)]),
            ],
        }
        summary = merge_equibles_facts(package, payload, PROV, as_of=AS_OF)
        actuals = package["company_inputs"]["actuals"]
        self.assertEqual(actuals["revenue"], 1000.0)  # existing authoritative value retained
        self.assertEqual(actuals["cash_and_equivalents"], 500.0)
        self.assertEqual(actuals["diluted_shares"], 50.0)
        self.assertEqual(actuals["total_debt"], 200.0)
        self.assertEqual(actuals["derived_metrics"]["total_debt"], "equibles:short-term-debt+long-term-debt")
        self.assertIn("cash_and_equivalents", summary["accepted_actuals"])
        self.assertIn("total_debt", summary["accepted_actuals"])
        self.assertTrue(any(item["metric"] == "revenue" for item in summary["conflicting_actuals"]))
        self.assertIn("Equibles financial-facts", actuals["claim_evidence"]["cash_and_equivalents"]["basis"])
        self.assertEqual(actuals["claim_evidence"]["total_debt"]["status"], "independently_derived")

    def test_missing_debt_component_is_not_inferred_as_zero(self):
        package = _package()
        payload = {"data": [_fact("long-term-debt", "USD", [_annual("2025-12-31", 300_000_000)]), _fact("cash", "USD", [_annual("2025-12-31", 100_000_000)])]}
        summary = merge_equibles_facts(package, payload, PROV, as_of=AS_OF)
        actuals = package["company_inputs"]["actuals"]
        self.assertNotIn("total_debt", actuals)
        self.assertTrue(any("only one debt component" in item for item in summary["limitations"]))
        # A concept absent from the payload is not zero.
        self.assertNotIn("dividends_paid", actuals)

    def test_point_in_time_restatement_filters_future_filings_and_periods(self):
        package = _package()
        original = _annual("2025-12-31", 100_000_000, filed="2026-01-15", form="10-K")
        restated = _annual("2025-12-31", 110_000_000, filed="2026-06-01", form="10-K/A")
        future_period = _annual("2026-12-31", 200_000_000, filed="2026-12-20", form="10-K")
        payload = {"data": [_fact("cash", "USD", [original, restated, future_period])]}
        merge_equibles_facts(package, payload, PROV, as_of=datetime(2026, 3, 1, tzinfo=UTC))
        self.assertEqual(package["company_inputs"]["actuals"]["cash_and_equivalents"], 100.0)
        package2 = _package()
        merge_equibles_facts(package2, payload, PROV, as_of=AS_OF)
        self.assertEqual(package2["company_inputs"]["actuals"]["cash_and_equivalents"], 110.0)
        # Restatement is retained in history by choosing the latest filing for the same period.
        hist = [row for row in package2["company_inputs"]["history"] if row["period_end"] == "2025-12-31"]
        self.assertEqual(len(hist), 1)
        self.assertEqual(hist[0]["metrics"]["cash_and_equivalents"], 110.0)
        self.assertEqual(hist[0]["sources"]["cash_and_equivalents"]["filed"], "2026-06-01")

    def test_currency_mismatch_rejected_and_units_scaled(self):
        package = _package(currency="EUR")
        payload = {
            "data": [
                _fact("revenue", "USD", [_annual("2025-12-31", 100_000_000)]),
                _fact("eps-diluted", "EUR", [_annual("2025-12-31", 5.25)]),
                _fact("shares-outstanding", "shares", [_annual("2025-12-31", 40_000_000)]),
                _fact("dividends-paid", "EUR", [_annual("2025-12-31", -80_000_000)]),
                _fact("share-repurchases", "EUR", [_annual("2025-12-31", 50_000_000)]),
            ]
        }
        summary = merge_equibles_facts(package, payload, PROV, as_of=AS_OF)
        actuals = package["company_inputs"]["actuals"]
        self.assertNotIn("revenue", actuals)
        self.assertTrue(any(item["reason"] == "currency_mismatch" for item in summary["rejected"]))
        self.assertEqual(actuals["eps_diluted"], 5.25)  # per-share not scaled
        self.assertEqual(actuals["shares_outstanding"], 40.0)  # shares millions
        row = package["company_inputs"]["history"][0]
        self.assertEqual(row["metrics"]["dividends_paid"], 80.0)
        self.assertEqual(row["metrics"]["buybacks"], 50.0)
        self.assertEqual(row["sources"]["dividends_paid"]["provider"], "Equibles")

    def test_reported_zero_is_verified_zero_but_absent_concept_is_not_zero(self):
        package = _package()
        payload = {
            "data": [
                _fact("short-term-investments", "USD", [_annual("2025-12-31", 0)]),
                _fact("cash", "USD", [_annual("2025-12-31", 25_000_000)]),
            ]
        }
        merge_equibles_facts(package, payload, PROV, as_of=AS_OF)
        actuals = package["company_inputs"]["actuals"]
        self.assertEqual(actuals["short_term_investments"], 0.0)
        self.assertEqual(actuals["claim_evidence"]["short_term_investments"]["status"], "verified_zero")
        self.assertNotIn("buybacks", actuals)
        self.assertNotIn("dividends_paid", package["company_inputs"]["history"][0].get("metrics", {}))

    def test_stale_concept_period_is_rejected_and_recovery_conflict_is_annotated(self):
        package = _package(actuals={"revenue": 1000.0})
        package["financial_data_quality"] = {"annual_report_date": "2025-12-31"}
        package["company_inputs"]["financial_evidence_recovery"] = {"conflicts": [{"metric": "revenue", "existing": 1000.0, "recovered": 1200.0}]}
        payload = {
            "data": [
                _fact("revenue", "USD", [_annual("2025-12-31", 1_200_000_000)]),
                _fact("short-term-investments", "USD", [_annual("2020-12-31", 50_000_000)]),
            ]
        }
        summary = merge_equibles_facts(package, payload, PROV, as_of=AS_OF)
        conflict = next(item for item in summary["conflicting_actuals"] if item["metric"] == "revenue")
        self.assertTrue(conflict["matches_existing_recovery_value"])
        self.assertIn("SEC recovery candidate", conflict["interpretation"])
        self.assertTrue(any(item["concept"] == "short-term-investments" and item["reason"] == "stale_concept_period" for item in summary["rejected"]))
        self.assertNotIn("short_term_investments", package["company_inputs"]["actuals"])
        self.assertEqual(summary["source_independence"], "issuer_filing_extraction_not_independent_of_issuer_filings")
        self.assertFalse(summary["common_source_lineage"]["independent_of_existing_filings"])

    def test_share_scale_inferred_or_rejected_never_silently_mis_scaled(self):
        package = _package(actuals={"diluted_shares": 716.4})
        package["financial_data_quality"] = {"annual_report_date": "2025-12-31"}
        payload = {
            "data": [
                _fact("weighted-average-shares-diluted", "shares", [_annual("2025-12-31", 716.4)]),
                _fact("shares-outstanding", "shares", [_annual("2025-12-31", 716.4)]),
            ]
        }
        summary = merge_equibles_facts(package, payload, PROV, as_of=AS_OF)
        self.assertEqual(package["company_inputs"]["actuals"]["diluted_shares"], 716.4)
        self.assertFalse(any(item["metric"] == "diluted_shares" for item in summary["conflicting_actuals"]))
        self.assertTrue(any("scale factor 1" in item for item in summary["limitations"]))
        # Without an existing canonical scale observation, an ambiguous small "shares" value is rejected.
        package2 = _package()
        package2["financial_data_quality"] = {"annual_report_date": "2025-12-31"}
        payload2 = {"data": [_fact("shares-outstanding", "shares", [_annual("2025-12-31", 716.4)])]}
        summary2 = merge_equibles_facts(package2, payload2, PROV, as_of=AS_OF)
        self.assertTrue(any(item["reason"] == "ambiguous_share_scale_rejected" for item in summary2["rejected"]))
        self.assertNotIn("shares_outstanding", package2["company_inputs"]["actuals"])


class SegmentAndKpiTests(unittest.TestCase):
    def _breakdown(self, members, consolidated=1000):
        return {
            "ticker": "TEST",
            "segments": {
                "periodEnds": ["2025-12-31"],
                "members": [{"member": name, "label": name, "values": [value]} for name, value in members],
            },
            "geographies": {
                "periodEnds": ["2025-12-31"],
                "members": [{"member": "US", "label": "United States", "values": [600_000_000]}, {"member": "EU", "label": "Europe", "values": [400_000_000]}],
            },
            "consolidatedRevenue": [{"periodEnd": "2025-12-31", "value": consolidated * 1_000_000}],
        }

    def test_reconciled_segments_and_geography_attach_to_existing_structure(self):
        package = _package()
        payload = self._breakdown([("Cloud", 700_000_000), ("Devices", 300_000_000)])
        summary = attach_equibles_revenue_breakdown(package, payload, PROV, as_of=AS_OF)
        self.assertEqual(summary["attached"][0]["reconciliation"], "reconciled")
        self.assertEqual(summary["attached"][1]["reconciliation"], "reconciled")
        segment = package["segment_financials"][0]
        self.assertEqual(segment["axis"], "BusinessSegment")
        self.assertEqual(segment["members"][0]["value_m"], 700.0)
        self.assertEqual(package["geography_revenue"][0]["reconciliation"]["status"], "reconciled")

    def test_material_difference_is_not_reconciled_and_existing_sec_group_kept(self):
        package = _package()
        payload = self._breakdown([("Cloud", 700_000_000), ("Devices", 100_000_000)], consolidated=1000)
        attach_equibles_revenue_breakdown(package, payload, PROV, as_of=AS_OF)
        self.assertEqual(package["segment_financials"][0]["reconciliation"]["status"], "material_difference")
        self.assertGreater(abs(package["segment_financials"][0]["reconciliation"]["difference_m"]), 1.0)

        existing = {
            "kind": "segment",
            "axis": "BusinessSegment",
            "period_end": "2025-12-31",
            "members": [{"member_name": "SEC Segment", "value_m": 1000.0}],
            "reconciliation": {"status": "reconciled"},
            "source": "inline_xbrl_10k",
        }
        package2 = _package()
        package2["segment_financials"] = [existing]
        summary = attach_equibles_revenue_breakdown(package2, self._breakdown([("Cloud", 700_000_000), ("Devices", 300_000_000)]), PROV, as_of=AS_OF)
        self.assertIn("segment_financials", summary["skipped_existing"])
        self.assertEqual(len(package2["segment_financials"]), 1)

    def test_kpi_units_periods_cutoff_and_operating_history_flow(self):
        payload = {
            "data": [
                {
                    "name": "Annualized Recurring Revenue",
                    "metricKey": "arr",
                    "unit": "USD billions",
                    "isNonGaap": False,
                    "points": [
                        {"value": 12.5, "periodEnd": "2024-12-31", "filedDate": "2025-02-01", "isAnnual": True, "periodCadence": "Annual"},
                        {"value": 15.0, "periodEnd": "2025-12-31", "filedDate": "2026-02-01", "isAnnual": True, "periodCadence": "Annual", "sourceQuote": "ARR grew to $15.0 billion."},
                    ],
                },
                {
                    "name": "Custom Unit Metric",
                    "metricKey": "custom_widgets",
                    "unit": "millions",
                    "points": [{"value": 7, "periodEnd": "2025-12-31", "filedDate": "2026-02-01", "isAnnual": True, "periodCadence": "Annual"}],
                },
                {
                    "name": "Gross Margin",
                    "metricKey": "gross_margin",
                    "unit": "percent",
                    "points": [{"value": 65.0, "periodEnd": "2025-12-31", "filedDate": "2026-02-01", "isAnnual": True, "periodCadence": "Annual"}],
                },
                {
                    "name": "Future Metric",
                    "metricKey": "future",
                    "unit": "USD millions",
                    "points": [{"value": 9, "periodEnd": "2026-12-31", "filedDate": "2027-02-01", "isAnnual": True, "periodCadence": "Annual"}],
                },
            ]
        }
        normalised = normalise_equibles_kpis(payload, PROV, as_of=AS_OF, reporting_currency="USD")
        points = normalised["points"]
        arr = [point for point in points if point["metric_key"] == "arr"]
        self.assertEqual(arr[-1]["value"], 15000.0)
        self.assertEqual(arr[-1]["unit"], "m")
        margin = next(point for point in points if point["metric_key"] == "gross_margin")
        self.assertEqual(margin["value"], 0.65)
        self.assertEqual(margin["unit"], "fraction")
        self.assertFalse(any(point["metric_key"] == "future" for point in points))

        document = {
            "ticker": "TEST",
            "as_of": AS_OF.isoformat(),
            "identity": {"ticker": "TEST", "reporting_currency": "USD"},
            "financial_package": {"reporting_currency": "USD", "company_inputs": {"company_id": "test", "history": []}},
            "equibles": {"kpis": {"points": points, "summary": normalised["summary"]}},
        }
        history = acquire_operating_history(document, cache_dir="/nonexistent-equibles-unit-cache", as_of=AS_OF.isoformat(), ticker="test")
        self.assertTrue(history["available"])
        metrics = {series["canonical_metric"] for series in history["series"]}
        self.assertIn("arr", metrics)
        self.assertIn("gross_margin", metrics)
        self.assertTrue(any(metric.startswith("kpi:") for metric in metrics))  # unfamiliar KPI retained
        arr_series = [series for series in history["series"] if series["canonical_metric"] == "arr"]
        self.assertTrue(all(series["unit"] == "m" for series in arr_series))


class GuidanceTranscriptGovernanceTests(unittest.TestCase):
    def _guidance_payload(self):
        return {
            "data": [
                {
                    "filedDate": "2026-12-09",
                    "form": "Earnings Call",
                    "documentId": "doc-g",
                    "filingUrl": "https://equibles.com/stocks/test/documents/doc-g",
                    "metric": "Gap EPS",
                    "metricKind": "EpsDiluted",
                    "period": "Q1 FY27",
                    "low": 5.70,
                    "high": 5.75,
                    "midpoint": 5.725,
                    "unit": "USD/share",
                    "basis": "Gaap",
                    "quote": "Gap EPS of $5.70 to $5.75.",
                },
                {
                    "filedDate": "2026-12-09",
                    "form": "Earnings Call",
                    "documentId": "doc-g",
                    "metric": "non-gap operating margin",
                    "metricKind": "Other",
                    "period": "Q1 FY27",
                    "low": 46.5,
                    "high": 46.5,
                    "midpoint": 46.5,
                    "unit": "percent",
                    "basis": "NonGaap",
                    "quote": "Our Q1 targets assume non-gap operating margin of approximately 46.5%.",
                },
            ]
        }

    def test_guidance_preserves_period_and_basis_in_existing_ledger(self):
        built = build_equibles_guidance_evidence(self._guidance_payload(), PROV, company_id="test", ticker="TEST", as_of=AS_OF)
        self.assertEqual(len(built["evidence"]), 2)
        self.assertIn("GAAP Guidance for Q1 FY2027", built["evidence"][0]["text"])
        result = build_structured_guidance(
            {"evidence": built["evidence"], "financial_package": {"company_inputs": {"actuals": {}}}},
            as_of=AS_OF.isoformat(),
            currency="USD",
            subject_id="test",
        )
        keyed = {(row["metric"], row["accounting_basis"]): row for row in result["commitments"]}
        self.assertIn(("eps", "gaap"), keyed)
        self.assertEqual(keyed[("eps", "gaap")]["period"], "Q12027")
        self.assertIn(("operating_margin", "non_gaap"), keyed)
        self.assertEqual(keyed[("operating_margin", "non_gaap")]["low"], 0.465)
        self.assertEqual(keyed[("operating_margin", "non_gaap")]["basis"], "reported")  # reported currency not FX-neutral

    def test_transcript_excerpts_preserve_speaker_section_and_cutoff(self):
        transcript = {
            "eventTitle": "Q4 FY2026 earnings call",
            "fiscalYear": 2026,
            "fiscalQuarter": 4,
            "totalTurnCount": 6,
            "data": [
                {"speakerName": "Operator", "speakerRole": "Operator", "text": "Good day, and welcome to the earnings call. Today's call is being recorded."},
                {
                    "speakerName": "CEO Name",
                    "speakerRole": "Chief Executive Officer",
                    "text": "Demand remained strong and we expect pricing to support margins while we invest in capacity for the backlog.",
                },
                {"speakerName": "CFO Name", "speakerRole": "Chief Financial Officer", "text": "Our guidance for next quarter reflects customer retention and disciplined cost management."},
                {"speakerName": "Operator", "speakerRole": "Operator", "text": "We will now begin the question-and-answer session."},
                {"speakerName": "Analyst", "speakerRole": "Analyst", "text": "Can you address competitive pressure and capacity constraints?"},
                {
                    "speakerName": "CEO Name",
                    "speakerRole": "Chief Executive Officer",
                    "text": "We see no material competitive change, and capacity will expand in the second half to support the order backlog.",
                },
            ],
        }
        event = {"id": "evt1", "title": "Q4 FY2026 earnings call", "callDate": "2026-12-09T22:00:00+00:00", "fiscalYear": 2026, "fiscalQuarter": 4, "hasTranscript": True}
        built = build_transcript_evidence(transcript, event, PROV, company_id="test", ticker="TEST", as_of=AS_OF)
        self.assertGreaterEqual(len(built["evidence"]), 2)
        self.assertTrue(all(item["kind"] == "earnings_call_transcript_excerpt" for item in built["evidence"]))
        self.assertTrue(all(item["management_testimony"] is True for item in built["evidence"]))
        self.assertFalse(any(item["speaker"] == "Operator" for item in built["evidence"]))
        self.assertTrue(any(item["section"] == "qa" for item in built["evidence"]))
        self.assertTrue(all(item["fiscal_year"] == 2026 and item["fiscal_quarter"] == 4 for item in built["evidence"]))
        # Analytical cutoff removes later calls rather than leaking future information.
        future = build_transcript_evidence(transcript, {**event, "callDate": "2027-01-15T22:00:00+00:00"}, PROV, company_id="test", ticker="TEST", as_of=AS_OF)
        self.assertEqual(future["evidence"], [])

    def test_evidence_kinds_are_registered_for_scope_and_priority(self):
        from invest.analysis.evidence import EVIDENCE_KIND_PRIORITY
        from invest.analysis.evidence_scope import _ISSUER_OWNED_KINDS

        for kind in ("earnings_call_transcript_excerpt", "segment_revenue_observation", "equibles_operating_kpi", "shareholder_distribution_observation"):
            self.assertIn(kind, EVIDENCE_KIND_PRIORITY)
            self.assertIn(kind, _ISSUER_OWNED_KINDS)

    def test_insider_transactions_distinguish_scheduled_and_open_market(self):
        payload = {
            "data": [
                {
                    "transactionDate": "2026-11-10",
                    "filingDate": "2026-11-12",
                    "insiderName": "A",
                    "role": "CEO",
                    "transactionType": "Sell",
                    "shares": 100,
                    "pricePerShare": 10,
                    "value": 1000,
                    "isRule10b5One": True,
                    "isOpenMarketTrade": True,
                },
                {
                    "transactionDate": "2026-11-20",
                    "filingDate": "2026-11-21",
                    "insiderName": "B",
                    "role": "Director",
                    "transactionType": "Buy",
                    "shares": 50,
                    "pricePerShare": 9,
                    "value": 450,
                    "isRule10b5One": False,
                    "isOpenMarketTrade": True,
                },
                {
                    "transactionDate": "2026-11-22",
                    "filingDate": "2026-11-23",
                    "insiderName": "C",
                    "role": "Officer",
                    "transactionType": "Tax",
                    "shares": 10,
                    "pricePerShare": 9,
                    "value": 90,
                    "isRule10b5One": False,
                    "isOpenMarketTrade": False,
                },
                {"transactionDate": "2025-01-01", "filingDate": "2025-01-02", "insiderName": "OLD", "role": "CEO", "transactionType": "Sell", "shares": 999},
            ]
        }
        normalised = normalise_insider_transactions(payload, as_of=AS_OF)
        self.assertTrue(normalised["insider_covered"])
        types = [row["type"] for row in normalised["insider_transactions"]]
        self.assertEqual(types, ["sale", "purchase", "tax"])
        sale = normalised["insider_transactions"][0]
        self.assertTrue(sale["scheduled_10b5_1"])
        self.assertIn("Rule 10b5-1", " ".join(sale["counterevidence"]))
        tax = normalised["insider_transactions"][2]
        self.assertFalse(tax["open_market"])
        self.assertIn("non-open-market", " ".join(tax["counterevidence"]))

    def test_customer_concentration_feeds_existing_redflag_scope_without_new_score(self):
        analysis = {
            "equibles": {
                "risk": {
                    "customer_concentration": {
                        "form": "10-K",
                        "filed_date": "2026-02-01",
                        "headline": {"percent": 23.5, "basis": "Revenue", "period": "FY2025", "customerCount": 1},
                    }
                }
            }
        }
        scopes = {"top_customer_share": None}
        _apply_equibles_business_scopes(scopes, analysis)
        self.assertAlmostEqual(scopes["top_customer_share"], 0.235)
        self.assertEqual(scopes["top_customer_share_source"], "Equibles customer-concentration disclosure")
        # Existing sourced value is not overwritten; receivables basis is not treated as revenue concentration.
        scopes2 = {"top_customer_share": 0.1}
        _apply_equibles_business_scopes(scopes2, analysis)
        self.assertEqual(scopes2["top_customer_share"], 0.1)
        scopes3 = {"top_customer_share": None}
        _apply_equibles_business_scopes(scopes3, {"equibles": {"risk": {"customer_concentration": {"headline": {"percent": 40, "basis": "Receivables"}}}}})
        self.assertIsNone(scopes3["top_customer_share"])

    def test_going_concern_and_missing_customer_disclosure_are_honest(self):
        going = {
            "examined": True,
            "currentStatus": {
                "isActive": True,
                "form": "10-Q",
                "flaggedDate": "2026-08-01",
                "quote": "substantial doubt about the company's ability to continue as a going concern",
                "filingUrl": "https://www.sec.gov/x",
            },
        }
        customer = {"hasDisclosure": False, "missReason": "No customer-concentration disclosure found"}
        built = build_risk_evidence(going, customer, PROV, PROV, company_id="test", ticker="TEST", as_of=AS_OF)
        self.assertEqual(len(built["evidence"]), 1)
        self.assertEqual(built["evidence"][0]["risk_kind"], "going_concern")
        self.assertTrue(built["evidence"][0]["requires_investigation"])
        self.assertTrue(any("absence is not evidence" in item for item in built["summary"]["limitations"]))


class EstimatesAndDividendTests(unittest.TestCase):
    def _dividend_evidence_record(self, dividends):
        rows = dividends.get("rows") or []
        return {
            "evidence_id": "equ-dividends-test",
            "kind": "shareholder_distribution_observation",
            "provider": "Equibles",
            "published_at": f"{dividends.get('as_of')}T00:00:00+00:00",
            "available_at": f"{dividends.get('as_of')}T00:00:00+00:00",
            "source_locator": "Equibles dividends",
            "verified_zero_distributions": dividends.get("verified_zero_distributions_in_window"),
            "provider_observed_frequency": dividends.get("observed_frequency"),
            "provider_event_rows_observed": dividends.get("event_rows_observed"),
            "provider_event_rows_excluded": dividends.get("event_rows_excluded"),
            "provider_event_conversion_limitations": dividends.get("event_conversion_limitations") or [],
            "provider_special_dividend_labeling": "not_provided" if rows else None,
            "distribution_events": dividends.get("distribution_events") or [],
            "distribution_annual_events": dividends.get("distribution_annual_events") or [],
        }

    def _quarterly_dividend_document(self):
        payload = {
            "data": [
                {"exDate": "2026-12-01", "amountPerShare": 0.50, "currency": "USD"},
                {"exDate": "2026-09-01", "amountPerShare": 0.50, "currency": "USD"},
                {"exDate": "2026-06-01", "amountPerShare": 0.50, "currency": "USD"},
                {"exDate": "2026-03-01", "amountPerShare": 0.50, "currency": "USD"},
                {"exDate": "2025-12-01", "amountPerShare": 0.50, "currency": "USD"},
            ]
        }
        dividends = normalise_dividend_history(payload, as_of=AS_OF)
        self.assertEqual(len(dividends["distribution_events"]), 5)
        self.assertEqual(dividends["distribution_annual_events"], [])
        return {
            "as_of": AS_OF.isoformat(),
            "market": {"price": 100.0, "price_currency": "USD"},
            "valuation": {"price": 100.0, "valuation_currency": "USD"},
            "financial_package": {
                "company_inputs": {
                    "company_id": "test",
                    "ticker": "TEST",
                    "reporting_currency": "USD",
                    "unit": "millions",
                    "actuals": {},
                    "facts": {},
                    "history": [],
                }
            },
            "evidence": [self._dividend_evidence_record(dividends)],
        }

    def test_equibles_dividends_transmit_to_distribution_classification_and_yield(self):
        document = self._quarterly_dividend_document()
        evidence = extract_distribution_evidence(document, cache_root="/nonexistent")
        self.assertEqual(evidence["state"], "payer_with_forecast_evidence")
        self.assertEqual(evidence["classification_basis"], "interim_dividend_continuity_conditional_hold_current_dps")
        self.assertAlmostEqual(evidence["forecast"]["annual_ordinary_dps"], 2.0, places=6)
        self.assertAlmostEqual(evidence["forecast"]["annual_yield_on_initial_price"], 0.02, places=6)
        self.assertFalse(evidence["forecast"]["special_dividends_excluded"])
        source = evidence["sources"]["dividend_event_evidence"]
        self.assertEqual(source["providers"], ["Equibles"])
        self.assertEqual(source["interim_records_used"], 5)
        self.assertTrue(any("not label special dividends" in str(item) for item in source["limitations"]))
        # Counterfactual: removing provider dividend evidence restores the prior missing-evidence state.
        document["evidence"] = []
        without = extract_distribution_evidence(document, cache_root="/nonexistent")
        self.assertEqual(without["state"], "missing_evidence")
        self.assertIsNone(without["forecast"])

    def test_equibles_dividends_do_not_override_filing_derived_interim_and_verified_zero_absence(self):
        document = self._quarterly_dividend_document()
        inputs = document["financial_package"]["company_inputs"]
        inputs["history"] = [
            {
                "period_end": "2026-12-31",
                "metrics": {"dividends_paid": 0.0, "revenue": 100.0, "net_income": 10.0, "operating_cash_flow": 20.0},
                "sources": {"dividends_paid": {"tag": "us-gaap:PaymentsOfDividends"}},
            }
        ]
        empty = normalise_dividend_history({"data": []}, as_of=AS_OF)
        document["evidence"] = [self._dividend_evidence_record(empty)]
        evidence = extract_distribution_evidence(document, cache_root="/nonexistent")
        self.assertNotEqual(evidence["state"], "verified_non_payer")
        source = evidence["sources"]["dividend_event_evidence"]
        self.assertTrue(source["present"])
        self.assertEqual(source["interim_records_used"], 0)
        self.assertTrue(any("not treated as verified non-payer" in str(item) for item in source["limitations"]))

    def test_equibles_solo_buyback_history_row_is_consumed(self):
        package = _package()
        payload = {
            "annualHistory": [{"periodEnd": "2025-12-31", "filedDate": "2026-01-15", "dollarsRepurchased": 100_000_000, "form": "10-K"}],
            "programs": [],
        }
        merged = merge_equibles_buybacks_history(package, payload, PROV, as_of=AS_OF)
        self.assertEqual(merged["executed_history_added"], 1)
        document = {"as_of": AS_OF.isoformat(), "financial_package": package}
        evidence = extract_distribution_evidence(document, cache_root="/nonexistent")
        periods = [row.get("period_end") for row in evidence["buybacks_and_shares"]["buyback_records"]]
        self.assertIn("2025-12-31", periods)

    def test_inconsistent_package_currency_context_rejects_provider_currency_facts(self):
        package = _package()
        package["reporting_currency"] = "TWD"
        package["company_inputs"]["reporting_currency"] = "USD"
        package["company_inputs"]["unit"] = "USD_m"
        package["company_inputs"]["history"] = [{"period_end": "2025-12-31", "metrics": {"revenue": None}, "sources": {}}]
        payload = {
            "ticker": "TEST",
            "data": [
                _fact("revenue", "TWD", [_annual("2025-12-31", 3_809_054_000_000)]),
                _fact("dividends-paid", "TWD", [_annual("2025-12-31", 466_779_200_000)]),
                _fact("eps-diluted", "TWD/shares", [_annual("2025-12-31", 62.5)]),
            ],
        }
        merged = merge_equibles_facts(package, payload, PROV, as_of=AS_OF)
        self.assertEqual(merged["currency_context"], "inconsistent_package_and_inputs_currency")
        self.assertTrue(any(row.get("reason") == "currency_context_inconsistent" for row in merged["rejected"]))
        self.assertIsNone(package["company_inputs"]["history"][0]["metrics"].get("revenue"))
        # Per-share facts in the mismatched currency are rejected too.
        self.assertNotIn("revenue", package["company_inputs"]["actuals"])
        self.assertNotIn("eps_diluted", package["company_inputs"]["actuals"])

    def test_estimates_consensus_grouping_basis_cutoff_and_forward_comparison(self):
        payload = {
            "data": [
                {
                    "metric": "Revenue",
                    "period": "FY ending 2027-12-31",
                    "statistic": "Average",
                    "value": "1100000000",
                    "unit": "USD",
                    "capturedAt": "2026-12-20T00:00:00Z",
                    "yearAgo": 1000000000,
                    "growthPercent": 10.0,
                },
                {"metric": "Revenue", "period": "FY ending 2027-12-31", "statistic": "Low", "value": "1000000000", "unit": "USD", "capturedAt": "2026-12-20T00:00:00Z"},
                {"metric": "Revenue", "period": "FY ending 2027-12-31", "statistic": "High", "value": "1200000000", "unit": "USD", "capturedAt": "2026-12-20T00:00:00Z"},
                {"metric": "Revenue", "period": "FY ending 2027-12-31", "statistic": "Analyst count", "value": "12", "unit": "analysts", "capturedAt": "2026-12-20T00:00:00Z"},
                {"metric": "EPS", "period": "FY ending 2027-12-31", "statistic": "Average", "value": "5.25", "unit": "USD", "basis": "Non-GAAP", "capturedAt": "2026-12-20T00:00:00Z"},
                {"metric": "Revenue", "period": "FY ending 2028-12-31", "statistic": "Average", "value": "9999999999", "unit": "USD", "capturedAt": "2027-01-15T00:00:00Z"},
            ]
        }
        estimates = normalise_analyst_estimates(payload, PROV, as_of=AS_OF)
        self.assertEqual(estimates["consensus_row_count"], 2)
        self.assertEqual(len(estimates["annual_revenue"]), 1)
        revenue = estimates["annual_revenue"][0]
        self.assertEqual(revenue["low"], 1000000000.0)
        self.assertEqual(revenue["high"], 1200000000.0)
        self.assertEqual(revenue["analyst_count"], 12)
        self.assertEqual(estimates["annual_eps"][0]["basis"], "Non-GAAP")
        self.assertTrue(any("after the analytical cutoff" in item for item in estimates["limitations"]))
        comparison = compare_forward_consensus({"revenue_growth": [0.12, 0.08]}, estimates, as_of=AS_OF)
        self.assertTrue(comparison["available"])
        self.assertAlmostEqual(comparison["comparisons"][0]["independent_forecast_revenue_growth"], 0.12)
        self.assertAlmostEqual(comparison["comparisons"][0]["equibles_consensus_revenue_growth"], 0.10)
        self.assertEqual(comparison["comparisons"][0]["analyst_count"], 12)

    def test_dividend_history_distinguishes_verified_empty_and_no_recurrence_claims(self):
        empty = normalise_dividend_history({"data": []}, as_of=AS_OF)
        self.assertTrue(empty["verified_zero_distributions_in_window"])
        self.assertEqual(empty["observed_frequency"], "none_observed")
        rows = {
            "data": [
                {"exDate": "2026-12-01", "amountPerShare": 0.5, "currency": "USD"},
                {"exDate": "2026-09-01", "amountPerShare": 0.5, "currency": "USD"},
                {"exDate": "2026-06-01", "amountPerShare": 0.5, "currency": "USD"},
                {"exDate": "2026-03-01", "amountPerShare": 0.5, "currency": "USD"},
                {"exDate": "2027-03-01", "amountPerShare": 0.5, "currency": "USD"},
            ]
        }
        history = normalise_dividend_history(rows, as_of=AS_OF)
        self.assertEqual(history["record_count"], 4)
        self.assertEqual(history["observed_frequency"], "quarterly")
        self.assertIn("special dividends", " ".join(history["limitations"]).lower())
        self.assertIsNone(history["latest_ex_date"] > "2026-12-27" or None)


class AcquisitionOrchestrationTests(unittest.TestCase):
    def _payload_for(self, url: str):
        if "/financial-facts" in url:
            return {
                "ticker": "TEST",
                "companyFactsThrough": "2026-12-01",
                "data": [
                    _fact("revenue", "USD", [_annual("2025-12-31", 1_000_000_000)]),
                    _fact("cost-of-revenue", "USD", [_annual("2025-12-31", 600_000_000)]),
                    _fact("operating-income", "USD", [_annual("2025-12-31", 200_000_000)]),
                    _fact("net-income", "USD", [_annual("2025-12-31", 150_000_000)]),
                    _fact("total-assets", "USD", [_annual("2025-12-31", 2_000_000_000)]),
                    _fact("total-liabilities", "USD", [_annual("2025-12-31", 1_200_000_000)]),
                    _fact("stockholders-equity", "USD", [_annual("2025-12-31", 800_000_000)]),
                    _fact("cash", "USD", [_annual("2025-12-31", 300_000_000)]),
                    _fact("short-term-debt", "USD", [_annual("2025-12-31", 100_000_000)]),
                    _fact("long-term-debt", "USD", [_annual("2025-12-31", 400_000_000)]),
                    _fact("operating-cash-flow", "USD", [_annual("2025-12-31", 220_000_000)]),
                    _fact("capital-expenditures", "USD", [_annual("2025-12-31", 80_000_000)]),
                    _fact("shares-outstanding", "shares", [_annual("2025-12-31", 100_000_000)]),
                    _fact("weighted-average-shares-diluted", "shares", [_annual("2025-12-31", 101_000_000)]),
                ],
            }
        if "/revenue-breakdown" in url:
            return {
                "ticker": "TEST",
                "segments": {
                    "periodEnds": ["2025-12-31"],
                    "members": [{"member": "Cloud", "label": "Cloud", "values": [700_000_000]}, {"member": "Devices", "label": "Devices", "values": [300_000_000]}],
                },
                "geographies": {
                    "periodEnds": ["2025-12-31"],
                    "members": [{"member": "US", "label": "United States", "values": [600_000_000]}, {"member": "EU", "label": "Europe", "values": [400_000_000]}],
                },
                "consolidatedRevenue": [{"periodEnd": "2025-12-31", "value": 1_000_000_000}],
            }
        if "/stocks/TEST/kpis" in url:
            return {
                "data": [
                    {
                        "name": "Annualized Recurring Revenue",
                        "metricKey": "arr",
                        "unit": "USD millions",
                        "points": [{"value": 450, "periodEnd": "2025-12-31", "filedDate": "2026-02-01", "isAnnual": True, "periodCadence": "Annual", "sourceQuote": "ARR reached $450 million."}],
                    }
                ]
            }
        if "/guidance" in url:
            return {
                "data": [
                    {
                        "filedDate": "2026-12-09",
                        "form": "Earnings Call",
                        "documentId": "doc-g",
                        "metric": "Gap EPS",
                        "metricKind": "EpsDiluted",
                        "period": "Q1 FY27",
                        "low": 5.70,
                        "high": 5.75,
                        "midpoint": 5.725,
                        "unit": "USD/share",
                        "basis": "Gaap",
                        "quote": "Gap EPS of $5.70 to $5.75.",
                    }
                ]
            }
        if "/dividends" in url:
            return {"data": [{"exDate": "2026-12-01", "amountPerShare": 0.5, "currency": "USD"}]}
        if "/splits" in url:
            return {"data": []}
        if "/buyback-programs" in url:
            return {
                "authorizedAmount": 500,
                "authorizedUnit": "USD millions",
                "authorizedAsOf": "2026-01-01",
                "annualHistory": [{"periodEnd": "2025-12-31", "filedDate": "2026-02-01", "dollarsRepurchased": 50_000_000, "form": "10-K"}],
                "programs": [],
            }
        if "/insider-transactions" in url:
            return {
                "data": [
                    {
                        "transactionDate": "2026-11-20",
                        "filingDate": "2026-11-21",
                        "insiderName": "Director",
                        "role": "Director",
                        "transactionType": "Buy",
                        "shares": 50,
                        "pricePerShare": 9,
                        "value": 450,
                        "isRule10b5One": False,
                        "isOpenMarketTrade": True,
                    }
                ],
                "meta": {"hasMore": False},
            }
        if "/financial-statements/balance" in url:
            return {
                "ticker": "TEST",
                "statement": "balance",
                "fiscalYear": 2025,
                "fiscalPeriod": "FY",
                "data": [
                    {
                        "lineItem": "Cash & Cash Equivalents", "value": 3e8, "unit": "USD", "basis": "reported",
                        "periodStart": "2025-01-01", "periodEnd": "2025-12-31", "form": "10-K",
                        "filedDate": "2026-01-15", "documentId": "stmt-balance-1",
                    },
                    {
                        "lineItem": "Short-Term Investments", "value": 5e7, "unit": "USD", "basis": "reported",
                        "periodStart": "2025-01-01", "periodEnd": "2025-12-31", "form": "10-K",
                        "filedDate": "2026-01-15", "documentId": "stmt-balance-1",
                    },
                ],
            }
        if "/financial-statements/" in url:
            return {"ticker": "TEST", "statement": url.rsplit("/", 1)[-1].split("?")[0], "data": []}
        if "/non-gaap-bridge" in url:
            return {"data": []}
        if "/atm-programs" in url:
            return {"ticker": "TEST", "programs": []}
        if "/insider-ownership" in url:
            return {"data": []}
        if "/executive-compensation" in url:
            return {"ticker": "TEST", "years": []}
        if "/shareholder-votes" in url:
            return {"ticker": "TEST", "status": "available", "data": []}
        if "/ir-news" in url:
            return {"coverage": {"status": "scraped"}, "data": [], "meta": {"limit": 10, "offset": 0, "count": 0, "hasMore": False}}
        if "/valuation-multiples" in url:
            return {"ticker": "TEST", "evToRevenue": 2.0, "enterpriseValueDefinition": "market cap plus debt minus cash"}
        if "/investor-events" in url:
            return {
                "data": [
                    {
                        "id": "evt1",
                        "eventType": "EarningsCall",
                        "title": "Q4 FY2026 earnings call",
                        "callDate": "2026-12-09T22:00:00+00:00",
                        "fiscalYear": 2026,
                        "fiscalQuarter": 4,
                        "hasTranscript": True,
                    }
                ]
            }
        if "/earnings-calls/2026/4/speakers" in url:
            return {
                "fiscalYear": 2026,
                "fiscalQuarter": 4,
                "callDate": "2026-12-09T22:00:00+00:00",
                "totalTurnCount": 2,
                "data": [
                    {
                        "speakerName": "CEO",
                        "speakerRole": "Chief Executive Officer",
                        "text": "Demand remained strong and we expect pricing to support margins while we invest in capacity for the order backlog.",
                    },
                    {"speakerName": "Analyst", "speakerRole": "Analyst", "text": "Can you address competitive pressure and capacity constraints in the second half of the year?"},
                ],
            }
        if "/customer-concentration" in url:
            return {"hasDisclosure": True, "form": "10-K", "filedDate": "2026-02-01", "headline": {"percent": 20.0, "basis": "Revenue", "period": "FY2025", "customerCount": 1}}
        raise AssertionError(f"unexpected URL {url}")

    def _http(self, tmp: Path, calls: list[str], *, transport=None):
        payload_for = self._payload_for

        class _Transport:
            def request(self, method, url, headers, body, timeout):
                calls.append(url)
                if transport is not None:
                    return transport.request(method, url, headers, body, timeout)
                payload = payload_for(url)
                return 200, "application/json", json.dumps(payload).encode("utf-8"), {"X-RateLimit-Remaining": "70", "X-RateLimit-Limit": "100"}

        return CachedHttpClient(transport=_Transport(), cache_dir=tmp / "http", quota_path=tmp / "quotas.json", metrics_path=tmp / "metrics.json", min_interval_seconds=0, clock=lambda: AS_OF)

    def test_end_to_end_acquisition_reuse_and_component_parity(self):
        from invest.analysis.equibles import acquire_equibles_evidence, enrich_equibles_package
        from invest.dev.stages import stage_equibles_evidence

        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            calls: list[str] = []
            http = self._http(tmp, calls)
            package = _package()
            with patch.dict(os.environ, {"EQUIBLES_API_KEY": "eq_test", "EQUIBLES_ENABLED": "true"}):
                enrich_equibles_package(package, ticker="TEST", http=http, as_of=AS_OF)
                document = {
                    "ticker": "TEST",
                    "as_of": AS_OF.isoformat(),
                    "identity": {"ticker": "TEST", "slug": "test", "reporting_currency": "USD"},
                    "financial_package": package,
                }
                result = acquire_equibles_evidence(document=document, identity={"slug": "test", "ticker": "TEST"}, http=http, ticker="TEST", as_of=AS_OF, depth="standard")
            # facts + 10 original standard capabilities (transcript = 2 calls) + 7 Equibles Plus standard calls.
            self.assertEqual(len(calls), 18)
            self.assertGreaterEqual(result["summary"]["evidence_records"], 5)
            self.assertTrue(any(g.get("source") == "equibles_revenue_breakdown" for g in package["segment_financials"]))
            self.assertTrue(document["equibles"]["kpis"]["points"])
            self.assertTrue(document["equibles"]["shareholder_returns"]["dividends"]["record_count"])
            self.assertEqual(document["equibles"]["governance"]["insider_transactions"]["insider_covered"], True)
            self.assertTrue(document["equibles"]["transcript"]["excerpt_count"])
            kinds = {row["kind"] for row in result["evidence"]}
            self.assertIn("earnings_call_transcript_excerpt", kinds)
            self.assertIn("equibles_operating_kpi", kinds)
            self.assertIn("earnings_release_excerpt", kinds)
            self.assertIn("segment_revenue_observation", kinds)
            self.assertIn("shareholder_distribution_observation", kinds)

            # Warm replay with a transport that would fail proves zero additional provider requests.
            class _Boom:
                def request(self, *_a):
                    raise AssertionError("warm Equibles cache replay must not touch transport")

            replay_calls: list[str] = []
            replay_http = self._http(tmp, replay_calls, transport=_Boom())
            before_replay_external = replay_http.external_calls
            with patch.dict(os.environ, {"EQUIBLES_API_KEY": "eq_test", "EQUIBLES_ENABLED": "true"}):
                replay_package = _package(actuals={"revenue": 1000.0}, history=[])
                enrich_equibles_package(replay_package, ticker="TEST", http=replay_http, as_of=AS_OF)
                replay_document = {
                    "ticker": "TEST",
                    "as_of": AS_OF.isoformat(),
                    "identity": {"ticker": "TEST", "slug": "test", "reporting_currency": "USD"},
                    "financial_package": replay_package,
                }
                replay_result = acquire_equibles_evidence(document=replay_document, identity={"slug": "test", "ticker": "TEST"}, http=replay_http, ticker="TEST", as_of=AS_OF, depth="standard")
            self.assertEqual(replay_http.external_calls - before_replay_external, 0)
            self.assertEqual(replay_calls, [])
            self.assertEqual([row["evidence_id"] for row in replay_result["evidence"]], [row["evidence_id"] for row in result["evidence"]])
            self.assertEqual(len(calls), 18)  # original run only (warm replay adds no calls)

            # Component stage parity: offline stage recomputes production consumption from frozen evidence.
            document["governance"] = {"insider_covered": True}
            document["evidence"] = result["evidence"]
            stage = stage_equibles_evidence(document)
            self.assertNotEqual(stage["validation"]["status"], "fail")
            self.assertTrue(stage["outputs"]["downstream_changes"]["dividend_event_evidence_present"])
            self.assertGreaterEqual(stage["outputs"]["downstream_changes"]["dividend_event_rows_observed"], 1)
            direct_counts = {
                "segments": sum(1 for g in package["segment_financials"] if g.get("source") == "equibles_revenue_breakdown"),
                "kpi_points": len(document["equibles"]["kpis"]["points"]),
                "transcript_excerpts": document["equibles"]["transcript"]["excerpt_count"],
            }
            self.assertEqual(stage["outputs"]["downstream_changes"]["segment_groups_attached"] >= direct_counts["segments"], True)
            self.assertGreaterEqual(stage["outputs"]["downstream_changes"]["operating_kpi_observations"], direct_counts["kpi_points"])
            self.assertEqual(stage["outputs"]["selected_provider"], "Equibles")

    def test_budget_exhaustion_skips_optional_calls_without_breaking_pipeline(self):
        from invest.analysis.equibles import acquire_equibles_evidence

        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            calls: list[str] = []
            http = self._http(tmp, calls)
            package = _package()
            document = {"ticker": "TEST", "as_of": AS_OF.isoformat(), "identity": {"ticker": "TEST", "slug": "test"}, "financial_package": package}
            with patch.dict(os.environ, {"EQUIBLES_API_KEY": "eq_test", "EQUIBLES_ENABLED": "true", "INVEST_EQUIBLES_DAILY_BUDGET": "1"}):
                result = acquire_equibles_evidence(document=document, identity={"slug": "test"}, http=http, ticker="TEST", as_of=AS_OF, depth="standard")
            self.assertEqual(len(calls), 1)  # only first capability fits the 1-request local budget
            self.assertTrue(any(v.get("reason") == "local_daily_budget_exhausted" for v in result["summary"]["capabilities"].values()))
            self.assertIn(result["summary"]["status"], {"available", "partial"})


class AcquisitionRouteTests(unittest.TestCase):
    def _transport(self, calls):
        class _Transport:
            def request(self, method, url, headers, body, timeout):
                calls.append(url)
                if "api.equibles.com/v1/listings" in url:
                    payload = {
                        "data": [
                            {
                                "ticker": "XETR:TESTX",
                                "market": "DE",
                                "currency": "EUR",
                                "isin": "DE000TEST001",
                                "companyName": "Testx AG",
                                "cik": None,
                                "lei": "LEITEST",
                                "securityType": "OrdinaryShare",
                                "primary": True,
                            }
                        ],
                        "meta": {"count": 1, "hasMore": False},
                    }
                    return 200, "application/json", json.dumps(payload).encode("utf-8")
                if "api.equibles.com/v1/stocks/XETR:TESTX/financial-facts" in url:
                    payload = {
                        "ticker": "XETR:TESTX",
                        "companyFactsThrough": "2026-12-01",
                        "data": [
                            _fact("revenue", "EUR", [_annual("2025-12-31", 1_000_000_000)]),
                            _fact("cost-of-revenue", "EUR", [_annual("2025-12-31", 600_000_000)]),
                            _fact("operating-income", "EUR", [_annual("2025-12-31", 200_000_000)]),
                            _fact("net-income", "EUR", [_annual("2025-12-31", 150_000_000)]),
                            _fact("total-assets", "EUR", [_annual("2025-12-31", 2_000_000_000)]),
                            _fact("total-liabilities", "EUR", [_annual("2025-12-31", 1_200_000_000)]),
                            _fact("stockholders-equity", "EUR", [_annual("2025-12-31", 800_000_000)]),
                            _fact("cash", "EUR", [_annual("2025-12-31", 300_000_000)]),
                            _fact("short-term-investments", "EUR", [_annual("2025-12-31", 50_000_000)]),
                            _fact("short-term-debt", "EUR", [_annual("2025-12-31", 100_000_000)]),
                            _fact("long-term-debt", "EUR", [_annual("2025-12-31", 400_000_000)]),
                            _fact("operating-cash-flow", "EUR", [_annual("2025-12-31", 220_000_000)]),
                            _fact("capital-expenditures", "EUR", [_annual("2025-12-31", 80_000_000)]),
                            _fact("depreciation-and-amortization", "EUR", [_annual("2025-12-31", 70_000_000)]),
                            _fact("shares-outstanding", "shares", [_annual("2025-12-31", 100_000_000)]),
                            _fact("weighted-average-shares-diluted", "shares", [_annual("2025-12-31", 101_000_000)]),
                        ],
                    }
                    return 200, "application/json", json.dumps(payload).encode("utf-8")
                return 404, "application/json", json.dumps({"error": {"code": "not_found"}}).encode("utf-8")

        return _Transport()

    def test_non_sec_issuer_resolved_and_acquired_through_equibles_with_cache_reuse(self):
        from invest.analysis.financial_acquisition import acquire_financials, resolve_financial_identity

        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            calls = []
            http = CachedHttpClient(transport=self._transport(calls), cache_dir=tmp / "cache", min_interval_seconds=0)
            with patch.dict(os.environ, {"EQUIBLES_API_KEY": "eq_test", "EQUIBLES_ENABLED": "true"}):
                identity = resolve_financial_identity("TESTX", http=http, identities={}, sources=[])
                self.assertEqual(identity["status"], "resolved")
                self.assertEqual(identity["route"], "equibles")
                self.assertEqual(identity["equibles_ticker"], "XETR:TESTX")
                result = acquire_financials("TESTX", http=http, as_of=AS_OF, identities={}, sources=[], cache_dir=tmp / "cache")
                self.assertEqual(result["identity"]["route"], "equibles")
                self.assertEqual(result["status"], "acquired")
                self.assertTrue(result["completeness"]["usable_for_fundamental_analysis"])
                actuals = result["package"]["company_inputs"]["actuals"]
                self.assertEqual(actuals["revenue"], 1000.0)
                self.assertEqual(actuals["total_debt"], 500.0)
                self.assertEqual(result["provider_requests"], 1)  # financial-facts after identity resolution; listings preceded the counter
                self.assertTrue(any("listings" in url for url in calls))
                self.assertTrue(any("financial-facts" in url for url in calls))
                before = http.external_calls
                replay = acquire_financials("TESTX", http=http, as_of=AS_OF, identities={}, sources=[], cache_dir=tmp / "cache")
                self.assertEqual(replay["status"], "acquired")
                self.assertEqual(http.external_calls - before, 0)
                # Same generic code path works for another arbitrary issuer with no ticker-specific logic.
                self.assertNotIn("TESTX", json.dumps(identity.get("basis")))

    def test_missing_key_falls_back_to_unresolved_without_exception_or_request(self):
        from invest.analysis.financial_acquisition import acquire_financials

        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            calls = []
            http = CachedHttpClient(transport=self._transport(calls), cache_dir=tmp / "cache", min_interval_seconds=0)
            with patch.dict(os.environ, {"EQUIBLES_API_KEY": "", "EQUIBLES_ENABLED": "true"}):
                result = acquire_financials("TESTX", http=http, as_of=AS_OF, identities={}, sources=[], cache_dir=tmp / "cache")
            self.assertEqual(result["status"], "unresolved_identity")
            self.assertFalse(any("api.equibles.com" in url for url in calls))


if __name__ == "__main__":
    unittest.main()
