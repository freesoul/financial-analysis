"""Equibles Plus deterministic offline tests (docs/equibles_plus_plan.md).

No live Equibles calls and no paid AI: listing resolution uses fake clients,
statement/normalization logic uses real-shaped recorded payloads, and full
acquisition runs use a counting fake transport over a temporary cache.
"""

from __future__ import annotations

import copy
import json
import os
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

from invest.analysis.equibles import (
    build_equibles_guidance_evidence,
    compare_forward_consensus,
    extract_debt_profile_summary,
    lookup_equibles_listing,
    merge_equibles_statement,
    normalise_analyst_estimates,
)
from invest.analysis.equibles_research import (
    augment_capital_allocation_with_equibles,
    build_change_summary,
    build_earnings_brief_evidence,
    extend_debt_profile,
    normalise_atm_programs,
    normalise_executive_compensation,
    normalise_insider_ownership,
    normalise_ir_news,
    normalise_non_gaap_bridge,
    normalise_shareholder_votes,
)
from invest.data.http import CachedHttpClient
from invest.valuation.decision import freeze_valuation
from invest.valuation.external import fetch_external_analyst_checks, normalise_equibles_valuation_multiples
from invest.valuation.methods import build_frozen_valuation_payload

AS_OF = datetime(2026, 12, 27, 12, 0, tzinfo=UTC)
PROV = {
    "provider": "Equibles",
    "source_url": "https://api.equibles.com/v1/test",
    "retrieved_at": "2026-12-27T00:00:00+00:00",
    "sha256": "abc123sha",
    "from_cache": False,
    "stale": False,
    "status": 200,
}


class _FakeResponse:
    def __init__(self, payload, url="https://api.equibles.com/v1/listings"):
        self._payload = payload
        self.url = url
        self.status_code = 200
        self.headers = {}

    def json(self):
        return copy.deepcopy(self._payload)


class _FakeListingsClient:
    def __init__(self, rows):
        self.configured = True
        self.rows = rows
        self.calls = []

    def remaining_budget(self):
        return 8000

    def listings(self, *, query=None, isin=None, exchange=None, market=None, limit=20, offset=0):
        self.calls.append({"query": query, "isin": isin, "limit": limit})
        return _FakeResponse({"data": copy.deepcopy(self.rows), "meta": {"count": len(self.rows), "hasMore": False}})


HERMES_ROWS = [
    {
        "ticker": "HESAF",
        "exchange": None,
        "market": "US",
        "currency": "USD",
        "isin": "FR0000052292",
        "companyName": "Hermes International S.C.A.",
        "cik": "1436949",
        "lei": "969500Y4IJGHJE2MTJ13",
        "securityType": "Unknown",
        "primary": True,
    },
    {
        "ticker": "XETR:HMI",
        "exchange": "XETR",
        "market": "DE",
        "currency": "EUR",
        "isin": "FR0000052292",
        "companyName": "Hermes International S.C.A.",
        "cik": "1436949",
        "lei": "969500Y4IJGHJE2MTJ13",
        "securityType": "Unknown",
        "primary": False,
    },
    {
        "ticker": "XPAR:RMS",
        "exchange": "XPAR",
        "market": "FR",
        "currency": "EUR",
        "isin": "FR0000052292",
        "companyName": "Hermes International S.C.A.",
        "cik": "1436949",
        "lei": "969500Y4IJGHJE2MTJ13",
        "securityType": "Unknown",
        "primary": False,
    },
]

LEONARDO_ROWS = [
    {
        "ticker": "MTAA:LDO",
        "exchange": "MTAA",
        "market": "IT",
        "currency": "EUR",
        "isin": "IT0003856405",
        "companyName": "LEONARDO - SOCIETA' PER AZIONI",
        "cik": None,
        "lei": "529900X4EEX1U9LN3U39",
        "securityType": "Unknown",
        "primary": True,
    },
    {
        "ticker": "MTAH:2LDO",
        "exchange": "MTAH",
        "market": "IT",
        "currency": "EUR",
        "isin": "IT0003856405",
        "companyName": "LEONARDO - SOCIETA' PER AZIONI",
        "cik": None,
        "lei": "529900X4EEX1U9LN3U39",
        "securityType": "Unknown",
        "primary": False,
    },
    {
        "ticker": "XETR:FMNB",
        "exchange": "XETR",
        "market": "DE",
        "currency": "EUR",
        "isin": "IT0003856405",
        "companyName": "LEONARDO - SOCIETA' PER AZIONI",
        "cik": None,
        "lei": "529900X4EEX1U9LN3U39",
        "securityType": "Unknown",
        "primary": False,
    },
]


def _stmt_payload(lines):
    return {"ticker": "TEST", "statement": "balance", "fiscalYear": 2026, "fiscalPeriod": "Q3", "data": lines}


def _line(label, value, unit="USD", period_end="2026-09-30", filed="2026-11-05", **extra):
    row = {
        "lineItem": label,
        "value": value,
        "unit": unit,
        "basis": "reported",
        "periodStart": "2025-10-01",
        "periodEnd": period_end,
        "form": "10-Q",
        "filedDate": filed,
        "documentId": "doc-stmt-1",
    }
    row.update(extra)
    return row


def _package(actuals=None, currency="USD"):
    return {
        "ticker": "TEST",
        "reporting_currency": currency,
        "company_inputs": {
            "company_id": "test",
            "ticker": "TEST",
            "reporting_currency": currency,
            "unit": f"{currency}_M",
            "actuals": dict(actuals or {}),
            "claim_evidence": {},
            "history": [],
            "source_urls": {},
        },
    }


