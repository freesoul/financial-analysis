"""7.2G-R3 tests: structured management guidance and promise-ledger integration (offline)."""

from __future__ import annotations

import copy
import unittest

from invest.analysis.guidance import (
    MIN_EVALUATED_FOR_CREDIBILITY,
    build_structured_guidance,
    compare_guidance_to_forecast,
    guidance_assumption_hints,
    management_quality_from_ledger,
    summary_for_research,
)


def _evidence(evidence_id: str, text: str, published: str = "2027-01-15") -> dict:
    return {
        "evidence_id": evidence_id,
        "kind": "earnings_release_excerpt",
        "text": text,
        "published_at": published,
        "source_url": f"https://sec.gov/{evidence_id}",
    }


def _analysis(evidence: list[dict], *, latest_period_end: str = "2026-12-31", revenue: float = 10000.0) -> dict:
    return {
        "evidence": evidence,
        "financial_package": {
            "company_inputs": {
                "reporting_currency": "USD",
                "history": [{"period_end": latest_period_end, "metrics": {"revenue": revenue}}],
            }
        },
    }


def _ledger_commitment(metric: str, period: str, low: float, high: float, actual: float | None, *, index: int = 0, external_shock: bool = False) -> dict:
    return {
        "commitment_id": f"{metric}:{period}",
        "metric": metric,
        "period": period,
        "basis": "yoy" if metric == "revenue_growth" else "reported",
        "currency": "USD",
        "representative": "management",
        "published": "2022-02-01",
        "original": {"low": low, "high": high, "definition": metric, "unit": "pct", "deadline": None},
        "revisions": [],
        "actual": actual,
        "actual_period": period,
        "actual_definition": metric,
        "external_shock": external_shock,
        "abandoned": False,
        "evidence": [{"evidence_id": f"E-{metric}-{period}-{index}", "source_url": "https://sec.gov/x", "quote": "guidance", "published_at": "2022-02-01"}],
    }


def _track_record(*outcomes: bool) -> list[dict]:
    commitments = []
    for index, hit in enumerate(outcomes):
        period = f"FY{2021 + index}"
        commitments.append(_ledger_commitment("revenue_growth", period, 0.05, 0.10, 0.08 if hit else 0.01, index=index))
    return commitments


class StructuredExtractionTests(unittest.TestCase):
    def test_extracts_ranges_and_forward_period_per_metric(self):
        analysis = _analysis(
            [
                _evidence("E-REV", "We expect full-year FY2027 revenue growth of 8% to 10%."),
                _evidence("E-MARGIN", "We expect full-year FY2027 operating margin of 45% to 46%."),
                _evidence("E-CAPEX", "We expect full-year FY2027 capital expenditures between $2.0 billion and $2.2 billion."),
            ]
        )
        guidance = build_structured_guidance(analysis, as_of="2027-03-01")

        self.assertTrue(guidance["available"])
        self.assertEqual(len(guidance["commitments"]), 3)
        by_metric = {item["metric"]: item for item in guidance["commitments"]}
        self.assertAlmostEqual(by_metric["revenue_growth"]["low"], 0.08)
        self.assertAlmostEqual(by_metric["revenue_growth"]["high"], 0.10)
        self.assertAlmostEqual(by_metric["revenue_growth"]["midpoint"], 0.09)
        self.assertEqual(by_metric["revenue_growth"]["period"], "FY2027")
        self.assertAlmostEqual(by_metric["operating_margin"]["low"], 0.45)
        self.assertAlmostEqual(by_metric["operating_margin"]["high"], 0.46)
        self.assertAlmostEqual(by_metric["capex"]["low"], 2000.0)
        self.assertAlmostEqual(by_metric["capex"]["high"], 2200.0)
        self.assertEqual(by_metric["capex"]["unit"], "m")
        self.assertEqual(by_metric["capex"]["currency"], "USD")
        self.assertIn("E-REV", by_metric["revenue_growth"]["source_evidence_ids"])
        self.assertEqual(by_metric["revenue_growth"]["status"], "pending")

        forward = guidance["by_metric"]
        self.assertEqual(set(forward), {"revenue_growth", "operating_margin", "capex"})
        self.assertAlmostEqual(forward["revenue_growth"]["next_period_low"], 0.08)
        self.assertAlmostEqual(forward["revenue_growth"]["next_period_high"], 0.10)
        self.assertEqual(forward["revenue_growth"]["period"], "FY2027")
        self.assertEqual(guidance["comparability"], {"agree": [], "differ": [], "incomparable": []})
        self.assertEqual(guidance["provenance"]["forecast_start_year"], 2027)
        self.assertIsNone(guidance["credibility"])

    def test_no_guidance_evidence_returns_unavailable_without_fabrication(self):
        analysis = _analysis([_evidence("E-RESULT", "Revenue for FY2023 was $4 billion in the prior year.")])
        guidance = build_structured_guidance(analysis, as_of="2027-03-01")

        self.assertFalse(guidance["available"])
        self.assertEqual(guidance["commitments"], [])
        self.assertEqual(guidance["by_metric"], {})
        self.assertIsNone(guidance["credibility"])
        self.assertEqual(guidance["historical_accuracy"]["evaluated"], 0)
        self.assertTrue(guidance["limitations"])

    def test_missing_period_guidance_is_not_fabricated(self):
        analysis = _analysis([_evidence("E-NOPERIOD", "We expect revenue growth of 8% to 10%.")])
        guidance = build_structured_guidance(analysis, as_of="2027-03-01")
        self.assertFalse(guidance["available"])
        self.assertEqual(guidance["commitments"], [])


