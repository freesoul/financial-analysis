"""7.2E-E guidance/promise ledger tests: dedup, optimism, deadline slips, compatibility."""
# pylint: disable=missing-class-docstring, missing-function-docstring, import-outside-toplevel, unused-argument, redefined-outer-name

import unittest

from invest.redflags.ledger import evaluate_commitments, ledger_findings


def _c(**kw):
    base = {
        "commitment_id": "c1",
        "metric": "revenue_growth",
        "period": "FY2025",
        "original": {"low": 0.10, "high": 0.15, "definition": "total revenue"},
        "actual": 0.12,
        "actual_period": "FY2025",
        "actual_definition": "total revenue",
    }
    base.update(kw)
    return base


class LedgerTests(unittest.TestCase):
    def test_hit_and_direction(self):
        out = evaluate_commitments([_c()])
        self.assertEqual(out["counts"]["evaluated"], 1)
        self.assertEqual(out["hit_rate"], 1.0)
        self.assertEqual(out["directional_accuracy"], 1.0)

    def test_revisions_not_counted_as_independent_forecasts(self):
        # One commitment with 3 revisions is still 1 evaluated forecast.
        out = evaluate_commitments([_c(revisions=[{"date": "2024-05", "low": 0.08, "high": 0.12}, {"date": "2024-08", "low": 0.09, "high": 0.13}, {"date": "2024-11", "low": 0.10, "high": 0.14}])])
        self.assertEqual(out["counts"]["evaluated"], 1)
        self.assertEqual(out["commitments"][0]["revision_count"], 3)

    def test_optimism_detected(self):
        out = evaluate_commitments([_c(actual=0.05), _c(commitment_id="c2", actual=0.04), _c(commitment_id="c3", actual=0.06)])
        self.assertEqual(out["counts"]["optimistic"], 3)
        self.assertEqual(out["optimism_rate"], 1.0)

    def test_incompatible_definition_refused(self):
        out = evaluate_commitments([_c(actual_definition="adjusted revenue")])
        self.assertFalse(out["commitments"][0]["evaluated"])
        self.assertIn("definition", out["commitments"][0]["excluded_reason"])

    def test_period_mismatch_refused(self):
        out = evaluate_commitments([_c(actual_period="FY2024")])
        self.assertFalse(out["commitments"][0]["evaluated"])

    def test_miss_without_shock_is_execution_failure(self):
        out = evaluate_commitments([_c(actual=0.02)])  # below 10% low
        self.assertTrue(out["commitments"][0]["execution_failure"])

    def test_miss_with_external_shock_not_execution_failure(self):
        out = evaluate_commitments([_c(actual=0.02, external_shock=True)])
        self.assertFalse(out["commitments"][0]["execution_failure"])

    def test_deadline_slips_and_definition_changes_findings(self):
        commits = [
            _c(commitment_id="a", deadline_met=False),
            _c(commitment_id="b", deadline_met=False),
            _c(commitment_id="d", revisions=[{"date": "x", "definition": "constant currency revenue"}], actual_definition="total revenue"),
        ]
        ledger = evaluate_commitments(commits)
        findings = ledger_findings(ledger, "ACME")
        rule_ids = {f.rule_id for f in findings}
        self.assertIn("GUIDE_DEADLINE_SLIPS", rule_ids)
        self.assertIn("GUIDE_DEFINITION_CHANGE", rule_ids)

    def test_low_hit_rate_finding(self):
        commits = [_c(commitment_id=str(i), actual=0.01) for i in range(4)]
        findings = ledger_findings(evaluate_commitments(commits), "ACME")
        self.assertIn("GUIDE_HIT_RATE", {f.rule_id for f in findings})


if __name__ == "__main__":
    unittest.main()