class ListingResolutionTests(unittest.TestCase):
    def test_isin_fr_prefers_local_fr_listing_over_us_primary(self):
        client = _FakeListingsClient(HERMES_ROWS)
        result = lookup_equibles_listing("FR0000052292", http=object(), client=client)
        self.assertIsNotNone(result)
        self.assertEqual(result["ticker"], "XPAR:RMS")
        self.assertEqual(result["market"], "FR")
        self.assertEqual(result["currency"], "EUR")
        self.assertIn("isin_country_market_match:FR", result["selection_basis"])
        self.assertEqual(len(result["candidates"]), 3)
        self.assertEqual(set(result["candidates"][0]), {"ticker", "market", "currency", "isin", "security_type", "primary"})
        self.assertEqual({c["ticker"] for c in result["candidates"]}, {"HESAF", "XETR:HMI", "XPAR:RMS"})

    def test_isin_it_prefers_mtaa_local_listing(self):
        client = _FakeListingsClient(LEONARDO_ROWS)
        result = lookup_equibles_listing("IT0003856405", http=object(), client=client)
        self.assertIsNotNone(result)
        self.assertEqual(result["ticker"], "MTAA:LDO")
        self.assertIn("isin_country_market_match:IT", result["selection_basis"])

    def test_explicit_market_preserves_us_listing_request(self):
        client = _FakeListingsClient(HERMES_ROWS)
        result = lookup_equibles_listing("FR0000052292", http=object(), client=client, market="US")
        self.assertIsNotNone(result)
        self.assertEqual(result["ticker"], "HESAF")
        self.assertIn("explicit_market:US", result["selection_basis"])

    def test_explicit_exchange_and_currency_constrain_selection(self):
        client = _FakeListingsClient(HERMES_ROWS)
        by_exchange = lookup_equibles_listing("HMI", http=object(), client=client, exchange="XETR")
        self.assertEqual(by_exchange["ticker"], "XETR:HMI")
        by_currency = lookup_equibles_listing("FR0000052292", http=object(), client=_FakeListingsClient(HERMES_ROWS), currency="EUR")
        self.assertEqual(by_currency["ticker"], "XPAR:RMS")

    def test_exchange_ticker_query_parses_exactly(self):
        result = lookup_equibles_listing("XETR:HMI", http=object(), client=_FakeListingsClient(HERMES_ROWS))
        self.assertIsNotNone(result)
        self.assertEqual(result["ticker"], "XETR:HMI")
        self.assertIn("exact_exchange_ticker", result["selection_basis"])

    def test_ambiguous_name_query_returns_none_instead_of_guessing(self):
        result = lookup_equibles_listing("Hermes International", http=object(), client=_FakeListingsClient(HERMES_ROWS))
        self.assertIsNone(result)

    def test_distinct_issuers_return_none(self):
        rows = [
            {"ticker": "ABC", "market": "US", "currency": "USD", "isin": "US0000000001", "companyName": "Alpha Corp", "cik": "111", "lei": "LEI1", "securityType": "OrdinaryShare", "primary": True},
            {
                "ticker": "XYZ:ABC", "exchange": "XYZ", "market": "DE", "currency": "EUR", "isin": "DE0000000002",
                "companyName": "Beta AG", "cik": None, "lei": "LEI2", "securityType": "OrdinaryShare", "primary": True,
            },
        ]
        result = lookup_equibles_listing("ABC", http=object(), client=_FakeListingsClient(rows))
        self.assertIsNone(result)

    def test_single_german_listing_preserved(self):
        rows = [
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
        ]
        result = lookup_equibles_listing("TESTX", http=object(), client=_FakeListingsClient(rows))
        self.assertIsNotNone(result)
        self.assertEqual(result["ticker"], "XETR:TESTX")

    def test_resolve_identity_passes_selection_context(self):
        from invest.analysis.financial_acquisition import _resolve_equibles_identity

        fake = _FakeListingsClient(HERMES_ROWS)
        with patch("invest.data.equibles.EquiblesClient", lambda http: fake):
            identity = _resolve_equibles_identity("FR0000052292", object())
        self.assertIsNotNone(identity)
        self.assertEqual(identity["canonical_ticker"], "XPAR:RMS")
        self.assertIn("isin_country_market_match:FR", identity["listing_selection_basis"])
        self.assertEqual(len(identity["listing_candidates"]), 3)


class StatementMergeTests(unittest.TestCase):
    def test_meli_cash_short_term_and_lease_sum_restricted_not_conflated(self):
        package = _package({"revenue": 1000.0})
        payload = _stmt_payload(
            [
                _line("Cash & Cash Equivalents", 4_162_000_000.0),
                _line("Restricted cash and cash equivalents", 14_559_000_000.0),
                _line("Short-Term Investments", 3_213_000_000.0),
                _line("Operating lease liabilities", 599_000_000.0),
                _line("Operating Lease Liabilities", 2_365_000_000.0),
                _line("Total Assets", 57_254_000_000.0),
                _line("Total Liabilities", 49_054_000_000.0),
                _line("Total Stockholders' Equity", 8_200_000_000.0),
                _line("Long-Term Debt", 13_190_000_000.0),
            ]
        )
        summary = merge_equibles_statement(package, payload, PROV, statement="balance", as_of=AS_OF)
        actuals = package["company_inputs"]["actuals"]
        self.assertEqual(actuals["cash_and_equivalents"], 4162.0)
        self.assertEqual(actuals["short_term_investments"], 3213.0)
        self.assertEqual(actuals["operating_lease_liabilities"], 2964.0)
        claim = actuals["claim_evidence"]["cash_and_equivalents"]
        self.assertEqual(claim["source"]["line_item"], "Cash & Cash Equivalents")
        self.assertEqual(claim["source"]["sha256"], "abc123sha")
        self.assertEqual(claim["source"]["statement"], "balance")
        restricted = [row for row in summary["checked"] if row["line_item"] and "Restricted cash" in str(row["line_item"])]
        self.assertEqual(restricted[0]["metric"], None)
        self.assertTrue(any("restricted" in item.lower() for item in summary["limitations"]))
        self.assertTrue(any("operating_lease_liabilities" in item for item in summary["limitations"]))
        self.assertTrue(summary["evidence_records"])
        self.assertEqual(summary["evidence_records"][0]["kind"], "equibles_statement_observation")

    def test_mcd_explicit_preferred_zero_is_verified_zero(self):
        package = _package({})
        payload = _stmt_payload(
            [
                _line("Preferred stock, no par value; authorized—165.0 million shares; issued—none", 0.0),
                _line("Cash & Cash Equivalents", 1_193_000_000.0),
            ]
        )
        summary = merge_equibles_statement(package, payload, PROV, statement="balance", as_of=AS_OF)
        actuals = package["company_inputs"]["actuals"]
        self.assertEqual(actuals["preferred_stock"], 0.0)
        claim = actuals["claim_evidence"]["preferred_stock"]
        self.assertEqual(claim["status"], "verified_zero")
        self.assertIn("explicit preferred-stock line", claim["basis"])
        self.assertIn("preferred_stock", summary["accepted_actuals"])

    def test_missing_or_partial_statement_creates_no_zero(self):
        package = _package({})
        summary = merge_equibles_statement(package, {"data": []}, PROV, statement="balance", as_of=AS_OF)
        self.assertEqual(summary["rows_considered"], 0)
        self.assertNotIn("preferred_stock", package["company_inputs"]["actuals"])
        self.assertNotIn("cash_and_equivalents", package["company_inputs"]["actuals"])
        # RACE-shaped limited statement: only listed lines fill; absent cash stays absent.
        package_eur = _package({}, currency="EUR")
        payload = _stmt_payload(
            [
                _line("Inventory", 1_244_243_000.0, unit="EUR"),
                _line("Total Assets", 10_427_229_000.0, unit="EUR"),
                _line("Total Stockholders' Equity", 3_918_127_000.0, unit="EUR"),
            ]
        )
        merge_equibles_statement(package_eur, payload, PROV, statement="balance", as_of=AS_OF)
        actuals = package_eur["company_inputs"]["actuals"]
        self.assertEqual(actuals["total_assets"], 10427.229)
        self.assertNotIn("cash_and_equivalents", actuals)
        self.assertNotIn("preferred_stock", actuals)

    def test_currency_mismatch_and_future_rows_rejected(self):
        package = _package({})
        payload = _stmt_payload(
            [
                _line("Cash & Cash Equivalents", 1_000_000_000.0, unit="EUR"),
                _line("Total Assets", 2_000_000_000.0, period_end="2027-09-30", filed="2027-11-01"),
                _line("Total Liabilities", 3_000_000_000.0, filed="2027-01-05"),
            ]
        )
        summary = merge_equibles_statement(package, payload, PROV, statement="balance", as_of=AS_OF)
        actuals = package["company_inputs"]["actuals"]
        self.assertNotIn("cash_and_equivalents", actuals)
        self.assertNotIn("total_assets", actuals)
        self.assertNotIn("total_liabilities", actuals)
        reasons = {row["reason"] for row in summary["rejected"]}
        self.assertIn("currency_mismatch", reasons)
        self.assertIn("future_period_end", reasons)
        self.assertIn("filed_after_cutoff", reasons)

    def test_conflict_preserves_authoritative_value(self):
        package = _package({"cash_and_equivalents": 4000.0})
        payload = _stmt_payload([_line("Cash & Cash Equivalents", 4_162_000_000.0)])
        summary = merge_equibles_statement(package, payload, PROV, statement="balance", as_of=AS_OF)
        self.assertEqual(package["company_inputs"]["actuals"]["cash_and_equivalents"], 4000.0)
        self.assertEqual(len(summary["conflicting_actuals"]), 1)
        self.assertEqual(summary["conflicting_actuals"][0]["resolution"], "existing_authoritative_value_retained")