class CredibilityAndQualityTests(unittest.TestCase):
    def test_four_hits_one_miss_gives_hit_rate_and_credibility(self):
        guidance = build_structured_guidance({}, as_of="2026-12-01", commitments=_track_record(True, True, True, True, False))
        accuracy = guidance["historical_accuracy"]
        self.assertEqual(accuracy["evaluated"], 5)
        self.assertEqual(accuracy["hits"], 4)
        self.assertEqual(accuracy["misses"], 1)
        self.assertEqual(accuracy["hit_rate"], 0.8)
        self.assertIsNotNone(guidance["credibility"])
        self.assertGreater(guidance["credibility"], 0.0)
        self.assertLessEqual(guidance["credibility"], 1.0)

    def test_credibility_withheld_below_minimum_evaluated(self):
        guidance = build_structured_guidance({}, as_of="2026-12-01", commitments=_track_record(True, True))
        self.assertEqual(guidance["historical_accuracy"]["evaluated"], 2)
        self.assertLess(2, MIN_EVALUATED_FOR_CREDIBILITY)
        self.assertIsNone(guidance["credibility"])
        self.assertIn("credibility withheld", " ".join(guidance["limitations"]))

    def test_management_quality_classifications(self):
        high = build_structured_guidance({}, as_of="2026-12-01", commitments=_track_record(True, True, True, True, False))
        self.assertEqual(management_quality_from_ledger(high)["management_quality"], "high")

        medium = build_structured_guidance({}, as_of="2026-12-01", commitments=_track_record(True, True, True, False, False))
        self.assertEqual(management_quality_from_ledger(medium)["management_quality"], "medium")

        low = build_structured_guidance({}, as_of="2026-12-01", commitments=_track_record(True, False, False, False, False))
        self.assertEqual(management_quality_from_ledger(low)["management_quality"], "low")

        unknown = build_structured_guidance({}, as_of="2026-12-01", commitments=_track_record(True, False))
        result = management_quality_from_ledger(unknown)
        self.assertEqual(result["management_quality"], "unknown")
        self.assertIn("fewer than", result["basis"])

    def test_misses_detail_distinguishes_external_shock_from_execution_failure(self):
        commitments = [
            _ledger_commitment("revenue_growth", "FY2021", 0.05, 0.10, 0.01, index=0),
            _ledger_commitment("revenue_growth", "FY2022", 0.05, 0.10, 0.01, index=1, external_shock=True),
            _ledger_commitment("revenue_growth", "FY2023", 0.05, 0.10, 0.08, index=2),
        ]
        quality = management_quality_from_ledger(build_structured_guidance({}, as_of="2026-12-01", commitments=commitments))
        misses = quality["guidance_track_record"]["misses_detail"]
        self.assertEqual(len(misses), 2)
        by_period = {item["period"]: item for item in misses}
        self.assertTrue(by_period["FY2021"]["execution_failure"])
        self.assertFalse(by_period["FY2022"]["execution_failure"])
        self.assertTrue(by_period["FY2022"]["external_shock"])


