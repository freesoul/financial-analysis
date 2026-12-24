"""7.2F-integration: regression using the real NVIDIA 10-Q disclosure + contrasting synthetics.

Source: NVIDIA Form 10-Q for the quarter ended 2026-10-25 (CIK 1045810, accession 0001045810-26-000101,
https://www.sec.gov/Archives/edgar/data/1045810/000104581026000101/nvda-20261025.htm). The filing
confirms ICFR material weaknesses and non-reliance on prior *control-effectiveness* assessments,
while explicitly stating the weaknesses did NOT result in a misstatement of previously issued
financial statements. These must be modelled as control-integrity concerns, not a financial-statement
restatement, and must not force a blocking educational outcome.
"""
# pylint: disable=missing-class-docstring, missing-function-docstring, unused-argument

import unittest

from invest.redflags.context import CompanyContext
from invest.redflags.control_disclosure import (
    AUDITOR_OPINION_INTERNAL_CONTROL,
    FINANCIAL_STATEMENT_RESTATEMENT,
    MATERIAL_WEAKNESS_NO_MISSTATEMENT,
    NON_RELIANCE_INTERNAL_CONTROL,
    classify_disclosure,
)
from invest.redflags.models import Status
from invest.redflags.rules_accounting import material_weakness, restatement

# Verbatim sentences from the NVIDIA 10-Q (2026-10-25).
NVIDIA_MGMT_ICFR_NON_RELIANCE = (
    "Management\u2019s conclusion with respect to the effectiveness of our internal control over financial reporting "
    "as of January 25, 2026, included in Item 9A of our Annual Report on Form 10-K for the fiscal year ended "
    "January 25, 2026, should no longer be relied upon."
)
NVIDIA_AUDITOR_ICFR_NON_RELIANCE = (
    "PricewaterhouseCoopers LLP\u2019s report included in such Form 10-K (insofar as it relates to the effectiveness "
    "of our internal control over financial reporting as of January 25, 2026) should no longer be relied upon."
)
NVIDIA_NO_MISSTATEMENT = (
    "These material weaknesses did not result in a misstatement of our previously issued historical consolidated "
    "financial statements or the Condensed Consolidated Financial Statements for the fiscal quarter ended October 25, 2026."
)


class NvidiaRegressionTests(unittest.TestCase):
    def test_disclosure_sentences_are_classified_correctly(self):
        self.assertEqual(classify_disclosure(NVIDIA_MGMT_ICFR_NON_RELIANCE), NON_RELIANCE_INTERNAL_CONTROL)
        self.assertEqual(classify_disclosure(NVIDIA_AUDITOR_ICFR_NON_RELIANCE), AUDITOR_OPINION_INTERNAL_CONTROL)
        self.assertEqual(classify_disclosure(NVIDIA_NO_MISSTATEMENT), MATERIAL_WEAKNESS_NO_MISSTATEMENT)

    def test_nvidia_finding_is_control_integrity_not_a_financial_restatement(self):
        nvidia = {
            "filed": "2026-12-09",
            "category": NON_RELIANCE_INTERNAL_CONTROL,
            "summary": NVIDIA_MGMT_ICFR_NON_RELIANCE,
        }
        ctx = CompanyContext(
            issuer_id="NVDA",
            as_of="2026-12-24",
            governance={"internal_control_weaknesses": [{"filed": "2026-12-09", "category": MATERIAL_WEAKNESS_NO_MISSTATEMENT, "summary": NVIDIA_NO_MISSTATEMENT}]},
            extra={"restatements": [nvidia], "filings_complete": True},
        )
        r = restatement(ctx, {})
        self.assertEqual(r.status, Status.SERIOUS)  # control-integrity -> manual review, not blocked
        self.assertNotIn("financial_statement_restatement", r.calculations.get("categories", []))
        mw = material_weakness(ctx, {})
        self.assertEqual(mw.status, Status.SERIOUS)

    def test_contrast_financial_restatement_is_critical(self):
        ctx = CompanyContext(
            issuer_id="X",
            as_of="2026-12-24",
            governance={},
            extra={"restatements": [{"filed": "2026-11-01", "category": FINANCIAL_STATEMENT_RESTATEMENT, "summary": "the company restated its financial statements"}], "filings_complete": True},
        )
        self.assertEqual(restatement(ctx, {}).status, Status.CRITICAL)

    def test_contrast_old_remediated_is_historical(self):
        ctx = CompanyContext(
            issuer_id="X",
            as_of="2026-12-24",
            governance={},
            extra={"restatements": [{"filed": "2006-11-06", "category": FINANCIAL_STATEMENT_RESTATEMENT, "remediated": True, "summary": "options restatement"}], "filings_complete": True},
        )
        r = restatement(ctx, {})
        self.assertEqual(r.status, Status.WARNING)
        self.assertEqual(r.calculations["lifecycle_state"], "resolved_historical")


if __name__ == "__main__":
    unittest.main()