class GuidanceTests(unittest.TestCase):
    def _row(self, filed, low, high, **extra):
        row = {
            "filedDate": filed,
            "form": "8-K",
            "documentId": f"doc-{filed}",
            "metric": "Revenue",
            "metricKind": "Revenue",
            "period": "FY ending 2027-12-31",
            "low": low,
            "high": high,
            "midpoint": (low + high) / 2,
            "unit": "USD millions",
            "basis": "GAAP",
            "quote": f"Revenue guidance {low} to {high}.",
            "periodEnded": "2027-12-31",
        }
        row.update(extra)
        return row

    def test_guidance_fields_preserved_and_scorecard_original_current_latest(self):
        payload = {
            "data": [
                self._row("2026-01-20", 900.0, 1000.0),
                self._row("2026-06-20", 950.0, 1050.0),
                self._row(
                    "2026-12-10",
                    980.0,
                    1020.0,
                    actual=1010.0,
                    actualVerdict="met",
                    actualIsDerived=False,
                    priorActual=900.0,
                    changeVsPrior=110.0,
                ),
            ]
        }
        built = build_equibles_guidance_evidence(payload, PROV, company_id="test", ticker="TEST", as_of=AS_OF)
        self.assertEqual(len(built["evidence"]), 3)
        latest_evidence = next(row for row in built["evidence"] if row.get("actual") is not None)
        latest_row = latest_evidence["guidance_metric_rows"][0]
        self.assertEqual(latest_row["actual"], 1010.0)
        self.assertEqual(latest_row["actual_verdict"], "met")
        self.assertEqual(latest_row["actual_is_derived"], False)
        self.assertEqual(latest_row["prior_actual"], 900.0)
        self.assertEqual(latest_row["change_vs_prior"], 110.0)
        self.assertEqual(latest_evidence["guidance_provenance"]["actual_verdict"], "met")
        scorecard = built["summary"]["scorecard"]
        self.assertEqual(len(scorecard), 1)
        entry = scorecard[0]
        self.assertEqual(entry["original"]["filed_date"], "2026-01-20")
        self.assertEqual(entry["current"]["filed_date"], "2026-12-10")
        self.assertEqual(entry["latest"]["midpoint"], 1000.0)
        self.assertEqual(entry["revision_count"], 2)
        self.assertEqual(entry["actual"], 1010.0)
        self.assertEqual(entry["actual_verdict"], "met")


class NonGaapTests(unittest.TestCase):
    def test_bridge_reconciliation_recurring_labels_and_cutoff(self):
        payload = {
            "data": [
                {
                    "nonGaapMetricName": "Adjusted EBITDA",
                    "gaapMetricName": "Net income",
                    "period": "Q3 FY2026",
                    "fiscalYear": 2026,
                    "periodEnded": "2026-09-30",
                    "nonGaapValue": 150.0,
                    "gaapValue": 100.0,
                    "unit": "USD millions",
                    "basis": "non-GAAP",
                    "adjustments": [
                        {"label": "Stock-based compensation", "amount": 30.0},
                        {"label": "Restructuring", "amount": 20.0},
                    ],
                    "sourceQuote": "Adjusted EBITDA reconciles from net income.",
                    "filedDate": "2026-11-05",
                    "form": "8-K",
                    "documentId": "doc-ng-1",
                },
                {
                    "nonGaapMetricName": "Adjusted EBITDA",
                    "gaapMetricName": "Net income",
                    "period": "Q2 FY2026",
                    "fiscalYear": 2026,
                    "periodEnded": "2026-06-30",
                    "nonGaapValue": 140.0,
                    "gaapValue": 100.0,
                    "unit": "USD millions",
                    "basis": "non-GAAP",
                    "adjustments": [{"label": "Stock-based compensation", "amount": 25.0}],
                    "sourceQuote": "Adjusted EBITDA reconciles from net income.",
                    "filedDate": "2026-08-05",
                    "form": "8-K",
                    "documentId": "doc-ng-2",
                },
                {
                    "nonGaapMetricName": "Adjusted EBITDA",
                    "gaapMetricName": "Net income",
                    "period": "Q4 FY2026",
                    "periodEnded": "2026-12-31",
                    "nonGaapValue": 999.0,
                    "gaapValue": 100.0,
                    "unit": "USD millions",
                    "basis": "non-GAAP",
                    "adjustments": [],
                    "filedDate": "2027-02-01",
                    "form": "8-K",
                    "documentId": "doc-ng-3",
                },
            ]
        }
        result = normalise_non_gaap_bridge(payload, PROV, company_id="test", ticker="TEST", as_of=AS_OF)
        self.assertEqual(result["summary"]["rows_accepted"], 2)
        self.assertEqual(result["summary"]["skipped_after_cutoff"], 1)
        by_period = {row["period"]: row for row in result["rows"]}
        self.assertEqual(by_period["Q3 FY2026"]["adjustment_total"], 50.0)
        self.assertEqual(by_period["Q3 FY2026"]["reconciliation"]["status"], "reconciled")
        self.assertEqual(by_period["Q2 FY2026"]["reconciliation"]["status"], "does_not_reconcile")
        recurring = {item["label"] for item in result["summary"]["recurring_adjustment_labels"]}
        self.assertEqual(recurring, {"Stock-based compensation"})
        self.assertEqual(result["evidence"][0]["kind"], "equibles_non_gaap_reconciliation")
        self.assertIn("not GAAP cash economics", result["evidence"][0]["text"])


