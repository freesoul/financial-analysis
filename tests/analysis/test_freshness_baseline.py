"""Tests for updating the analytical baseline from post-anchor earnings releases (7.2G R4)."""

from __future__ import annotations

import unittest
from datetime import UTC, datetime
from unittest.mock import patch

from invest.analysis import financials
from invest.analysis.financials import _financial_freshness, _foreign_6k_interim, _parse_earnings_release_bridge

EARNINGS_HTML = """<html><body>
<h1>ACME Reports Third Quarter 2026 Results</h1>
<p>In millions, except per share data.</p>
<table>
<tr><th></th><th>Three Months Ended Sep 30, 2026</th><th>Sep 30, 2025</th><th>Nine Months Ended Sep 30, 2026</th><th>Sep 30, 2025</th></tr>
<tr><td>Total revenues</td><td>28,000</td><td>25,000</td><td>78,000</td><td>70,000</td></tr>
<tr><td>Operating income</td><td>6,500</td><td>5,500</td><td>18,000</td><td>15,000</td></tr>
<tr><td>Net income</td><td>4,500</td><td>3,800</td><td>12,000</td><td>10,000</td></tr>
<tr><td>Net cash provided by operating activities</td><td>5,000</td><td>4,000</td><td>14,000</td><td>11,000</td></tr>
</table>
</body></html>"""

MATERIAL_HTML = """<html><body>
<h1>ACME Reports Third Quarter 2026 Results</h1>
<p>In millions.</p>
<table>
<tr><th></th><th>Three Months Ended Sep 30, 2026</th><th>Sep 30, 2025</th><th>Nine Months Ended Sep 30, 2026</th><th>Sep 30, 2025</th></tr>
<tr><td>Total revenues</td><td>40,000</td><td>20,000</td><td>100,000</td><td>60,000</td></tr>
<tr><td>Operating income</td><td>10,000</td><td>5,000</td><td>25,000</td><td>15,000</td></tr>
<tr><td>Net income</td><td>5,000</td><td>2,000</td><td>12,000</td><td>7,000</td></tr>
</table>
</body></html>"""

NO_TABLE_HTML = """<html><body><h1>ACME announces results</h1><p>Revenue grew strongly this quarter.</p></body></html>"""

THOUSANDS_HTML = """<html><body>
<h1>ACME Reports Third Quarter 2026 Results</h1>
<p>In thousands, except per share data.</p>
<table>
<tr><th></th><th>Three Months Ended Sep 30, 2026</th><th>Sep 30, 2025</th><th>Nine Months Ended Sep 30, 2026</th><th>Sep 30, 2025</th></tr>
<tr><td>Total revenues</td><td>28,000,000</td><td>25,000,000</td><td>78,000,000</td><td>70,000,000</td></tr>
<tr><td>Operating income</td><td>6,500,000</td><td>5,500,000</td><td>18,000,000</td><td>15,000,000</td></tr>
<tr><td>Net income</td><td>4,500,000</td><td>3,800,000</td><td>12,000,000</td><td>10,000,000</td></tr>
</table>
</body></html>"""

# "In millions" is only in the headline area, far outside the bounded statement window.
NO_LOCAL_UNIT_HTML = (
    """<html><body>
<h1>ACME Reports Third Quarter 2026 Results</h1>
<p>In millions, except per share data.</p>
<p>"""
    + ("The company continued to invest in its operations during the period. " * 70)
    + """</p>
<table>
<tr><th></th><th>Three Months Ended Sep 30, 2026</th><th>Sep 30, 2025</th><th>Nine Months Ended Sep 30, 2026</th><th>Sep 30, 2025</th></tr>
<tr><td>Total revenues</td><td>28,000</td><td>25,000</td><td>78,000</td><td>70,000</td></tr>
<tr><td>Operating income</td><td>6,500</td><td>5,500</td><td>18,000</td><td>15,000</td></tr>
<tr><td>Net income</td><td>4,500</td><td>3,800</td><td>12,000</td><td>10,000</td></tr>
</table>
</body></html>"""
)

