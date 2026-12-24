"""7.2E-K validation harness tests: detection, false positives, cyclical-vs-structural."""
# pylint: disable=missing-class-docstring, missing-function-docstring, import-outside-toplevel, unused-argument, redefined-outer-name

import unittest

from invest.redflags.validation import run_case_study, validation_report


class CaseStudyTests(unittest.TestCase):
    def setUp(self):
        self.report = validation_report()

    def test_high_quality_has_no_false_positive(self):
        hq = self.report["cases"]["high_quality"]
        self.assertEqual(hq["highest_severity"], "none")
        self.assertEqual(hq["purchase_eligibility"], "allowed")

    def test_successful_executor_clean(self):
        self.assertEqual(self.report["cases"]["successful"]["highest_severity"], "none")

    def test_manipulation_detected(self):
        self.assertTrue(self.report["detected_patterns"]["manipulation"])

    def test_leverage_detected(self):
        self.assertTrue(self.report["detected_patterns"]["leverage"])

    def test_governance_failure_detected(self):
        self.assertTrue(self.report["detected_patterns"]["governance_failure"])

    def test_cyclical_not_structural(self):
        self.assertTrue(self.report["cyclical_not_structural"])

    def test_no_false_positive_cases(self):
        self.assertEqual(self.report["false_positive_cases"], [])
        self.assertEqual(self.report["false_positive_rate"], 0.0)

    def test_deterministic(self):
        a = run_case_study("manipulation")
        b = run_case_study("manipulation")
        self.assertEqual(a["actionable_rules"], b["actionable_rules"])


if __name__ == "__main__":
    unittest.main()