class DebtProfileTests(unittest.TestCase):
    def test_extended_debt_schedule_covenants_and_backward_compatible_shape(self):
        payload = {
            "instruments": [
                {
                    "instrumentType": "SeniorNotes",
                    "instrumentReference": "2030 notes",
                    "legalIssuer": "Example Corp",
                    "outstandingPrincipal": 500_000_000,
                    "carryingAmount": 495_000_000,
                    "outstandingPrincipalAsOf": "2026-09-30",
                    "currency": "USD",
                    "maturityDate": "2030-06-15",
                    "status": "Active",
                    "covenants": ["Net leverage ratio must not exceed 4.0x"],
                    "terms": "Unsecured senior notes due 2030.",
                    "history": [{"date": "2026-09-30", "outstandingPrincipal": 500_000_000}],
                },
                {
                    "instrumentType": "TermLoan",
                    "instrumentReference": "Term loan B",
                    "legalIssuer": "Example Corp",
                    "outstandingPrincipal": 300_000_000,
                    "carryingAmount": 298_000_000,
                    "outstandingPrincipalAsOf": "2026-09-30",
                    "currency": "USD",
                    "maturityDate": "2028-03-31",
                    "status": "Active",
                },
                {
                    "instrumentType": "Notes",
                    "instrumentReference": "Undated notes",
                    "legalIssuer": "Example Corp",
                    "outstandingPrincipal": 50_000_000,
                    "carryingAmount": 50_000_000,
                    "currency": "EUR",
                    "status": "Redeemed",
                },
            ],
            "reportedBalances": [{"label": "Total debt", "amount": 850_000_000, "currency": "USD", "asOfDate": "2026-09-30", "filedDate": "2026-11-05"}],
            "coverage": {"read_limit_reached": False, "unprocessedInstruments": 0},
        }
        summary = extract_debt_profile_summary(payload, as_of=AS_OF)
        self.assertIn("instruments", summary)
        self.assertIn("reported_balances", summary)
        extended = extend_debt_profile(summary, payload, PROV, company_id="test", ticker="TEST", as_of=AS_OF)
        result = extended["summary"]
        years = {row["year"]: row for row in result["maturity_schedule"]}
        self.assertEqual(years[2030]["principal_total"], 500.0 - 500.0 + 500_000_000.0)
        self.assertEqual(years[2028]["instrument_count"], 1)
        self.assertEqual(result["currencies"], ["EUR", "USD"])
        self.assertEqual(result["instruments"][0]["covenant_count"], 1)
        self.assertEqual(result["instruments"][0]["history_count"], 1)
        self.assertTrue(any("missing maturities are not inferred" in item for item in result["limitations"]))
        kinds = [row["kind"] for row in extended["evidence"]]
        self.assertTrue(all(kind == "equibles_debt_observation" for kind in kinds))
        self.assertTrue(any("covenant" in row["text"].lower() for row in extended["evidence"]))


class AtmAndGovernanceTests(unittest.TestCase):
    def test_atm_authorization_vs_sold_and_cutoff_filtering(self):
        payload = {
            "programs": [
                {
                    "announcedDate": "2026-05-07",
                    "capacityShares": 150_000_000.0,
                    "currency": "USD",
                    "soldAmount": 10_000_000.0,
                    "soldAsOf": "2026-06-30",
                    "remainingAmount": 90_000_000.0,
                    "remainingAsOf": "2026-06-30",
                    "lastObservedFiledDate": "2026-08-06",
                    "latestForm": "10-Q",
                },
                {
                    "announcedDate": "2027-01-15",
                    "capacityShares": 10_000_000.0,
                    "currency": "USD",
                    "lastObservedFiledDate": "2027-01-16",
                },
            ]
        }
        result = normalise_atm_programs(payload, PROV, company_id="test", ticker="TEST", as_of=AS_OF)
        self.assertEqual(result["summary"]["program_count"], 1)
        self.assertEqual(result["summary"]["skipped_after_cutoff"], 1)
        self.assertEqual(result["programs"][0]["sold_amount"], 10_000_000.0)
        self.assertEqual(result["summary"]["sold_amount_total_by_currency"], {"USD": 10_000_000.0})
        self.assertIn("Authorization capacity is distinguished", result["evidence"][0]["text"])

    def test_insider_ownership_aggregate_and_future_row_excluded(self):
        payload = {
            "data": [
                {"insiderName": "A", "role": "CEO", "sharesOwned": 1000, "lastTransactionType": "Sale", "lastTransactionDate": "2026-01-02"},
                {"insiderName": "B", "role": "Director", "sharesOwned": 500, "lastTransactionType": "Buy", "lastTransactionDate": "2026-02-02"},
                {"insiderName": "C", "role": "Director", "sharesOwned": 9999, "lastTransactionType": "Buy", "lastTransactionDate": "2027-01-02"},
            ]
        }
        result = normalise_insider_ownership(payload, PROV, company_id="test", ticker="TEST", as_of=AS_OF)
        self.assertEqual(result["summary"]["row_count"], 2)
        self.assertEqual(result["summary"]["aggregate_reported_shares"], 1500.0)
        self.assertEqual(result["evidence"][0]["kind"], "equibles_governance_observation")

    def test_executive_compensation_newest_mix_without_judgement(self):
        payload = {
            "years": [
                {
                    "fiscalYear": 2025,
                    "executives": [
                        {
                            "fullName": "Chief Executive",
                            "role": "CHIEF EXECUTIVE OFFICER",
                            "salary": 100.0,
                            "stockAwards": 700.0,
                            "optionAwards": 100.0,
                            "total": 1000.0,
                        }
                    ],
                },
                {"fiscalYear": 2024, "executives": [{"fullName": "Chief Executive", "role": "CEO", "total": 800.0}]},
            ]
        }
        result = normalise_executive_compensation(payload, PROV, company_id="test", ticker="TEST", as_of=AS_OF)
        newest = result["summary"]["newest_year_summary"]
        self.assertEqual(newest["fiscal_year"], 2025)
        self.assertEqual(newest["executives"][0]["award_share_of_total"], 0.8)
        self.assertEqual(result["summary"]["summary_by_year"][0]["chief_executive_total"], 1000.0)
        text = result["evidence"][0]["text"].lower()
        self.assertNotIn("excessive", text)
        self.assertNotIn("undeserved", text)

    def test_shareholder_votes_outcomes_and_future_meeting_filtered(self):
        payload = {
            "status": "available",
            "data": [
                {
                    "meetingDate": "2026-04-22",
                    "filings": [
                        {
                            "role": "originalFiling",
                            "source": {"documentId": "doc-v1", "form": "8-K", "filedDate": "2026-04-24", "filingUrl": "https://example.test/v1"},
                            "proposals": [
                                {"number": "1", "title": "Elect director", "kind": "directorElection", "votesFor": 100, "votesAgainst": 5, "outcome": "passed"},
                                {"number": "2", "title": "Say on pay", "votesFor": 40, "votesAgainst": 60, "outcome": "failed"},
                            ],
                        }
                    ],
                },
                {"meetingDate": "2027-04-22", "filings": [{"source": {"filedDate": "2027-04-24"}, "proposals": []}]},
            ],
        }
        result = normalise_shareholder_votes(payload, PROV, company_id="test", ticker="TEST", as_of=AS_OF)
        self.assertEqual(result["summary"]["meeting_count"], 1)
        self.assertEqual(result["meetings"][0]["proposal_count"], 2)
        self.assertEqual(result["meetings"][0]["passed_count"], 1)
        self.assertIn("no inference", " ".join(result["summary"]["limitations"]))

    def test_ir_news_filter_dedupe_sort_and_evidence_kind(self):
        payload = {
            "data": [
                {"publishedAt": "2026-12-09T00:00:00Z", "title": "Results", "url": "https://example.test/1", "summary": None, "documentId": "doc-1"},
                {"publishedAt": "2026-12-09T00:00:00Z", "title": "Results duplicate", "url": "https://example.test/1b", "summary": None, "documentId": "doc-1"},
                {"publishedAt": "2027-01-09T00:00:00Z", "title": "Future", "url": "https://example.test/2", "summary": None, "documentId": "doc-2"},
                {"publishedAt": "2026-11-01T00:00:00Z", "title": "Older", "url": "https://example.test/3", "summary": "Older summary", "documentId": "doc-3"},
            ]
        }
        result = normalise_ir_news(payload, PROV, company_id="test", ticker="TEST", as_of=AS_OF)
        self.assertEqual([item["document_id"] for item in result["items"]], ["doc-1", "doc-3"])
        self.assertEqual(result["summary"]["duplicates_removed"], 1)
        self.assertEqual(result["evidence"][0]["kind"], "provider_ir_news")

    def test_earnings_briefs_labelled_provider_summaries(self):
        briefs = [
            {"fiscalYear": 2026, "fiscalQuarter": 4, "callDate": "2026-12-09", "tldr": "Revenue grew with demand."},
            {"fiscalYear": 2027, "fiscalQuarter": 1, "callDate": "2027-03-09", "tldr": "Future brief."},
        ]
        evidence = build_earnings_brief_evidence({"data": briefs}, PROV, company_id="test", ticker="TEST", as_of=AS_OF)
        self.assertEqual(len(evidence), 1)
        self.assertEqual(evidence[0]["kind"], "provider_earnings_brief")
        self.assertIn("not an independent fact", evidence[0]["text"])


