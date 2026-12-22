"""Tests for shared economic, volatility, event-duration and sector conditions."""

import json
import tempfile
import unittest
from pathlib import Path

from invest.cases.conditions_case import (
    build_conditions_case_report,
    replay_conditions_case_report,
)
from invest.conditions.model import (
    DurationBranch,
    classify_sector,
    drawdown_from_peak,
    event_duration_metrics,
    moving_average,
    percentile_rank,
    realized_volatility,
    trailing_return,
    uncertainty_interval,
)
from invest.errors import EvidenceError
from invest.reporting.render import render_conditions_text, report_to_json


class ConditionsModelTests(unittest.TestCase):
    """Tests for pure conditions calculations and hand-checked examples."""

    def test_event_duration_hand_checked_example_and_revision_rule(self):
        branches = [
            DurationBranch(1.0, 0.30, "early"),
            DurationBranch(4.0, 0.50, "middle"),
            DurationBranch(10.0, 0.20, "late"),
        ]
        result = event_duration_metrics(
            branches,
            horizons=(1.0, 3.0, 6.0, 12.0),
            survived_months=3.0,
        )
        self.assertAlmostEqual(result["expected_duration_months"], 4.3)
        self.assertAlmostEqual(result["survival_probabilities"]["3.0"], 0.70)
        self.assertAlmostEqual(result["survival_probabilities"]["6.0"], 0.20)
        self.assertAlmostEqual(result["survival_probabilities"]["1.0"], 0.70)
        self.assertAlmostEqual(result["survival_probability_to_date"], 0.70)
        conditional = {row["resolution_month"]: row["conditional_weight"] for row in result["conditional_branches"]}
        self.assertAlmostEqual(conditional[4.0], 5.0 / 7.0)
        self.assertAlmostEqual(conditional[10.0], 2.0 / 7.0)
        self.assertAlmostEqual(result["conditional_expected_total_months"], 40.0 / 7.0)
        self.assertAlmostEqual(result["conditional_expected_remaining_months"], 19.0 / 7.0)
        self.assertAlmostEqual(result["forward_survival_probabilities"]["3.0"], 2.0 / 7.0)
        self.assertAlmostEqual(result["forward_survival_probabilities"]["6.0"], 2.0 / 7.0)
        self.assertAlmostEqual(result["forward_survival_probabilities"]["12.0"], 0.0)

    def test_event_duration_unweighted_real_event_scenarios(self):
        branches = [
            DurationBranch(24.0, 1.0),
            DurationBranch(30.0, 1.0),
            DurationBranch(36.0, 1.0),
        ]
        result = event_duration_metrics(branches, survived_months=20.6)
        self.assertAlmostEqual(result["expected_duration_months"], 30.0)
        self.assertAlmostEqual(result["median_duration_months"], 30.0)
        self.assertEqual(result["range_months"], [24.0, 36.0])
        self.assertAlmostEqual(result["conditional_expected_remaining_months"], 9.4)

    def test_price_and_volatility_helpers(self):
        prices = [100.0, 110.0, 99.0, 108.9]
        self.assertAlmostEqual(trailing_return(prices, 1), 0.10)
        self.assertAlmostEqual(drawdown_from_peak(prices), -0.01)
        self.assertAlmostEqual(moving_average(prices, 2), 103.95)
        self.assertIsNone(trailing_return(prices, 10))
        self.assertIsNone(moving_average(prices, 10))
        self.assertAlmostEqual(percentile_rank([1.0, 2.0, 3.0], 2.5), 2.0 / 3.0)
        interval = uncertainty_interval([1.0, 4.0, 2.0, 3.0])
        self.assertEqual(interval["low"], 1.0)
        self.assertEqual(interval["high"], 4.0)
        self.assertAlmostEqual(rev_vol([100.0] * 30), 0.0)
        rising = [100.0 * (1.01**i) for i in range(30)]
        self.assertAlmostEqual(realized_volatility(rising, window=20), 0.0, places=6)

    def test_sector_classification(self):
        self.assertEqual(classify_sector(0.05, 0.1), "expansion")
        self.assertEqual(classify_sector(-0.05, -0.1), "contraction")
        self.assertEqual(classify_sector(-0.05, 0.1), "recovery_candidate")
        self.assertEqual(classify_sector(0.05, -0.1), "valuation_review")
        self.assertEqual(classify_sector(0.05, None), "price_only_operating_missing")
        self.assertEqual(classify_sector(None, 0.1), "insufficient_price_evidence")