class AssumptionHintTests(unittest.TestCase):
    def _guidance_with_forward(self, outcomes: tuple[bool, ...]):
        commitments = _track_record(*outcomes)
        commitments.append(_ledger_commitment("revenue_growth", "FY2027", 0.08, 0.10, None, index=99))
        return build_structured_guidance({}, as_of="2026-12-01", commitments=commitments)

    def test_credible_guidance_returns_bounded_evidence_cited_anchors(self):
        guidance = self._guidance_with_forward((True, True, True, True, False))
        hints = guidance_assumption_hints(guidance, credibility_min=0.5)

        self.assertTrue(hints["available"])
        anchor = hints["hints"]["revenue_growth"]
        self.assertEqual(anchor["forecast_metric"], "revenue_growth")
        self.assertAlmostEqual(anchor["low"], 0.08)
        self.assertAlmostEqual(anchor["high"], 0.10)
        self.assertEqual(anchor["period"], "FY2027")
        self.assertEqual(anchor["credibility"], guidance["credibility"])
        self.assertTrue(anchor["evidence_ids"])
        self.assertTrue(anchor["usable_as_model_anchor"])

    def test_low_credibility_guidance_is_not_injected_as_anchor(self):
        guidance = self._guidance_with_forward((True, False, False, False, False))
        hints = guidance_assumption_hints(guidance, credibility_min=0.5)
        self.assertFalse(hints["available"])
        self.assertEqual(hints["hints"], {})
        self.assertIn("below the anchor threshold", hints["note"])

    def test_unavailable_credibility_is_not_injected_as_anchor(self):
        guidance = self._guidance_with_forward((True, True))
        self.assertIsNone(guidance["credibility"])
        hints = guidance_assumption_hints(guidance)
        self.assertFalse(hints["available"])
        self.assertEqual(hints["hints"], {})
        self.assertIn("credibility is unavailable", hints["note"])