class ValuationMultiplesTests(unittest.TestCase):
    def _multiples_payload(self):
        return {
            "ticker": "MELI",
            "companyName": "Mercadolibre Inc",
            "industry": "Internet Retail",
            "marketCap": 77_555_967_699.6,
            "marketCapCloseDate": "2026-12-24",
            "enterpriseValue": 83_370_967_699.6,
            "enterpriseValueDefinition": "Enterprise value is the market cap plus debt minus cash; preferred stock and minority interest are not added.",
            "enterpriseValueClaims": {
                "balanceSheetDate": "2026-09-30",
                "preferredStock": None,
                "preferredStockStatus": "None",
                "minorityInterest": None,
                "minorityInterestStatus": "None",
            },
            "ttmRevenue": 38_523_000_000.0,
            "ttmEbit": 2_859_000_000.0,
            "ttmEpsDiluted": 37.28,
            "enterpriseValueBalanceSheetDate": "2026-09-30",
            "ttmRevenueWindowEnd": "2026-09-30",
            "ttmEbitWindowEnd": "2026-09-30",
            "ttmEpsWindowEnd": "2026-09-30",
            "bookValue": 8_200_000_000.0,
            "bookValueDate": "2026-09-30",
            "bookValueLine": "stockholders-equity",
            "evToRevenue": 2.16,
            "evToEbit": 29.16,
            "peRatio": 41.04,
            "ttmEbitda": 3_941_000_000.0,
            "ttmEbitdaWindowEnd": "2026-09-30",
            "evToEbitda": 21.15,
            "forwardPe": 41.81,
            "forwardEps": 36.58893,
            "forwardEpsCurrency": None,
            "forwardEpsFiscalYearEnd": "2026-12-31",
            "forwardEpsAnalystCount": 23,
            "forwardEpsCapturedAt": "2026-12-26T18:23:17.076515Z",
            "estimatedNtmPe": 29.7,
            "estimatedNtmEps": 51.505,
            "estimatedNtmEpsBasis": "GAAP",
            "estimatedNtmEpsCurrency": "USD",
            "estimatedNtmEpsCapturedAt": "2026-12-26T18:23:17.076515Z",
            "estimatedNtmPeAsOf": "2026-12-28",
            "estimatedNtmPriceDate": "2026-12-24",
            "priceToSales": 2.01,
            "priceToBook": 9.46,
            "peBasis": "diluted-eps",
            "priceToFfo": None,
            "priceToAffo": None,
            "ffoPerShare": None,
            "affoPerShare": None,
            "industryContext": {"industry": "Internet Retail", "companyCount": 42},
        }

    def test_normalise_preserves_none_claims_never_zero(self):
        result = normalise_equibles_valuation_multiples(self._multiples_payload(), PROV, ticker="MELI", as_of=AS_OF)
        self.assertTrue(result["available"])
        self.assertIsNone(result["enterprise_value_claims"]["minority_interest"])
        self.assertEqual(result["enterprise_value_claims"]["minority_interest_status"], "None")
        self.assertIsNone(result["multiples"]["price_to_ffo"])
        self.assertEqual(result["multiples"]["ev_to_revenue"], 2.16)
        self.assertEqual(result["enterprise_value"], 83_370_967_699.6)
        self.assertTrue(any("not zero" in item for item in result["limitations"]))

    def test_multiples_fetched_only_in_post_freeze_external_checks(self):
        calls = []

        class _FakeEquibles:
            configured = True

            def remaining_budget(self):
                return 100

            def analyst_estimates(self, ticker, *, as_of=None, limit=100):
                calls.append("analyst_estimates")
                return _FakeResponse({"data": []}, url="https://api.equibles.com/v1/stocks/MELI/analyst-estimates")

            def valuation_multiples(self, ticker):
                calls.append("valuation_multiples")
                return _FakeResponse(self._payload(), url="https://api.equibles.com/v1/stocks/MELI/valuation-multiples")

            def _payload(self):
                return {
                    "ticker": "MELI",
                    "industry": "Internet Retail",
                    "enterpriseValueDefinition": "market cap plus debt minus cash",
                    "enterpriseValueClaims": {"balanceSheetDate": "2026-09-30", "preferredStock": 0, "preferredStockStatus": "reported", "minorityInterest": None, "minorityInterestStatus": "None"},
                    "evToRevenue": 2.16,
                    "marketCapCloseDate": "2026-12-24",
                }

        profile = {"company_id": "meli", "ticker": "MELI", "name": "Mercadolibre", "valuation_currency": "USD", "price": 100.0}
        valuation = {"base_value_per_share": 120.0, "base_equity_value": 1000.0, "base_upside_downside_pct": 0.2, "methods": [], "scenarios": {}}
        frozen_payload = build_frozen_valuation_payload(profile, valuation, AS_OF, include_refused_methods=False)
        frozen = freeze_valuation(copy.deepcopy(frozen_payload), as_of=AS_OF)
        frozen_before = copy.deepcopy(frozen)
        self.assertNotIn("equibles_valuation_multiples", json.dumps(frozen))
        self.assertEqual(calls, [])
        external = fetch_external_analyst_checks(object(), ticker="MELI", fmp_key="", skip_fmp=True, as_of=AS_OF, equibles_client=_FakeEquibles())
        self.assertEqual(calls, ["analyst_estimates", "valuation_multiples"])
        self.assertTrue(external["equibles_valuation_multiples"]["available"])
        self.assertEqual(frozen, frozen_before)


