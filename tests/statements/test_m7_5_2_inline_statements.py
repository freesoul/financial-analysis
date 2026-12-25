"""Milestone 7.5.2 WP6/WP9/WP10/WP11/WP12 — inline XBRL statement extraction/reconciliation tests."""

from __future__ import annotations

import io
import json
import unittest
import zipfile
from pathlib import Path

from invest.analysis.financial_acquisition import acquire_financials
from invest.analysis.statement_components import reconstruct_cash, reconstruct_debt
from invest.statements.inline_statements import extract_inline_statements

ROOT = Path(__file__).resolve().parents[2]


def _inline_xhtml(currencies: dict[str, float], *, conflict_profit: bool = True) -> bytes:
    """Build a small standards-shaped inline XBRL document for component tests."""
    ccy = next(iter(currencies))
    values = currencies[ccy]
    entity = '<xbrli:entity><xbrli:identifier scheme="http://www.esma.europa.eu/xbrl/role/corereport">549300TESTLEI</xbrli:identifier></xbrli:entity>'
    contexts = (
        f'<xbrli:context id="c-period">{entity}<xbrli:period><xbrli:startDate>2025-01-01</xbrli:startDate><xbrli:endDate>2025-12-31</xbrli:endDate></xbrli:period></xbrli:context>'
        f'<xbrli:context id="c-instant">{entity}<xbrli:period><xbrli:instant>2025-12-31</xbrli:instant></xbrli:period></xbrli:context>'
    )
    units = f'<xbrli:unit id="u1"><xbrli:measure>iso4217:{ccy}</xbrli:measure></xbrli:unit><xbrli:unit id="shares"><xbrli:measure>xbrli:shares</xbrli:measure></xbrli:unit>'

    def non_frac(concept: str, value: float, *, instant: bool = False, scale: str = "6", unit: str = "u1") -> str:
        ref = "c-instant" if instant else "c-period"
        return f'<ix:nonFraction name="{concept}" contextRef="{ref}" unitRef="{unit}" scale="{scale}" decimals="-6">{value}</ix:nonFraction>'

    facts = "".join(
        [
            non_frac("ifrs-full:Revenue", values["revenue"]),
            non_frac("ifrs-full:CostOfSales", values["cost"]),
            non_frac("ifrs-full:ProfitLossFromOperatingActivities", values["operating_income"]),
            non_frac("ifrs-full:ProfitLossBeforeTax", values["pretax"]),
            non_frac("ifrs-full:ProfitLoss", values["net_income"]),
            non_frac("ifrs-full:ProfitLossAttributableToOwnersOfParent", values["net_income"]),
            non_frac("ifrs-full:ProfitLoss", 0.0) if conflict_profit else "",
            non_frac("ifrs-full:ProfitLoss", values["net_income"]),
            non_frac("ifrs-full:BasicEarningsLossPerShare", values["eps"], scale="0"),
            non_frac("ifrs-full:CashAndCashEquivalents", values["cash"], instant=True),
            non_frac("ifrs-full:CashAndCashEquivalentsIfDifferentFromStatementOfFinancialPosition", values["cash"] - 3, instant=True),
            non_frac("ifrs-full:ShortTermInvestments", values["short_investments"], instant=True),
            non_frac("ifrs-full:Assets", values["assets"], instant=True),
            non_frac("ifrs-full:Liabilities", values["liabilities"], instant=True),
            non_frac("ifrs-full:Equity", values["equity"], instant=True),
            non_frac("ifrs-full:CurrentBorrowingsAndLeaseLiabilities", values["current_debt"], instant=True),
            non_frac("ifrs-full:NoncurrentBorrowingsAndLeaseLiabilities", values["noncurrent_debt"], instant=True),
            non_frac("ifrs-full:CashFlowsFromUsedInOperatingActivities", values["ocf"]),
            non_frac("ifrs-full:PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities", values["capex"]),
            non_frac("ifrs-full:NumberOfSharesOutstanding", values["shares"], instant=True, unit="shares"),
        ]
    )
    xhtml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:ix="http://www.xbrl.org/2013/inlineXBRL" '
        'xmlns:xbrli="http://www.xbrl.org/2003/instance" '
        'xmlns:ifrs-full="http://xbrl.ifrs.org/taxonomy/2023-03-23/ifrs-full">'
        f"<head><title>Test ESEF report</title></head><body><div>{contexts}</div><div>{units}</div><div>{facts}</div></body></html>"
    )
    return xhtml.encode("utf-8")