# Two annual columns, but the release discusses the first quarter and repeats a post-anchor
# period elsewhere; neither may turn this annual statement into a quarterly bridge.
ANNUAL_TWO_COLUMN_HTML = """<html><body>
<h1>ACME Reports First Quarter 2026 Results</h1>
<p>In millions, except per share data.</p>
<p>Three Months Ended March 31, 2026</p>
<table>
<tr><th></th><th>Year Ended Dec 31, 2026</th><th>Year Ended Dec 31, 2025</th></tr>
<tr><td>Total revenues</td><td>28,000</td><td>25,000</td></tr>
<tr><td>Operating income</td><td>6,500</td><td>5,500</td></tr>
<tr><td>Net income</td><td>4,500</td><td>3,800</td></tr>
</table>
</body></html>"""

AMBIGUOUS_UNIT_HTML = EARNINGS_HTML.replace("In millions, except per share data.", "In millions, except per share data. DKK thousands.")

Q1_QUARTERLY_HTML = """<html><body>
<h1>ACME Reports First Quarter 2026 Results</h1>
<p>In millions.</p>
<p>Three Months Ended March 31, 2026 March 31, 2025</p>
<p>Total revenues 30,000 27,000</p>
<p>Operating income 7,000 6,000</p>
<p>Net income 5,000 4,000</p>
</body></html>"""

Q2_QUARTERLY_HTML = """<html><body>
<h1>ACME Reports Second Quarter 2026 Results</h1>
<p>In millions.</p>
<p>Three Months Ended June 30, 2026 June 30, 2025</p>
<p>Total revenues 31,000 28,000</p>
<p>Operating income 7,500 6,500</p>
<p>Net income 5,200 4,400</p>
</body></html>"""

SIX_K_HTML = """<html><body>
<p>Three months ended September 30, 2026</p>
<p>Nine months ended September 30, 2026</p>
<p>Sep 30, 2026 Sep 30, 2025 Sep 30, 2026 Sep 30, 2025</p>
<p>Total net sales 11,662.0 7,516.0 29,755.4 22,949.2</p>
<p>Income from operations 5,000.0 4,000.0 13,000.0 11,000.0</p>
<p>Net income 4,000.0 3,000.0 10,000.0 8,000.0</p>
</body></html>"""


class _FakeResponse:
    def __init__(self, status=200, payload=None, body=b"", sha256="fake", retrieved_at="2026-11-05T21:05:00Z"):
        self.status = status
        self.payload = payload
        self.body = body
        self.sha256 = sha256
        self.retrieved_at = retrieved_at

    def json(self):
        """Return the stubbed JSON payload."""
        return self.payload


class _FakeSec:
    def __init__(self, submissions, facts=None, documents=None, default_document=None):
        self.submissions = submissions
        self.facts = facts or {"facts": {}}
        self.documents = documents or {}
        self.default_document = default_document

    def fetch_submissions(self, _cik):
        """Return the stubbed submissions payload and response."""
        return self.submissions, _FakeResponse(payload=self.submissions, sha256="submissions")

    def fetch_companyfacts(self, _cik):
        """Return the stubbed companyfacts payload and response."""
        return self.facts, _FakeResponse(payload=self.facts, sha256="facts")

    def fetch_filing_document(self, _cik, _accession, document):
        """Return the requested stubbed filing document and response."""
        body = self.documents.get(document, self.default_document)
        if body is None:
            body = next(iter(self.documents.values()), "<html><body>no document</body></html>")
        encoded = body.encode("utf-8")
        return encoded, _FakeResponse(body=encoded)


class _FakeHttp:
    def __init__(self, index_payload=None):
        self.index_payload = index_payload

    def get(self, _url, headers=None):  # pylint: disable=unused-argument
        """Return the stubbed index payload or a 404 response."""
        if self.index_payload is not None:
            return _FakeResponse(payload=self.index_payload)
        return _FakeResponse(status=404)


