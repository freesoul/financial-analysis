"""Milestone 7.5.2B — acceptance artifact consistency assertions."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load(path: str) -> dict:
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


class M752BCorrectnessPassDocumentationTests(unittest.TestCase):
    def test_correctness_pass_report_matches_json(self):
        payload = _load("docs/audit/m7_5_2b_correctness_pass.json")
        report = (ROOT / "docs/audit/m7_5_2b_correctness_pass.md").read_text(encoding="utf-8")
        before = payload["before_absence_correction"]
        after = payload["after_absence_correction"]
        self.assertEqual(before["resolved_claims_depending_solely_on_keyword_absence"]["minority_interest"]["issuers"], 13)
        self.assertEqual(before["resolved_claims_depending_solely_on_keyword_absence"]["preferred_stock"]["issuers"], 8)
        self.assertEqual(after["publishable_valuations"], 7)
        self.assertEqual(after["valuations_withheld_after_absence_correction"], ["ASML", "META", "MSFT"])
        self.assertEqual(after["minority_resolved"]["issuers"], 28)
        self.assertEqual(after["preferred_resolved"]["issuers"], 29)
        for phrase in ("ASML, MSFT, META", "79.35%", "73.09%", "66.55%", "36.68%", "30.43%"):
            self.assertIn(phrase, report)


class M752BDocumentationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.coverage = _load("docs/audit/m7_5_2b_portfolio_coverage.json")
        cls.accuracy = _load("docs/audit/m7_5_2b_financial_accuracy_results.json")
        cls.component = _load("docs/audit/m7_5_2b_component_testing_results.json")
        cls.acceptance = (ROOT / "docs/audit/m7_5_2b_acceptance.md").read_text(encoding="utf-8")
        cls.reconciliation = (ROOT / "docs/audit/m7_5_2b_reconciliation.md").read_text(encoding="utf-8")
        cls.claims = (ROOT / "docs/audit/m7_5_2b_capital_claims.md").read_text(encoding="utf-8")
        cls.consistency = (ROOT / "docs/audit/m7_5_2b_readiness_consistency.md").read_text(encoding="utf-8")

    def test_required_deliverables_exist_and_json_reconciles(self):
        for path in (
            "docs/milestones/m7.5.2b_financial_reconciliation_and_valuation_readiness.md",
            "docs/audit/m7_5_2b_reconciliation.md",
            "docs/audit/m7_5_2b_capital_claims.md",
            "docs/audit/m7_5_2b_readiness_consistency.md",
            "docs/audit/m7_5_2b_financial_accuracy.md",
            "docs/audit/m7_5_2b_component_testing.md",
            "docs/audit/m7_5_2b_acceptance.md",
            "docs/audit/m7_5_2b_portfolio_coverage.json",
            "docs/audit/m7_5_2b_financial_accuracy_results.json",
            "docs/audit/m7_5_2b_component_testing_results.json",
        ):
            self.assertTrue((ROOT / path).exists(), path)
        after = self.coverage["after_7_5_2b"]
        self.assertEqual(self.coverage["research_eligible_issuers"], 47)
        self.assertEqual(after["reconciliation_grades"], {"A": 37, "D": 5, "E": 2})
        self.assertAlmostEqual(sum(after["reconciliation_grade_nav_pct"].values()), 94.54, delta=0.05)
        self.assertAlmostEqual(after["blocker_nav_pct"]["missing_compatible_analysis"], 5.46, delta=0.05)
        self.assertEqual(after["publishable_valuations"], 10)
        self.assertEqual(after["expected_return_available"], 10)
        self.assertEqual(after["allocation_eligible"], 0)
        self.assertEqual(after["reit_ffo_affo_issuer_count"], 2)
        self.assertGreater(after["recovered_observation_count"], 0)
        self.assertGreater(after["recovered_liability_observation_count"], 0)
        caps = after["capability_readiness"]
        self.assertEqual(caps["basic_fundamental_research_readiness"]["ready_issuers"], 41)
        self.assertEqual(caps["financial_statement_reconciliation"]["ready_issuers"], 37)
        self.assertEqual(caps["conventional_fcff_valuation_readiness"]["ready_issuers"], 14)
        self.assertEqual(caps["conventional_fcff_valuation_readiness"]["applicable_issuers"], 38)
        self.assertEqual(caps["specialized_methodology_readiness"]["ready_issuers"], 3)
        self.assertEqual(self.accuracy["all_cases_match"], True)
        self.assertEqual(len(self.accuracy["cases"]), 6)
        self.assertTrue(self.component["all_commands_succeeded"])

    def test_markdown_reports_match_machine_readable_aggregates(self):
        after = self.coverage["after_7_5_2b"]
        caps = after["capability_readiness"]
        for text in (self.acceptance, self.reconciliation):
            self.assertIn("81.11%", text)
            self.assertIn("37/47", text)
        self.assertIn("62.94%", self.acceptance)
        self.assertIn("14/47", self.acceptance)
        self.assertIn("55.50%", self.acceptance)
        self.assertIn("25.71%", self.acceptance)
        self.assertIn("3/6", self.acceptance)
        self.assertIn("46.26%", self.acceptance)
        self.assertIn("469", self.acceptance)
        self.assertIn("109", self.acceptance)
        self.assertIn(str(after["recovered_claim_evidence_count"]), self.acceptance)
        self.assertIn("80.79%", self.claims)
        self.assertIn("88.73%", self.claims)
        self.assertIn("82.45%", self.claims)
        self.assertIn("69.92%", self.claims)
        self.assertIn("24 hand-solvable", self.component_text())
        for ticker in ("ADBE", "AMZN", "ASML", "AVGO", "GOOG", "MU", "NFLX", "NVDA", "MSFT", "META"):
            self.assertIn(ticker, self.consistency)
        self.assertIn("AMZN is grade D", self.consistency)
        self.assertEqual(caps["financial_statement_reconciliation"]["grade_A_issuers"], 37)
        self.assertEqual(after["claims_unresolved_issuers"].get("short_term_investments"), 22)

    def component_text(self) -> str:
        return (ROOT / "docs/audit/m7_5_2b_component_testing.md").read_text(encoding="utf-8")


if __name__ == "__main__":
    unittest.main()