class EstimatesComparisonTests(unittest.TestCase):
    def _estimates_payload(self):
        def row(metric, period, statistic, value, captured, **extra):
            base = {
                "metric": metric, "period": period, "statistic": statistic, "value": str(value), "unit": "USD",
                "capturedAt": captured, "verifiedAt": "2026-12-27T04:54:58Z", "publicationLabel": None,
            }
            base.update(extra)
            return base

        return {
            "snapshotId": "snap-2",
            "capturedAt": "2026-12-24T03:52:36Z",
            "newestCapturedAt": "2026-12-27T04:54:58Z",
            "verifiedAt": "2026-12-27T04:54:58Z",
            "snapshots": [
                {"id": "snap-2", "capturedAt": "2026-12-27T04:54:58Z", "verifiedAt": "2026-12-27T04:54:58Z", "publicationLabel": None},
                {"id": "snap-1", "capturedAt": "2026-12-24T03:52:36Z", "verifiedAt": "2026-12-24T03:52:36Z", "publicationLabel": None},
            ],
            "data": [
                row("Revenue", "FY ending 2027-12-31", "Average", 1_100_000_000, "2026-12-20T00:00:00Z", yearAgo=1_000_000_000, growthPercent=10.0),
                row("Revenue", "FY ending 2027-12-31", "Average", 1_210_000_000, "2026-12-27T00:00:00Z", yearAgo=1_000_000_000, growthPercent=21.0, revisionNote="raised"),
                row("Revenue", "FY ending 2027-12-31", "Low", 1_150_000_000, "2026-12-27T00:00:00Z"),
                row("Revenue", "FY ending 2027-12-31", "High", 1_300_000_000, "2026-12-27T00:00:00Z"),
                row("Revenue", "FY ending 2027-12-31", "Analyst count", 15, "2026-12-27T00:00:00Z", unit="analysts"),
                row("EPS", "FY ending 2027-12-31", "Average", 2.2, "2026-12-27T00:00:00Z", basis="GAAP"),
                row("EPS", "FY ending 2027-12-31", "Low", 2.0, "2026-12-27T00:00:00Z", basis="GAAP"),
                row("EPS", "FY ending 2027-12-31", "High", 2.5, "2026-12-27T00:00:00Z", basis="GAAP"),
                row("EPS", "FY ending 2027-12-31", "Analyst count", 15, "2026-12-27T00:00:00Z", unit="analysts", basis="GAAP"),
            ],
        }

    def test_capture_metadata_and_previous_revision_retained(self):
        estimates = normalise_analyst_estimates(self._estimates_payload(), PROV, as_of=AS_OF)
        self.assertEqual(estimates["snapshot_id"], "snap-2")
        self.assertEqual(estimates["verified_at"], "2026-12-27T04:54:58Z")
        self.assertIsNotNone(estimates["previous_capture"])
        revenue = estimates["annual_revenue"][0]
        self.assertEqual(revenue["snapshot_id"], "snap-2")
        self.assertEqual(revenue["previous_average"], 1_100_000_000.0)
        self.assertEqual(revenue["revision_difference"], 110_000_000.0)

    def test_forward_comparison_revenue_and_eps_without_mutating_forecast(self):
        estimates = normalise_analyst_estimates(self._estimates_payload(), PROV, as_of=AS_OF)
        forecast = {"revenue_growth": [0.15], "eps_diluted": [2.0], "eps_basis": "GAAP"}
        before = copy.deepcopy(forecast)
        comparison = compare_forward_consensus(forecast, estimates, as_of=AS_OF, valuation_currency="USD")
        self.assertEqual(forecast, before)
        self.assertTrue(comparison["available"])
        revenue = comparison["comparisons"][0]
        self.assertEqual(revenue["consensus_range"], {"low": 1_150_000_000.0, "high": 1_300_000_000.0})
        self.assertEqual(revenue["analyst_count"], 15)
        self.assertIn("age_days", revenue)
        self.assertEqual(len(comparison["eps_comparisons"]), 1)
        eps = comparison["eps_comparisons"][0]
        self.assertAlmostEqual(eps["independent_forecast_eps"], 2.0)
        self.assertAlmostEqual(eps["difference"], -0.2)
        self.assertEqual(eps["consensus_eps_basis"], "GAAP")

    def test_eps_basis_mismatch_suppresses_difference(self):
        estimates = normalise_analyst_estimates(self._estimates_payload(), PROV, as_of=AS_OF)
        for row in estimates["annual_eps"]:
            row["basis"] = "Non-GAAP"
        comparison = compare_forward_consensus({"revenue_growth": [], "eps": [2.0], "eps_basis": "GAAP"}, estimates, as_of=AS_OF)
        self.assertEqual(len(comparison["eps_comparisons"]), 1)
        self.assertIsNone(comparison["eps_comparisons"][0]["difference"])
        self.assertEqual(comparison["eps_comparisons"][0]["comparability"], "incompatible_basis")

    def test_no_forecast_eps_path_means_no_eps_comparison(self):
        estimates = normalise_analyst_estimates(self._estimates_payload(), PROV, as_of=AS_OF)
        comparison = compare_forward_consensus({"revenue_growth": [0.15]}, estimates, as_of=AS_OF)
        self.assertEqual(comparison["eps_comparisons"], [])


class ChangeSummaryTests(unittest.TestCase):
    def test_build_change_summary_kpi_guidance_commentary_news(self):
        doc = {
            "ticker": "TEST",
            "kpis": {
                "points": [
                    {
                        "metric_key": "subscribers", "definition": "Subscribers", "value": 100.0, "unit": "count",
                        "accounting_basis": "reported", "period_end": "2025-12-31", "published_at": "2026-02-01",
                    },
                    {
                        "metric_key": "subscribers", "definition": "Subscribers", "value": 120.0, "unit": "count",
                        "accounting_basis": "reported", "period_end": "2026-09-30", "published_at": "2026-11-01",
                    },
                    {"metric_key": "single", "definition": "Single series", "value": 5.0, "unit": "count", "accounting_basis": "reported", "period_end": "2026-09-30"},
                ]
            },
            "guidance": {
                "scorecard": [
                    {
                        "metric": "Revenue",
                        "period": "FY ending 2027-12-31",
                        "basis": "GAAP",
                        "unit": "USD millions",
                        "original": {"filed_date": "2026-01-20", "low": 900.0, "high": 1000.0, "midpoint": 950.0},
                        "current": {"filed_date": "2026-12-10", "low": 980.0, "high": 1020.0, "midpoint": 1000.0},
                        "revision_count": 1,
                        "actual": 1010.0,
                        "actual_verdict": "met",
                        "evidence_ids": ["equ-guidance-1"],
                    }
                ]
            },
            "transcript": {
                "call_date": "2026-12-09",
                "fiscal_year": 2026,
                "fiscal_quarter": 4,
                "excerpts": [{"speaker": "CEO", "speaker_role": "Chief Executive Officer", "section": "Prepared remarks", "excerpt": "Demand remained strong.", "evidence_id": "equ-tr-1"}],
            },
            "ir_news": {
                "items": [
                    {"published_at": "2026-12-20T00:00:00Z", "title": "New release", "url": "https://example.test/news", "summary": None, "document_id": "doc-news-1"}
                ]
            },
        }
        summary = build_change_summary(doc, AS_OF)
        kpi = summary["operating_kpi_changes"][0]
        self.assertEqual(kpi["kind"], "operating_kpi_change")
        self.assertEqual(kpi["change"], 20.0)
        self.assertAlmostEqual(kpi["change_percent"], 0.2)
        self.assertIn("cause is not established", kpi["interpretation"])
        guidance = summary["guidance_revisions"][0]
        self.assertEqual(guidance["previous"]["midpoint"], 950.0)
        self.assertEqual(guidance["current"]["midpoint"], 1000.0)
        self.assertEqual(guidance["change"], 50.0)
        self.assertEqual(guidance["actual_verdict"], "met")
        self.assertEqual(summary["management_commentary"][0]["kind"], "management_commentary")
        self.assertEqual(summary["ir_news"][0]["kind"], "ir_news")
        self.assertTrue(any("missing prior period" in item for item in summary["limitations"]))


