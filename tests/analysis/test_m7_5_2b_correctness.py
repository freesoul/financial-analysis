"""Milestone 7.5.2B correctness pass: absence evidence, cutoff and production integration tests."""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

from invest.analysis import financial_reconciliation as fr
from invest.analysis.financial_acquisition import acquire_financials
from invest.analysis.financial_reconciliation import (
    extract_filing_claim_text_evidence,
    prepare_financial_package_evidence,
    recover_frozen_financial_evidence,
)
from invest.statements.inline_statements import assess_statement_completeness

ROOT = Path(__file__).resolve().parents[2]

COMPLETE_STATEMENT_TEXT = (
    "CONSOLIDATED BALANCE SHEETS (In millions) Total assets 1,000 Total liabilities 600 "
    "Stockholders' equity Common stock 10 Additional paid-in capital 200 Retained earnings 190 "
    "Total stockholders' equity 400 CONSOLIDATED STATEMENTS OF OPERATIONS Net income 100 "
    "CONSOLIDATED STATEMENTS OF CASH FLOWS Net cash provided by operating activities 120"
)


def _doc(actuals: dict, *, as_of: str | None = "2025-12-31T00:00:00Z") -> dict:
    package = {
        "company_inputs": {
            "actuals": actuals,
            "history": [],
            "annual_filing": {"form": "10-K", "report_date": "2024-03-31"},
        },
        "reporting_currency": "USD",
        "financial_data_quality": {"annual_report_date": "2024-03-31", "annual_filing": {"form": "10-K", "report_date": "2024-03-31"}},
    }
    document = {"identity": {"ticker": "TEST", "cik": "123456"}, "financial_package": package}
    if as_of is not None:
        document["as_of"] = as_of
    return document


class AbsenceEvidenceTests(unittest.TestCase):
    def test_incomplete_document_absence_is_not_zero_or_inapplicable(self):
        text = "This annual report narrative mentions revenue and profit but contains no balance sheet data."
        evidence = extract_filing_claim_text_evidence(text)
        self.assertEqual(evidence["minority_interest"]["status"], "incomplete_document_extraction")
        self.assertEqual(evidence["preferred_stock"]["status"], "incomplete_document_extraction")
        self.assertIsNone(evidence["minority_interest"]["value_m"])
        self.assertIsNone(evidence["preferred_stock"]["value_m"])
        self.assertNotIn(evidence["minority_interest"]["status"], {"explicitly_zero", "economically_inapplicable"})

    def test_alternative_minority_terminology_is_detected_not_treated_as_absence(self):
        text = COMPLETE_STATEMENT_TEXT + " Minority shareholders hold a 10% ownership interest in a consolidated subsidiary."
        evidence = extract_filing_claim_text_evidence(text)
        self.assertEqual(evidence["minority_interest"]["status"], "no_disclosure_detected")
        self.assertIsNone(evidence["minority_interest"]["value_m"])

    def test_alternative_zero_wording_is_explicit_zero(self):
        text = COMPLETE_STATEMENT_TEXT + " The Company has no non-controlling shareholders."
        evidence = extract_filing_claim_text_evidence(text)
        self.assertEqual(evidence["minority_interest"]["status"], "explicitly_zero")
        self.assertEqual(evidence["minority_interest"]["value_m"], 0.0)

    def test_preferred_stock_disclosed_outside_equity_section_is_not_corroborated_absence(self):
        padding = " ".join(["Narrative discussion of operations and markets."] * 90)
        text = COMPLETE_STATEMENT_TEXT + " " + padding + " Note 12: The Company may issue preferred stock with terms approved by the board."
        evidence = extract_filing_claim_text_evidence(text)
        preferred = evidence["preferred_stock"]
        self.assertEqual(preferred["status"], "no_disclosure_detected")
        self.assertIsNone(preferred["value_m"])
        self.assertTrue(preferred.get("term_outside_equity_section"))
        self.assertNotIn(preferred["status"], {"explicitly_zero", "economically_inapplicable"})

    def test_complete_document_absence_is_corroborated_absence_not_verified_zero(self):
        evidence = extract_filing_claim_text_evidence(COMPLETE_STATEMENT_TEXT)
        for claim in ("minority_interest", "preferred_stock"):
            row = evidence[claim]
            self.assertEqual(row["status"], "independently_corroborated_absence")
            self.assertIsNone(row["value_m"])
            self.assertIn("corroborated", row["basis"].lower())
            self.assertNotEqual(row["status"], "explicitly_zero")

    def test_explicit_zero_disclosure_remains_explicit_zero(self):
        text = COMPLETE_STATEMENT_TEXT + " Preferred stock: none issued and outstanding. The Company has no noncontrolling interests."
        evidence = extract_filing_claim_text_evidence(text)
        self.assertEqual(evidence["preferred_stock"]["status"], "explicitly_zero")
        self.assertEqual(evidence["preferred_stock"]["value_m"], 0.0)
        self.assertEqual(evidence["minority_interest"]["status"], "explicitly_zero")
        self.assertEqual(evidence["minority_interest"]["value_m"], 0.0)


