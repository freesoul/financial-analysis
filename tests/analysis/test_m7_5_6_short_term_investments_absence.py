"""Milestone 7.5.6: corroborated short-term-investments absence and scale anchors."""

from __future__ import annotations

import unittest

from invest.analysis.financial_reconciliation import (
    _derive_tax_rate_anchors,
    extract_filing_claim_text_evidence,
)

_COMPLETE_STATEMENTS = (
    "CONSOLIDATED BALANCE SHEET Cash and equivalents $774 Total assets 10000 Total stockholders' equity 9750 "
    "CONSOLIDATED STATEMENTS OF INCOME Revenues 1000 Net income 500 "
    "CONSOLIDATED STATEMENTS OF CASH FLOWS Operating activities 600 "
    "Stockholders' equity: Common stock 10 Additional paid-in capital 200 Retained earnings 400"
)


class ShortTermInvestmentsAbsenceTests(unittest.TestCase):
    def test_complete_document_without_investment_terms_records_corroborated_absence(self):
        evidence = extract_filing_claim_text_evidence(_COMPLETE_STATEMENTS)
        record = evidence["short_term_investments"]
        self.assertEqual(record["status"], "independently_corroborated_absence")
        self.assertIsNone(record["value_m"])
        self.assertTrue(record["document_complete"])

    def test_marketable_securities_mention_does_not_claim_absence(self):
        evidence = extract_filing_claim_text_evidence(_COMPLETE_STATEMENTS + " Marketable securities 120")
        self.assertNotIn("short_term_investments", evidence)

    def test_incomplete_document_does_not_claim_absence(self):
        evidence = extract_filing_claim_text_evidence("Cash and equivalents 100")
        record = evidence.get("short_term_investments") or {}
        self.assertNotEqual(record.get("status"), "independently_corroborated_absence")


class TaxAnchorDerivationTests(unittest.TestCase):
    def test_missing_pretax_and_cash_rate_are_derived_from_statement_identities(self):
        ci = {
            "actuals": {
                "net_income": 8995.0,
                "income_tax_expense": 2334.0,
                "cash_taxes_paid": 2688.0,
                "cash_tax_rate": None,
                "pretax_income": None,
            }
        }
        recovery: dict = {}
        _derive_tax_rate_anchors(ci, recovery)
        actuals = ci["actuals"]
        self.assertAlmostEqual(actuals["pretax_income"], 11329.0)
        self.assertAlmostEqual(actuals["cash_tax_rate"], 2688.0 / 11329.0)
        self.assertEqual(recovery["derived_anchors"][0]["target"], "actuals")

    def test_existing_reported_values_are_never_overwritten(self):
        ci = {"actuals": {"net_income": 100.0, "income_tax_expense": 20.0, "pretax_income": 150.0, "cash_tax_rate": 0.2}}
        recovery: dict = {}
        _derive_tax_rate_anchors(ci, recovery)
        self.assertEqual(ci["actuals"]["pretax_income"], 150.0)
        self.assertEqual(ci["actuals"]["cash_tax_rate"], 0.2)
        self.assertNotIn("derived_anchors", recovery)


if __name__ == "__main__":
    unittest.main()