class CapitalAllocationTests(unittest.TestCase):
    def test_augment_per_share_economics_without_mutating_input(self):
        capital = {
            "available": True,
            "totals": {"buybacks": 300.0, "sbc": 100.0},
            "share_evolution": {"first_period": "2023-12-31", "last_period": "2025-12-31", "net_reduction_pct": 0.05},
            "forecast": {"expected_return": 0.1},
        }
        before = copy.deepcopy(capital)
        equibles_doc = {
            "as_of": AS_OF.date().isoformat(),
            "shareholder_returns": {
                "buybacks": {"authorized_amount": 500.0, "authorized_unit": "USD millions", "executed_history_added": 2, "remaining_authorized_amount": None},
                "atm_programs": {
                    "programs": [{"capacity_amount": 100.0, "sold_amount": 10.0, "remaining_amount": 90.0, "currency": "USD"}],
                    "summary": {},
                },
            },
        }
        result = augment_capital_allocation_with_equibles(capital, equibles_doc, None)
        self.assertNotIn("equibles_per_share_economics", capital)
        record = result["equibles_per_share_economics"]
        self.assertEqual(record["buybacks_total"], 300.0)
        self.assertEqual(record["buybacks_minus_sbc"], 200.0)
        self.assertEqual(record["buybacks_over_sbc"], 3.0)
        self.assertEqual(record["atm_programs"]["sold_amounts_disclosed"], [10.0])
        self.assertTrue(any("authorizations are not executed" in item for item in record["observations"]))
        self.assertEqual(result["forecast"], before["forecast"])

    def test_no_share_reduction_claim_without_share_evidence(self):
        result = augment_capital_allocation_with_equibles({"totals": {"buybacks": 300.0, "sbc": None}, "share_evolution": None}, {}, None)
        record = result["equibles_per_share_economics"]
        self.assertIsNone(record["buybacks_over_sbc"])
        self.assertTrue(any("not described as a net share-count reduction" in item for item in record["limitations"]))


class _AcquireTransport:
    def __init__(self, calls, *, transcript_pages=2, bounded=False):
        self.calls = calls
        self.transcript_pages = transcript_pages
        self.bounded = bounded

    def request(self, method, url, headers, body, timeout):
        self.calls.append(url)
        payload = self._payload_for(url)
        return 200, "application/json", json.dumps(payload).encode("utf-8"), {"X-RateLimit-Remaining": "70", "X-RateLimit-Limit": "100"}

    def _payload_for(self, url):
        if "/revenue-breakdown" in url:
            return {"ticker": "TEST", "segments": {"periodEnds": [], "members": []}, "geographies": {"periodEnds": [], "members": []}, "consolidatedRevenue": []}
        if "/stocks/TEST/kpis" in url:
            return {"data": [{"name": "Subscribers", "metricKey": "subscribers", "unit": "count", "points": [
                {"value": 100, "periodEnd": "2025-12-31", "filedDate": "2026-02-01", "isAnnual": True, "periodCadence": "Annual"},
                {"value": 120, "periodEnd": "2026-09-30", "filedDate": "2026-11-01", "isAnnual": False, "periodCadence": "Quarterly"},
            ]}]}
        if "/guidance" in url:
            return {"data": [{
                "filedDate": "2026-12-09", "form": "Earnings Call", "documentId": "doc-g", "metric": "Revenue",
                "metricKind": "Revenue", "period": "FY ending 2027-12-31", "low": 900.0, "high": 1000.0,
                "midpoint": 950.0, "unit": "USD millions", "basis": "GAAP", "quote": "Revenue guidance 900 to 1000.",
                "periodEnded": "2027-12-31",
            }]}
        if "/dividends" in url:
            return {"data": []}
        if "/splits" in url:
            return {"data": []}
        if "/buyback-programs" in url:
            return {"programs": [], "annualHistory": []}
        if "/financial-statements/balance" in url:
            return _stmt_payload([
                _line("Cash & Cash Equivalents", 3e8, period_end="2025-12-31", filed="2026-01-15", periodStart="2025-01-01"),
                _line("Short-Term Investments", 5e7, period_end="2025-12-31", filed="2026-01-15", periodStart="2025-01-01"),
            ])
        if "/financial-statements/" in url:
            return {"ticker": "TEST", "data": []}
        if "/non-gaap-bridge" in url:
            return {"data": [{
                "nonGaapMetricName": "Adjusted EBITDA", "gaapMetricName": "Net income", "period": "FY2025",
                "periodEnded": "2025-12-31", "nonGaapValue": 150.0, "gaapValue": 100.0, "unit": "USD",
                "basis": "non-GAAP", "adjustments": [{"label": "SBC", "amount": 50.0}],
                "filedDate": "2026-02-01", "form": "10-K", "documentId": "doc-ng",
            }]}
        if "/atm-programs" in url:
            return {"ticker": "TEST", "programs": [{
                "announcedDate": "2026-05-07", "capacity": 100_000_000.0, "currency": "USD",
                "soldAmount": 10_000_000.0, "soldAsOf": "2026-06-30", "remainingAmount": 90_000_000.0,
                "remainingAsOf": "2026-06-30", "lastObservedFiledDate": "2026-08-06", "latestForm": "10-Q",
            }]}
        if "/insider-ownership" in url:
            return {"data": [{"insiderName": "A", "role": "CEO", "sharesOwned": 1000, "lastTransactionDate": "2026-01-02"}]}
        if "/executive-compensation" in url:
            return {"ticker": "TEST", "years": [{"fiscalYear": 2025, "executives": [{"fullName": "CEO", "role": "CEO", "salary": 100.0, "stockAwards": 700.0, "total": 1000.0}]}]}
        if "/shareholder-votes" in url:
            return {"ticker": "TEST", "status": "available", "data": [{
                "meetingDate": "2026-04-22",
                "filings": [{"source": {"documentId": "doc-v", "form": "8-K", "filedDate": "2026-04-24"}, "proposals": [{"number": "1", "title": "Elect", "outcome": "passed", "votesFor": 10}]}],
            }]}
        if "/insider-transactions" in url:
            return {"data": [], "meta": {"hasMore": False}}
        if "/investor-events" in url:
            return {"data": [{
                "id": "evt1", "eventType": "EarningsCall", "title": "Q4 FY2026 earnings call",
                "callDate": "2026-12-09T22:00:00+00:00", "fiscalYear": 2026, "fiscalQuarter": 4,
                "hasTranscript": True, "transcriptTurnCount": 3,
            }]}
        if "/earnings-calls/2026/4/speakers" in url:
            is_second_page = "offset=200" in url
            has_more = True if self.bounded else not is_second_page
            turns = [{
                "speakerName": "CEO", "speakerRole": "Chief Executive Officer",
                "text": f"Turn text page {'2' if is_second_page else '1'} demand remained strong.",
            }]
            return {"fiscalYear": 2026, "fiscalQuarter": 4, "callDate": "2026-12-09T22:00:00+00:00", "totalTurnCount": 99 if self.bounded else 2, "hasMore": has_more, "data": turns}
        if "/ir-news" in url:
            return {
                "coverage": {"status": "scraped"},
                "data": [{
                    "publishedAt": "2026-12-20T00:00:00Z", "title": "Issuer release",
                    "url": "https://example.test/news", "summary": None, "documentId": "doc-news",
                }],
                "meta": {"limit": 10, "offset": 0, "count": 1, "hasMore": False},
            }
        if "/debt-profile" in url:
            return {
                "instruments": [{
                    "instrumentType": "SeniorNotes", "instrumentReference": "2030 notes", "legalIssuer": "Test Corp",
                    "outstandingPrincipal": 500_000_000, "carryingAmount": 495_000_000, "outstandingPrincipalAsOf": "2026-09-30",
                    "currency": "USD", "maturityDate": "2030-06-15", "status": "Active",
                    "covenants": ["Net leverage ratio must not exceed 4.0x"],
                }],
                "reportedBalances": [],
                "coverage": {"read_limit_reached": False, "unprocessedInstruments": 0},
            }
        if "/earnings-briefs" in url:
            return {"data": [{"fiscalYear": 2026, "fiscalQuarter": 4, "callDate": "2026-12-09", "tldr": "Demand remained strong."}]}
        if "/customer-concentration" in url or "/going-concern" in url:
            return {"data": []}
        if "/valuation-multiples" in url:
            raise AssertionError("valuation multiples must not be fetched during evidence acquisition")
        raise AssertionError(f"unexpected URL {url}")