class CutoffRegressionTests(unittest.TestCase):
    def test_missing_cutoff_fails_explicitly_without_fixed_date(self):
        document = _doc({"total_liabilities": 100.0}, as_of=None)
        corrected, recovery = recover_frozen_financial_evidence(document, cache_root=".cache/invest/analyze")
        self.assertFalse(recovery["executed"])
        self.assertEqual(recovery["status"], "missing_analytical_cutoff")
        self.assertNotIn("cutoff", recovery)
        self.assertIn("missing_analytical_cutoff", " ".join(recovery["notes"]))
        self.assertEqual(corrected["financial_package"]["company_inputs"]["financial_evidence_recovery"]["status"], "missing_analytical_cutoff")

    def test_malformed_cutoff_fails_explicitly(self):
        document = _doc({"total_liabilities": 100.0}, as_of="not-a-date")
        _corrected, recovery = recover_frozen_financial_evidence(document, cache_root=".cache/invest/analyze")
        self.assertFalse(recovery["executed"])
        self.assertEqual(recovery["status"], "malformed_analytical_cutoff")
        self.assertIn("malformed_analytical_cutoff", " ".join(recovery["notes"]))

    def test_historical_cutoff_is_supplied_to_sec_extraction(self):
        captured: dict = {}

        def _fake_extract(**_kwargs):
            captured["as_of"] = _kwargs.get("as_of")
            return {
                "actuals": {"total_liabilities": 100.0, "liabilities": 100.0},
                "annual_filing": {"report_date": "2024-03-31", "form": "10-K"},
            }

        document = _doc({"liabilities": None}, as_of="2024-06-30T00:00:00Z")
        with (
            mock.patch.object(fr, "_find_sec_cache_dir", return_value=Path(tempfile.gettempdir())),
            mock.patch.object(fr, "_find_filing_body", return_value=None),
            mock.patch.object(fr, "extract_sec_company_inputs", side_effect=_fake_extract),
        ):
            _corrected, recovery = recover_frozen_financial_evidence(
                document,
                cache_root=".cache/invest/analyze",
                as_of="2024-06-30T00:00:00Z",
            )
        self.assertTrue(recovery["executed"])
        self.assertEqual(recovery["status"], "executed")
        self.assertEqual(recovery["cutoff"], "2024-06-30T00:00:00+00:00")
        self.assertEqual(recovery["cutoff_source"], "supplied_analytical_cutoff")
        self.assertEqual(captured["as_of"], datetime(2024, 6, 30, tzinfo=UTC))
        self.assertNotEqual(captured["as_of"].year, 2026)

    def test_current_mode_requires_explicit_current_run_timestamp(self):
        captured: dict = {}

        def _fake_extract(**_kwargs):
            captured["as_of"] = _kwargs.get("as_of")
            return {"actuals": {"total_liabilities": 100.0}, "annual_filing": {"report_date": "2024-03-31", "form": "10-K"}}

        document = _doc({"liabilities": None}, as_of=None)
        with (
            mock.patch.object(fr, "_find_sec_cache_dir", return_value=Path(tempfile.gettempdir())),
            mock.patch.object(fr, "_find_filing_body", return_value=None),
            mock.patch.object(fr, "extract_sec_company_inputs", side_effect=_fake_extract),
        ):
            _corrected, recovery = recover_frozen_financial_evidence(
                document,
                cache_root=".cache/invest/analyze",
                current_run_timestamp="2026-05-01T12:00:00Z",
            )
        self.assertTrue(recovery["executed"])
        self.assertEqual(recovery["cutoff_source"], "explicit_current_run_timestamp")
        self.assertEqual(recovery["cutoff"], "2026-05-01T12:00:00+00:00")
        self.assertEqual(captured["as_of"], datetime(2026, 5, 1, 12, 0, tzinfo=UTC))


