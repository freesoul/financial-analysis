"""Tests for shared economic, volatility, event-duration and sector conditions."""

import copy
import json
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from invest.cases.conditions_case import (
    build_conditions_case_report,
    replay_conditions_case_report,
)
from invest.conditions.cache import ConditionDependencyCache
from invest.conditions.macro import build_regional_macro
from invest.conditions.model import (
    SECTOR_CYCLE_CLASSIFICATIONS,
    DurationBranch,
    classify_operating_cycle,
    classify_sector,
    drawdown_from_peak,
    event_duration_metrics,
    moving_average,
    percentile_rank,
    realized_volatility,
    trailing_return,
    uncertainty_interval,
)
from invest.conditions.series import summarize_series
from invest.config import fixtures_dir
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

    def test_operating_cycle_classifications_and_insufficient_gate(self):
        self.assertEqual(
            classify_operating_cycle(
                level_score=0.7,
                momentum_score=0.8,
                improving_count=2,
                deteriorating_count=0,
                valid_count=2,
            ),
            "expansion",
        )
        self.assertEqual(
            classify_operating_cycle(
                level_score=0.3,
                momentum_score=0.8,
                improving_count=2,
                deteriorating_count=0,
                valid_count=2,
            ),
            "recovery",
        )
        self.assertEqual(
            classify_operating_cycle(
                level_score=0.3,
                momentum_score=0.2,
                improving_count=0,
                deteriorating_count=2,
                valid_count=2,
            ),
            "contraction",
        )
        self.assertEqual(
            classify_operating_cycle(
                level_score=0.5,
                momentum_score=0.5,
                improving_count=0,
                deteriorating_count=0,
                valid_count=2,
            ),
            "stabilization",
        )
        self.assertEqual(
            classify_operating_cycle(
                level_score=0.9,
                momentum_score=0.9,
                improving_count=1,
                deteriorating_count=0,
                valid_count=1,
            ),
            "insufficient_evidence",
        )
        self.assertEqual(
            classify_operating_cycle(
                level_score=0.6,
                momentum_score=0.6,
                improving_count=1,
                deteriorating_count=1,
                valid_count=2,
            ),
            "mixed",
        )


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
        selection = macro["europe"]["hicp_selection"]
        self.assertEqual(selection["status"], "primary_stale_fallback_fresh")
        self.assertTrue(selection["fallback_used"])
        self.assertFalse(selection["selected"]["stale"])
        self.assertEqual(selection["selected"]["source"]["series_id"], "CP0000EZ19M086NEST")
        self.assertAlmostEqual(
            selection["selected"]["value"],
            macro["europe"]["hicp_fallback"]["value"],
        )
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
        us = macro["us"]
        required_groups = {
            "inflation",
            "employment",
            "activity_and_demand",
            "yield_curve_and_real_rates",
            "credit_and_lending",
            "financial_stress_and_liquidity",
            "recession_indicators",
        }
        self.assertTrue(required_groups <= set(us))
        for key in ("headline_cpi_yoy", "core_cpi_yoy", "core_pce_yoy"):
            self.assertEqual(us["inflation"][key]["status"], "available")
            self.assertEqual(us["inflation"][key]["percentile_sufficient"], True)
        for key in ("unemployment_rate", "initial_claims", "payrolls_yoy"):
            self.assertEqual(us["employment"][key]["status"], "available")
        for path in (
            ("activity_and_demand", "industrial_production_yoy"),
            ("activity_and_demand", "real_pce_yoy"),
            ("yield_curve_and_real_rates", "slope_10y_2y"),
            ("yield_curve_and_real_rates", "slope_10y_3m"),
            ("yield_curve_and_real_rates", "ten_year_real_yield"),
            ("credit_and_lending", "hy_oas"),
            ("credit_and_lending", "ig_oas"),
            ("credit_and_lending", "lending_standards_large_mid"),
            ("financial_stress_and_liquidity", "nfci"),
            ("financial_stress_and_liquidity", "stlfsi4"),
            ("recession_indicators", "sahm_realtime"),
            ("recession_indicators", "nber_recession_indicator"),
        ):
            self.assertEqual(us[path[0]][path[1]]["status"], "available", path)
        self.assertGreater(len(us["employment"]["initial_claims"]["last_three"]), 0)
        self.assertTrue(us["employment"]["payrolls_yoy"]["freshness"]["max_age_days"] > 0)
        vol = report["volatility_conditions"]
        self.assertEqual(vol["observation_date"], "2026-12-21")
        self.assertEqual(vol["vix_close"], 17.0)
        self.assertAlmostEqual(vol["vix_percentile_3y"], 0.5502645502645502)
        self.assertGreater(vol["spx_20d_realized_volatility_pct"], 0.0)
        self.assertEqual(vol["stress_band"], "normal")
        self.assertLess(vol["vix_uncertainty_90pct_20d"]["low"], vol["vix_close"])
        self.assertGreater(vol["vix_uncertainty_90pct_20d"]["high"], vol["vix_close"])
        self.assertGreater(len(vol["missing_components"]), 0)

    def test_vx_futures_vix_options_and_historical_coverage(self):
        vol = self.report["volatility_conditions"]
        coverage = vol["historical_coverage"]
        self.assertGreater(coverage["vix_spx_sessions"], 756)
        self.assertTrue(coverage["percentile_3y_sufficient"])
        self.assertEqual(coverage["start_date"], "1990-01-02")
        vx = vol["vix_futures"]
        self.assertEqual(vx["status"], "available")
        self.assertEqual(len(vx["contracts"]), 2)
        self.assertIn(vx["term_structure"]["structure"], ("contango", "backwardation", "flat"))
        self.assertIsNotNone(vx["turnover"]["median_60_session_volume"])
        self.assertEqual(vx["turnover"]["sessions_in_median"], 60)
        self.assertFalse(vx["sample_quality"]["long_history_sufficient"])
        options = vol["vix_options"]
        self.assertEqual(options["status"], "available")
        self.assertEqual(options["report_date"], "2026-12-21")
        self.assertEqual(options["effective_open_interest_date"], "2026-12-18")
        self.assertIsNotNone(options["volume"]["call"])
        self.assertIsNotNone(options["volume"]["put"])
        self.assertIsNotNone(options["open_interest"]["call"])
        self.assertIsNotNone(options["open_interest"]["put"])
        self.assertAlmostEqual(
            options["put_call_volume_ratio"],
            options["volume"]["put"] / options["volume"]["call"],
        )
        self.assertEqual(options["turnover"]["sessions_in_median"], 60)
        self.assertFalse(options["sample_quality"]["long_history_sufficient"])
        self.assertFalse(options["expiry_breakdown_available"])
        self.assertGreater(options["turnover"]["volume_vs_60s_median"], 0)

    def test_recession_market_risk_and_financial_stress_are_separate_no_probabilities(self):
        risk = self.report["risk_panels"]
        allowed = {"low", "moderate", "elevated", "high", "insufficient_evidence"}
        self.assertIn(risk["current_recession"]["band"], allowed)
        self.assertIn(risk["recession_risk_6m"]["band"], allowed)
        self.assertIn(risk["recession_risk_12m"]["band"], allowed)
        self.assertIn(risk["financial_system_stress"]["band"], allowed)
        market = risk["market_correction_crash"]
        self.assertIn(market["correction_risk_band"], allowed)
        self.assertIn(market["crash_risk_band"], allowed)
        self.assertFalse(risk["current_recession"]["probability_published"])
        self.assertFalse(risk["recession_risk_6m"]["probability_published"])
        self.assertFalse(risk["recession_risk_12m"]["probability_published"])
        self.assertFalse(market["probability_published"])
        self.assertFalse(risk["financial_system_stress"]["probability_published"])
        self.assertIn("63 sessions", market["definitions"]["correction"])
        self.assertIn("126 sessions", market["definitions"]["crash"])
        self.assertGreater(
            risk["recession_risk_12m"]["signal_count"],
            risk["recession_risk_6m"]["signal_count"],
        )
        for panel_key in ("current_recession", "recession_risk_6m", "recession_risk_12m"):
            for signal in risk[panel_key]["signals"]:
                for field_name in ("name", "reading", "rule", "triggered", "percentile"):
                    self.assertIn(field_name, signal)
        self.assertTrue(any(signal["triggered"] for signal in risk["current_recession"]["signals"]))
        self.assertTrue(any(signal["triggered"] for signal in market["signals"]))
        self.assertIn("ECB CISS", " ".join(risk["financial_system_stress"]["missing_components"]))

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
        supported = set(SECTOR_CYCLE_CLASSIFICATIONS)
        seen = set()
        by_ticker = {item["proxy_etf"]: item for item in sectors["sectors"]}
        for ticker, item in by_ticker.items():
            self.assertIn(item["classification"], supported, ticker)
            seen.add(item["classification"])
            self.assertGreaterEqual(item["operating_cycle_view"]["indicator_count"], 2, ticker)
            self.assertEqual(item["valuation_view"]["status"], "insufficient_evidence")
            self.assertTrue(item["opportunities"])
            self.assertTrue(item["risks"])
            self.assertTrue(item["uncertainty"])
            self.assertTrue(item["invalidation_conditions"])
            self.assertFalse(item["market_price_view"]["history_sample"]["percentile_3y_sufficient"])
            self.assertIn("operating_cycle_view", item)
            self.assertIn("market_price_view", item)
            self.assertIn("operating_signal", item)
            self.assertIn(
                item["operating_signal"]["quality"],
                ("composite_operating_score", "missing"),
            )
        self.assertIn("expansion", seen)
        self.assertIn("contraction", seen)
        self.assertIn("mixed", seen)
        self.assertEqual(by_ticker["XLU"]["classification"], "contraction")
        self.assertEqual(by_ticker["XLB"]["classification"], "expansion")
        self.assertEqual(by_ticker["XLB"]["market_lead"], "weak_price_with_improving_activity")
        self.assertIn(
            "weak_price_with_improving_activity",
            {item["market_lead"] for item in sectors["sectors"]},
        )
        self.assertIn("3m", by_ticker["XLB"]["market_price_view"]["returns_usd_proxy"])
        self.assertIn("6m", by_ticker["XLB"]["market_price_view"]["returns_eur"])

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

    def test_regional_coverage_is_independent(self):
        regional = self.report["regional_conditions"]
        self.assertEqual(set(regional), {"us", "europe", "asia", "global"})
        self.assertIn("inflation", regional["us"]["macro"])
        self.assertIn("hicp", regional["europe"]["macro"])
        self.assertIn("china", regional["asia"]["macro"])
        self.assertEqual(regional["asia"]["macro"]["japan"]["status"], "insufficient_snapshot")
        fixtures = fixtures_dir() / "conditions"
        fred = json.loads((fixtures / "fred_macro.json").read_text(encoding="utf-8"))
        ecb = json.loads((fixtures / "ecb_macro.json").read_text(encoding="utf-8"))
        worldbank = json.loads((fixtures / "worldbank_macro.json").read_text(encoding="utf-8"))
        treasury = json.loads((fixtures / "treasury_yields.json").read_text(encoding="utf-8"))
        now = self.report["as_of"]
        parsed_now = datetime.fromisoformat(now)
        baseline = build_regional_macro(fred, ecb, worldbank, treasury, parsed_now)
        mutated = copy.deepcopy(fred)
        mutated["series"]["CPIAUCSL"]["values"][-1] *= 1.10
        changed = build_regional_macro(mutated, ecb, worldbank, treasury, parsed_now)
        self.assertNotEqual(
            changed["us"]["inflation"]["headline_cpi_yoy"]["value"],
            baseline["us"]["inflation"]["headline_cpi_yoy"]["value"],
        )
        self.assertEqual(changed["europe"], baseline["europe"])
        self.assertEqual(changed["asia"], baseline["asia"])

    def test_point_in_time_revisions_and_market_close_cutoffs(self):
        pit = self.report["point_in_time_checks"]
        self.assertTrue(all(pit["verified"].values()))
        values = [item["selected"]["value"] for item in pit["macro_revision_checks"]]
        self.assertEqual(values, [159044.0, 159128.0, 159071.0])
        vintages = [item["selected"]["vintage_date"] for item in pit["macro_revision_checks"]]
        self.assertEqual(vintages, ["2026-10-02", "2026-11-06", "2026-12-04"])
        self.assertIsNone(pit["macro_not_yet_published_check"]["selected"])
        markets = pit["market_close_checks"]
        self.assertEqual(markets["before_close_latest_observation"], "2026-12-18")
        self.assertEqual(markets["after_close_latest_observation"], "2026-12-21")
        earlier = build_conditions_case_report(as_of=datetime(2026, 12, 21, 12, 0, tzinfo=UTC))
        self.assertEqual(earlier["volatility_conditions"]["observation_date"], "2026-12-18")
        self.assertEqual(earlier["sector_conditions"]["observation_date"], "2026-12-18")
        self.assertEqual(self.report["volatility_conditions"]["observation_date"], "2026-12-21")

    def test_macro_pit_guard_and_sector_metadata_currency_separation(self):
        series = {"series_id": "X", "title": "test", "frequency": "monthly", "last_updated": "2026-12-20 10:00:00-06", "dates": ["2026-10-01", "2026-11-01"], "values": [1.0, 2.0]}
        early = summarize_series(series, as_of=datetime(2026, 12, 20, 12, 0, tzinfo=UTC), mode="level")
        self.assertEqual(early["status"], "not_point_in_time_current_snapshot")
        self.assertIn("ALFRED vintages", early["reason"])
        for sector in self.report["sector_conditions"]["sectors"]:
            self.assertIn("geographical_scope", sector)
            self.assertIn("currency_basis", sector)
            self.assertIn("instrument_currency", sector["currency_basis"])
            for indicator in sector["operating_cycle_view"]["indicators"]:
                if indicator.get("status") == "available":
                    for field in ("economic_relevance", "geography", "reliability"):
                        self.assertTrue(indicator.get(field), (sector["proxy_etf"], field))

    def test_shared_condition_cache_and_structured_inputs(self):
        demo = self.report["shared_condition_cache_demo"]
        self.assertEqual(demo["invalidated_keys"], ["sector_financials_panel", "us_recession_panel"])
        self.assertEqual(demo["unaffected_keys"], ["europe_macro_panel"])
        self.assertEqual(demo["remaining_valid"], ["europe_macro_panel"])
        cache = ConditionDependencyCache()
        cache.set_condition("a", "v1")
        cache.set_condition("b", "v1")
        cache.put("a_only", ("a",), "value-a")
        cache.put("b_only", ("b",), "value-b")
        invalidated = cache.set_condition("a", "v2")
        self.assertEqual(invalidated, ["a_only"])
        self.assertIsNone(cache.get("a_only"))
        self.assertEqual(cache.get("b_only"), "value-b")
        structured = self.report["structured_inputs"]
        self.assertIn("us.inflation.headline_cpi_yoy", structured["condition_ids"])
        self.assertIn("current_recession", structured["risk_bands"])
        self.assertEqual(len(structured["sector_inputs"]), 11)
        self.assertEqual(len(structured["scenario_path_ids"]), 4)
        json.dumps(structured)


def rev_vol(values):
    """Helper to test zero volatility on flat prices."""
    return realized_volatility(values, window=20)


if __name__ == "__main__":
    unittest.main()