def _submissions(include_release=True):
    forms = ["10-K"]
    accessions = ["0001234567-26-000001"]
    filing_dates = ["2026-02-20"]
    report_dates = ["2025-12-31"]
    accepted = ["2026-02-20T21:00:00Z"]
    documents = ["acme-10k.htm"]
    items = [""]
    if include_release:
        forms.append("8-K")
        accessions.append("0001234567-26-000123")
        filing_dates.append("2026-11-05")
        report_dates.append("2026-11-05")
        accepted.append("2026-11-05T21:00:00Z")
        documents.append("press-release.htm")
        items.append("2.02,9.01")
    return {
        "cik": "1234567",
        "entity_name": "Acme Corp",
        "filings": {
            "recent": {
                "form": forms,
                "accessionNumber": accessions,
                "filingDate": filing_dates,
                "reportDate": report_dates,
                "acceptanceDateTime": accepted,
                "primaryDocument": documents,
                "items": items,
                "isXBRL": [1] * len(forms),
            }
        },
    }


def _annual_filing():
    return {
        "form": "10-K",
        "report_date": "2025-12-31",
        "filing_date": "2026-02-20",
        "accession": "0001234567-26-000001",
        "primary_document": "acme-10k.htm",
        "accepted_at": "2026-02-20T21:00:00Z",
        "items": "",
    }


def _inputs():
    return {
        "company_id": "acme",
        "ticker": "ACME",
        "cik": "1234567",
        "entity_name": "Acme Corp",
        "reporting_currency": "USD",
        "unit": "USD_m",
        "annual_filing": _annual_filing(),
        "actuals": {
            "revenue": 100000.0,
            "operating_income": 20000.0,
            "net_income": 15000.0,
            "operating_cash_flow": 18000.0,
            "capex": 5000.0,
            "cash_and_equivalents": 12000.0,
            "total_debt": 20000.0,
            "diluted_shares": 1000.0,
            "shares_outstanding": 1000.0,
            "cash_tax_rate": 0.21,
            "depreciation_amortization": 3000.0,
            "sbc": 1500.0,
        },
        "missing_metrics": [],
        "stale_metrics": {},
        "source_digests": {},
    }


def _ten_q_facts():
    def record(value, start, end, filed, accession):
        return {"val": value, "start": start, "end": end, "filed": filed, "form": "10-Q", "unit": "USD", "accn": accession}

    return {
        "facts": {
            "us-gaap": {
                "RevenueFromContractWithCustomerExcludingAssessedTax": {
                    "units": {
                        "USD": [
                            record(50e9, "2026-01-01", "2026-06-30", "2026-08-01", "q2"),
                            record(45e9, "2025-01-01", "2025-06-30", "2025-08-01", "q2-prior"),
                        ]
                    }
                },
                "OperatingIncomeLoss": {
                    "units": {
                        "USD": [
                            record(11e9, "2026-01-01", "2026-06-30", "2026-08-01", "q2"),
                            record(9.5e9, "2025-01-01", "2025-06-30", "2025-08-01", "q2-prior"),
                        ]
                    }
                },
                "NetIncomeLoss": {
                    "units": {
                        "USD": [
                            record(8e9, "2026-01-01", "2026-06-30", "2026-08-01", "q2"),
                            record(7e9, "2025-01-01", "2025-06-30", "2025-08-01", "q2-prior"),
                        ]
                    }
                },
            }
        }
    }


def _empty_fmp():
    return {"income_annual": None, "balance_annual": None, "cashflow_annual": None, "income_quarterly": None, "errors": {}}


def _release_filing():
    return {
        "form": "8-K",
        "filing_date": "2026-11-05",
        "accepted_at": "2026-11-05T21:00:00Z",
        "accession": "0001234567-26-000123",
        "primary_document": "press-release.htm",
        "document": "press-release.htm",
        "items": "2.02,9.01",
    }