def _acquire_package():
    return {
        "ticker": "TEST",
        "reporting_currency": "USD",
        "company_inputs": {
            "company_id": "test",
            "ticker": "TEST",
            "reporting_currency": "USD",
            "unit": "USD_M",
            "actuals": {
                "revenue": 1000.0,
                "operating_income": 200.0,
                "net_income": 150.0,
                "operating_cash_flow": 220.0,
                "capex": 80.0,
            },
            "claim_evidence": {},
            "history": [],
            "source_urls": {},
            "segment_financials": [],
            "geography_revenue": [],
        },
        "segment_financials": [],
        "geography_revenue": [],
    }


class FullAcquisitionTests(unittest.TestCase):
    def _run_acquire(self, tmp: Path, calls: list[str], *, depth="standard", bounded=False):
        from invest.analysis.equibles import acquire_equibles_evidence

        transport = _AcquireTransport(calls, bounded=bounded)
        http = CachedHttpClient(transport=transport, cache_dir=tmp / "http", quota_path=tmp / "quotas.json", metrics_path=tmp / "metrics.json", min_interval_seconds=0, clock=lambda: AS_OF)
        package = _acquire_package()
        document = {
            "ticker": "TEST",
            "as_of": AS_OF.isoformat(),
            "identity": {"ticker": "TEST", "slug": "test", "reporting_currency": "USD"},
            "financial_package": package,
        }
        with patch.dict(os.environ, {"EQUIBLES_API_KEY": "eq_test_secret", "EQUIBLES_ENABLED": "true"}):
            result = acquire_equibles_evidence(document=document, identity={"slug": "test", "ticker": "TEST"}, http=http, ticker="TEST", as_of=AS_OF, depth=depth)
        return result, document, package

    def test_standard_acquire_covers_plus_endpoints_and_warm_replay_is_free(self):
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            calls: list[str] = []
            result, document, package = self._run_acquire(tmp, calls)
            joined = "\n".join(calls)
            self.assertIn("maxReleases=8", joined)
            self.assertIn("/financial-statements/balance", joined)
            self.assertNotIn("/financial-statements/income", joined)
            self.assertNotIn("/financial-statements/cashflow", joined)
            self.assertIn("/non-gaap-bridge", joined)
            self.assertIn("/atm-programs", joined)
            self.assertIn("/insider-ownership", joined)
            self.assertIn("/executive-compensation", joined)
            self.assertIn("/shareholder-votes", joined)
            self.assertIn("/ir-news", joined)
            self.assertNotIn("valuation-multiples", joined)
            eq = document["equibles"]
            self.assertIn("short_term_investments", eq["financial_statements"]["statements"]["balance"]["accepted_actuals"])
            self.assertEqual(package["company_inputs"]["actuals"]["short_term_investments"], 50.0)
            self.assertEqual(eq["non_gaap"]["rows"][0]["non_gaap_metric"], "Adjusted EBITDA")
            self.assertEqual(eq["shareholder_returns"]["atm_programs"]["programs"][0]["sold_amount"], 10_000_000.0)
            self.assertIn("insider_ownership", eq["governance"])
            self.assertIn("executive_compensation", eq["governance"])
            self.assertIn("shareholder_votes", eq["governance"])
            self.assertEqual(eq["ir_news"]["items"][0]["title"], "Issuer release")
            self.assertEqual(eq["transcript"]["pages_fetched"], 2)
            self.assertEqual(eq["transcript"]["turns_fetched"], 2)
            self.assertIn("scorecard", eq["guidance"]["summary"])
            self.assertIn("change_summary", eq)
            self.assertNotIn("eq_test_secret", json.dumps(eq))
            kinds = {row["kind"] for row in result["evidence"]}
            self.assertIn("equibles_non_gaap_reconciliation", kinds)
            self.assertIn("equibles_atm_program", kinds)
            self.assertIn("provider_ir_news", kinds)
            # Warm replay: identical requests are served from cache, zero new calls.
            calls.clear()
            self._run_acquire(tmp, calls)
            self.assertEqual(calls, [])

    def test_deep_acquire_adds_debt_earnings_briefs_and_bounded_transcript(self):
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            calls: list[str] = []
            result, document, _package = self._run_acquire(tmp, calls, depth="deep", bounded=True)
            eq = document["equibles"]
            self.assertIn("maturity_schedule", eq["debt_profile"])
            self.assertEqual(eq["debt_profile"]["maturity_schedule"][0]["year"], 2030)
            self.assertEqual(eq["transcript"]["pages_fetched"], 3)
            self.assertTrue(any("truncated" in item for item in eq["transcript"]["limitations"]))
            kinds = {row["kind"] for row in result["evidence"]}
            self.assertIn("equibles_debt_observation", kinds)
            self.assertIn("provider_earnings_brief", kinds)
            speaker_calls = [url for url in calls if "/speakers" in url]
            self.assertEqual(len(speaker_calls), 3)

    def test_stage_reports_plus_downstream_consumption_and_forecast_isolation(self):
        from invest.dev.stages import stage_equibles_evidence

        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            result, document, _package = self._run_acquire(tmp, [])
            document["evidence"] = result["evidence"]
            document["capital_allocation"] = {"equibles_per_share_economics": {"available": True}}
            document["external_comparison"] = {
                "equibles_estimates": {},
                "forward_consensus_comparison": {"available": True, "eps_comparisons": [{"metric": "eps"}]},
                "equibles_valuation_multiples": {"available": True, "limitations": []},
            }
            stage = stage_equibles_evidence(document)
            changes = stage["outputs"]["downstream_changes"]
            self.assertIn("short_term_investments", changes["statement_accepted_actuals"])
            self.assertEqual(changes["non_gaap_rows"], 1)
            self.assertEqual(changes["atm_programs"], 1)
            self.assertEqual(changes["insider_ownership_rows"], 1)
            self.assertEqual(changes["executive_compensation_years"], 1)
            self.assertEqual(changes["shareholder_vote_meetings"], 1)
            self.assertEqual(changes["ir_news_items"], 1)
            self.assertEqual(changes["change_summary_items"], 2)
            self.assertTrue(changes["valuation_multiples_context_available"])
            self.assertEqual(changes["forward_consensus_eps_comparisons"], 1)
            self.assertTrue(changes["equibles_per_share_economics_available"])
            checks = {row["check"]: row["status"] for row in stage["validation"]["checks"]}
            self.assertEqual(checks["production_downstream_consumption"], "pass")
            self.assertEqual(checks["non_gaap_recurring_adjustments_disclosed"], "pass")
            self.assertEqual(checks["valuation_multiples_post_freeze_context_only"], "pass")


if __name__ == "__main__":
    unittest.main()
