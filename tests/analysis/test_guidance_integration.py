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
        "company_id": "test_co",
        "text": text,
        "published_at": published,
        "source_url": f"https://sec.gov/{evidence_id}",
    }


def _release_evidence(evidence_id: str, text: str, available_at: str = "2026-10-20T20:00:00Z") -> dict:
    """Acquired 8-K exhibit excerpt shape: top-level ``available_at`` + metadata accession."""
    return {
        "evidence_id": evidence_id,
        "kind": "earnings_release_excerpt",
        "company_id": "test_co",
        "text": text,
        "available_at": available_at,
        "source_url": f"https://sec.gov/{evidence_id}",
        "locator": "8-K exhibit 99.1 excerpt",
        "metadata": {"accession": "0001-26-000001", "form": "8-K", "items": "2.02"},
    }


def _analysis(evidence: list[dict], *, latest_period_end: str = "2026-12-31", revenue: float = 10000.0) -> dict:
    return {
        "ticker": "TEST",
        "identity": {"company_id": "test_co", "ticker": "TEST"},
        "evidence": evidence,
        "financial_package": {
            "company_inputs": {
                "company_id": "test_co",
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
    def test_adjustments_are_annotations_not_anchors(self):
        analysis = _analysis(
            [
                _release_evidence("M", "Our updated 2026 margin guidance includes ~30 basis points negative impact associated with our Q4 headcount reductions."),
                _release_evidence("R", "We expect revenue of $51.1B, or growth of 13% (+12% on a F/X neutral basis). This is 0.2% below the mid-point of our prior 2026 revenue forecast range."),
            ]
        )
        guidance = build_structured_guidance(analysis, as_of="2026-12-20")
        types = {item["change_type"] for item in guidance["observations"]}
        self.assertEqual(types, {"level", "growth_reported", "growth_fx_neutral", "prior_guidance_revision", "bps_impact"})
        self.assertNotIn("operating_margin", guidance["by_metric"])
        self.assertAlmostEqual(guidance["by_metric"]["revenue_growth"]["next_period_low"], 0.13)
        guidance["credibility"] = 0.9
        self.assertNotIn("operating_margin", guidance_assumption_hints(guidance)["hints"])
        comparison = compare_guidance_to_forecast(guidance, {"revenue_growth": [0.13]}, horizon=1, start_year=2026, forecast_currency="USD")
        self.assertEqual([row["guidance_low"] for row in comparison["rows"] if row["metric"] == "revenue_growth"], [0.13])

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


class AccountingBasisGuidanceTests(unittest.TestCase):
    """7.2G.2 review #5: non-GAAP guidance is kept but never reconciled/compared as reported."""

    def test_non_gaap_commitment_is_excluded_from_hit_rate_and_anchors(self):
        commitment = _ledger_commitment("operating_margin", "FY2022", 0.28, 0.30, 0.29)
        commitment["accounting_basis"] = "non_gaap"
        guidance = build_structured_guidance({}, as_of="2026-12-01", commitments=[commitment])

        self.assertEqual(guidance["historical_accuracy"]["evaluated"], 0)
        self.assertEqual(guidance["commitments"][0]["status"], "pending")
        self.assertFalse(guidance["commitments"][0]["accounting_basis_compatible"])
        self.assertTrue(any("non-GAAP" in item for item in guidance["limitations"]))

    def test_non_gaap_forward_guidance_is_incomparable_to_the_reported_model(self):
        commitment = _ledger_commitment("operating_margin", "FY2027", 0.28, 0.30, None)
        commitment["accounting_basis"] = "non_gaap"
        guidance = build_structured_guidance({}, as_of="2026-12-01", commitments=[commitment])

        # A non-GAAP target is not a reported-basis anchor.
        self.assertNotIn("operating_margin", guidance["by_metric"])
        comparison = compare_guidance_to_forecast(guidance, {"ebit_margin": [0.29]}, horizon=1, start_year=2027)
        self.assertEqual(len(comparison["rows"]), 1)
        row = comparison["rows"][0]
        self.assertEqual(row["status"], "incomparable")
        self.assertIn("accounting_basis_mismatch", row["reason"])
        self.assertEqual(comparison["summary"]["incomparable"], 1)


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


class GuidanceAcquisitionEndToEndTests(unittest.TestCase):
    """7.2G.1/#4: real earnings-release guidance flows through the structured guidance block."""

    def _analysis(self) -> dict:
        return {
            "ticker": "TEST",
            "identity": {"company_id": "test_co", "ticker": "TEST"},
            "evidence": [
                _release_evidence("E-GROWTH", "Our forecast implies annual operating income growth of 20%+ for 2026."),
                _release_evidence("E-OCF", "We expect operating cash flow of ~$11 billion for fiscal 2027."),
                _release_evidence("E-FCF", "We expect full-year FY2027 free cash flow of $1.2-$1.4 billion."),
                _release_evidence("E-REV", "We expect full-year FY2027 revenue growth of 8% to 10%."),
                _release_evidence("E-MARGIN", "We expect full-year FY2027 operating margin of 30% to 31%."),
                _release_evidence("E-FUTURE", "We expect full-year FY2027 capex of $2.0 billion to $2.2 billion.", available_at="2027-02-01T20:00:00Z"),
            ],
            "financial_package": {
                "company_inputs": {
                    "company_id": "test_co",
                    "reporting_currency": "USD",
                    "history": [{"period_end": "2026-12-31", "metrics": {"revenue": 10000.0, "operating_income": 2500.0}}],
                }
            },
        }

    def test_available_at_earnings_release_excerpts_surface_commitments_and_forward_metrics(self):
        guidance = build_structured_guidance(self._analysis(), as_of="2026-12-20")

        self.assertTrue(guidance["available"])
        by_metric = {commitment["metric"]: commitment for commitment in guidance["commitments"]}
        self.assertIn("operating_income_growth", by_metric)
        self.assertIn("operating_cash_flow", by_metric)
        self.assertIn("fcf", by_metric)
        self.assertIn("revenue_growth", by_metric)
        self.assertIn("operating_margin", by_metric)
        # The 2027-02-01 excerpt is after the as-of cutoff and must not leak in.
        self.assertNotIn("capex", by_metric)

        growth = by_metric["operating_income_growth"]
        self.assertEqual(growth["period"], "FY2026")
        self.assertAlmostEqual(growth["low"], 0.20)
        self.assertIsNone(growth["high"])
        self.assertEqual(growth["bound"], "min")
        self.assertTrue(growth["directional"])
        self.assertTrue(growth["source_evidence_ids"])

        operating_cash_flow = by_metric["operating_cash_flow"]
        self.assertEqual(operating_cash_flow["period"], "FY2027")
        self.assertAlmostEqual(operating_cash_flow["low"], 11000.0)
        self.assertEqual(operating_cash_flow["currency"], "USD")
        self.assertEqual(operating_cash_flow["unit"], "m")

        forward = guidance["by_metric"]
        self.assertIn("operating_income_growth", forward)
        self.assertEqual(forward["operating_income_growth"]["period"], "FY2026")
        self.assertAlmostEqual(forward["operating_income_growth"]["next_period_low"], 0.20)
        self.assertIsNone(forward["operating_income_growth"]["next_period_high"])
        self.assertEqual(forward["operating_income_growth"]["bound"], "min")
        self.assertEqual(forward["operating_cash_flow"]["period"], "FY2027")
        self.assertIsNone(guidance["credibility"])
        self.assertIn("credibility withheld", " ".join(guidance["limitations"]))

    def test_one_sided_guidance_anchor_and_advisory_comparison(self):
        directional = _ledger_commitment("revenue_growth", "FY2027", 0.10, None, None, index=99)
        directional["original"].update({"bound": "min", "directional": True})
        directional.update({"bound": "min", "directional": True})
        guidance = build_structured_guidance({}, as_of="2026-12-01", commitments=[*_track_record(True, True, True, True, False), directional])

        hints = guidance_assumption_hints(guidance)
        self.assertTrue(hints["available"])
        anchor = hints["hints"]["revenue_growth"]
        self.assertAlmostEqual(anchor["low"], 0.10)
        self.assertIsNone(anchor["high"])
        self.assertEqual(anchor["bound"], "min")
        self.assertTrue(anchor["directional"])
        self.assertIn("floor", anchor["usage_note"])

        below = compare_guidance_to_forecast(guidance, {"revenue_growth": [0.05]}, horizon=1, start_year=2027)
        below_row = below["rows"][0]
        self.assertEqual(below_row["status"], "differ")
        self.assertTrue(below_row["material"])
        self.assertTrue(below_row["requires_adversarial_review"])
        self.assertAlmostEqual(below_row["deviation"], 0.05)
        self.assertIsNone(below_row["guidance_high"])

        satisfied = compare_guidance_to_forecast(guidance, {"revenue_growth": [0.12]}, horizon=1, start_year=2027)
        self.assertEqual(satisfied["rows"][0]["status"], "agree")


class ManagementQualityEvidenceTests(unittest.TestCase):
    def test_unavailable_evidence_is_distinguished_from_a_short_track_record(self):
        unavailable = management_quality_from_ledger(build_structured_guidance({}, as_of="2026-12-01"))
        self.assertEqual(unavailable["management_quality"], "unknown")
        self.assertIn("no quantitative management guidance evidence", unavailable["basis"])
        self.assertFalse(unavailable["guidance_track_record"]["evidence_available"])

        short = management_quality_from_ledger(build_structured_guidance({}, as_of="2026-12-01", commitments=_track_record(True, False)))
        self.assertEqual(short["management_quality"], "unknown")
        self.assertIn("fewer than", short["basis"])
        self.assertTrue(short["guidance_track_record"]["evidence_available"])

        observed = management_quality_from_ledger(build_structured_guidance({}, as_of="2026-12-01", commitments=_track_record(True, True, True, True, False)))
        self.assertEqual(observed["management_quality"], "high")
        self.assertIn("ledger hit rate", observed["basis"])


class MixedAccountingBasisTests(unittest.TestCase):
    """7.2G.2 second review A1: same metric/period on different bases stays independent."""

    def test_gaap_and_non_gaap_margin_are_evaluated_independently(self):
        analysis = {
            "ticker": "TEST",
            "identity": {"company_id": "test_co", "ticker": "TEST"},
            "evidence": [
                _evidence("E-GAAP", "We expect full-year FY2023 GAAP operating margin of 20% to 22%.", published="2023-02-01"),
                _evidence("E-NG", "We expect full-year FY2023 non-GAAP operating margin of 28% to 30%.", published="2023-02-01"),
            ],
            "financial_package": {
                "company_inputs": {
                    "company_id": "test_co",
                    "reporting_currency": "USD",
                    "history": [
                        {"period_end": "2022-12-31", "metrics": {"revenue": 1000.0, "operating_income": 200.0}},
                        {"period_end": "2023-12-31", "metrics": {"revenue": 1400.0, "operating_income": 300.0}},
                    ],
                }
            },
        }
        guidance = build_structured_guidance(analysis, as_of="2025-06-01")
        by_basis = {item["accounting_basis"]: item for item in guidance["commitments"]}
        self.assertEqual(set(by_basis), {"gaap", "non_gaap"})
        self.assertAlmostEqual(by_basis["gaap"]["actual"], 300.0 / 1400.0, places=4)
        self.assertEqual(by_basis["gaap"]["status"], "met")
        # The non-GAAP row is neither reconciled nor given the GAAP row's status.
        self.assertIsNone(by_basis["non_gaap"]["actual"])
        self.assertEqual(by_basis["non_gaap"]["status"], "pending")
        self.assertNotEqual(by_basis["gaap"]["commitment_id"], by_basis["non_gaap"]["commitment_id"])
        self.assertEqual(guidance["historical_accuracy"]["evaluated"], 1)

    def test_gaap_and_non_gaap_forward_guidance_compares_independently(self):
        analysis = _analysis(
            [
                _evidence("E-GAAP", "We expect full-year FY2027 GAAP operating margin of 20% to 22%."),
                _evidence("E-NG", "We expect full-year FY2027 non-GAAP operating margin of 28% to 30%."),
            ]
        )
        guidance = build_structured_guidance(analysis, as_of="2027-03-01")
        self.assertEqual(len(guidance["commitments"]), 2)
        # Only the reported-basis row is an anchor for the reported model.
        self.assertEqual(guidance["by_metric"]["operating_margin"]["commitment_id"], next(item["commitment_id"] for item in guidance["commitments"] if item["accounting_basis"] == "gaap"))

        comparison = compare_guidance_to_forecast(guidance, {"ebit_margin": [0.30]}, horizon=1, start_year=2027, forecast_currency="USD")
        rows = [row for row in comparison["rows"] if row["metric"] == "operating_margin"]
        self.assertEqual(len(rows), 2)
        by_status = {row["status"]: row for row in rows}
        self.assertEqual(by_status["differ"]["accounting_basis"], "gaap")
        self.assertEqual(by_status["differ"]["forecast_year"], 1)
        self.assertEqual(by_status["incomparable"]["accounting_basis"], "non_gaap")
        self.assertIn("accounting_basis_mismatch", by_status["incomparable"]["reason"])
        self.assertEqual(comparison["summary"]["differ"], 1)
        self.assertEqual(comparison["summary"]["incomparable"], 1)


class FxNeutralForecastComparisonTests(unittest.TestCase):
    """7.2G.2 second review A2: FX-neutral LEVEL guidance never compares to reported forecasts."""

    def test_fx_neutral_revenue_level_is_incomparable_to_a_reported_forecast(self):
        analysis = _analysis([_evidence("E-FX-REV", "We expect full-year FY2027 revenue of $10.0 billion to $10.5 billion on a constant-currency basis.")])
        guidance = build_structured_guidance(analysis, as_of="2027-03-01")
        commitment = guidance["commitments"][0]
        self.assertEqual(commitment["change_type"], "level")
        self.assertEqual(commitment["basis"], "fx_neutral")
        self.assertNotIn("revenue", guidance["by_metric"])

        comparison = compare_guidance_to_forecast(guidance, {"revenue_level": [10200.0]}, horizon=1, start_year=2027, forecast_currency="USD")
        # The row stays visible as incomparable instead of being silently dropped.
        self.assertEqual(len(comparison["rows"]), 1)
        row = comparison["rows"][0]
        self.assertEqual(row["status"], "incomparable")
        self.assertEqual(row["basis"], "fx_neutral")
        self.assertIn("fx_basis_mismatch", row["reason"])
        self.assertEqual(comparison["summary"]["incomparable"], 1)

    def test_reported_basis_revenue_level_still_compares_normally(self):
        analysis = _analysis([_evidence("E-REV-LVL", "We expect full-year FY2027 revenue of $10.0 billion to $10.5 billion.")])
        guidance = build_structured_guidance(analysis, as_of="2027-03-01")
        self.assertEqual(guidance["commitments"][0]["basis"], "reported")
        self.assertIn("revenue", guidance["by_metric"])

        comparison = compare_guidance_to_forecast(guidance, {"revenue_level": [10200.0]}, horizon=1, start_year=2027, forecast_currency="USD")
        self.assertEqual(comparison["rows"][0]["status"], "agree")
        self.assertEqual(comparison["summary"]["agree"], 1)


class BroadenedMetricsTests(unittest.TestCase):
    """WP-D1: ARR/subscription/RPO/bookings/segment/share-count/tax guidance extraction."""

    def test_broadened_metrics_extract_with_bounds_and_segment(self):
        analysis = _analysis(
            [
                _evidence("E-ARR", "We expect ending ARR to grow approximately 3% for FY2027."),
                _evidence("E-SUB", "We expect subscription revenue of between $8.0 billion and $8.2 billion for FY2027."),
                _evidence("E-RPO", "We expect remaining performance obligations of at least $9.0 billion for FY2027."),
                _evidence("E-BOOK", "We expect bookings of up to $5.0 billion for FY2027."),
                _evidence("E-SEG", "We expect Cloud segment revenue of $2.0 billion for FY2027."),
                _evidence("E-SHARES", "We expect diluted share count of approximately 380 million for FY2027."),
                _evidence("E-TAX", "We expect a GAAP tax rate of ~20.5% for FY2027."),
            ]
        )
        guidance = build_structured_guidance(analysis, as_of="2027-03-01")
        by_metric = {item["metric"]: item for item in guidance["commitments"]}
        self.assertAlmostEqual(by_metric["arr_growth"]["low"], 0.03)
        self.assertEqual(by_metric["arr_growth"]["change_type"], "growth_reported")
        self.assertAlmostEqual(by_metric["subscription_revenue"]["low"], 8000.0)
        self.assertAlmostEqual(by_metric["subscription_revenue"]["high"], 8200.0)
        self.assertEqual(by_metric["remaining_performance_obligations"]["bound"], "min")
        self.assertAlmostEqual(by_metric["remaining_performance_obligations"]["low"], 9000.0)
        self.assertEqual(by_metric["bookings"]["bound"], "max")
        self.assertAlmostEqual(by_metric["bookings"]["high"], 5000.0)
        self.assertEqual(by_metric["segment_revenue"]["segment"], "Cloud")
        self.assertAlmostEqual(by_metric["segment_revenue"]["low"], 2000.0)
        self.assertEqual(by_metric["diluted_share_count"]["metric"], "diluted_share_count")
        self.assertAlmostEqual(by_metric["diluted_share_count"]["low"], 380.0)
        self.assertIsNone(by_metric["diluted_share_count"]["currency"])
        self.assertAlmostEqual(by_metric["tax_rate"]["low"], 0.205)
        self.assertEqual(by_metric["tax_rate"]["accounting_basis"], "gaap")

    def test_segment_revenues_do_not_collide(self):
        analysis = _analysis(
            [
                _evidence("E-CLOUD", "We expect Cloud segment revenue of $2.0 billion for FY2027."),
                _evidence("E-DATA", "We expect Data segment revenue of $3.0 billion for FY2027."),
            ]
        )
        guidance = build_structured_guidance(analysis, as_of="2027-03-01")
        segments = [item for item in guidance["commitments"] if item["metric"] == "segment_revenue"]
        self.assertEqual(len(segments), 2)
        self.assertEqual({item["segment"] for item in segments}, {"Cloud", "Data"})
        self.assertEqual(len({item["commitment_id"] for item in segments}), 2)
        self.assertIn("segment_revenue#Cloud", guidance["by_metric"])
        self.assertIn("segment_revenue#Data", guidance["by_metric"])

    def test_repeated_reference_counts_once_and_revision_keeps_history(self):
        from invest.redflags.promise_ledger import build_ledger_inputs

        analysis = _analysis(
            [
                _release_evidence("E1", "We expect full-year FY2027 revenue of $10.0 billion to $10.5 billion.", available_at="2026-10-20T20:00:00Z"),
                _release_evidence("E2", "We expect full-year FY2027 revenue of $10.0 billion to $10.5 billion.", available_at="2026-12-01T20:00:00Z"),
                _release_evidence("E3", "We are raising our full-year FY2027 revenue outlook to $11.0 billion to $11.5 billion.", available_at="2027-01-10T20:00:00Z"),
            ]
        )
        built = build_ledger_inputs(analysis, as_of="2027-03-01")
        revenue = [item for item in built["commitments"] if item["metric"] == "revenue"]
        self.assertEqual(len(revenue), 1)
        self.assertAlmostEqual(revenue[0]["original"]["low"], 10000.0)
        self.assertEqual(len(revenue[0]["revisions"]), 1)
        self.assertAlmostEqual(revenue[0]["revisions"][0]["low"], 11000.0)

    def test_eligible_and_evaluated_counts_exposed_below_credibility_minimum(self):
        guidance = build_structured_guidance({}, as_of="2026-12-01", commitments=_track_record(True))
        self.assertIsNone(guidance["credibility"])
        self.assertEqual(guidance["historical_accuracy"]["eligible"], 1)
        self.assertEqual(guidance["historical_accuracy"]["evaluated"], 1)
        self.assertEqual(guidance["historical_accuracy"]["minimum_evaluated_for_credibility"], MIN_EVALUATED_FOR_CREDIBILITY)
        self.assertEqual(guidance["provenance"]["eligible_count"], 1)
        self.assertEqual(guidance["provenance"]["evaluated_count"], 1)
        self.assertEqual(guidance["provenance"]["credibility_minimum_evaluated"], MIN_EVALUATED_FOR_CREDIBILITY)
        self.assertTrue(any("1 evaluated" in item for item in guidance["limitations"]))


class GuidanceRealReleaseNoiseTests(unittest.TestCase):
    RELEASE = (
        "Adobe Raises FY26 Total Revenue and Non-GAAP EPS Targets. Adobe Raises FY26 Total Revenue and Non-GAAP EPS Targets "
        "AI-first ARR triples year over year and exceeds $500 million. “Adobe delivered record revenue of $6.62 billion "
        "in Q2 reflecting strong AI-driven demand across our customer groups and we are raising our full-year fiscal 2026 "
        "revenue and non-GAAP EPS targets on the strength of that performance,” said Shantanu Narayen, chair and CEO, Adobe.. "
        "Total Adobe Annualized Recurring Revenue (“ARR”) exiting the quarter was $27.10 billion, including approximately $480 million from Semrush.. "
        "The following table summarizes Adobe’s third quarter FY2026 targets: Total revenue $6.67 billion to $6.72 billion. "
        "The following table summarizes Adobe’s third quarter FY2026 targets: Business Professionals & Consumers subscription revenue $1.87 billion to $1.89 billion. "
        "The following table summarizes Adobe’s third quarter FY2026 targets: Earnings per share 1 GAAP: $4.40 to $4.45 Non-GAAP: $6.05 to $6.10. "
        "1 Targets assume non-GAAP operating margin of ~44.0%, GAAP tax rate of ~23.0%, non-GAAP tax rate of ~18.0% and diluted share count of ~395 million for third quarter FY2026.. "
        "The following table summarizes Adobe’s updated FY2026 targets: Total revenue $26.50 billion to $26.60 billion. "
        "The following table summarizes Adobe’s updated FY2026 targets: Business Professionals & Consumers subscription revenue $7.44 billion to $7.48 billion. "
        "The following table summarizes Adobe’s updated FY2026 targets: Creative & Marketing Professionals subscription revenue $18.21 billion to $18.27 billion. "
        "The following table summarizes Adobe’s updated FY2026 targets: Total Adobe ending ARR growth 10.2% year over year. "
        "The following table summarizes Adobe’s updated FY2026 targets: Earnings per share 2 GAAP: $17.90 to $18.00 Non-GAAP: $24.35 to $24.45. "
        "2 Targets assume non-GAAP operating margin of ~45.0%, GAAP tax rate of ~22.5%, non-GAAP tax rate of ~18.0% and diluted share count of ~399 million for FY2026."
    )

    def test_reported_actuals_not_misparsed_as_guidance_and_ranges_preserved(self):
        evidence = [_release_evidence("EARN-ADBE", self.RELEASE, available_at="2026-06-11T20:00:00Z")]
        guidance = build_structured_guidance(_analysis(evidence), as_of="2026-12-20", subject_id="test_co", currency="USD")
        self.assertTrue(guidance["available"])
        revenue = [c for c in guidance["commitments"] if c["metric"] == "revenue" and c["period"] == "FY2026"]
        self.assertEqual(len(revenue), 1)
        self.assertAlmostEqual(revenue[0]["low"], 26500.0)
        self.assertAlmostEqual(revenue[0]["high"], 26600.0)
        # Reported Q2 revenue ($6.62bn) and actual ARR ($27.10bn) are not commitments.
        self.assertFalse(any(c["metric"] == "revenue" and c["low"] == 6620.0 for c in guidance["commitments"]))
        self.assertFalse(any(c["metric"] == "arr" and c["low"] in {27100.0, 500.0} for c in guidance["commitments"]))
        arr_growth = [c for c in guidance["commitments"] if c["metric"] == "arr_growth" and c["period"] == "FY2026"]
        self.assertEqual(len(arr_growth), 1)
        self.assertAlmostEqual(arr_growth[0]["low"], 0.102)
        # Customer-group subscription guidance keeps distinct segment identities instead of overwriting.
        subs = [c for c in guidance["commitments"] if c["metric"] == "subscription_revenue" and c["period"] == "FY2026"]
        self.assertEqual({c["segment"] for c in subs}, {"Business Professionals & Consumers", "Creative & Marketing Professionals"})
        self.assertEqual(len({c["commitment_id"] for c in subs}), 2)
        self.assertIn("subscription_revenue#Business Professionals & Consumers", guidance["by_metric"])
        # EPS/non-GAAP/margin/tax/share-count note fields are captured with basis separation.
        eps = [c for c in guidance["commitments"] if c["metric"] == "eps" and c["period"] == "FY2026"]
        self.assertEqual({(c["accounting_basis"], c["low"], c["high"]) for c in eps}, {("gaap", 17.9, 18.0), ("non_gaap", 24.35, 24.45)})
        margin = [c for c in guidance["commitments"] if c["metric"] == "operating_margin" and c["period"] == "FY2026"]
        self.assertTrue(any(c["accounting_basis"] == "non_gaap" and abs(c["low"] - 0.45) < 1e-9 for c in margin))
        shares = [c for c in guidance["commitments"] if c["metric"] == "diluted_share_count" and c["period"] == "FY2026"]
        self.assertTrue(any(c["low"] == 399.0 for c in shares))


if __name__ == "__main__":
    unittest.main()