class EarningsReleaseBridgeParsingTests(unittest.TestCase):
    """Deterministic parsing of post-anchor 8-K/6-K earnings releases."""

    def _parse(self, html, *, as_of=None, release=None):
        sec = _FakeSec(_submissions(), default_document=html)
        return _parse_earnings_release_bridge(
            sec,
            _FakeHttp(),
            "1234567",
            release or _release_filing(),
            _annual_filing(),
            {"revenue": 100000.0, "operating_income": 20000.0, "net_income": 15000.0, "operating_cash_flow": 18000.0},
            as_of or datetime(2026, 11, 15, tzinfo=UTC),
            "USD",
        )

    def test_annual_plus_ytd_bridge_is_hand_verifiable(self):
        result = self._parse(EARNINGS_HTML)
        self.assertTrue(result["available"])
        self.assertTrue(result["ttm_supersedes_annual"])
        self.assertTrue(result["unaudited"])
        self.assertTrue(result["preliminary"])
        self.assertEqual(result["source"], financials.EARNINGS_RELEASE_SOURCE)
        self.assertEqual(result["ttm"]["period_end"], "2026-09-30")
        self.assertAlmostEqual(result["ttm"]["revenue_m"], 108000.0)  # 100000 + 78000 - 70000
        self.assertAlmostEqual(result["ttm"]["operating_income_m"], 23000.0)  # 20000 + 18000 - 15000
        self.assertAlmostEqual(result["ttm"]["net_income_m"], 17000.0)  # 15000 + 12000 - 10000
        self.assertAlmostEqual(result["ttm"]["operating_cash_flow_m"], 21000.0)  # 18000 + 14000 - 11000
        self.assertEqual(result["latest_quarter"]["date"], "2026-09-30")
        self.assertAlmostEqual(result["latest_quarter"]["revenue_m"], 28000.0)
        reconciliation = {row["metric"]: row for row in result["reconciliation"]}
        self.assertAlmostEqual(reconciliation["revenue"]["relative_difference"], 0.08, places=6)
        self.assertAlmostEqual(reconciliation["operating_income"]["relative_difference"], 0.15, places=6)
        self.assertFalse(result["material_discrepancy"])

    def test_no_reliable_table_returns_unavailable(self):
        result = self._parse(NO_TABLE_HTML)
        self.assertFalse(result["available"])
        self.assertFalse(result["ttm_supersedes_annual"])
        self.assertIn("no reliable income-statement bridge", result["reason"])
        self.assertNotIn("filing", result)

    def test_release_after_as_of_is_ignored(self):
        future_release = {**_release_filing(), "filing_date": "2026-12-09", "accepted_at": "2026-12-09T21:00:00Z"}
        result = self._parse(EARNINGS_HTML, as_of=datetime(2026, 12, 1, tzinfo=UTC), release=future_release)
        self.assertFalse(result["available"])
        self.assertEqual(result["reason"], "release_not_yet_accepted_as_of")

    def test_quarterly_only_bridge_requires_first_quarter_and_never_mislabels_annual(self):
        q1 = self._parse(Q1_QUARTERLY_HTML)
        self.assertTrue(q1["available"])
        self.assertAlmostEqual(q1["ttm"]["revenue_m"], 103000.0)  # 100000 + 30000 - 27000
        self.assertAlmostEqual(q1["ttm"]["operating_income_m"], 21000.0)  # 20000 + 7000 - 6000
        self.assertIsNone(q1["ttm"]["ytd_current"])
        self.assertIsNotNone(q1["ttm"]["quarter_current"])
        self.assertNotEqual(q1["ttm"]["revenue_m"], 100000.0)

        q2 = self._parse(Q2_QUARTERLY_HTML)
        self.assertFalse(q2["available"])
        self.assertIsNone(q2["ttm"])
        self.assertIn("no reliable income-statement bridge", q2["reason"])

    def test_material_discrepancy_is_flagged_not_hidden(self):
        result = self._parse(MATERIAL_HTML)
        self.assertTrue(result["available"])
        self.assertAlmostEqual(result["ttm"]["revenue_m"], 140000.0)  # 100000 + 100000 - 60000
        self.assertAlmostEqual(result["ttm"]["operating_income_m"], 30000.0)  # 20000 + 25000 - 15000
        self.assertTrue(result["material_discrepancy"])
        self.assertTrue(result["requires_review"])
        self.assertEqual(sorted(result["material_metrics"]), ["operating_income", "revenue"])
        self.assertIn("material reconciliation discrepancy", result["note"].lower())

    def test_statement_local_unit_marker_is_required_and_diagnostics_recorded(self):
        result = self._parse(EARNINGS_HTML)
        self.assertTrue(result["available"])
        self.assertTrue(result["unit_statement_local"])
        self.assertFalse(result["unit_ambiguous"])
        self.assertFalse(result["units_assumed_millions"])
        self.assertEqual(result["scale_to_millions"], 1.0)
        self.assertEqual(result["document_text_units"], "millions")

    def test_units_far_from_statement_are_refused(self):
        result = self._parse(NO_LOCAL_UNIT_HTML)
        self.assertFalse(result["available"])
        self.assertFalse(result["ttm_supersedes_annual"])
        self.assertIsNone(result["ttm"])
        self.assertEqual(result["reason"], "unit_not_statement_local")
        self.assertFalse(result["unit_statement_local"])
        self.assertFalse(result["units_assumed_millions"])

    def test_ambiguous_statement_units_are_refused(self):
        result = self._parse(AMBIGUOUS_UNIT_HTML)
        self.assertFalse(result["available"])
        self.assertFalse(result["ttm_supersedes_annual"])
        self.assertEqual(result["reason"], "unit_ambiguous")
        self.assertTrue(result["unit_ambiguous"])
        self.assertTrue(result["units_assumed_millions"])

    def test_statement_in_thousands_is_scaled_to_millions(self):
        result = self._parse(THOUSANDS_HTML)
        self.assertTrue(result["available"])
        self.assertEqual(result["scale_to_millions"], 0.001)
        self.assertEqual(result["document_text_units"], "thousands")
        self.assertAlmostEqual(result["ttm"]["revenue_m"], 108000.0)  # 100000 + 78000 - 70000
        self.assertAlmostEqual(result["ttm"]["operating_income_m"], 23000.0)  # 20000 + 18000 - 15000
        self.assertAlmostEqual(result["ttm"]["net_income_m"], 17000.0)  # 15000 + 12000 - 10000

    def test_two_column_annual_statement_is_periodicity_ambiguous(self):
        result = self._parse(ANNUAL_TWO_COLUMN_HTML)
        self.assertFalse(result["available"])
        self.assertFalse(result["ttm_supersedes_annual"])
        self.assertIsNone(result["ttm"])
        self.assertEqual(result["reason"], "periodicity_ambiguous")


