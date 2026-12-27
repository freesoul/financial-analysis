"""7.2E/7.2F tests: control-disclosure taxonomy + finding lifecycle (active/historical/recurrence)."""
# pylint: disable=missing-class-docstring, missing-function-docstring, import-outside-toplevel, unused-argument

import unittest

from invest.redflags.context import CompanyContext
from invest.redflags.control_disclosure import (
    AUDITOR_OPINION_INTERNAL_CONTROL,
    CONFIRMED_ACCOUNTING_MISSTATEMENT,
    FINANCIAL_STATEMENT_RESTATEMENT,
    INVESTIGATION_OR_ALLEGATION,
    MATERIAL_WEAKNESS_NO_MISSTATEMENT,
    NON_RELIANCE_FINANCIAL_STATEMENTS,
    NON_RELIANCE_INTERNAL_CONTROL,
    classify_disclosure,
)
from invest.redflags.models import Severity, Status
from invest.redflags.rules_accounting import material_weakness, restatement


def _ctx(restatements=None, weaknesses=None, as_of="2026-12-24", filings_complete=True):
    return CompanyContext(issuer_id="X", as_of=as_of, governance={"internal_control_weaknesses": weaknesses or []}, extra={"restatements": restatements or [], "filings_complete": filings_complete})


class ClassificationTests(unittest.TestCase):
    def test_nvidia_disclosure_sentences_are_classified_correctly(self):
        # Verbatim NVIDIA 10-Q sentences (2026-10-25, CIK 1045810) plus straight-apostrophe variants:
        # ICFR non-reliance and auditor-opinion non-reliance are control-integrity concerns, and a
        # material weakness without misstatement is not a financial-statement restatement.
        self.assertEqual(
            classify_disclosure(
                "Management\u2019s conclusion with respect to the effectiveness of our internal control over financial reporting "
                "as of January 25, 2026, included in Item 9A of our Annual Report on Form 10-K for the fiscal year ended "
                "January 25, 2026, should no longer be relied upon."
            ),
            NON_RELIANCE_INTERNAL_CONTROL,
        )
        self.assertEqual(
            classify_disclosure("Management's conclusion with respect to the effectiveness of our internal control over financial reporting as of January 25, 2026 should no longer be relied upon."),
            NON_RELIANCE_INTERNAL_CONTROL,
        )
        self.assertEqual(
            classify_disclosure(
                "PricewaterhouseCoopers LLP\u2019s report included in such Form 10-K (insofar as it relates to the effectiveness "
                "of our internal control over financial reporting as of January 25, 2026) should no longer be relied upon."
            ),
            AUDITOR_OPINION_INTERNAL_CONTROL,
        )
        self.assertEqual(
            classify_disclosure(
                "PricewaterhouseCoopers LLP's report included in such Form 10-K (insofar as it relates to the "
                "effectiveness of our internal control over financial reporting) should no longer be relied upon."
            ),
            AUDITOR_OPINION_INTERNAL_CONTROL,
        )
        self.assertEqual(
            classify_disclosure(
                "These material weaknesses did not result in a misstatement of our previously issued historical consolidated "
                "financial statements or the Condensed Consolidated Financial Statements for the fiscal quarter ended October 25, 2026."
            ),
            MATERIAL_WEAKNESS_NO_MISSTATEMENT,
        )
        self.assertEqual(
            classify_disclosure("These material weaknesses did not result in a misstatement of our previously issued historical consolidated financial statements."),
            MATERIAL_WEAKNESS_NO_MISSTATEMENT,
        )

    def test_risk_factor_hypothetical_is_not_an_event(self):
        self.assertIsNone(classify_disclosure("we may be required to restate our financial statements"))

    def test_actual_financial_restatement(self):
        self.assertEqual(classify_disclosure("the Company restated its previously issued financial statements for fiscal 2024"), FINANCIAL_STATEMENT_RESTATEMENT)

    def test_confirmed_misstatement(self):
        self.assertEqual(classify_disclosure("These control deficiencies resulted in a material misstatement of previously reported revenue"), CONFIRMED_ACCOUNTING_MISSTATEMENT)

    def test_non_reliance_on_financial_statements(self):
        self.assertEqual(classify_disclosure("the Company's previously issued financial statements should no longer be relied upon"), NON_RELIANCE_FINANCIAL_STATEMENTS)

    def test_investigation(self):
        self.assertEqual(classify_disclosure("a purported shareholder derivative lawsuit was filed"), INVESTIGATION_OR_ALLEGATION)


class RestatementLifecycleTests(unittest.TestCase):
    def test_recent_financial_restatement_is_critical(self):
        r = restatement(_ctx(restatements=[{"filed": "2026-12-09", "category": FINANCIAL_STATEMENT_RESTATEMENT, "summary": "restated financial statements"}]), {})
        self.assertEqual(r.status, Status.CRITICAL)
        self.assertEqual(r.calculations["lifecycle_state"], "active")

    def test_recent_control_non_reliance_is_serious_not_blocking(self):
        # NVIDIA-style: ICFR non-reliance without a financial-statement restatement -> SERIOUS, not blocked.
        r = restatement(_ctx(restatements=[{"filed": "2026-12-09", "category": NON_RELIANCE_INTERNAL_CONTROL, "summary": "ICFR conclusion no longer reliable"}]), {})
        self.assertEqual(r.status, Status.SERIOUS)
        self.assertEqual(r.severity, Severity.HIGH)

    def test_weakness_without_misstatement_is_serious(self):
        r = restatement(_ctx(restatements=[{"filed": "2026-10-25", "category": MATERIAL_WEAKNESS_NO_MISSTATEMENT, "summary": "material weakness, no misstatement"}]), {})
        self.assertEqual(r.status, Status.SERIOUS)

    def test_old_financial_restatement_remediated_is_historical_warning(self):
        r = restatement(_ctx(restatements=[{"filed": "2006-11-06", "category": FINANCIAL_STATEMENT_RESTATEMENT, "remediated": True, "summary": "options restatement"}]), {})
        self.assertEqual(r.status, Status.WARNING)
        self.assertEqual(r.calculations["lifecycle_state"], "resolved_historical")

    def test_recurrence_of_financial_restatement_is_critical(self):
        events = [
            {"filed": "2020-01-01", "category": FINANCIAL_STATEMENT_RESTATEMENT, "remediated": True, "summary": "a"},
            {"filed": "2026-06-01", "category": NON_RELIANCE_FINANCIAL_STATEMENTS, "summary": "b"},
        ]
        self.assertEqual(restatement(_ctx(restatements=events), {}).status, Status.CRITICAL)


class MaterialWeaknessLifecycleTests(unittest.TestCase):
    def test_recent_weakness_is_serious(self):
        r = material_weakness(_ctx(weaknesses=[{"filed": "2026-10-25", "category": MATERIAL_WEAKNESS_NO_MISSTATEMENT, "summary": "material weakness"}]), {})
        self.assertEqual(r.status, Status.SERIOUS)
        self.assertEqual(r.calculations["lifecycle_state"], "active")

    def test_old_remediated_weakness_is_historical_warning(self):
        r = material_weakness(
            _ctx(weaknesses=[{"filed": "2010-01-01", "category": MATERIAL_WEAKNESS_NO_MISSTATEMENT, "summary": "material weakness has been fully remediated", "remediated": True}]), {}
        )
        self.assertEqual(r.status, Status.WARNING)


if __name__ == "__main__":
    unittest.main()