class ConditionsCaseTests(unittest.TestCase):
    """Tests for the combined shared conditions report and replay."""

    @classmethod
    def setUpClass(cls):
        cls.report = build_conditions_case_report()

    def test_macro_volatility_and_event_outputs_are_dated_and_source(self):
        report = self.report
        self.assertEqual(report["milestone"], "3")
        self.assertEqual(report["cost_summary"]["external_calls"], 0)
        macro = report["macro_conditions"]
        self.assertEqual(macro["euro_area"]["policy_rate"]["latest"]["value"], 2.5)
        self.assertEqual(macro["euro_area"]["policy_rate"]["latest"]["date"], "2026-12-22")
        self.assertEqual(macro["euro_area"]["hicp"]["latest"]["period"], "2025-12")
        self.assertTrue(macro["euro_area"]["hicp"]["stale"])
        self.assertGreater(macro["euro_area"]["hicp"]["staleness_days"], 60)
        self.assertAlmostEqual(macro["united_states"]["yield_curve"]["slope_10y_2y"], 0.16)
        self.assertEqual(macro["united_states"]["worldbank"]["gdp_growth"]["latest"]["year"], 2025)
        self.assertEqual(len(macro["scenario_paths"]), 4)
        self.assertEqual(
            {path["path_id"] for path in macro["scenario_paths"]},
            {
                "GLOBAL_BASELINE",
                "GLOBAL_CONTRACTION",
                "GLOBAL_INFLATION_SHOCK",
                "GLOBAL_STRONGER_GROWTH",
            },
        )
        vol = report["volatility_conditions"]
        self.assertEqual(vol["observation_date"], "2026-12-21")
        self.assertEqual(vol["vix_close"], 17.0)
        self.assertAlmostEqual(vol["vix_percentile_3y"], 0.5502645502645502)
        self.assertGreater(vol["spx_20d_realized_volatility_pct"], 0.0)
        self.assertEqual(vol["stress_band"], "normal")
        self.assertLess(vol["vix_uncertainty_90pct_20d"]["low"], vol["vix_close"])
        self.assertGreater(vol["vix_uncertainty_90pct_20d"]["high"], vol["vix_close"])
        self.assertGreater(len(vol["missing_components"]), 0)

    def test_event_duration_timeline_and_uncertainty(self):
        event = self.report["event_duration"]
        self.assertEqual(event["event_id"], "US_AUTO_SECTION232_2025")
        self.assertEqual(event["event_start_date"], "2025-04-03")
        self.assertGreater(event["event_age_months"], 20)
        self.assertEqual(len(event["timeline"]), 3)
        self.assertEqual(
            [doc["document_number"] for doc in event["timeline"]],
            ["2025-05930", "2025-07833", "2025-18015"],
        )
        duration = event["duration_model"]
        self.assertEqual(duration["expected_duration_months"], 30.0)
        self.assertEqual(duration["range_months"], [24.0, 36.0])
        self.assertIn("unweighted", event["probability_basis"].lower())
        self.assertGreater(duration["conditional_expected_remaining_months"], 0)

    def test_sector_outputs_uncertainty_and_missingness(self):
        sectors = self.report["sector_conditions"]
        self.assertEqual(len(sectors["sectors"]), 11)
        summary = sectors["market_summary"]
        self.assertEqual(summary["sector_count"], 11)
        self.assertGreater(summary["breadth_above_200d"], 0)
        self.assertLess(summary["breadth_above_200d"], 1)
        self.assertGreater(summary["relative_6m_dispersion_iqr"], 0)
        self.assertGreater(summary["operating_proxy_missing_share"], 0)
        self.assertEqual(summary["operating_proxy_missing_count"], 7)
        by_ticker = {item["proxy_etf"]: item for item in sectors["sectors"]}
        for ticker in ("XLK", "XLY", "XLF", "XLE"):
            self.assertIsNotNone(by_ticker[ticker]["operating_signal"]["value"])
        self.assertEqual(by_ticker["XLK"]["classification"], "recovery_candidate")
        self.assertEqual(by_ticker["XLY"]["classification"], "expansion")
        self.assertIsNotNone(by_ticker["XLY"]["uncertainty"]["return_3m_80pct_band"])
        self.assertEqual(by_ticker["XLB"]["operating_signal"]["quality"], "missing")
        self.assertEqual(by_ticker["XLB"]["classification"], "price_only_operating_missing")
        self.assertIn("separation", self.report)
        self.assertIn("do not alter", self.report["separation"]["statement"])
        self.assertEqual(len(self.report["checks"]), 4)
        self.assertTrue(all(check["passed"] for check in self.report["checks"]))

    def test_report_json_render_replay_and_tamper_rejection(self):
        round_tripped = json.loads(report_to_json(self.report))
        replayed = replay_conditions_case_report(round_tripped)
        self.assertEqual(replayed["manifest"]["fingerprint"], self.report["manifest"]["fingerprint"])
        self.assertEqual(replayed["macro_conditions"], self.report["macro_conditions"])
        self.assertEqual(replayed["volatility_conditions"], self.report["volatility_conditions"])
        self.assertEqual(replayed["event_duration"], self.report["event_duration"])
        self.assertEqual(replayed["sector_conditions"], self.report["sector_conditions"])
        self.assertTrue(replayed["manifest"]["replay_verification"]["verified"])
        self.assertEqual(replayed["cost_summary"]["external_calls"], 0)
        text = render_conditions_text(self.report)
        self.assertIn("Shared conditions report", text)
        self.assertIn("Volatility conditions:", text)
        self.assertIn("Event duration:", text)
        self.assertIn("Sector conditions:", text)
        tampered = json.loads(report_to_json(self.report))
        tampered["manifest"]["input_digests"]["cboe_volatility.json"] = "0" * 64
        with self.assertRaises(EvidenceError):
            replay_conditions_case_report(tampered)
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(EvidenceError):
            build_conditions_case_report(fixtures=Path(tmp))


def rev_vol(values):
    """Helper to test zero volatility on flat prices."""
    return realized_volatility(values, window=20)


if __name__ == "__main__":
    unittest.main()