class _AcquireHarness(unittest.TestCase):
    def _run_acquire(self, *, release_html=None, include_release=True, facts=None, fmp=None, as_of=None):
        inputs = _inputs()
        sec = _FakeSec(_submissions(include_release=include_release), facts=facts or {"facts": {}}, default_document=release_html)
        with (
            patch.object(financials, "SecEdgarClient", return_value=sec),
            patch.object(financials, "extract_sec_company_inputs", return_value=inputs),
            patch.object(financials, "extract_annual_history", return_value=[]),
            patch.object(financials, "_fetch_fmp_statements", return_value=fmp or _empty_fmp()),
        ):
            return financials.acquire_financial_package(
                ticker="ACME",
                cik="1234567",
                identity_name="Acme Corp",
                market={"price": 10.0, "price_currency": "USD", "market_cap": 10_000_000_000, "currency": "USD", "sector": "Technology"},
                http=_FakeHttp(),
                as_of=as_of or datetime(2026, 11, 15, tzinfo=UTC),
                reporting_currency_override="USD",
            )


class AcquirePreliminaryBaselineTests(_AcquireHarness):
    """Acquire-level application of a parsed preliminary bridge."""

    def test_annual_accounting_tables_reach_package_actuals_and_provenance(self):
        filing = """<h2>Content assets (in thousands)</h2><table>
        <tr><th>Year ended December 31</th><th>2025</th><th>2024</th></tr>
        <tr><td>Additions to content assets</td><td>4,235,454</td><td>4,002,744</td></tr>
        <tr><td>Amortization of content assets</td><td>3,000,000</td><td>2,900,000</td></tr></table>"""
        package = self._run_acquire(release_html=filing, include_release=False)
        self.assertAlmostEqual(package["company_inputs"]["actuals"]["content_production"], 4235.454)
        provenance = package["financial_data_quality"]["accounting_table_provenance"]["observations"]
        self.assertIn("acme-10k.htm", provenance[0]["locator"])

    def test_preliminary_bridge_updates_actuals_and_labels(self):
        package = self._run_acquire(release_html=EARNINGS_HTML)
        actuals = package["company_inputs"]["actuals"]
        quality = package["financial_data_quality"]
        self.assertAlmostEqual(actuals["revenue"], 108000.0)
        self.assertAlmostEqual(actuals["operating_income"], 23000.0)
        self.assertAlmostEqual(actuals["net_income"], 17000.0)
        self.assertAlmostEqual(actuals["operating_cash_flow"], 21000.0)
        self.assertEqual(quality["anchor_basis"], "ttm_income_from_earnings_release_preliminary")
        self.assertEqual(quality["metric_periods"]["revenue"], "ttm_preliminary")
        self.assertEqual(quality["metric_periods"]["operating_income"], "ttm_preliminary")
        self.assertEqual(quality["metric_periods"]["net_income"], "ttm_preliminary")
        self.assertEqual(quality["metric_periods"]["operating_cash_flow"], "ttm_preliminary")
        self.assertEqual(quality["metric_periods"]["capex"], "annual")
        self.assertEqual(quality["financial_freshness"]["status"], "newer_earnings_release_incorporated_preliminary")
        self.assertFalse(quality["financial_freshness"]["anchor_may_understate_most_recent_period"])
        self.assertTrue(quality["financial_freshness"]["preliminary_incorporated"])
        self.assertTrue(quality["financial_freshness"]["preliminary_bridge"]["unaudited"])
        self.assertEqual(quality["interim_reconciliation"]["source"], financials.EARNINGS_RELEASE_SOURCE)
        self.assertTrue(quality["interim_reconciliation"]["valuation_anchor_applied"])
        self.assertEqual(actuals["_audited_anchor"]["revenue"], 100000.0)
        self.assertEqual(actuals["_audited_anchor"]["period"], "annual")

    def test_structured_interim_anchor_is_not_mixed_into_preliminary_bridge(self):
        package = self._run_acquire(release_html=EARNINGS_HTML, facts=_ten_q_facts())
        actuals = package["company_inputs"]["actuals"]
        quality = package["financial_data_quality"]
        # The 10-Q bridge TTM is 105000; the release bridge must use the audited 100000 annual anchor,
        # not the 105000 structured interim, so 100000 + 78000 - 70000 = 108000.
        self.assertAlmostEqual(actuals["revenue"], 108000.0)
        self.assertAlmostEqual(actuals["operating_income"], 23000.0)
        self.assertEqual(quality["interim_reconciliation"]["structured_interim"]["ttm"]["revenue_m"], 105000.0)
        self.assertEqual(actuals["_audited_anchor"]["revenue"], 100000.0)
        self.assertEqual(quality["anchor_basis"], "ttm_income_from_earnings_release_preliminary")

    def test_unparseable_release_preserves_disclose_only_behaviour(self):
        package = self._run_acquire(release_html=NO_TABLE_HTML)
        actuals = package["company_inputs"]["actuals"]
        quality = package["financial_data_quality"]
        self.assertEqual(actuals["revenue"], 100000.0)
        self.assertEqual(actuals["operating_income"], 20000.0)
        self.assertEqual(quality["metric_periods"]["revenue"], "annual")
        self.assertEqual(quality["financial_freshness"]["status"], "newer_earnings_release_not_fully_incorporated")
        self.assertTrue(quality["financial_freshness"]["anchor_may_understate_most_recent_period"])
        self.assertFalse(quality["earnings_release_preliminary"]["available"])
        self.assertTrue(any("earnings_release_not_incorporated_disclose_only" in warning for warning in quality["warnings"]))

    def test_material_preliminary_bridge_is_disclosed_without_overwriting_actuals(self):
        package = self._run_acquire(release_html=MATERIAL_HTML)
        actuals = package["company_inputs"]["actuals"]
        quality = package["financial_data_quality"]
        # A >25% reconciliation gap against the audited anchor is disclose-only, never applied.
        self.assertEqual(actuals["revenue"], 100000.0)
        self.assertEqual(actuals["operating_income"], 20000.0)
        self.assertEqual(actuals["net_income"], 15000.0)
        self.assertEqual(quality["metric_periods"]["revenue"], "annual")
        self.assertNotIn("_audited_anchor", actuals)
        self.assertTrue(quality["earnings_release_preliminary"]["material_discrepancy"])
        self.assertTrue(quality["earnings_release_preliminary"]["requires_review"])
        self.assertFalse(quality["earnings_release_preliminary"]["valuation_anchor_applied"])
        self.assertFalse(quality["earnings_release_preliminary"]["ttm_supersedes_annual"])
        self.assertEqual(quality["financial_freshness"]["status"], "newer_earnings_release_not_fully_incorporated")
        self.assertTrue(quality["financial_freshness"]["anchor_may_understate_most_recent_period"])
        attempt = quality["financial_freshness"]["earnings_release_parse_attempt"]
        self.assertEqual(attempt["reason"], "material_discrepancy_requires_review")
        self.assertTrue(attempt["material_discrepancy"])
        self.assertTrue(attempt["requires_review"])
        self.assertTrue(any("disclose_only:material_discrepancy_requires_review" in warning for warning in quality["warnings"]))
        self.assertFalse(quality["financial_freshness"].get("preliminary_incorporated", False))

    def test_release_without_statement_local_units_does_not_overwrite_actuals(self):
        package = self._run_acquire(release_html=NO_LOCAL_UNIT_HTML)
        actuals = package["company_inputs"]["actuals"]
        quality = package["financial_data_quality"]
        self.assertEqual(actuals["revenue"], 100000.0)
        self.assertEqual(actuals["operating_income"], 20000.0)
        self.assertEqual(quality["metric_periods"]["revenue"], "annual")
        self.assertFalse(quality["earnings_release_preliminary"]["available"])
        self.assertEqual(quality["earnings_release_preliminary"]["reason"], "unit_not_statement_local")
        self.assertEqual(quality["financial_freshness"]["status"], "newer_earnings_release_not_fully_incorporated")
        self.assertTrue(any("disclose_only:unit_not_statement_local" in warning for warning in quality["warnings"]))

    def test_two_column_annual_release_is_not_applied_as_a_quarter(self):
        package = self._run_acquire(release_html=ANNUAL_TWO_COLUMN_HTML)
        actuals = package["company_inputs"]["actuals"]
        quality = package["financial_data_quality"]
        self.assertEqual(actuals["revenue"], 100000.0)
        self.assertEqual(actuals["operating_income"], 20000.0)
        self.assertEqual(quality["metric_periods"]["revenue"], "annual")
        self.assertFalse(quality["earnings_release_preliminary"]["available"])
        self.assertEqual(quality["earnings_release_preliminary"]["reason"], "periodicity_ambiguous")
        self.assertEqual(quality["financial_freshness"]["status"], "newer_earnings_release_not_fully_incorporated")

    def test_quarterly_only_second_quarter_is_refused_and_actuals_stay_annual(self):
        package = self._run_acquire(release_html=Q2_QUARTERLY_HTML)
        actuals = package["company_inputs"]["actuals"]
        quality = package["financial_data_quality"]
        self.assertEqual(actuals["revenue"], 100000.0)
        self.assertEqual(quality["metric_periods"]["revenue"], "annual")
        self.assertEqual(quality["financial_freshness"]["status"], "newer_earnings_release_not_fully_incorporated")

    def test_quarterly_only_first_quarter_labels_are_preliminary(self):
        package = self._run_acquire(release_html=Q1_QUARTERLY_HTML)
        actuals = package["company_inputs"]["actuals"]
        quality = package["financial_data_quality"]
        self.assertAlmostEqual(actuals["revenue"], 103000.0)
        self.assertEqual(quality["metric_periods"]["revenue"], "ttm_preliminary")
        self.assertNotEqual(quality["metric_periods"]["revenue"], "ttm")
        self.assertEqual(quality["interim_reconciliation"]["ttm"]["quarter_current"]["revenue_m"], 30000.0)
        self.assertIsNone(quality["interim_reconciliation"]["ttm"]["ytd_current"])

    def test_no_earnings_release_leaves_structured_interim_path_unchanged(self):
        fmp = _empty_fmp()
        package = self._run_acquire(release_html=None, include_release=False, facts=_ten_q_facts(), fmp=fmp)
        actuals = package["company_inputs"]["actuals"]
        quality = package["financial_data_quality"]
        self.assertAlmostEqual(actuals["revenue"], 105000.0)  # 100000 + 50000 - 45000
        self.assertAlmostEqual(actuals["operating_income"], 21500.0)  # 20000 + 11000 - 9500
        self.assertEqual(quality["anchor_basis"], "ttm_income_from_sec_10q_bridge")
        self.assertEqual(quality["metric_periods"]["revenue"], "ttm")
        self.assertEqual(quality["financial_freshness"]["status"], "current_within_anchor")
        self.assertIsNone(quality["earnings_release_preliminary"])
        self.assertNotIn("earnings_release_preliminary", quality["interim_reconciliation"])


