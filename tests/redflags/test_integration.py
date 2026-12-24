"""7.2E-I integration tests: cause grouping, no double count, eligibility, unassessed."""
# pylint: disable=missing-class-docstring, missing-function-docstring, import-outside-toplevel, unused-argument, redefined-outer-name

import unittest

from invest.redflags.integration import aggregate_by_cause, consequence_model, issuer_assessment, portfolio_red_flag_summary
from invest.redflags.models import (
    ClaimCategory,
    Confidence,
    EligibilityEffect,
    Finding,
    Lifecycle,
    Materiality,
    Severity,
    Status,
)


def _f(rule, category, status, severity, materiality=Materiality.MEDIUM, lifecycle=Lifecycle.NEW, claim=ClaimCategory.CONFIRMED_FACT):
    return Finding(
        finding_id=f"RF-{rule}",
        issuer_id="ACME",
        rule_id=rule,
        rule_version="1",
        category=category,
        subcategory="s",
        segment=None,
        detection="deterministic_rule",
        status=status,
        severity=severity,
        confidence=Confidence.MEDIUM,
        materiality=materiality,
        claim_category=claim,
        lifecycle=lifecycle,
        statement=f"{rule} stmt",
        valuation_impact=EligibilityEffect.NONE,
    )


class CauseGroupingTests(unittest.TestCase):
    def test_multiple_accounting_rules_grouped_to_one_cause(self):
        fs = [
            _f("ACC_CASH_CONVERSION", "accounting_and_financial_quality", Status.SERIOUS, Severity.HIGH),
            _f("ACC_ACCRUALS", "accounting_and_financial_quality", Status.WARNING, Severity.MEDIUM),
            _f("ACC_LEVERAGE", "accounting_and_financial_quality", Status.WARNING, Severity.MEDIUM),
        ]
        groups = aggregate_by_cause(fs)
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups["reported_earnings_reliability"]["finding_count"], 3)
        self.assertEqual(groups["reported_earnings_reliability"]["max_severity"], "high")


class ConsequenceTests(unittest.TestCase):
    def test_no_numeric_haircut_and_double_count_avoided(self):
        fs = [_f("ACC_CASH_CONVERSION", "accounting_and_financial_quality", Status.SERIOUS, Severity.HIGH)]
        model = consequence_model(fs)
        self.assertIsNone(model["valuation_haircut"])
        self.assertTrue(model["double_counting_avoided"])
        self.assertIn("reported_earnings_reliability", model["reduced_confidence_causes"])

    def test_critical_blocks_purchase_not_sell(self):
        fs = [_f("ACC_RESTATEMENT", "accounting_and_financial_quality", Status.CRITICAL, Severity.CRITICAL, claim=ClaimCategory.CONFIRMED_FACT)]
        model = consequence_model(fs)
        self.assertFalse(model["purchase_eligibility"]["automatic_purchase_allowed"])
        self.assertTrue(model["purchase_eligibility"]["requires_manual_review"])
        self.assertIn("never", model["purchase_eligibility"]["note"])

    def test_clear_findings_allow_purchase(self):
        fs = [_f("ACC_LEVERAGE", "accounting_and_financial_quality", Status.CLEAR, Severity.NONE)]
        self.assertTrue(consequence_model(fs)["purchase_eligibility"]["automatic_purchase_allowed"])


class UnassessedTests(unittest.TestCase):
    def test_no_coverage_is_unassessed_not_healthy(self):
        a = issuer_assessment([], covered=False)
        self.assertTrue(a["unassessed"])
        self.assertEqual(a["purchase_eligibility"], "unassessed")
        self.assertIn("NOT healthy", a["note"])


class PortfolioSummaryTests(unittest.TestCase):
    def test_affected_nav_counted_once_per_issuer(self):
        holdings = [
            {
                "issuer_id": "A",
                "nav": 100.0,
                "covered": True,
                "findings": [
                    _f("ACC_CASH_CONVERSION", "accounting_and_financial_quality", Status.SERIOUS, Severity.HIGH),
                    _f("ACC_LEVERAGE", "accounting_and_financial_quality", Status.WARNING, Severity.MEDIUM),
                ],
            },
            {"issuer_id": "B", "nav": 50.0, "covered": True, "findings": [_f("ACC_LEVERAGE", "accounting_and_financial_quality", Status.CLEAR, Severity.NONE)]},
            {"issuer_id": "C", "nav": 25.0, "covered": False, "findings": []},
        ]
        s = portfolio_red_flag_summary(holdings)
        # A affected once (100), B clear, C unassessed; total 175
        self.assertEqual(s["affected_nav"], 100.0)
        self.assertEqual(s["total_nav"], 175.0)
        self.assertIn("issuer_id", s["unassessed"][0])
        self.assertEqual(len(s["unassessed"]), 1)

    def test_lifecycle_buckets(self):
        holdings = [
            {
                "issuer_id": "A",
                "nav": 10.0,
                "covered": True,
                "findings": [
                    _f("R1", "accounting_and_financial_quality", Status.WARNING, Severity.MEDIUM, lifecycle=Lifecycle.NEW),
                    _f("R2", "accounting_and_financial_quality", Status.SERIOUS, Severity.HIGH, lifecycle=Lifecycle.WORSENING),
                    _f("R3", "accounting_and_financial_quality", Status.CLEAR, Severity.NONE, lifecycle=Lifecycle.RESOLVED),
                ],
            },
        ]
        s = portfolio_red_flag_summary(holdings)
        self.assertEqual(len(s["newly_emerging"]), 1)
        self.assertEqual(len(s["worsening"]), 1)
        self.assertEqual(len(s["resolved"]), 1)


if __name__ == "__main__":
    unittest.main()
