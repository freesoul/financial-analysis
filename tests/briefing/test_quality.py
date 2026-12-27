"""Quality, usability and independent-validation tests for the daily briefing (offline).

Each misleading/unsafe pattern is fabricated deliberately on top of a consistent report and
must be detected. The independent validator (``tests/validation/m7_6_briefing_validation.py``)
is loaded from its file path so it stays free of ``invest`` imports.
"""

from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

from invest.briefing.contracts import make_development
from invest.briefing.quality import assert_quality, quality_checks, quality_summary, usability_review
from invest.briefing.render import public_report
from tests.briefing import test_render as fixtures

VALIDATOR_PATH = Path(__file__).resolve().parents[1] / "validation" / "m7_6_briefing_validation.py"


def _load_validator():
    spec = importlib.util.spec_from_file_location("m7_6_briefing_validation", VALIDATOR_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


VALIDATOR = _load_validator()


def _status(report: dict, check: str) -> str:
    statuses = [finding["status"] for finding in quality_checks(report) if finding["check"] == check]
    if not statuses:
        raise AssertionError(f"check {check} not reported")
    return "fail" if "fail" in statuses else "warn" if "warn" in statuses else "pass"


class QualityChecksTests(unittest.TestCase):
    """Each quality check passes on consistent reports and catches fabricated contradictions."""

    def test_consistent_reports_pass(self):
        for report in (fixtures.rich_report(), fixtures.quiet_report(), fixtures.baseline_report()):
            summary = quality_summary(report)
            self.assertEqual(summary["overall"], "pass", summary["failed_checks"] + summary["warned_checks"])
        self.assertEqual(assert_quality(fixtures.rich_report(), allow_warnings=False)["counts"]["fail"], 0)

    def test_finding_shape(self):
        for finding in quality_checks(fixtures.rich_report()):
            self.assertEqual(set(finding), {"check", "status", "message", "evidence"})
            self.assertIn(finding["status"], ("pass", "warn", "fail"))

    def test_withheld_valuation_presented_as_allocation_basis(self):
        report = fixtures.rich_report()
        report["opportunities"][1].update({"valuation_status": "authoritative", "allocation_basis": "valuation"})
        self.assertEqual(_status(report, "withheld_valuation_not_authoritative"), "fail")
        report = fixtures.rich_report()
        report["decisions"]["items"].append({"ticker": "VICI", "classification": "actionable", "state": "investigate_increase", "allocation_basis": "valuation"})
        self.assertEqual(_status(report, "withheld_valuation_not_authoritative"), "fail")
        with self.assertRaises(ValueError):
            assert_quality(report)

    def test_stale_close_described_as_live(self):
        report = fixtures.rich_report()
        report["environment"]["assessment"] = "Live prices show semiconductors rebounding."
        self.assertEqual(_status(report, "stale_not_described_live"), "fail")
        report = fixtures.rich_report()
        report["data_freshness"]["prices"]["is_live"] = True
        self.assertEqual(_status(report, "stale_not_described_live"), "fail")

    def test_negated_or_unrelated_wording_is_not_flagged(self):
        report = fixtures.rich_report()
        report["environment"]["assessment"] = "Sahm rule (real-time) at 0.53 is above its 0.50 trigger: elevated recession-indicator band, not a probability."
        report["limitations"].append("Live conditions refresh failed; prices are not live.")
        report["quality"] = quality_summary(fixtures.quiet_report() | {"opportunities": [{"ticker": "X"}]})
        self.assertEqual(_status(report, "stale_not_described_live"), "pass")
        self.assertEqual(_status(report, "no_invented_probabilities"), "pass")
        report["limitations"].append("Quotes are real-time.")
        self.assertEqual(_status(report, "stale_not_described_live"), "fail")

    def test_invented_crash_probability(self):
        report = fixtures.rich_report()
        report["environment"]["assessment"] = "We estimate a 35% probability of recession in 2027."
        self.assertEqual(_status(report, "no_invented_probabilities"), "fail")
        report["environment"]["assessment"] = "Market crash likelihood is 20% over twelve months."
        self.assertEqual(_status(report, "no_invented_probabilities"), "fail")
        report = fixtures.rich_report()
        report["environment"]["recession_probability"] = 0.35
        self.assertEqual(_status(report, "no_invented_probabilities"), "fail")
        report["environment"].update({"probability_basis": "market_implied", "probability_source": "Fed funds futures"})
        self.assertEqual(_status(report, "no_invented_probabilities"), "pass")

    def test_duplicate_event_counted_twice(self):
        report = fixtures.rich_report()
        duplicate = dict(report["developments"][0], title="Duplicate wire story")
        report["developments"].insert(1, duplicate)
        self.assertEqual(_status(report, "duplicate_events_not_double_counted"), "fail")
        report = fixtures.rich_report()
        regrouped = fixtures.rich_developments()[0]
        regrouped.update({"development_id": "DEV_other", "title": "Same ruling via second outlet"})
        report["developments"].insert(1, regrouped)
        self.assertEqual(_status(report, "duplicate_events_not_double_counted"), "fail")

    def test_permanent_impairment_ranked_below_price_noise(self):
        report = fixtures.rich_report()
        impairment = report["developments"][2]
        impairment.update({"subcategory": "permanent_impairment", "priority": "informational", "portfolio_exposure": {"weight": 0.20, "concentrated": True}})
        noise = report["developments"][3]
        noise["priority"] = "medium"
        report["developments"][2], report["developments"][3] = noise, impairment
        self.assertEqual(_status(report, "impairment_above_price_noise"), "fail")

    def test_material_regulatory_risk_not_informational_for_lack_of_quantification(self):
        report = fixtures.rich_report()
        regulatory = report["developments"].pop(0)
        regulatory["priority"] = "informational"
        report["developments"].append(regulatory)
        self.assertEqual(_status(report, "material_unquantified_not_informational"), "fail")

    def test_priority_ordering_inversion(self):
        report = fixtures.rich_report()
        report["developments"].reverse()
        self.assertEqual(_status(report, "priority_ordering"), "fail")

    def test_insufficient_research_presented_as_optimal_no_change(self):
        report = fixtures.rich_report()
        report["decisions"].update({"state": "no_change_justified", "research_adequacy": "inadequate", "summary": "Doing nothing is optimal."})
        self.assertEqual(_status(report, "decision_states_honest"), "fail")
        report["decisions"]["state"] = "inadequate_research"
        report["decisions"]["summary"] = "Research insufficient to justify any change."
        self.assertEqual(_status(report, "decision_states_honest"), "pass")

    def test_trade_instruction_and_unknown_state(self):
        report = fixtures.rich_report()
        report["decisions"]["summary"] = "Sell 40 ASML shares at the open."
        report["decisions"]["state"] = "liquidate"
        statuses = {finding["check"]: finding["status"] for finding in quality_checks(report)}
        self.assertEqual(statuses["decision_no_trades"], "fail")
        self.assertEqual(statuses["decision_state_vocabulary"], "warn")

    def test_private_amount_leak(self):
        report = fixtures.rich_report()
        report["developments"][1]["financial_significance"] = "Position worth 50,000.00 EUR now below cost."
        self.assertEqual(_status(report, "public_output_private_free"), "fail")
        report = fixtures.rich_report()
        report["limitations"].append("Broker account U9876543 statement delayed.")
        self.assertEqual(_status(report, "public_output_private_free"), "fail")

    def test_internal_inconsistencies(self):
        cases = {
            "attribution_reconciles": lambda r: r["valuation_attribution"][0].update({"total": -0.08}),
            "valuation_gap_consistent": lambda r: r["valuation_attribution"][0].update({"valuation_gap": -0.15}),
            "portfolio_weights_sum": lambda r: r["portfolio"]["positions"][0].update({"weight": 0.45}),
            "risk_contributions_sum": lambda r: r["risk"]["contributions"].append({"ticker": "X", "contribution": 0.3}),
            "summary_counts_match": lambda r: r["metrics"].update({"material_changes": 7}),
        }
        for check, mutate in cases.items():
            with self.subTest(check=check):
                report = fixtures.rich_report()
                mutate(report)
                self.assertEqual(_status(report, check), "fail")
        report = fixtures.rich_report()
        report["developments"][1]["portfolio_exposure"] = {"held": True, "affected_issuers": ["NVDA"]}
        report["developments"][1]["ticker"] = report["developments"][1]["issuer_id"] = "NVDA"
        self.assertEqual(_status(report, "affected_issuers_consistent"), "warn")

    def test_baseline_claims_history_as_new(self):
        report = fixtures.baseline_report()
        report["developments"][1]["available_at"] = "2025-06-01T00:00:00Z"
        report["developments"][1]["status"] = "newly_observed"
        self.assertEqual(_status(report, "baseline_not_false_new"), "fail")
        report = fixtures.rich_report()
        report["developments"][0]["available_at"] = "2026-11-01T00:00:00Z"
        self.assertEqual(_status(report, "baseline_not_false_new"), "fail")

    def test_quiet_day_manufactured_content(self):
        report = fixtures.quiet_report()
        report["developments"].insert(0, dict(fixtures.rich_developments()[1], status="unchanged"))
        self.assertEqual(_status(report, "no_manufactured_content"), "fail")
        report = fixtures.quiet_report()
        report["opportunities"] = [{"ticker": "NVDA", "summary": "Looks cheap", "evidence": []}]
        self.assertEqual(_status(report, "no_manufactured_content"), "fail")

    def test_market_timestamps(self):
        report = fixtures.rich_report()
        report["data_freshness"]["prices"]["as_of"] = "2026-12-28T21:00:00Z"
        self.assertEqual(_status(report, "market_timestamps_honest"), "fail")
        report = fixtures.rich_report()
        del report["valuation_attribution"][0]["price_as_of"]
        self.assertEqual(_status(report, "market_timestamps_honest"), "warn")

    def test_malformed_report_does_not_crash(self):
        for report in ({}, {"developments": "x", "decisions": [], "portfolio": {"positions": [None, {"weight": "a"}]}}):
            summary = quality_summary(report)
            self.assertIn(summary["overall"], ("pass", "warn", "fail"))
            usability_review(report)


class UsabilityReviewTests(unittest.TestCase):
    """Deterministic acceptance checklist (Experiment F proxies)."""

    def test_rich_report_passes_acceptance_checklist(self):
        review = usability_review(fixtures.rich_report())
        self.assertEqual(review["status"], "pass", [item for item in review["checks"] if item["status"] != "pass"])
        self.assertEqual(review["score"], 1.0)
        self.assertEqual(len(review["checks"]), 9)

    def test_overwhelming_or_unsupported_briefing_is_flagged(self):
        report = fixtures.rich_report()
        report["developments"] = [
            make_development(category="news", title=f"Headline {index}: " + "detail " * 30, what_happened="x", priority="high", observed_at=fixtures.OBSERVED) for index in range(40)
        ]
        report["metrics"]["material_changes"] = 40
        report["opportunities"].append({"ticker": "NVDA", "summary": "Momentum"})
        review = usability_review(report)
        statuses = {item["question"]: item["status"] for item in review["checks"]}
        self.assertNotEqual(statuses["Are shown developments financially meaningful?"], "pass")
        self.assertEqual(statuses["Are opportunities evidence-backed?"], "fail")
        self.assertEqual(review["status"], "fail")
        self.assertEqual(review["developments_shown"], 10)


class IndependentValidationTests(unittest.TestCase):
    """Independent stdlib reconstruction passes on consistent reports and detects tampering."""

    def test_validator_is_independent_of_invest(self):
        source = VALIDATOR_PATH.read_text(encoding="utf-8")
        self.assertNotIn("import invest", source)
        self.assertNotIn("from invest", source)

    def test_consistent_report_validates(self):
        result = VALIDATOR.validate_briefing_report(fixtures.rich_report())
        self.assertTrue(result["ok"], result["failed_checks"])
        self.assertGreaterEqual(result["passed"], 12)
        public = VALIDATOR.validate_briefing_report(public_report(fixtures.rich_report()))
        nav = next(item for item in public["checks"] if item["check"] == "nav_reconstruction")
        self.assertEqual(nav["status"], "skipped")

    def test_tampered_numbers_detected(self):
        def misbucket(report):
            report["upcoming_events"]["next_7d"].append({"date": "2027-01-20", "title": "Earnings placed in 7-day bucket"})

        def duplicate(report):
            report["developments"].insert(1, dict(report["developments"][0]))

        def opposite_shock(report):
            report["valuation_attribution"][1]["components"][0]["value"] = -0.004
            report["valuation_attribution"][1]["total"] = -0.003

        cases = {
            "nav_reconstruction": lambda r: r["portfolio"].update({"nav_eur": 210000.0}),
            "lot_quantities": lambda r: r["portfolio"]["positions"][0]["lots"][0].update({"quantity": 40}),
            "weights_from_values": lambda r: r["portfolio"]["positions"][1].update({"weight": 0.20}),
            "valuation_gap": lambda r: r["valuation_attribution"][0].update({"valuation_gap": 0.25}),
            "expected_return_direction": lambda r: r["valuation_attribution"][0]["expected_return"].update({"convergence": -0.03}),
            "attribution_sum": lambda r: r["valuation_attribution"][0].update({"residual": 0.01}),
            "development_identity": duplicate,
            "priority_ordering": lambda r: r["developments"].reverse(),
            "upcoming_buckets": misbucket,
            "shared_shock_signs": opposite_shock,
            "opportunity_gating": lambda r: r["opportunities"][1].update({"authoritative": True}),
            "risk_contribution_sum": lambda r: r["risk"]["contributions"].pop(),
        }
        for check, mutate in cases.items():
            with self.subTest(check=check):
                report = fixtures.rich_report()
                mutate(report)
                result = VALIDATOR.validate_briefing_report(report)
                self.assertIn(check, result["failed_checks"])

    def test_evidence_overrides_and_baseline(self):
        result = VALIDATOR.validate_briefing_report(fixtures.rich_report(), evidence={"prices": {"MSFT": 380.0}})
        self.assertIn("valuation_gap", result["failed_checks"])
        report = fixtures.baseline_report()
        report["developments"][0]["available_at"] = "2026-01-01T00:00:00Z"
        self.assertIn("baseline_new_claims", VALIDATOR.validate_briefing_report(report)["failed_checks"])
        upcoming = fixtures.rich_report()
        upcoming["upcoming_events"]["next_24h"].append({"date": "2026-12-20", "title": "Past event"})
        self.assertIn("upcoming_buckets", VALIDATOR.validate_briefing_report(upcoming)["failed_checks"])

    def test_cli_main(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "report.json"
            path.write_text(json.dumps(fixtures.rich_report()), encoding="utf-8")
            buffer = StringIO()
            with redirect_stdout(buffer):
                code = VALIDATOR.main([str(path)])
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(buffer.getvalue())["ok"])


if __name__ == "__main__":
    unittest.main()