class FreshnessPointInTimeTests(unittest.TestCase):
    """Point-in-time gating of post-anchor earnings releases."""

    def test_future_release_is_not_flagged_or_parsed(self):
        future = [{"form": "8-K", "filing_date": "2026-12-09", "accepted_at": "2026-12-09T21:00:00Z", "items": "2.02", "accession": "a", "document": "d"}]
        freshness = _financial_freshness("latest_annual_sec", "2025-12-31", {"available": False}, future, datetime(2026, 12, 1, tzinfo=UTC))
        self.assertEqual(freshness["status"], "current_within_anchor")
        self.assertIsNone(freshness["latest_earnings_release"])


class ForeignSixKRegressionTests(unittest.TestCase):
    """Shared document helpers must preserve 6-K interim parsing."""

    def test_shared_document_helpers_preserve_6k_interim_parsing(self):
        submissions = {
            "cik": "1234567",
            "entity_name": "Acme Corp",
            "filings": {
                "recent": {
                    "form": ["10-K", "6-K"],
                    "accessionNumber": ["0001234567-26-000001", "0001234567-26-000100"],
                    "filingDate": ["2026-02-20", "2026-10-15"],
                    "reportDate": ["2025-12-31", "2026-09-30"],
                    "acceptanceDateTime": ["2026-02-20T21:00:00Z", "2026-10-15T21:00:00Z"],
                    "primaryDocument": ["acme-10k.htm", "ex99-1.htm"],
                    "items": ["", ""],
                    "isXBRL": [1, 0],
                }
            },
        }
        sec = _FakeSec(submissions, documents={"ex99-1.htm": SIX_K_HTML})
        http = _FakeHttp(index_payload={"directory": {"item": [{"name": "ex99-1.htm"}]}})
        annual = {"form": "10-K", "report_date": "2025-12-31", "accession": "0001234567-26-000001", "primary_document": "acme-10k.htm"}
        actuals = {"revenue": 100000.0, "operating_income": 20000.0, "net_income": 15000.0}
        result = _foreign_6k_interim(sec, http, "1234567", annual, actuals, datetime(2026, 11, 15, tzinfo=UTC), "USD")
        self.assertTrue(result["available"])
        self.assertEqual(result["source"], "issuer 6-K exhibit financial statements")
        self.assertEqual(result["ttm"]["period_end"], "2026-09-30")
        self.assertAlmostEqual(result["ttm"]["revenue_m"], 106806.2)  # 100000 + 29755.4 - 22949.2
        self.assertAlmostEqual(result["ttm"]["operating_income_m"], 22000.0)  # 20000 + 13000 - 11000
        self.assertAlmostEqual(result["ttm"]["net_income_m"], 17000.0)  # 15000 + 10000 - 8000
        subsequent = [
            {
                "form": "6-K",
                "filing_date": "2026-10-15",
                "accepted_at": "2026-10-15T21:00:00Z",
                "items": "2.02",
                "accession": "0001234567-26-000100",
                "document": "ex99-1.htm",
            }
        ]
        freshness = _financial_freshness("ttm_income_from_6k_exhibit", "2025-12-31", result, subsequent, datetime(2026, 11, 15, tzinfo=UTC))
        self.assertEqual(freshness["status"], "current_within_anchor")
        self.assertTrue(freshness["release_incorporated_in_structured_interim"])


if __name__ == "__main__":
    unittest.main()