class ForecastComparisonTests(unittest.TestCase):
    def _guidance(self) -> dict:
        analysis = _analysis(
            [
                _evidence("E-REV", "We expect full-year FY2027 revenue growth of 8% to 10%."),
                _evidence("E-MARGIN", "We expect full-year FY2027 operating margin of 45% to 46%."),
                _evidence("E-CAPEX", "We expect full-year FY2027 capital expenditures between $2.0 billion and $2.2 billion."),
                _evidence("E-FCF", "We expect full-year FY2027 free cash flow between $1.2 billion and $1.4 billion."),
                _evidence("E-Q3REV", "We provide guidance for its fiscal 2027 third quarter: revenue between $2.5 billion and $2.6 billion."),
            ]
        )
        return build_structured_guidance(analysis, as_of="2027-03-01")

    def _forecast(self) -> dict:
        return {
            "assumptions": [
                {"metric": "revenue_growth", "values": [0.09, 0.08, 0.07]},
                {"metric": "ebit_margin", "values": [0.30, 0.45, 0.46]},
                {"metric": "capex_pct_revenue", "values": [0.20, 0.20, 0.20]},
            ],
            "rows": [
                {"year": 1, "revenue": 10000.0, "capex": 2050.0},
                {"year": 2, "revenue": 10800.0, "capex": 2100.0},
                {"year": 3, "revenue": 11600.0, "capex": 2150.0},
            ],
        }

    def test_inside_range_agrees_and_material_departure_differs(self):
        guidance = self._guidance()
        comparison = compare_guidance_to_forecast(guidance, self._forecast(), horizon=3, forecast_currency="USD")
        rows = {(row["metric"], row["period"]): row for row in comparison["rows"]}

        revenue = rows[("revenue_growth", "FY2027")]
        self.assertEqual(revenue["status"], "agree")
        self.assertFalse(revenue["material"])
        self.assertEqual(revenue["forecast_year"], 1)

        capex = rows[("capex", "FY2027")]
        self.assertEqual(capex["status"], "agree")

        margin = rows[("operating_margin", "FY2027")]
        self.assertEqual(margin["status"], "differ")
        self.assertTrue(margin["material"])
        self.assertTrue(margin["requires_adversarial_review"])
        self.assertEqual(margin["resolution"], "flagged_for_adversarial_review")
        self.assertIn("explicit departure mechanism", margin["reason"])

        summary = comparison["summary"]
        self.assertEqual(summary["agree"], 2)
        self.assertEqual(summary["differ"], 1)
        self.assertEqual(summary["incomparable"], 2)
        self.assertEqual(summary["material_differences"], 1)
        self.assertEqual(summary["unresolved_differences"], 1)
        # The disagreement is surfaced in the grouped block, not silently accepted.
        self.assertEqual(len(comparison["comparability"]["differ"]), 1)

    def test_model_mechanism_resolves_material_difference(self):
        forecast = self._forecast()
        forecast["assumptions"][1]["mechanism"] = "mix shift to higher-margin services lifts operating margin"
        comparison = compare_guidance_to_forecast(self._guidance(), forecast, horizon=3, forecast_currency="USD")
        margin = next(row for row in comparison["rows"] if row["metric"] == "operating_margin")
        self.assertEqual(margin["status"], "differ")
        self.assertTrue(margin["material"])
        self.assertFalse(margin["requires_adversarial_review"])
        self.assertEqual(margin["resolution"], "model_justification_recorded")
        self.assertIn("mix shift", margin["model_mechanism"])
        self.assertEqual(comparison["summary"]["unresolved_differences"], 0)

    def test_unsupported_metric_and_wrong_period_are_incomparable(self):
        comparison = compare_guidance_to_forecast(self._guidance(), self._forecast(), horizon=3, forecast_currency="USD")
        rows = {(row["metric"], row["period"]): row for row in comparison["rows"]}
        fcf = rows[("fcf", "FY2027")]
        self.assertEqual(fcf["status"], "incomparable")
        self.assertIn("no comparable", fcf["reason"])
        quarter = rows[("revenue", "Q32027")]
        self.assertEqual(quarter["status"], "incomparable")
        self.assertIn("quarterly guidance", quarter["reason"])

    def test_currency_mismatch_is_incomparable_for_monetary_metrics_only(self):
        comparison = compare_guidance_to_forecast(self._guidance(), self._forecast(), horizon=3, forecast_currency="EUR")
        rows = {(row["metric"], row["period"]): row for row in comparison["rows"]}
        # Rate metrics are currency-agnostic; absolute-currency metrics are not comparable.
        self.assertEqual(rows[("revenue_growth", "FY2027")]["status"], "agree")
        self.assertEqual(rows[("operating_margin", "FY2027")]["status"], "differ")
        for key in (("capex", "FY2027"), ("fcf", "FY2027"), ("revenue", "Q32027")):
            self.assertEqual(rows[key]["status"], "incomparable")
            self.assertIn("currency mismatch", rows[key]["reason"])
        self.assertEqual(comparison["summary"]["agree"], 1)
        self.assertEqual(comparison["summary"]["differ"], 1)
        self.assertEqual(comparison["summary"]["incomparable"], 3)

    def test_monetary_guidance_with_unknown_currency_is_incomparable(self):
        commitments = [
            _ledger_commitment("revenue", "FY2027", 1000.0, 1100.0, None),
            _ledger_commitment("revenue_growth", "FY2027", 0.08, 0.10, None),
        ]
        for commitment in commitments:
            commitment["currency"] = None
        guidance = build_structured_guidance({}, as_of="2026-12-01", commitments=commitments)
        forecast = {
            "assumptions": [
                {"metric": "revenue_level", "values": [1050.0]},
                {"metric": "revenue_growth", "values": [0.09]},
            ]
        }
        comparison = compare_guidance_to_forecast(guidance, forecast, horizon=1, forecast_currency="USD")
        rows = {row["metric"]: row for row in comparison["rows"]}
        self.assertEqual(rows["revenue"]["status"], "incomparable")
        self.assertIn("currency_unknown", rows["revenue"]["reason"])
        # A rate metric is unaffected by the unknown currency.
        self.assertEqual(rows["revenue_growth"]["status"], "agree")

    def test_non_calendar_fiscal_year_is_year_aligned_with_assumed_calendar(self):
        commitment = _ledger_commitment("revenue_growth", "FY2027", 0.08, 0.10, None)
        commitment["currency"] = None  # rate metrics are currency-agnostic
        guidance = build_structured_guidance({}, as_of="2026-12-01", commitments=[commitment])
        comparison = compare_guidance_to_forecast(guidance, {"revenue_growth": [0.09]}, horizon=1, start_year=2027)
        row = comparison["rows"][0]
        self.assertEqual(row["status"], "agree")
        self.assertEqual(row["forecast_year"], 1)
        self.assertEqual(row["limitations"], ["fiscal_calendar_assumed"])

        known_calendar = compare_guidance_to_forecast(guidance, {"revenue_growth": [0.09]}, horizon=1, start_year=2027, fiscal_year_end_month=6)
        self.assertEqual(known_calendar["rows"][0]["status"], "agree")
        self.assertEqual(known_calendar["rows"][0]["limitations"], [])

    def test_period_outside_horizon_is_incomparable(self):
        comparison = compare_guidance_to_forecast(self._guidance(), self._forecast(), horizon=0, forecast_currency="USD")
        self.assertEqual(comparison["summary"]["incomparable"], 5)
        annual = [row for row in comparison["rows"] if row["period"] == "FY2027"]
        self.assertTrue(annual)
        self.assertTrue(all("after the 0-year forecast horizon" in row["reason"] for row in annual))

    def test_metric_to_values_mapping_is_accepted(self):
        mapping = {
            "revenue_growth": [0.09, 0.08, 0.07],
            "ebit_margin": [0.30, 0.45, 0.46],
        }
        comparison = compare_guidance_to_forecast(self._guidance(), mapping, horizon=3, forecast_currency="USD")
        rows = {(row["metric"], row["period"]): row for row in comparison["rows"]}
        self.assertEqual(rows[("revenue_growth", "FY2027")]["status"], "agree")
        self.assertEqual(rows[("operating_margin", "FY2027")]["status"], "differ")
        self.assertEqual(comparison["summary"]["agree"], 1)
        self.assertEqual(comparison["summary"]["differ"], 1)
        self.assertEqual(comparison["summary"]["incomparable"], 3)

    def test_comparison_does_not_mutate_guidance(self):
        guidance = self._guidance()
        before = copy.deepcopy(guidance)
        compare_guidance_to_forecast(guidance, self._forecast(), horizon=3, forecast_currency="USD")
        self.assertEqual(guidance, before)
        self.assertEqual(guidance["comparability"]["differ"], [])