class ProductionIntegrationTests(unittest.TestCase):
    def test_shared_preparation_recovers_liabilities_and_claims_for_new_acquired_package(self):
        path = ROOT / ".cache/reports/research/msft.json"
        if not path.exists():
            self.skipTest("recorded MSFT research document unavailable")
        raw = json.loads(path.read_text())
        document = raw["results"][0] if raw.get("results") else raw
        # Simulate a freshly acquired package lacking recovered liabilities/claims.
        stripped = json.loads(json.dumps(document))
        package = stripped["financial_package"]
        actuals = package["company_inputs"]["actuals"]
        actuals.pop("total_liabilities", None)
        actuals.pop("liabilities", None)
        actuals.pop("minority_interest", None)
        actuals.pop("preferred_stock", None)
        actuals.pop("claim_evidence", None)
        actuals["claim_statuses"] = {}
        prepared, assessment = prepare_financial_package_evidence(
            stripped,
            cache_root=ROOT / ".cache/invest/analyze",
            as_of=stripped.get("as_of"),
        )
        new_package = prepared["financial_package"]
        new_actuals = new_package["company_inputs"]["actuals"]
        self.assertIsNotNone(new_actuals.get("total_liabilities"))
        self.assertTrue(assessment.get("balance_sheet_reconciliation_grade") in {"A", "B", "C"})
        completeness = assess_statement_completeness(new_package, valuation=prepared.get("valuation"))
        self.assertTrue(completeness["basic_fundamental_research_ready"])
        self.assertTrue(completeness["financial_statements_reconciled"])
        self.assertTrue(new_package.get("capital_claims"))
        self.assertTrue(new_package["financial_data_quality"].get("statement_reconciliation"))
        # Absence-based preferred evidence must not be counted as a verified zero/economically inapplicable.
        preferred = (completeness.get("capital_claims") or {}).get("preferred_stock") or {}
        self.assertNotIn(preferred.get("status"), {"explicitly_zero", "economically_inapplicable"})
        # Milestone 7.5.6 WP2: MSFT preferred stock appears only in fair-value/investment
        # methodology outside the balance-sheet equity section, so it is now scoped
        # independently_corroborated_absence (still not a numeric zero) and the bridge is ready.
        self.assertEqual(preferred.get("status"), "independently_corroborated_absence")
        self.assertTrue(completeness.get("conventional_fcff_valuation_ready"))

    def test_acquire_financials_offline_uses_shared_preparation(self):
        cache = ROOT / ".cache/invest/analyze/asml"
        if not cache.exists():
            self.skipTest("recorded ASML acquisition cache unavailable")
        result = acquire_financials("ASML", as_of="2026-12-25", cache_dir=str(cache), offline=True)
        self.assertEqual(result["status"], "acquired")
        package = result["package"]
        self.assertTrue(package.get("capital_claims"))
        self.assertTrue((package.get("financial_data_quality") or {}).get("statement_reconciliation"))
        self.assertEqual(package["completeness"]["balance_sheet_reconciliation_grade"], "A")
        self.assertIn("conventional_fcff_valuation_ready", package["completeness"])


if __name__ == "__main__":
    unittest.main()