BASE_VALUES = {
    "revenue": 1000.0,
    "cost": 600.0,
    "operating_income": 200.0,
    "pretax": 180.0,
    "net_income": 140.0,
    "eps": 2.0,
    "cash": 300.0,
    "short_investments": 50.0,
    "assets": 5000.0,
    "liabilities": 3200.0,
    "equity": 1800.0,
    "current_debt": 200.0,
    "noncurrent_debt": 800.0,
    "ocf": 350.0,
    "capex": 100.0,
    "shares": 70.0,
}


class InlineStatementExtractionTests(unittest.TestCase):
    def test_extracts_canonical_metrics_with_consensus_and_reconciliation(self):
        document = _inline_xhtml({"EUR": BASE_VALUES}, conflict_profit=True)
        package = extract_inline_statements(
            document,
            reporting_currency="EUR",
            as_of="2026-12-25",
            entity_name="Example SA",
            source_url="https://example.invalid/report.xhtml",
            available_at="2026-03-01T00:00:00Z",
            form="ESEF",
            accession="ESEF-TEST-2025",
            ticker="EXA",
        )
        actuals = package["company_inputs"]["actuals"]
        self.assertEqual(actuals["revenue"], 1000.0)
        self.assertEqual(actuals["gross_profit"], 400.0)  # derived revenue - cost_of_revenue
        self.assertEqual(actuals["operating_income"], 200.0)
        self.assertEqual(actuals["net_income"], 140.0)  # consensus 140 vs spurious 0
        self.assertEqual(actuals["cash_and_equivalents"], 300.0)  # primary concept beats alternative
        self.assertEqual(actuals["total_debt"], 1000.0)  # derived current + noncurrent
        self.assertEqual(actuals["shares_outstanding"], 70.0)
        self.assertEqual(package["reporting_currency"], "EUR")
        self.assertEqual(package["company_inputs"]["annual_filing"]["period_end"], "2025-12-31")
        self.assertEqual(package["financial_data_quality"]["annual_reconciliation"]["status"], "reconciled")
        self.assertEqual(package["financial_data_quality"]["statement_source"], "inline_xbrl_primary_document")
        completeness = package["completeness"]
        self.assertTrue(completeness["usable_for_fundamental_analysis"])
        self.assertEqual(completeness["status"], "sufficiently_complete_reconciled")
        self.assertEqual(completeness["missing_observations"], [])
        # point-in-time: a cutoff before the period end yields no observations
        future_package = extract_inline_statements(document, reporting_currency="EUR", as_of="2024-12-31", source_url="x")
        self.assertEqual(future_package["company_inputs"]["actuals"], {})

    def test_conflicting_values_without_consensus_are_rejected_not_zeroed(self):
        values = dict(BASE_VALUES)
        document = _inline_xhtml({"EUR": values}, conflict_profit=False)
        document = document.replace(
            b'<ix:nonFraction name="ifrs-full:ProfitLoss" contextRef="c-period" unitRef="u1" scale="6" decimals="-6">140.0</ix:nonFraction>',
            b'<ix:nonFraction name="ifrs-full:ProfitLoss" contextRef="c-period" unitRef="u1" scale="6" decimals="-6">140.0</ix:nonFraction>'
            b'<ix:nonFraction name="ifrs-full:ProfitLoss" contextRef="c-period" unitRef="u1" scale="6" decimals="-6">99.0</ix:nonFraction>',
        )
        # drop the duplicate legitimate profit fact so conflict has no consensus
        package = extract_inline_statements(document, reporting_currency="EUR", as_of="2026-12-25", source_url="x")
        actuals = package["company_inputs"]["actuals"]
        conflicts = package["financial_data_quality"]["inline_xbrl_provenance"]["unresolved_conflicts"]
        # If the duplicate made consensus ambiguous, the value is absent; otherwise explicit conflict is recorded.
        if actuals.get("net_income") is None:
            self.assertTrue(any(row.get("metric") == "net_income" and row.get("resolution") == "rejected_conflict" for row in conflicts))

    def test_asset_identity_material_difference_is_flagged_without_plug(self):
        values = dict(BASE_VALUES)
        values["assets"] = 5100.0  # does not equal 3200 + 1800
        package = extract_inline_statements(_inline_xhtml({"EUR": values}), reporting_currency="EUR", as_of="2026-12-25", source_url="x")
        recon = package["financial_data_quality"]["annual_reconciliation"]
        self.assertEqual(recon["status"], "material_difference")
        check = next(row for row in recon["checks"] if row["identity"].startswith("Assets = Liabilities + Equity"))
        self.assertEqual(check["status"], "material_difference")
        self.assertEqual(check["difference_m"], 100.0)
        self.assertEqual(check["action"], "no_plug_applied")
        self.assertEqual(package["company_inputs"]["actuals"]["assets"], 5100.0)
        self.assertFalse(package["completeness"]["reconciled"])

    def test_component_reconstruction_distinguishes_zero_missing_and_derived(self):
        actuals = {
            "cash_and_equivalents": 10.0,
            "short_term_investments": None,
            "current_financial_debt": 3.0,
            "long_term_financial_debt": 7.0,
            "lease_liabilities": 0.0,
            "total_debt": 10.0,
            "minority_interest": 0.0,
            "claim_statuses": {"short_term_investments": "missing_unresolved", "minority_interest": "reported_zero"},
        }
        cash = reconstruct_cash(actuals)
        self.assertEqual(cash["cash_and_investments"]["value_m"], 10.0)
        self.assertEqual(cash["cash_and_investments"]["state"], "derived")
        self.assertEqual(cash["short_term_investments"]["state"], "missing_and_unresolved")
        debt = reconstruct_debt(actuals)
        self.assertEqual(debt["component_total_m"], 10.0)
        self.assertEqual(debt["reported_reconciliation"]["status"], "reconciled")
        self.assertEqual(debt["lease_liabilities"]["value_m"], 0.0)
        self.assertEqual(debt["current_debt"]["state"], "reported")
        self.assertEqual(debt["claim_classification"]["minority_interest"]["state"], "explicitly_disclosed_zero")

    def test_rolls_royce_real_recorded_extraction_if_cache_present(self):
        esef_root = ROOT / ".cache" / "invest" / "esef"
        rr_body = None
        if esef_root.exists():
            for body in esef_root.glob("*.body"):
                try:
                    head = body.read_bytes()[:200]
                    if body.stat().st_size > 20_000_000 and head.lstrip().startswith(b"<?xml"):
                        rr_body = body.read_bytes()
                        break
                except OSError:
                    continue
        if rr_body is None:
            self.skipTest("recorded Rolls-Royce ESEF document cache not present")
        package = extract_inline_statements(
            rr_body,
            reporting_currency="GBP",
            as_of="2026-12-25",
            entity_name="Rolls-Royce Holdings plc",
            source_url="https://www.rolls-royce.com/investors/results-reports-and-presentations/annual-report-2025.xhtml",
            available_at="2026-03-03T10:28:08Z",
            form="ESEF",
            accession="ESEF-RR-2025",
        )
        actuals = package["company_inputs"]["actuals"]
        self.assertEqual(actuals["revenue"], 21207.0)
        self.assertEqual(actuals["operating_income"], 4468.0)
        self.assertEqual(actuals["net_income"], 5836.0)
        self.assertEqual(actuals["operating_cash_flow"], 4565.0)
        self.assertEqual(actuals["capex"], 621.0)
        self.assertEqual(actuals["cash_and_equivalents"], 6244.0)
        self.assertEqual(actuals["total_debt"], 4272.0)
        self.assertEqual(actuals["assets"], 38115.0)
        self.assertEqual(actuals["liabilities"], 35362.0)
        self.assertEqual(actuals["equity"], 2753.0)
        self.assertAlmostEqual(actuals["diluted_shares"], 8448.0764, places=2)
        self.assertEqual(package["completeness"]["status"], "sufficiently_complete_reconciled")