class ResearchSummaryTests(unittest.TestCase):
    def test_structured_summary_includes_comparison_counts(self):
        analysis = _analysis(
            [
                _evidence("E-REV", "We expect full-year FY2027 revenue growth of 8% to 10%."),
                _evidence("E-MARGIN", "We expect full-year FY2027 operating margin of 45% to 46%."),
                _evidence("E-CAPEX", "We expect full-year FY2027 capital expenditures between $2.0 billion and $2.2 billion."),
                _evidence("E-FCF", "We expect full-year FY2027 free cash flow between $1.2 billion and $1.4 billion."),
                _evidence("E-Q3REV", "We provide guidance for its fiscal 2027 third quarter: revenue between $2.5 billion and $2.6 billion."),
            ]
        )
        guidance = build_structured_guidance(analysis, as_of="2027-03-01")
        forecast = {
            "assumptions": [
                {"metric": "revenue_growth", "values": [0.09, 0.08, 0.07]},
                {"metric": "ebit_margin", "values": [0.30, 0.45, 0.46]},
            ],
            "rows": [{"year": 1, "revenue": 10000.0, "capex": 2050.0}],
        }
        comparison = compare_guidance_to_forecast(guidance, forecast, horizon=3, forecast_currency="USD")
        summary = summary_for_research(guidance, comparison=comparison)

        self.assertTrue(summary["available"])
        self.assertEqual(summary["guidance_evidence_count"], 5)
        self.assertEqual(summary["structured_commitment_count"], 5)
        self.assertTrue(summary["forward_guidance"])
        self.assertEqual(summary["comparison_summary"]["agree"], 2)
        self.assertEqual(summary["comparison_summary"]["differ"], 1)
        self.assertEqual(summary["comparison_summary"]["incomparable"], 2)
        self.assertEqual(len(summary["comparison_rows"]), 5)
        self.assertEqual(summary["management_quality"], "unknown")
        self.assertIsInstance(summary["limitation"], str)
        self.assertTrue(all(isinstance(item, str) for item in summary["limitations"]))

    def test_summary_without_comparison_is_still_structured(self):
        guidance = build_structured_guidance(_analysis([_evidence("E-REV", "We expect full-year FY2027 revenue growth of 8% to 10%.")]), as_of="2027-03-01")
        summary = summary_for_research(guidance)
        self.assertIsNone(summary["comparison_summary"])
        self.assertEqual(summary["comparison_rows"], [])
        self.assertEqual(summary["forward_guidance"][0]["metric"], "revenue_growth")
        self.assertEqual(summary["management_quality"], "unknown")


if __name__ == "__main__":
    unittest.main()
