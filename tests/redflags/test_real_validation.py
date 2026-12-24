"""7.2E-K2 tests: real-data historical validation set + honest statistics."""
# pylint: disable=missing-class-docstring, missing-function-docstring, import-outside-toplevel, unused-argument, redefined-outer-name

import unittest

from invest.redflags.real_validation import REAL_CASES, _wilson, real_validation_report, run_real_case
from invest.redflags.validation import validation_report


class RealValidationTests(unittest.TestCase):
    def setUp(self):
        self.report = real_validation_report()

    def test_required_categories_present(self):
        categories = {case["category"] for case in REAL_CASES.values()}
        for required in (
            "accounting_manipulation_or_restatement",
            "governance_failure",
            "excessive_leverage",
            "aggressive_acquisitions",
            "guidance_credibility",
            "healthy_company",
            "temporary_cyclical_deterioration",
            "complex_but_legitimate_accounting",
        ):
            self.assertIn(required, categories)

    def test_sample_sizes_and_uncertainty_reported(self):
        sample = self.report["sample"]
        self.assertEqual(sample["should_flag"] + sample["should_clear"], sample["total"])
        det = self.report["detection"]
        low, high = det["wilson_95_ci"]
        self.assertLessEqual(low, det["rate"])
        self.assertGreaterEqual(high, det["rate"])
        # small-sample uncertainty is explicit
        self.assertLess(det["wilson_95_ci"][1] - det["wilson_95_ci"][0], 1.01)

    def test_detection_and_misses_reported(self):
        det = self.report["detection"]
        self.assertEqual(det["detected"] + len(det["missed"]), det["n"])
        self.assertEqual(det["rate"], round(det["detected"] / det["n"], 4))

    def test_false_positives_reported(self):
        fp = self.report["false_positives"]
        self.assertEqual(fp["n"] + 0, len([c for c in REAL_CASES.values() if c["expect"] == "clear"]))
        self.assertIsNotNone(fp["rate"])

    def test_contamination_documented(self):
        self.assertTrue(self.report["contamination"]["retrospective_case_selection"])
        self.assertFalse(self.report["contamination"]["ai_assisted_recognition_counted"])

    def test_healthy_and_cyclical_do_not_become_high_severity(self):
        healthy = run_real_case("healthy_compounders")
        self.assertNotIn(healthy["highest_severity"], ("high", "critical"))
        cyclical = run_real_case("temporary_cyclical")
        self.assertNotIn("BUS_STRUCTURAL_DECLINE", cyclical["actionable_rules"])

    def test_deterministic(self):
        self.assertEqual(run_real_case("manipulation_restatement")["actionable_rules"], run_real_case("manipulation_restatement")["actionable_rules"])

    def test_does_not_replace_synthetic_fixtures(self):
        synthetic = validation_report()
        # the two synthetic credible fixtures remain regression cases in the original harness
        self.assertIn("high_quality", synthetic["cases"])
        self.assertIn("successful", synthetic["cases"])


class WilsonTests(unittest.TestCase):
    def test_wilson_bounds(self):
        low, high = _wilson(5, 5)
        self.assertLess(low, 1.0)
        self.assertEqual(high, 1.0)
        self.assertEqual(_wilson(0, 0), (0.0, 1.0))


if __name__ == "__main__":
    unittest.main()