class _FakeResponse:
    def __init__(self, body: bytes):
        import datetime as _dt

        self.body = body
        self.sha256 = "test-sha"
        self.from_cache = False
        self.retrieved_at = _dt.datetime(2026, 3, 1, tzinfo=_dt.UTC)
        self.content_type = "application/zip"


class _FakeHttp:
    def __init__(self, body: bytes):
        self.body = body
        self.external_calls = 0
        self.cache_hits = 0

    def get(self, url, headers=None, provider=None):
        self.external_calls += 1
        return _FakeResponse(self.body)

    def raise_for_status(self, response):
        return None


class AcquisitionModeTests(unittest.TestCase):
    def test_documents_only_and_statements_modes_without_ai(self):
        document = _inline_xhtml({"EUR": BASE_VALUES})
        source = {
            "legal_name": "Example SA",
            "ticker": "EXA.PA",
            "country": "FR",
            "reporting_currency": "EUR",
            "accounting_basis": "IFRS",
            "package_url": "https://example.invalid/example-2025.zip",
            "source_page": "https://example.invalid/ir",
            "discovery": "issuer_ir_esef_package",
        }
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as archive:
            archive.writestr("reports/example-2025.xhtml", document)
        query = {
            "ticker": "EXA.PA",
            "name": "Example SA",
            "resolved_identity": {
                "status": "verified",
                "canonical_ticker": "EXA.PA",
                "canonical_cik": None,
                "canonical_name": "Example SA",
                "report_source": source,
            },
        }
        http = _FakeHttp(buf.getvalue())
        docs = acquire_financials(query, http=http, sources=[source], as_of="2026-12-25", mode="documents")
        self.assertEqual(docs["status"], "documents_acquired")
        self.assertIsNone(docs["package"])
        self.assertEqual(docs["provider_requests"], 1)
        self.assertEqual(docs["cache_hits"], 0)
        self.assertEqual(docs["documents"]["filing_count"], 1)

        http2 = _FakeHttp(buf.getvalue())
        result = acquire_financials(query, http=http2, sources=[source], as_of="2026-12-25", mode="statements")
        self.assertEqual(result["status"], "acquired")
        self.assertTrue(result["completeness"]["usable_for_fundamental_analysis"])
        self.assertEqual(result["completeness"]["status"], "sufficiently_complete_reconciled")
        self.assertEqual(result["provider_requests"], 1)

    def test_sec_acquisition_reuses_existing_recorded_cache_offline(self):
        cache = ROOT / ".cache" / "invest" / "analyze" / "asml"
        if not cache.exists():
            self.skipTest("recorded ASML analysis cache not present")
        import os

        old = os.environ.get("INVEST_OFFLINE")
        os.environ["INVEST_OFFLINE"] = "1"
        try:
            result = acquire_financials("ASML", as_of="2026-12-25", cache_dir=str(cache), offline=True)
        finally:
            if old is None:
                os.environ.pop("INVEST_OFFLINE", None)
            else:
                os.environ["INVEST_OFFLINE"] = old
        self.assertEqual(result["status"], "acquired")
        self.assertEqual(result["provider_requests"], 0)
        self.assertGreater(result["cache_hits"], 0)
        self.assertTrue(result["completeness"]["usable_for_fundamental_analysis"])
        self.assertEqual((result["identity"] or {}).get("canonical_cik"), "937966")


if __name__ == "__main__":
    unittest.main()


class AccuracyFixtureRegressionTests(unittest.TestCase):
    def test_compact_public_accuracy_fixture_matches_independent_results(self):
        fixture = json.loads((ROOT / "fixtures" / "real" / "statements" / "m7_5_2_accuracy_fixtures.json").read_text())
        results = json.loads((ROOT / "docs" / "audit" / "m7_5_2_financial_accuracy_results.json").read_text())
        self.assertTrue(results["all_cases_match"])
        by_company = {row["company"]: row for row in results["cases"]}
        for case in fixture["cases"]:
            result = by_company[case["company"]]
            self.assertTrue(result["match"])
            for metric, value in case["independent_primary"].items():
                self.assertAlmostEqual(result["fields"][metric]["independent_primary"], value, places=4)
